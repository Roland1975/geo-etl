# tests/utils_mock_factories.py
# VERSION ID: 03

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
        h3_res10: int = 613046197090779135,
        h3_res15: int = 613046197090779135,
        infra_types: str = "['primary']::VARCHAR[]"
    ) -> str:
        contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
        orig_key = "origin_h3_cell" if "origin_h3_cell" in contract else "origin_h3_res10"
        anchor_key = "origin_anchor_h3_cell" if "origin_anchor_h3_cell" in contract else "centroid_h3_res15"
        rows = [{
            orig_key: f"{h3_res10}::BIGINT",
            anchor_key: f"{h3_res15}::BIGINT",
            "infra_types": infra_types
        }]
        ContractMockBuilder.create_table(conn, table_name, contract, rows)
        return table_name


class QAHubMockFactory:
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-47] Centralizes the scaffolding required to test the UI QA Hub
    and GeoJSON extractors across the 3-way split (Alias 25 Raw WKB, Alias 26 Flat H3, Alias 27 Smooth Hull).
    [REG-FLT-SEM-01] & [REG-FLT-DEDUP-01] Populates bi-level semantics (basic_category/category, subtype/class)
    and anti-stacking siblings_ids reconciliation.
    """
    @staticmethod
    def build_qa_hub_environment(
        conn: duckdb.DuckDBPyConnection,
        run_dir: Path,
        toi_name: str = "uccle"
    ) -> Dict[str, Path]:
        step_dirs: Dict[str, Path] = {
            "alias_15__filter_entity_store": run_dir / "alias_15__filter_entity_store",
            "alias_20__build_feature_store": run_dir / "alias_20__build_feature_store",
            "alias_25__build_isochrones": run_dir / "alias_25__build_isochrones",
            "alias_26__polyfill_isochrones": run_dir / "alias_26__polyfill_isochrones",
            "alias_27__smooth_isochrones": run_dir / "alias_27__smooth_isochrones",
            "alias_32__assemble_metrics": run_dir / "alias_32__assemble_metrics"
        }
        for d in step_dirs.values():
            d.mkdir(parents=True, exist_ok=True)

        # Mirror exec_40_qa.py role_dirs mapping for direct QAHubExtractor consumption
        step_dirs["semantic_filtering"] = step_dirs["alias_15__filter_entity_store"]
        step_dirs["spatial_feature_store"] = step_dirs["alias_20__build_feature_store"]
        step_dirs["isochrone_raw"] = step_dirs["alias_25__build_isochrones"]
        step_dirs["coverage_matrix"] = step_dirs["alias_26__polyfill_isochrones"]
        step_dirs["isochrone_smoothing"] = step_dirs["alias_27__smooth_isochrones"]
        step_dirs["accessibility_metrics"] = step_dirs["alias_32__assemble_metrics"]

        # 1. Alias 32: Consolidated Metrics (1 POI, 2 physical transit stops via siblings, 1 building)
        pq_path_5 = step_dirs["alias_32__assemble_metrics"] / f"metrics_pedestrian_15m_{toi_name}.parquet"
        contract_5 = ParquetContractValidator.get_metrics_schema_contract()
        rows_5 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "accessible_places_count": "1",
            "accessible_transit_stops_count": "2",
            "accessible_buildings_count": "1"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_metrics", contract_5, rows_5)
        conn.execute(f"COPY mock_alias_metrics TO '{pq_path_5.as_posix()}' (FORMAT PARQUET)")

        # 2a. Alias 25: Raw WKB Isochrones
        contract_25 = ParquetContractValidator.get_raw_isochrone_schema_contract()
        poly_3812 = "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')"
        for mode, contour, tbl_sfx in [("pedestrian", "15", "ped"), ("auto", "5", "auto")]:
            pq_25 = step_dirs["alias_25__build_isochrones"] / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
            ContractMockBuilder.create_table(conn, f"mock_alias_25_{tbl_sfx}", contract_25, [{
                "origin_h3_res10": "622053393961615359::BIGINT",
                "costing": f"'{mode}'",
                "contour": contour,
                "geom_valhalla": poly_3812,
                "is_island": "FALSE"
            }])
            conn.execute(f"COPY mock_alias_25_{tbl_sfx} TO '{pq_25.as_posix()}' (FORMAT PARQUET)")

        # 2b. Alias 26: Flat H3 Coverage Matrix
        contract_26 = ParquetContractValidator.get_flat_h3_schema_contract()
        for mode, contour, tbl_sfx in [("pedestrian", "15", "ped"), ("auto", "5", "auto")]:
            pq_26 = step_dirs["alias_26__polyfill_isochrones"] / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
            ContractMockBuilder.create_table(conn, f"mock_alias_26_{tbl_sfx}", contract_26, [{
                "origin_h3_res10": "622053393961615359::BIGINT",
                "costing": f"'{mode}'",
                "contour": contour,
                "isochrone_h3_cell": "622053393961615359::BIGINT",
                "parent_h3_res9": "999::BIGINT"
            }])
            conn.execute(f"COPY mock_alias_26_{tbl_sfx} TO '{pq_26.as_posix()}' (FORMAT PARQUET)")

        # 2c. Alias 27: Smooth Hulls
        contract_27 = ParquetContractValidator.get_smooth_hull_schema_contract()
        for mode, contour, tbl_sfx in [("pedestrian", "15", "ped"), ("auto", "5", "auto")]:
            pq_27 = step_dirs["alias_27__smooth_isochrones"] / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
            ContractMockBuilder.create_table(conn, f"mock_alias_27_{tbl_sfx}", contract_27, [{
                "origin_h3_res10": "622053393961615359::BIGINT",
                "costing": f"'{mode}'",
                "contour": contour,
                "geom_h3_hull": poly_3812
            }])
            conn.execute(f"COPY mock_alias_27_{tbl_sfx} TO '{pq_27.as_posix()}' (FORMAT PARQUET)")

        # 3. Alias 20: Vertical Feature Store (includes unpacked sibling stop_hub_2 and bld_hub_1)
        pq_path_fs = step_dirs["alias_20__build_feature_store"] / f"feature_store_res10_{toi_name}.parquet"
        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'poi_hub_1'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'stop_hub_1'", "theme": "'transit'", "type": "'stop'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'stop_hub_2'", "theme": "'transit'", "type": "'stop'"},
            {"h3_index": "622053393961615359::BIGINT", "entity_id": "'bld_hub_1'", "theme": "'buildings'", "type": "'building'"}
        ]
        ContractMockBuilder.create_table(conn, "mock_alias_fs", contract_fs, rows_fs)
        conn.execute(f"COPY mock_alias_fs TO '{pq_path_fs.as_posix()}' (FORMAT PARQUET)")

        # 4. Alias 15: Filtered Entities (Places, Transit Stops with siblings_ids, Buildings with subtype/class)
        contract_2 = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)

        pq_path_2 = step_dirs["alias_15__filter_entity_store"] / f"places_place_{toi_name}.parquet"
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_places", contract_2, [{
            "id": "'poi_hub_1'",
            "siblings_ids": "[]::VARCHAR[]",
            "theme": "'places'",
            "type": "'place'",
            "geometry": "ST_GeomFromText('POINT(649010 665010)')",
            "misc": "{'name': 'Test Trattoria', 'basic_category': 'restaurant', 'category': 'italian_restaurant'}"
        }])
        conn.execute(f"COPY mock_alias_filtering_places TO '{pq_path_2.as_posix()}' (FORMAT PARQUET)")

        pq_path_2_t = step_dirs["alias_15__filter_entity_store"] / f"transit_stop_{toi_name}.parquet"
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_transit", contract_2, [{
            "id": "'stop_hub_1'",
            "siblings_ids": "['stop_hub_2']::VARCHAR[]",
            "theme": "'transit'",
            "type": "'stop'",
            "geometry": "ST_GeomFromText('POINT(649020 665020)')",
            "misc": "{'operator': 'STIB', 'name': 'Churchill'}"
        }])
        conn.execute(f"COPY mock_alias_filtering_transit TO '{pq_path_2_t.as_posix()}' (FORMAT PARQUET)")

        pq_path_2_b = step_dirs["alias_15__filter_entity_store"] / f"buildings_building_{toi_name}.parquet"
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_buildings", contract_2, [{
            "id": "'bld_hub_1'",
            "siblings_ids": "[]::VARCHAR[]",
            "theme": "'buildings'",
            "type": "'building'",
            "geometry": "ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649010 665000, 649000 665000))')",
            "misc": "{'subtype': 'residential', 'class': 'house'}"
        }])
        conn.execute(f"COPY mock_alias_filtering_buildings TO '{pq_path_2_b.as_posix()}' (FORMAT PARQUET)")

        return step_dirs