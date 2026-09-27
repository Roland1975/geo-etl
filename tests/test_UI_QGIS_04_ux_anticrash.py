# tests/test_UI_QGIS_04_ux_anticrash.py
# VERSION ID: TUQ41
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_UI_QGIS_04_ux_anticrash(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-04] UX Anti-Crash.
    Ensures all QGIS layers default to unchecked to prevent rendering UI freezes on massive loads.
    Validating on the Step 1/2 generic Parametric Audit layout.
    """
    cell_hex = h3.latlng_to_cell(50.8, 4.3, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 8)
    cell_int = int(cell_hex, 16)

    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    rows = [{
        "id": "'p1'",
        "theme": "'places'",
        "type": "'place'",
        "h3_res8": f"[{cell_int}]::BIGINT[]",
        "h3_res8_str": f"'[{cell_int}]'",
        "misc": "{'categories': {'primary': 'cafe'}}",
        "qgis_misc_str": "'{\"subtype\": \"cafe\"}'"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_poi", contract, rows)
    pq_path = tmp_path / "places_place_test.parquet"
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=[], contours=[], h3_resolution=8)
    generator.generate_audit_workspaces(tmp_path, "step_1")
    
    qgs_file = list((tmp_path / "workspaces" / "details" / "axis_spatial").glob("*.qgs"))[0]
    tree = ET.parse(qgs_file)
    root = tree.getroot()
    
    all_groups = root.findall('.//layer-tree-group')
    for group in all_groups:
        name = group.get('name')
        if not name: continue
        assert group.get('expanded') in ["0", "1"] and group.get('checked') in ["Qt::Unchecked", "Qt::Checked"], f"[UI-QGIS-04] UX Anti-Crash Violation on Group {name}."
        
    data_layers = [l for l in root.findall('.//layer-tree-layer') if l.get('name') not in ["OpenStreetMap", "H3 K-Ring 2 Grid"]]
    for layer in data_layers:
        assert layer.get('expanded') == "0" and layer.get('checked') == "Qt::Unchecked", f"[UI-QGIS-04] UX Anti-Crash Violation on Layer {layer.get('name')}."