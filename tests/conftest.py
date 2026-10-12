# tests/conftest.py
# VERSION ID: 23

import pytest
import duckdb
from typing import Dict, Any, List, Generator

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
    Prevents Fail-Fast crashes during test executions.
    """
    return {
        "engine.mode": "memory",
        "global.toi_name": "test_toi",
        "global.toi": [4.34, 50.80, 4.37, 50.82],
        "global.h3_resolutions": [8, 9, 10],
        "global.segmentize_step_m": 5.0,
        "global.export_parquet": False,
        "global.max_threads": 2,
        "global.parquet_row_group_size": 100000,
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
        "alias_25__build_isochrones.max_threads": 2,
        "alias_25__build_isochrones.valhalla_concurrency": 16,
        "alias_25__build_isochrones.macro_cell_flush_interval": 50,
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
        "alias_30__consolidate_metrics.macro_cell_flush_interval": 50,
        "alias_30__consolidate_metrics.max_threads": 4,
        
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