# tests/conftest.py
# VERSION ID: 13
import os
# [OPTIMIZATION] Disable PROJ network requests to prevent 20-second CDN timeouts during ST_Transform
os.environ["PROJ_NETWORK"] = "OFF"
os.environ["PROJ_DEBUG"] = "OFF"

import duckdb
import pytest
from typing import Generator
from config.settings import StrictConfig

# Re-export ContractMockBuilder for backwards compatibility with existing test files [GLOBAL-ARC-31]
from tests.utils_mock import ContractMockBuilder

@pytest.fixture(scope="session", autouse=True)
def setup_spatial_extension() -> None:
    """
    Installe l'extension spatiale UNE SEULE FOIS pour toute la session Pytest.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial;")
    conn.close()

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """
    [GLOBAL-ARC-1] Global shared fixture for atomic DuckDB memory catalogs.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("LOAD spatial;")
    yield conn
    conn.close()

def get_mock_config() -> StrictConfig:
    """
    [GLOBAL-CFG-1] Provides a strictly compliant configuration dictionary for test isolation.
    Updated for [DAG-ARCHITECTURE].
    """
    conf = StrictConfig()
    conf["engine.mode"] = "memory"
    conf["engine.temp_dir"] = "data/temp_spill"
    conf["engine.max_memory"] = "4GB"
    
    conf["global.overture_base_dir"] = "data/in/overture"
    conf["global.active_toi"] = "test_toi"
    conf["global.toi_test_toi"] = [4.34, 50.80, 4.37, 50.82]
    conf["global.toi_name"] = "test_toi"
    conf["global.toi"] = [4.34, 50.80, 4.37, 50.82]
    
    conf["global.filter_script_path"] = "core/filters.py"
    conf["global.transit_baseline_dir"] = "data/in/transit_baseline"
    conf["ui_portal.sample_size"] = 15  
    
    conf["global.h3_resolutions"] = [8, 9, 10]
    conf["global.segmentize_step_m"] = 5.0
    conf["global.routing_profiles"] = [
        {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9},
        {"mode": "pedestrian", "contour": 5, "origin_res": 11, "target_res": 10},
        {"mode": "bicycle", "contour": 5, "origin_res": 9, "target_res": 9},
        {"mode": "transit", "contour": 15, "origin_res": 9, "target_res": 9}
    ]
    
    # [DAG-ARCHITECTURE] Mock DAG Configuration
    conf["dag.execution_order"] = [
        "alias_mapping", "alias_indexing", "alias_filtering", 
        "alias_feature_store", "alias_routing", "alias_metrics", 
        "alias_topology", "alias_qa"
    ]
    
    executor_mapping = {
        "alias_mapping": "exec_semantic_mapping",
        "alias_indexing": "exec_spatial_indexing",
        "alias_filtering": "exec_semantic_filtering",
        "alias_feature_store": "exec_feature_store",
        "alias_routing": "exec_valhalla_routing",
        "alias_metrics": "exec_metrics_consolidation",
        "alias_topology": "exec_topology_face_to_face",
        "alias_qa": "exec_qa_portal"
    }
    
    for alias in conf["dag.execution_order"]:
        conf[f"{alias}.enabled"] = True
        conf[f"{alias}.executor"] = executor_mapping.get(alias, "dummy_executor")
        
    conf["alias_qa.run_semantic_matrix"] = True
    conf["alias_qa.run_spatial_analytics"] = True
    conf["alias_qa.run_exploration_queries"] = True
    
    # Configuration stricte pour l'alias routing (purgee des vieux step_4)
    conf["alias_routing.isochrone_hull_profiles"] = {
        "auto": {5: {"method": "convex"}, 10: {"method": "convex"}, 15: {"method": "convex"}},
        "pedestrian": {5: {"method": "convex"}, 10: {"method": "convex"}, 15: {"method": "convex"}},
        "bicycle": {5: {"method": "convex"}, 10: {"method": "convex"}, 15: {"method": "convex"}},
        "transit": {15: {"method": "convex"}, 30: {"method": "convex"}, 45: {"method": "convex"}}
    }
    conf["alias_routing.island_area_ratio_thresholds"] = {
        "auto": 0.005, "bicycle": 0.002, "pedestrian": 0.0005, "transit": 0.0005
    }
    conf["alias_routing.valhalla_api_url"] = "http://mock:8002"
    conf["alias_routing.isochrone_smoothing_profiles"] = {}
    conf["alias_routing.habitable_roads_classes"] = ["primary", "residential"]
    conf["alias_routing.valhalla_timeout_sec"] = 30

    conf["global.parquet_row_group_size"] = 5000
    conf["alias_metrics.macro_cell_flush_interval"] = 50
    conf["alias_routing.macro_cell_flush_interval"] = 50
    
    return conf