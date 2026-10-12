# tests/test_GLOBAL_ARC_14_empty_states.py
# VERSION ID: 08
import duckdb
import pytest
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.logic_35_topology_face_to_face import TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

def test_GLOBAL_ARC_14_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience & Short-Circuit.
    [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion).
    Ensures gracefully bypassing empty tables while maintaining contract schemas perfectly.
    Strictly enforces [GLOBAL-ARC-28] by generating the empty mock natively via ContractMockBuilder.
    """
    # [DAG-ARCHITECTURE] Cible le nouvel exécuteur sémantique
    contract_0 = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit")
    ContractMockBuilder.create_table(memory_db, "mock_empty_0", contract_0, rows=[])
    
    # Step 1 Test (H3 Indexation)
    processor1 = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [8])
    processor1.process_feature("mock_empty_0", "out_empty_1", "places", "place")
    
    # Verify Step 1 Output Schema exactly preserved GEOMETRY and H3 Arrays
    desc_1 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_1").fetchall()}
    assert desc_1["geometry"] == "GEOMETRY('EPSG:3812')", f"[GLOBAL-ARC-37] Step 1 Empty State Erosion: Found {desc_1['geometry']} instead of GEOMETRY('EPSG:3812')."
    assert desc_1["h3_res8"] == "BIGINT[]", f"[GLOBAL-ARC-37] Step 1 Empty State Erosion: Found {desc_1['h3_res8']} instead of BIGINT[]."
    
    # Step 2 Test (Semantic Filtering)
    processor2 = SemanticFilteringProcessor(memory_db)
    processor2.process_feature("out_empty_1", "out_empty_2", "places", "place")
    
    # Verify Step 2 Output Schema
    desc_2 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_2").fetchall()}
    assert desc_2["geometry"] == "GEOMETRY('EPSG:3812')", f"[GLOBAL-ARC-37] Step 2 Empty State Erosion: Found {desc_2['geometry']} instead of GEOMETRY('EPSG:3812')."
    assert desc_2["siblings_ids"] == "VARCHAR[]", f"[GLOBAL-ARC-37] Step 2 Empty State Erosion: Found {desc_2['siblings_ids']} instead of VARCHAR[]."
    
    # Create valid mock for downstream
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    ContractMockBuilder.create_table(memory_db, "mock_empty", contract, rows=[])
    
    # Step 3 Test (Feature Store)
    processor3 = FeatureStoreProcessor(memory_db)
    processor3.process_feature_store(["mock_empty"], "out_empty_3", 8)
    
    # Step 4 Test (Coverage Matrix)
    processor4 = ValhallaRoutingProcessor(memory_db, api_url="http://mock", config=get_mock_config())
    processor4.process_isochrones("mock_empty", "out_empty_4", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})
    
    # Step 6 Test (Topology Face-to-Face)
    contract_6 = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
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

    # Verify Step 6 Output Schema [GLOBAL-ARC-37]
    desc_6a = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_6_a").fetchall()}
    assert desc_6a["ray_pt_3812"] == "GEOMETRY", f"[GLOBAL-ARC-37] Step 6 Empty State Erosion: Found {desc_6a['ray_pt_3812']} instead of GEOMETRY."
    
    res1 = memory_db.execute("SELECT COUNT(*) FROM out_empty_1").fetchone()
    count1 = res1[0] if res1 else 0
    res2 = memory_db.execute("SELECT COUNT(*) FROM out_empty_2").fetchone()
    count2 = res2[0] if res2 else 0
    res3 = memory_db.execute("SELECT COUNT(*) FROM out_empty_3").fetchone()
    count3 = res3[0] if res3 else 0
    res4 = memory_db.execute("SELECT COUNT(*) FROM out_empty_4").fetchone()
    count4 = res4[0] if res4 else 0
    res6a = memory_db.execute("SELECT COUNT(*) FROM out_empty_6_a").fetchone()
    count6a = res6a[0] if res6a else 0
    res6b = memory_db.execute("SELECT COUNT(*) FROM out_empty_6_b").fetchone()
    count6b = res6b[0] if res6b else 0
    
    assert count1 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 1."
    assert count2 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 2."
    assert count3 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 3."
    assert count4 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 4."
    assert count6a == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 6 Table A."
    assert count6b == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 6 Table B."