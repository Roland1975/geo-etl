# tests/global_arc/test_GLOBAL_ARC_14_empty_states.py
# VERSION ID: 15

import duckdb
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_build_feature_store import FeatureStoreProcessor
from core.logic_build_isochrones import ValhallaRoutingProcessor
from core.logic_topology_face_to_face import TopologyProcessor
from core.logic_build_context_store_res10 import ContextStoreRes10Processor
from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def test_GLOBAL_ARC_14_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience & Short-Circuit.
    [GLOBAL-ARC-37] Ensures empty tables preserve strict EPSG:3812 CRS metadata and MAP/STRUCT types across all stages.
    """
    cfg = get_mock_config()
    contract_ingest = ParquetContractValidator._get_contract("exec_ingest_overture_transit")
    ContractMockBuilder.create_table(memory_db, "mock_empty_0", contract_ingest, rows=[])

    processor1 = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [10], config=cfg)
    processor1.process_feature("mock_empty_0", "out_empty_1", "places", "place")

    desc_1 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_1").fetchall()}
    assert desc_1["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_1["h3_res10"] == "BIGINT[]"

    processor1b = EntityClippedStoreProcessor(memory_db, h3_resolutions=[10], active_h3_resolution=10, config=cfg)
    processor1b.process_feature("out_empty_1", "out_empty_1b", "places", "place", stream_view=True)
    desc_1b = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_1b").fetchall()}
    assert desc_1b["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_1b["h3_cell"] == "BIGINT"

    processor2 = SemanticFilteringProcessor(memory_db, config=cfg)
    processor2.process_feature("out_empty_1b", "out_empty_2", "places", "place")

    desc_2 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_2").fetchall()}
    assert desc_2["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_2["siblings_ids"] == "VARCHAR[]"

    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
    ContractMockBuilder.create_table(memory_db, "mock_empty", contract, rows=[])

    processor3 = FeatureStoreProcessor(memory_db, config=cfg)
    processor3.process_feature_store(["mock_empty"], "out_empty_3", 10)

    contract_origins = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
    ContractMockBuilder.create_table(memory_db, "mock_empty_origins", contract_origins, rows=[])

    processor4 = ValhallaRoutingProcessor(memory_db, config=cfg)
    processor4.process_isochrones(
        "mock_empty_origins", "out_empty_4", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10}
    )

    contract_topo = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    ContractMockBuilder.create_table(memory_db, "mock_empty_road", contract_topo, rows=[])
    ContractMockBuilder.create_table(memory_db, "mock_empty_bld", contract_topo, rows=[])

    processor6 = TopologyProcessor(memory_db, config=cfg)
    processor6.process_face_to_face(
        road_expr="mock_empty_road",
        bld_expr="mock_empty_bld",
        out_table_a="out_empty_6_a",
        out_table_b="out_empty_6_b",
        road_params={"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}
    )

    desc_6a = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_6_a").fetchall()}
    assert desc_6a["ray_pt_3812"] == "GEOMETRY('EPSG:3812')"

    processor51 = ContextStoreRes10Processor(memory_db, config=cfg)
    processor51.process_context_store(
        flt_tables={},
        topo_store_expr=None,
        fs_res9_expr=None,
        polyfill_exprs={},
        output_table_name="out_empty_51"
    )
    desc_51 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_51").fetchall()}
    assert desc_51["accessibility_flags"] == "MAP(VARCHAR, BOOLEAN)"

    processor52 = WideFeatureTableRes11Processor(memory_db, config=cfg)
    processor52.process_wide_table(
        context_res10_expr="out_empty_51",
        flt_tables={},
        topo_store_expr=None,
        output_table_name="out_empty_52",
        only_eligible_res10_cells=True
    )
    desc_52 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_52").fetchall()}
    assert desc_52["h3_res11"] == "BIGINT"

    for t in [
        "out_empty_1", "out_empty_1b", "out_empty_2", "out_empty_3", "out_empty_4",
        "out_empty_6_a", "out_empty_6_b", "out_empty_51", "out_empty_52"
    ]:
        res = memory_db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()
        count = res[0] if res else 0
        assert count == 0, f"[GLOBAL-ARC-14] Empty State Violation for {t}."