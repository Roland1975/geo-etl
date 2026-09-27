# tests/test_UI_QGIS_07_audit_tree.py
# VERSION ID: TST46
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config, ContractMockBuilder

def test_UI_QGIS_07_3_axis_audit_tree_and_anticrash(tmp_path: Path) -> None:
    """
    [UI-QGIS-07] Verifies the dispersion of QA projects via Parametric K-Ring into specific directories.
    [UI-QGIS-08] Verifies the TOI skeleton generates pure reference grid projects.
    [UI-QGIS-04] Strictly verifies the UX Anti-Crash flags on all new generated nodes.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_ui_07")
    
    try:
        # Georeferenced on Uccle, Brussels
        cell_hex_1 = h3.latlng_to_cell(50.8, 4.3, 10) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 10)
        ring_hexes = h3.grid_disk(cell_hex_1, 1) if hasattr(h3, 'grid_disk') else h3.k_ring(cell_hex_1, 1)
        # Pick a neighbor cell (guaranteed to be within Ring 2 of cell 1)
        cell_hex_2 = [c for c in ring_hexes if c != cell_hex_1][0]
        
        cell_int_1 = int(cell_hex_1, 16)
        cell_int_2 = int(cell_hex_2, 16)
        
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        rows = [
            {
                "id": "'poi_1'",
                "theme": "'places'", "type": "'place'",
                "h3_res10": f"[{cell_int_1}::BIGINT]",
                "h3_res10_str": f"'[{cell_int_1}]'",
                "misc": "{'categories': {'primary': 'restaurant'}}",
                "qgis_misc_str": "'{\"primary\": \"restaurant\"}'"
            },
            {
                "id": "'poi_2'",
                "theme": "'places'", "type": "'place'",
                "h3_res10": f"[{cell_int_2}::BIGINT]",
                "h3_res10_str": f"'[{cell_int_2}]'",
                "misc": "{'categories': {'primary': 'cafe'}}",
                "qgis_misc_str": "'{\"primary\": \"cafe\"}'"
            }
        ]
        
        ContractMockBuilder.create_table(conn, "mock_places", contract, rows)
        pq_path = tmp_path / "places_place_uccle.parquet"
        conn.execute(f"COPY mock_places TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
        
        generator = QGISWorkspaceGenerator(conn, tmp_path, "uccle", [], [], 10)
        generator.generate_audit_workspaces(tmp_path, "test_step")
        
        workspaces_dir = tmp_path / "workspaces"
        assert (workspaces_dir / "details").exists(), "[UI-QGIS-08] 'details' directory missing."
        assert (workspaces_dir / "overview").exists(), "[UI-QGIS-08] 'overview' directory missing."
        assert (workspaces_dir / "toi").exists(), "[UI-QGIS-08] 'toi' directory missing."
        
        # [UI-QGIS-08] Validation of TOI pure grid isolation
        toi_grids = list((workspaces_dir / "toi").glob("*.qgs"))
        assert len(toi_grids) > 0, "[UI-QGIS-08] TOI skeleton grids were not generated."
        
        qgs_toi = toi_grids[0]
        tree_toi = ET.parse(qgs_toi)
        root_toi = tree_toi.getroot()
        feature_layers = [l for l in root_toi.findall('.//layer-tree-layer') if l.get('name') not in ["OpenStreetMap", "H3 K-Ring 5 Grid"]]
        assert len(feature_layers) == 0, "[UI-QGIS-08] TOI workspace must only contain the grid and OSM, no data layers."
        
        # Validation of Details vs Overview scaling
        details_axis1 = list((workspaces_dir / "details" / "axis_spatial").glob("*.qgs"))
        overview_axis1 = list((workspaces_dir / "overview" / "axis_spatial").glob("*.qgs"))
        assert len(details_axis1) == 2, "[UI-QGIS-08] Details mode failed to exhaustively list all centers."
        assert len(overview_axis1) == 1, "[UI-QGIS-08] Greedy Set Cover failed to eliminate redundant K-Ring 2 centers."
        
        # Verify Anti-Crash
        all_groups = root_toi.findall('.//layer-tree-group')
        for g in all_groups:
            name = g.get('name')
            if not name: continue
            assert g.get('expanded') in ["0", "1"], f"[UI-QGIS-04] UX Anti-Crash violation: Group '{name}' has invalid expanded state."
            
        all_layers = root_toi.findall('.//layer-tree-layer')
        for l in all_layers:
            name = l.get('name')
            assert name is not None, "[UI-QGIS-04] A generated layer is missing the 'name' attribute."
            assert l.get('expanded') == "0", f"[UI-QGIS-04] UX Anti-Crash violation: Layer '{name}' is expanded."
            
    finally:
        conn.close()