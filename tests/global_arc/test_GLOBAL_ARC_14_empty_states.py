# tests/global_arc/test_GLOBAL_ARC_14_empty_states.py
# VERSION ID: 19

from pathlib import Path
from typing import List
import duckdb
import yaml

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_build_division_store import DIVISION_LEVELS, DivisionStoreProcessor
from core.logic_build_super_entity_store import SuperEntityStoreProcessor
from core.logic_build_feature_store import FeatureStoreProcessor
from core.logic_build_isochrone_origins import IsochroneOriginsProcessor
from core.logic_build_isochrones import ValhallaRoutingProcessor
from core.logic_polyfill_isochrones import IsochronePolyfillProcessor
from core.logic_smooth_isochrones import IsochroneSmoothingProcessor
from core.logic_compute_metrics import MetricsComputeProcessor
from core.logic_assemble_metrics import MetricsAssembleProcessor
from core.logic_topology_face_to_face import TopologyProcessor
from core.logic_build_context_store_res10 import ContextStoreRes10Processor
from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils_logging_cli import get_latest_doc_version
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def _get_arc_14_perimeters() -> List[str]:
    latest_ver = get_latest_doc_version()
    specs_dir = Path(f"docs/{latest_ver}/yaml/specs")
    if not specs_dir.exists():
        return []
    for yf in sorted(specs_dir.rglob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
        for spec in data.get("specifications", []):
            if spec.get("id") == "GLOBAL-ARC-14":
                return [str(p) for p in spec.get("perimeters", []) if str(p) != "GLOBAL"]
    return []


def test_GLOBAL_ARC_14_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience & Short-Circuit.
    [GLOBAL-ARC-37] Ensures empty tables preserve strict EPSG:3812 CRS metadata and MAP/STRUCT types across all stages,
    and dynamically verifies that 100% of stages declared in GLOBAL-ARC-14 perimeters are covered.
    """
    cfg = get_mock_config()
    contract_ingest = ParquetContractValidator._get_contract("exec_ingest_overture_transit")
    ContractMockBuilder.create_table(memory_db, "mock_empty_0", contract_ingest, rows=[])

    processor1 = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [10], config=cfg)
    processor1.process_feature("mock_empty_0", "out_empty_10", "places", "place")
    desc_10 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_10").fetchall()}
    assert desc_10["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_10["has_name"] == "BOOLEAN"
    assert desc_10["h3_res10"] == "BIGINT[]"

    processor11 = EntityClippedStoreProcessor(memory_db, h3_resolutions=[10], active_h3_resolution=10, config=cfg)
    processor11.process_feature("out_empty_10", "out_empty_11", "places", "place", stream_view=True)
    desc_11 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_11").fetchall()}
    assert desc_11["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_11["has_name"] == "BOOLEAN"
    assert desc_11["h3_cell"] == "BIGINT"

    processor12 = SemanticFilteringProcessor(memory_db, config=cfg)
    processor12.process_feature("out_empty_11", "out_empty_12", "places", "place")
    desc_12 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_12").fetchall()}
    assert desc_12["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_12["has_name"] == "BOOLEAN"
    assert desc_12["siblings_ids"] == "VARCHAR[]"

    processor15 = DivisionStoreProcessor(memory_db, config=cfg)
    empty_div_levels = {lvl: f"out_empty_15_{lbl}" for lvl, lbl, _ in DIVISION_LEVELS}
    processor15.process_divisions(None, None, empty_div_levels, "out_empty_15_bridge")
    desc_15_l1 = {row[0]: row[1] for row in memory_db.execute(f"DESCRIBE {empty_div_levels[1]}").fetchall()}
    desc_15_br = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_15_bridge").fetchall()}
    assert desc_15_l1["geometry"] == "GEOMETRY('EPSG:3812')"
    assert desc_15_br["h3_cell"] == "BIGINT"

    processor18 = SuperEntityStoreProcessor(memory_db, config=cfg)
    processor18.process_super_entities({}, None, None, "out_empty_18_atomic", "out_empty_18_sites")
    desc_18a = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_18_atomic").fetchall()}
    desc_18s = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_18_sites").fetchall()}
    assert desc_18a["has_name"] == "BOOLEAN"
    assert desc_18s["addresses"].endswith("[]")

    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
    ContractMockBuilder.create_table(memory_db, "mock_empty", contract, rows=[])

    processor20 = FeatureStoreProcessor(memory_db, config=cfg)
    processor20.process_feature_store(["mock_empty"], "out_empty_20", 10)

    processor30 = IsochroneOriginsProcessor(memory_db, config=cfg)
    processor30.process_origins({}, "out_empty_30", 10)

    contract_origins = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
    ContractMockBuilder.create_table(memory_db, "mock_empty_origins", contract_origins, rows=[])

    processor31 = ValhallaRoutingProcessor(memory_db, config=cfg)
    processor31.process_isochrones(
        "mock_empty_origins", "out_empty_31", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10}
    )

    processor32 = IsochronePolyfillProcessor(memory_db, config=cfg)
    processor32.process_polyfill("out_empty_31", "out_empty_32", target_res=10)

    processor33 = IsochroneSmoothingProcessor(memory_db, config=cfg)
    processor33.process_smoothing("out_empty_32", "out_empty_33", {"mode": "auto", "contour": 5})

    empty_chunks_dir = tmp_path / "empty_metrics_chunks"
    processor40 = MetricsComputeProcessor(memory_db, config=cfg)
    processor40.process_metrics("out_empty_32", "out_empty_20", empty_chunks_dir)

    processor41 = MetricsAssembleProcessor(memory_db, config=cfg)
    processor41.process_reduce(empty_chunks_dir, "out_empty_41")

    contract_topo = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    ContractMockBuilder.create_table(memory_db, "mock_empty_road", contract_topo, rows=[])
    ContractMockBuilder.create_table(memory_db, "mock_empty_bld", contract_topo, rows=[])

    processor50 = TopologyProcessor(memory_db, config=cfg)
    processor50.process_face_to_face(
        road_expr="mock_empty_road",
        bld_expr="mock_empty_bld",
        out_table_a="out_empty_50_a",
        out_table_b="out_empty_50_b",
        road_params={"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}
    )
    desc_50a = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_50_a").fetchall()}
    assert desc_50a["ray_pt_3812"] == "GEOMETRY('EPSG:3812')"

    processor51 = ContextStoreRes10Processor(memory_db, config=cfg)
    processor51.process_context_store({}, None, None, {}, "out_empty_51")
    desc_51 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_51").fetchall()}
    assert desc_51["accessibility_flags"] == "MAP(VARCHAR, BOOLEAN)"

    processor52 = WideFeatureTableRes11Processor(memory_db, config=cfg)
    processor52.process_wide_table("out_empty_51", {}, None, "out_empty_52", only_eligible_res10_cells=True)
    desc_52 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_empty_52").fetchall()}
    assert desc_52["h3_res11"] == "BIGINT"

    tested_stage_tables = {
        "build_entity_store": "out_empty_10",
        "build_entity_clipped_store": "out_empty_11",
        "filter_entity_store": "out_empty_12",
        "build_division_store": "out_empty_15_bridge",
        "build_super_entity_store": "out_empty_18_atomic",
        "build_feature_store": "out_empty_20",
        "build_isochrone_origins": "out_empty_30",
        "build_isochrones": "out_empty_31",
        "polyfill_isochrones": "out_empty_32",
        "smooth_isochrones": "out_empty_33",
        "compute_metrics": "out_empty_41",
        "assemble_metrics": "out_empty_41",
        "topology_face_to_face": "out_empty_50_a",
        "build_context_store_res10": "out_empty_51",
        "build_wide_feature_table_res11": "out_empty_52",
    }

    for stage_id, tbl in tested_stage_tables.items():
        res = memory_db.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()
        count = res[0] if res else 0
        assert count == 0, f"[GLOBAL-ARC-14] Empty State Violation for {stage_id} ({tbl})."

    declared_perimeters = _get_arc_14_perimeters()
    for p in declared_perimeters:
        assert p in tested_stage_tables, f"[GLOBAL-ARC-14] Stage '{p}' declared in YAML perimeters but not tested."