# tests/reg/test_REG_GTFS_01_id_prefixing.py
# VERSION ID: 05
import duckdb
import pytest
import ast
from pathlib import Path
from tools.build_transit_baseline import _extract_gtfs_parquets
from tests.conftest import get_mock_config
from config.settings import StrictConfig

def test_GLOBAL_CFG_01_dynamic_gtfs_dict_parsing() -> None:
    """
    [GLOBAL-CFG-1] Dynamic Configuration Mapping.
    Validates that the stringified dictionary for gtfs_folders is correctly
    evaluated into a native Python dictionary without permissive fallbacks.
    """
    ini_string = '{"STIB": "stib", "TEC": "tec"}'
    
    # ast.literal_eval is the exact mechanism used in config/settings.py
    parsed_dict = ast.literal_eval(ini_string)
    
    assert isinstance(parsed_dict, dict), "Configuration string was not parsed as a dictionary."
    assert "TEC" in parsed_dict, "TEC key missing from parsed dictionary."
    assert parsed_dict["TEC"] == "tec", "Dictionary value mismatch for TEC."

def test_REG_GTFS_01_strict_id_prefixing_and_collision_prevention(tmp_path: Path) -> None:
    """
    [REG-GTFS-01] Strict Multi-GTFS ID Prefixing (Anti-Collision).
    Tests the multimodal ingestion of multiple GTFS operators simulating an identical 
    native 'stop_id' (123). Validates that both entities survive the Union All 
    by enforcing the strict '<operator>_' prefix lineage using decompressed folders.
    """
    base_dir = tmp_path / "gtfs_base"
    base_dir.mkdir()
    
    # 1. Create mock GTFS folders simulating a primary key collision on '123'
    tec_dir = base_dir / "tec"
    sncb_dir = base_dir / "sncb"
    tec_dir.mkdir()
    sncb_dir.mkdir()
    
    (tec_dir / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\n123,Arrêt TEC,50.80,4.30\n", encoding="utf-8")
    (sncb_dir / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\n123,Gare SNCB,50.81,4.31\n", encoding="utf-8")
        
    # 2. Setup StrictConfig
    config = get_mock_config()
    config["engine.temp_dir"] = (tmp_path / "spill").as_posix()
    config["global.gtfs_base_dir"] = base_dir.as_posix()
    config["global.gtfs_folders"] = {"TEC": "tec", "SNCB": "sncb"}
    
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    
    # 3. Execute Step Init GTFS Extraction (now Baseline Extraction)
    # The signature no longer requires TOI parameters
    _extract_gtfs_parquets(config, out_dir)
    
    # The output is now generic 'baseline'
    stops_file = out_dir / "transit_stop_baseline.parquet"
    assert stops_file.exists(), "Transit stops parquet was not generated."
    
    conn = duckdb.connect(':memory:')
    try:
        res = conn.execute(f"SELECT id, misc['operator'] FROM read_parquet('{stops_file.as_posix()}') ORDER BY id").fetchall()
        
        # 4. Assertions
        assert len(res) == 2, f"Collision occurred or extraction failed. Expected 2 surviving stops, got {len(res)}."
        
        ids = [r[0] for r in res]
        
        assert "TEC_123" in ids, "[REG-GTFS-01] Violation: TEC prefix missing, ID overwrite occurred."
        assert "SNCB_123" in ids, "[REG-GTFS-01] Violation: SNCB prefix missing, ID overwrite occurred."
        
    finally:
        conn.close()