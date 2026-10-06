# tests/conftest.py
# VERSION ID: 08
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
    Évite les dizaines de requêtes HTTP redondantes vers extensions.duckdb.org.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial;")
    conn.close()

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """
    [GLOBAL-ARC-1] Global shared fixture for atomic DuckDB memory catalogs.
    Fournit une connexion FRAÎCHE ET STRICTEMENT ISOLÉE pour chaque test.
    Garantit qu'aucune table temporaire ou UDF ne fuit d'un test à l'autre.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("LOAD spatial;")
    yield conn
    conn.close()

def get_mock_config() -> StrictConfig:
    """
    [GLOBAL-CFG-1] Provides a strictly compliant configuration dictionary for test isolation.
    """
    conf = StrictConfig()
    conf["engine.mode"] = "memory"
    conf["engine.temp_dir"] = "data/temp_spill"
    conf["engine.max_memory"] = "4GB"
    conf["global.toi_name"] = "test_toi"
    conf["global.filter_script_path"] = "core/filters.py"  # Injection de la clé manquante pour la Time Capsule
    conf["global.transit_baseline_dir"] = "data/in/transit_baseline" # [v0.58] Ajout de la clé de découplage
    conf["ui_portal.sample_size"] = 15  
    
    # [v0.68] Cross-step parameters promoted to global namespace
    conf["global.h3_resolutions"] = [8, 9, 10]
    conf["global.segmentize_step_m"] = 5.0
    conf["global.routing_profiles"] = [
        {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9},
        {"mode": "pedestrian", "contour": 5, "origin_res": 11, "target_res": 10},
        {"mode": "bicycle", "contour": 5, "origin_res": 9, "target_res": 9},
        {"mode": "transit", "contour": 15, "origin_res": 9, "target_res": 9}
    ]
    
    # [v0.55b] Explicitly adding the missing required hull profiles for tests bypassing standard INI loading
    conf["step_4.isochrone_hull_profiles"] = {
        "auto": {5: {"method": "convex"}, 10: {"method": "convex"}, 15: {"method": "convex"}},
        "pedestrian": {5: {"method": "convex"}, 10: {"method": "convex"}, 15: {"method": "convex"}},
        "bicycle": {5: {"method": "convex"}, 10: {"method": "convex"}, 15: {"method": "convex"}},
        "transit": {15: {"method": "convex"}, 30: {"method": "convex"}, 45: {"method": "convex"}}
    }
    
    # [v0.59] Topological Island Detection Thresholds required by StrictConfig
    conf["step_4.island_area_ratio_thresholds"] = {
        "auto": 0.005, 
        "bicycle": 0.002, 
        "pedestrian": 0.0005, 
        "transit": 0.0005
    }
    
    # [v0.61] Explicitly adding QA Orchestration flags
    conf["step_99.enabled"] = True
    conf["step_99.run_semantic_matrix"] = True
    conf["step_99.run_spatial_analytics"] = True
    conf["step_99.run_exploration_queries"] = True
    for i in range(6):
        conf[f"step_99.load_step_{i}_current_run"] = True
        conf[f"step_99.in_fallback_dir_step_{i}"] = f"data/in/step_{i}_stable"
    
    return conf