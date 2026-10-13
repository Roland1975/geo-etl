# tests/test_GLOBAL_ARC_14_empty_states.py
# VERSION ID: 11
import duckdb
import pytest
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.logic_35_topology_face_to_face import TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_14_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience & Short-Circuit.
    Ensures gracefully bypassing empty tables while maintaining contract schemas perfectly.
    """
    contract_0 = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit")
    ContractMockBuilder.create_table(memory_db, "mock_empty_0", contract_0, rows=[])
    
    processor1 = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [10])
    processor1.process_feature("mock_empty_0", "out_empty_1", "places", "place")
    
    desc_1 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_1").fetchall()}
    assert desc_1["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_1["h3_res10"] == "BIGINT[]"
    
    processor2 = SemanticFilteringProcessor(memory_db)
    processor2.process_feature("out_empty_1", "out_empty_2", "places", "place")
    
    desc_2 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_2").fetchall()}
    assert desc_2["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_2["siblings_ids"] == "VARCHAR[]"
    
    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
    ContractMockBuilder.create_table(memory_db, "mock_empty", contract, rows=[])
    
    processor3 = FeatureStoreProcessor(memory_db)
    processor3.process_feature_store(["mock_empty"], "out_empty_3", 10)
    
    contract_22 = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
    ContractMockBuilder.create_table(memory_db, "mock_empty_origins", contract_22, rows=[])
    
    processor4 = ValhallaRoutingProcessor(memory_db, config=get_mock_config())
    processor4.process_isochrones("mock_empty_origins", "out_empty_4", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10})
    
    contract_6 = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    ContractMockBuilder.create_table(memory_db, "mock_empty_road", contract_6, rows=[])
    ContractMockBuilder.create_table(memory_db, "mock_empty_bld", contract_6, rows=[])
    
    processor6 = TopologyProcessor(memory_db)
    processor6.process_face_to_face(
        road_expr="mock_empty_road",
        bld_expr="mock_empty_bld",
        out_table_a="out_empty_6_a",
        out_table_b="out_empty_6_b",
        road_params={"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}
    )

    desc_6a = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_6_a").fetchall()}
    assert desc_6a["ray_pt_3812"] == "GEOMETRY"
    
    for t in ["out_empty_1", "out_empty_2", "out_empty_3", "out_empty_4", "out_empty_6_a", "out_empty_6_b"]:
        res = memory_db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()
        count = res[0] if res else 0
        assert count == 0, f"[GLOBAL-ARC-14] Empty State Violation for {t}."