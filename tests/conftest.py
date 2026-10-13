# tests/conftest.py
# VERSION ID: 30

import pytest
import duckdb
from pathlib import Path
from typing import Dict, Any, List, Generator, Optional

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

def get_mock_config() -> Dict[str, Any]:
    """
    Provides a globally compliant StrictConfig mock utilizing the new DAG alias naming.
    [GLOBAL-ARC-25] Includes the new unified hardware profiles, routing constraints, and elastic RAM.
    """
    return {
        "engine.mode": "memory",
        "engine.active_profile": "fair",
        "global.cpu_max_workers": 2,
        "global.io_max_workers": 4,
        "global.spatial_batch_size_cpu": 10,
        "global.spatial_batch_size_io": 10,
        "global.parquet_row_group_size": 100000,
        "engine.max_memory_per_thread": "1GB",
        "engine.max_memory_global": "4GB",
        "global.toi_name": "test_toi",
        "global.toi": [4.34, 50.80, 4.37, 50.82],
        "global.h3_resolutions": [8, 9, 10],
        "global.segmentize_step_m": 5.0,
        "global.export_parquet": False,
        "global.transit_baseline_dir": "data/baselines/transit",
        "global.overture_base_dir": "data/in/overture",
        "global.routing_profiles": [
            {"mode": "pedestrian", "contour": 5, "origin_res": 11, "target_res": 10},
            {"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9},
            {"mode": "auto", "contour": 15, "origin_res": 8, "target_res": 9}
        ],
        "dag.execution_order": [
            "alias_05__ingest_overture_transit",
            "alias_10__build_entity_store",
            "alias_15__filter_entity_store",
            "alias_20__build_feature_store",
            "alias_22__build_isochrone_origins",
            "alias_25__build_isochrones",
            "alias_27__build_spatial_lookups",
            "alias_30__consolidate_metrics",
            "alias_35__topology_face_to_face",
            "alias_40__qa"
        ],
        
        "alias_05__ingest_overture_transit.enabled": True,
        "alias_05__ingest_overture_transit.overture_release": "2024-04-16",
        "alias_05__ingest_overture_transit.overture_source_dataset": "overture",
        "alias_05__ingest_overture_transit.places_place": True,
        "alias_05__ingest_overture_transit.buildings_building": True,
        "alias_05__ingest_overture_transit.transportation_segment": True,
        
        "alias_10__build_entity_store.enabled": True,
        "alias_10__build_entity_store.places_place": True,
        "alias_10__build_entity_store.buildings_building": True,
        "alias_10__build_entity_store.transportation_segment": True,
        
        "alias_15__filter_entity_store.enabled": True,
        "alias_15__filter_entity_store.places_place": True,
        "alias_15__filter_entity_store.buildings_building": True,
        "alias_15__filter_entity_store.transportation_segment": True,
        "alias_15__filter_entity_store.places_place_categories": ["cafe"],
        "alias_15__filter_entity_store.buildings_building_categories": ["*"],
        "alias_15__filter_entity_store.transportation_segment_categories": ["primary"],
        "alias_15__filter_entity_store.confidence": 0.7,
        "alias_15__filter_entity_store.building_min_area_m2": 20.0,
        "alias_15__filter_entity_store.dedup_h3_resolution": 15,
        
        "alias_20__build_feature_store.enabled": True,
        "alias_20__build_feature_store.target_resolutions": [9, 10],
        "alias_20__build_feature_store.places_place": True,
        "alias_20__build_feature_store.buildings_building": True,

        "alias_22__build_isochrone_origins.enabled": True,
        "alias_22__build_isochrone_origins.depends_on": ["alias_15__filter_entity_store"],
        "alias_22__build_isochrone_origins.load_alias_15__filter_entity_store_current_run": True,

        "alias_27__build_spatial_lookups.enabled": True,
        "alias_27__build_spatial_lookups.depends_on": ["alias_15__filter_entity_store"],
        "alias_27__build_spatial_lookups.load_alias_15__filter_entity_store_current_run": True,
        
        "alias_25__build_isochrones.enabled": True,
        "alias_25__build_isochrones.depends_on": ["alias_15__filter_entity_store", "alias_22__build_isochrone_origins"],
        "alias_25__build_isochrones.load_alias_15__filter_entity_store_current_run": True,
        "alias_25__build_isochrones.load_alias_22__build_isochrone_origins_current_run": True,
        "alias_25__build_isochrones.valhalla_api_url": "http://localhost:8002",
        "alias_25__build_isochrones.valhalla_timeout_sec": 30,
        "alias_25__build_isochrones.island_area_ratio_thresholds": '{"pedestrian": 0.1, "bicycle": 0.1, "auto": 0.1, "transit": 0.1}',
        "alias_25__build_isochrones.isochrone_smoothing_profiles": {},
        "alias_25__build_isochrones.isochrone_hull_profiles": {
            "pedestrian": {5: {"method": "concave", "ratio": 0.2, "tolerance": 0.001}},
            "auto": {
                5: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                10: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                15: {"method": "concave", "ratio": 0.2, "tolerance": 0.001}
            }
        },
        "alias_25__build_isochrones.habitable_roads_classes": ["primary", "secondary", "residential"],
        
        "alias_30__consolidate_metrics.enabled": True,
        "alias_30__consolidate_metrics.depends_on": ["alias_20__build_feature_store", "alias_25__build_isochrones", "alias_27__build_spatial_lookups"],
        "alias_30__consolidate_metrics.load_alias_20__build_feature_store_current_run": True,
        "alias_30__consolidate_metrics.load_alias_25__build_isochrones_current_run": True,
        "alias_30__consolidate_metrics.load_alias_27__build_spatial_lookups_current_run": True,
        
        "alias_35__topology_face_to_face.enabled": True,
        "alias_35__topology_face_to_face.road_parameters": '{"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}',
        
        "alias_40__qa.enabled": True,
        "alias_40__qa.run_semantic_matrix": True,
        "alias_40__qa.run_spatial_analytics": True,
        "alias_40__qa.run_exploration_queries": True,
        "ui_portal.sample_size": 5
    }

class ContractMockBuilder:
    """
    [GLOBAL-ARC-28] Native SQL Mocking utility.
    Forces unit tests to generate DuckDB tables that strictly adhere
    to the YAML SSOT contracts instead of relying on loose Pandas conversions.
    """
    @staticmethod
    def create_table(conn: duckdb.DuckDBPyConnection, table_name: str, contract: Dict[str, str], rows: List[Dict[str, Any]]) -> None:
        clean_contract = {}
        for name, dtype in contract.items():
            if dtype == "STRUCT" or name == "misc":
                clean_contract[name] = "STRUCT(category VARCHAR, class VARCHAR, subtype VARCHAR, confidence DOUBLE, name VARCHAR, \"primary\" VARCHAR, alternate VARCHAR[], operator VARCHAR, route_short_name VARCHAR, route_long_name VARCHAR, route_type VARCHAR, stop_code VARCHAR, is_underground BOOLEAN, has_parts BOOLEAN, height DOUBLE, num_floors INTEGER, street VARCHAR, number VARCHAR, names STRUCT(\"primary\" VARCHAR), categories STRUCT(\"primary\" VARCHAR, alternate VARCHAR[]))"
            elif dtype.startswith("STRUCT"):
                clean_contract[name] = dtype.replace("primary", '"primary"')
            else:
                clean_contract[name] = dtype

        cols_def = ", ".join([f"{name} {dtype}" for name, dtype in clean_contract.items()])
        
        try:
            cmd = "CREATE " + f"TABLE {table_name} ({cols_def})"
            conn.execute(cmd)
        except Exception as e:
            import pytest
            pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to create table: {e}")
        
        if rows:
            for row in rows:
                if not row:
                    cols = ", ".join(clean_contract.keys())
                    vals = ", ".join(["NULL"] * len(clean_contract))
                else:
                    if "confidence" in row and "misc" in row:
                        misc_str = str(row["misc"]).strip()
                        if misc_str.endswith("}"):
                            row["misc"] = misc_str[:-1] + f", 'confidence': {row['confidence']}}}"
                    
                    valid_keys = []
                    valid_vals = []
                    for k, v in row.items():
                        if k in clean_contract:
                            valid_keys.append(k)
                            valid_vals.append(str(v))
                    
                    if not valid_keys:
                        continue
                        
                    cols = ", ".join(valid_keys)
                    vals = ", ".join(valid_vals)
                
                try:
                    conn.execute(f"INSERT INTO {table_name} ({cols}) VALUES ({vals})")
                except Exception as e:
                    import pytest
                    pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to insert data: {e}\nSQL: INSERT INTO {table_name} ({cols}) VALUES ({vals})")

class ValhallaMockFactory:
    """
    Centralizes the repetitive setup logic for Valhalla tests (API mocking & Routing Origins tables).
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
        from core.parquet_contracts import ParquetContractValidator
        contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
        rows = [{
            "origin_h3_res10": f"{h3_res10}::BIGINT",
            "centroid_h3_res15": f"{h3_res15}::BIGINT",
            "infra_types": infra_types
        }]
        ContractMockBuilder.create_table(conn, table_name, contract, rows)
        return table_name

class QAHubMockFactory:
    """
    Centralizes the heavy scaffolding required to test the UI QA Hub and GeoJSON extractors.
    """
    @staticmethod
    def build_qa_hub_environment(conn: duckdb.DuckDBPyConnection, run_dir: Path, toi_name: str = "uccle") -> Dict[str, Path]:
        from core.parquet_contracts import ParquetContractValidator
        
        step_dirs = {
            "alias_15__filter_entity_store": run_dir / "alias_15__filter_entity_store",
            "alias_25__build_isochrones": run_dir / "alias_25__build_isochrones",
            "alias_30__consolidate_metrics": run_dir / "alias_30__consolidate_metrics"
        }
        for d in step_dirs.values():
            d.mkdir(parents=True, exist_ok=True)
            
        # Metrics
        pq_path_5 = step_dirs["alias_30__consolidate_metrics"] / f"metrics_pedestrian_15m_{toi_name}.parquet"
        contract_5 = ParquetContractValidator.get_metrics_schema_contract()
        rows_5 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "accessible_places_count": "1",
            "accessible_transit_stops_count": "1",
            "accessible_buildings_count": "5",
            "accessible_places_ids": "['poi_hub_1']::VARCHAR[]",
            "accessible_transit_stops_ids": "['stop_hub_1']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_metrics", contract_5, rows_5)
        conn.execute(f"COPY mock_alias_metrics TO '{pq_path_5.as_posix()}' (FORMAT PARQUET)")
        
        # Routing - Pedestrian 15m (For Spoke extraction)
        pq_path_4_ped = step_dirs["alias_25__build_isochrones"] / f"isochrones_pedestrian_15m_{toi_name}.parquet"
        contract_4 = ParquetContractValidator.get_coverage_schema_contract(target_res=10)
        rows_4_ped = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "h3_cell_res10": "622053393961615359::BIGINT",
            "parent_h3_res9": "999::BIGINT",
            "geom_valhalla": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
            "geom_h3_hull": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_routing_ped", contract_4, rows_4_ped)
        conn.execute(f"COPY mock_alias_routing_ped TO '{pq_path_4_ped.as_posix()}' (FORMAT PARQUET)")

        # Routing - Auto 5m (For GeoJSON Portal UI Laboratory tests)
        pq_path_4_auto = step_dirs["alias_25__build_isochrones"] / f"isochrones_auto_5m_{toi_name}.parquet"
        rows_4_auto = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "5",
            "h3_cell_res10": "622053393961615359::BIGINT",
            "parent_h3_res9": "999::BIGINT",
            "geom_valhalla": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
            "geom_h3_hull": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_routing_auto", contract_4, rows_4_auto)
        conn.execute(f"COPY mock_alias_routing_auto TO '{pq_path_4_auto.as_posix()}' (FORMAT PARQUET)")
        
        # Filtering - Places
        pq_path_2 = step_dirs["alias_15__filter_entity_store"] / f"places_place_{toi_name}.parquet"
        contract_2 = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        rows_2 = [{
            "id": "'poi_hub_1'",
            "theme": "'places'", "type": "'place'",
            "geometry": "ST_GeomFromText('POINT(649010 665010)')",
            "misc": "{'categories': {'primary': 'bakery'}, 'names': {'primary': 'Le Pain Quotidien'}}",
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_places", contract_2, rows_2)
        conn.execute(f"COPY mock_alias_filtering_places TO '{pq_path_2.as_posix()}' (FORMAT PARQUET)")

        # Filtering - Transit
        pq_path_2_t = step_dirs["alias_15__filter_entity_store"] / f"transit_stop_{toi_name}.parquet"
        contract_2_t = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        rows_2_t = [{
            "id": "'stop_hub_1'",
            "theme": "'transit'", "type": "'stop'",
            "geometry": "ST_GeomFromText('POINT(649020 665020)')",
            "misc": "{'operator': 'STIB', 'name': 'Gare Centrale'}",
        }]
        ContractMockBuilder.create_table(conn, "mock_alias_filtering_transit", contract_2_t, rows_2_t)
        conn.execute(f"COPY mock_alias_filtering_transit TO '{pq_path_2_t.as_posix()}' (FORMAT PARQUET)")
        
        return step_dirs