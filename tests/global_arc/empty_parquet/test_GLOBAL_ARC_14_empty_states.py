# tests/global_arc/empty_parquet/test_GLOBAL_ARC_14_empty_states.py
# VERSION ID: 24

from pathlib import Path
from typing import List
import yaml

from core.logic_build_division_store import DIVISION_LEVELS, DivisionStoreProcessor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_isochrone_origins import IsochroneOriginsProcessor
from core.logic_build_isochrones import ValhallaRoutingProcessor
from core.logic_build_super_magnet_store import SuperMagnetStoreProcessor
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_polyfill_isochrones import IsochronePolyfillProcessor
from core.logic_smooth_isochrones import IsochroneSmoothingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


def _get_arc_14_perimeters() -> List[str]:
    specs_dir = Path(f"docs/{get_latest_doc_version()}/yaml/specs")
    for yf in sorted(specs_dir.rglob("*.yaml")) if specs_dir.exists() else []:
        for spec in (yaml.safe_load(yf.read_text(encoding="utf-8")) or {}).get("specifications", []):
            if spec.get("id") == "GLOBAL-ARC-14":
                return [str(p) for p in spec.get("perimeters", []) if str(p) != "GLOBAL"]
    return []


class TestGlobalArc14EmptyStates(BaseGeoETLTest):
    """[GLOBAL-ARC-14] & [GLOBAL-ARC-37] Empty State Resilience across all declared DAG stages."""

    def test_GLOBAL_ARC_14_empty_state_resilience(self) -> None:
        self.given_table("mock_empty_0", ParquetContractValidator._get_contract("exec_ingest_overture_transit"), rows=[])
        SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.82], [10], config=self.config).process_feature(
            "mock_empty_0", "out_empty_10", "places", "place"
        )
        EntityClippedStoreProcessor(self.db, [10], 10, config=self.config).process_feature(
            "out_empty_10", "out_empty_11", "places", "place", stream_view=True
        )
        SemanticFilteringProcessor(self.db, config=self.config).process_feature("out_empty_11", "out_empty_12", "places", "place")

        empty_div_levels = {lvl: f"out_empty_15_{lbl}" for lvl, lbl, _ in DIVISION_LEVELS}
        DivisionStoreProcessor(self.db, config=self.config).process_divisions(None, None, empty_div_levels, "out_empty_15_bridge")
        IsochroneOriginsProcessor(self.db, config=self.config).process_origins({}, "out_empty_16", 10)
        SuperMagnetStoreProcessor(self.db, config=self.config).process_super_magnets(
            {}, None, None, None, {}, None, None,
            "out_empty_18_div", "out_empty_18_idx", "out_empty_18_feat", "out_empty_18_hw",
        )

        self.given_table("mock_empty_origins", ParquetContractValidator._get_contract("exec_build_isochrone_origins"), rows=[])
        ValhallaRoutingProcessor(self.db, config=self.config).process_isochrones(
            "mock_empty_origins", "out_empty_31", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10}
        )
        IsochronePolyfillProcessor(self.db, config=self.config).process_polyfill("out_empty_31", "out_empty_32", target_res=10)
        IsochroneSmoothingProcessor(self.db, config=self.config).process_smoothing("out_empty_32", "out_empty_33", {"mode": "auto", "contour": 5})
        ComputeTtMatrixRes12Processor(self.db, config=self.config).process_tt_matrix(None, None, None, None, "out_empty_35")
        WideFeatureTableRes12Processor(self.db, config=self.config).process_wide_tables_res12(
            None, None, {}, "out_empty_52_bool", "out_empty_52_cnt"
        )

        desc_10 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_10").fetchall()}
        desc_18 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_18_idx").fetchall()}
        assert desc_10["geometry"] == "GEOMETRY('EPSG:3812')" and desc_10["has_name"] == "BOOLEAN"
        assert desc_18["geometry"] == "GEOMETRY('EPSG:3812')" and desc_18["daas_confidence_score"] == "DOUBLE"

        tested_stage_tables = {
            "build_entity_store": "out_empty_10",
            "build_entity_clipped_store": "out_empty_11",
            "filter_entity_store": "out_empty_12",
            "build_division_store": "out_empty_15_bridge",
            "build_isochrone_origins": "out_empty_16",
            "build_super_magnet_store": "out_empty_18_idx",
            "build_isochrones": "out_empty_31",
            "polyfill_isochrones": "out_empty_32",
            "smooth_isochrones": "out_empty_33",
            "compute_tt_matrix_res12": "out_empty_35",
            "build_wide_feature_table_res12": "out_empty_52_bool",
        }
        for tbl in tested_stage_tables.values():
            self.assert_count(tbl, 0)
        for p in _get_arc_14_perimeters():
            assert p in tested_stage_tables, f"[GLOBAL-ARC-14] Stage '{p}' declared in YAML perimeters but not tested."
