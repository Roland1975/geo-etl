# tests/utils_mock_factories.py
# VERSION ID: 06

import duckdb
from pathlib import Path
from typing import Dict, Any, List, Optional

from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder


class ValhallaMockFactory:
    """
    [GLOBAL-ARC-28] Centralizes the setup logic for Valhalla tests (API mocking & Routing Origins tables).
    """
    @staticmethod
    def setup_mock_valhalla_response(mock_post: Any, coords: Optional[List[List[List[float]]]] = None) -> None:
        if coords is None:
            coords = [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]
        mock_post.return_value.json.return_value = {
            "features": [{"geometry": {"type": "Polygon", "coordinates": coords}}]
        }
        mock_post.return_value.raise_for_status.return_value = None

    @staticmethod
    def create_mock_routing_origins(
        conn: duckdb.DuckDBPyConnection,
        table_name: str = "mock_origins",
        origin_cell: int = 613046197090779135,
        anchor_cell: int = 613046197090779135,
        infra_types: str = "['primary']::VARCHAR[]"
    ) -> str:
        contract = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        rows = [{
            "origin_h3_cell": f"{origin_cell}::BIGINT",
            "origin_anchor_h3_cell": f"{anchor_cell}::BIGINT",
            "infra_types": infra_types
        }]
        ContractMockBuilder.create_table(conn, table_name, contract, rows)
        return table_name


class QAHubMockFactory:
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-47] Centralizes the scaffolding required to test the UI QA Hub
    and GeoJSON extractors across the 3-way split (build_isochrones, polyfill_isochrones, smooth_isochrones).
    [REG-FLT-SEM-01] & [REG-FLT-DEDUP-01] Populates bi-level semantics (basic_category/category, subtype/class)
    and anti-stacking siblings_ids reconciliation.
    """
    @staticmethod
    def build_qa_hub_environment(
        conn: duckdb.DuckDBPyConnection,
        run_dir: Path,
        toi_name: str = "uccle"
    ) -> Dict[str, Path]:
        stage_dirs: Dict[str, Path] = {
            "filter_entity_store": run_dir / "filter_entity_store",
            "build_feature_store": run_dir / "build_feature_store",
            "build_isochrones": run_dir / "build_isochrones",
            "polyfill_isochrones": run_dir / "polyfill_isochrones",
            "smooth_isochrones": run_dir / "smooth_isochrones",
            "assemble_metrics": run_dir / "assemble_metrics"
        }
        for d in stage_dirs.values():
            d.mkdir(parents=True, exist_ok=True)

        stage_dirs["semantic_filtering"] = stage_dirs["filter_entity_store"]
        stage_dirs["spatial_feature_store"] = stage_dirs["build_feature_store"]
        stage_dirs["isochrone_raw"] = stage_dirs["build_isochrones"]
        stage_dirs["coverage_matrix"] = stage_dirs["polyfill_isochrones"]
        stage_dirs["isochrone_smoothing"] = stage_dirs["smooth_isochrones"]
        stage_dirs["accessibility_metrics"] = stage_dirs["assemble_metrics"]

        pq_path_metrics = stage_dirs["assemble_metrics"] / f"metrics_pedestrian_15m_{toi_name}.parquet"
        contract_metrics = ParquetContractValidator.get_metrics_schema_contract()
        rows_metrics = [{
            "origin_h3_cell": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "accessible_places_count": "1",
            "accessible_transit_stops_count": "2",
            "accessible_transit_routes_count": "1",
            "accessible_buildings_count": "1"
        }]
        ContractMockBuilder.create_table(conn, "mock_stage_metrics", contract_metrics, rows_metrics)
        conn.execute(f"COPY mock_stage_metrics TO '{pq_path_metrics.as_posix()}' (FORMAT PARQUET)")

        contract_raw = ParquetContractValidator.get_raw_isochrone_schema_contract()
        poly_3812 = "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')"
        for mode, contour, tbl_sfx in [("pedestrian", "15", "ped"), ("auto", "5", "auto")]:
            pq_raw = stage_dirs["build_isochrones"] / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
            ContractMockBuilder.create_table(conn, f"mock_raw_iso_{tbl_sfx}", contract_raw, [{
                "origin_h3_cell": "622053393961615359::BIGINT",
                "costing": f"'{mode}'",
                "contour": contour,
                "geom_valhalla": poly_3812,
                "is_island": "FALSE"
            }])
            conn.execute(f"COPY mock_raw_iso_{tbl_sfx} TO '{pq_raw.as_posix()}' (FORMAT PARQUET)")

        contract_flat = ParquetContractValidator.get_flat_h3_schema_contract()
        for mode, contour, tbl_sfx in [("pedestrian", "15", "ped"), ("auto", "5", "auto")]:
            pq_flat = stage_dirs["polyfill_isochrones"] / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
            ContractMockBuilder.create_table(conn, f"mock_flat_iso_{tbl_sfx}", contract_flat, [{
                "origin_h3_cell": "622053393961615359::BIGINT",
                "costing": f"'{mode}'",
                "contour": contour,
                "isochrone_h3_cell": "622053393961615359::BIGINT",
                "parent_h3_cell": "999::BIGINT"
            }])
            conn.execute(f"COPY mock_flat_iso_{tbl_sfx} TO '{pq_flat.as_posix()}' (FORMAT PARQUET)")

        contract_smooth = ParquetContractValidator.get_smooth_hull_schema_contract()
        for mode, contour, tbl_sfx in [("pedestrian", "15", "ped"), ("auto", "5", "auto")]:
            pq_smooth = stage_dirs["smooth_isochrones"] / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
            ContractMockBuilder.create_table(conn, f"mock_smooth_iso_{tbl_sfx}", contract_smooth, [{
                "origin_h3_cell": "622053393961615359::BIGINT",
                "costing": f"'{mode}'",
                "contour": contour,
                "geom_h3_hull": poly_3812
            }])
            conn.execute(f"COPY mock_smooth_iso_{tbl_sfx} TO '{pq_smooth.as_posix()}' (FORMAT PARQUET)")

        pq_path_fs = stage_dirs["build_feature_store"] / f"feature_store_res9_{toi_name}.parquet"
        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'poi_hub_1'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'stop_hub_1'", "theme": "'transit'", "type": "'stop'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'stop_hub_2'", "theme": "'transit'", "type": "'stop'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'route_hub_1'", "theme": "'transit'", "type": "'route'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'bld_hub_1'", "theme": "'buildings'", "type": "'building'"}
        ]
        ContractMockBuilder.create_table(conn, "mock_stage_fs", contract_fs, rows_fs)
        conn.execute(f"COPY mock_stage_fs TO '{pq_path_fs.as_posix()}' (FORMAT PARQUET)")

        contract_flt = ParquetContractValidator.get_master_schema_contract([9], include_siblings=True)

        pq_path_places = stage_dirs["filter_entity_store"] / f"places_place_{toi_name}.parquet"
        ContractMockBuilder.create_table(conn, "mock_filtering_places", contract_flt, [{
            "id": "'poi_hub_1'",
            "siblings_ids": "[]::VARCHAR[]",
            "theme": "'places'",
            "type": "'place'",
            "geometry": "ST_GeomFromText('POINT(649010 665010)')",
            "misc": "{'name': 'Test Trattoria', 'basic_category': 'restaurant', 'category': 'italian_restaurant'}"
        }])
        conn.execute(f"COPY mock_filtering_places TO '{pq_path_places.as_posix()}' (FORMAT PARQUET)")

        pq_path_transit = stage_dirs["filter_entity_store"] / f"transit_stop_{toi_name}.parquet"
        ContractMockBuilder.create_table(conn, "mock_filtering_transit", contract_flt, [{
            "id": "'stop_hub_1'",
            "siblings_ids": "['stop_hub_2']::VARCHAR[]",
            "theme": "'transit'",
            "type": "'stop'",
            "geometry": "ST_GeomFromText('POINT(649020 665020)')",
            "misc": "{'operator': 'STIB', 'name': 'Churchill'}"
        }])
        conn.execute(f"COPY mock_filtering_transit TO '{pq_path_transit.as_posix()}' (FORMAT PARQUET)")

        pq_path_buildings = stage_dirs["filter_entity_store"] / f"buildings_building_{toi_name}.parquet"
        ContractMockBuilder.create_table(conn, "mock_filtering_buildings", contract_flt, [{
            "id": "'bld_hub_1'",
            "siblings_ids": "[]::VARCHAR[]",
            "theme": "'buildings'",
            "type": "'building'",
            "geometry": "ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649010 665000, 649000 665000))')",
            "misc": "{'subtype': 'residential', 'class': 'house'}"
        }])
        conn.execute(f"COPY mock_filtering_buildings TO '{pq_path_buildings.as_posix()}' (FORMAT PARQUET)")

        return stage_dirs