# tests/global_arc/empty_parquet/test_GLOBAL_ARC_14_empty_states.py

from pathlib import Path
from typing import List
import pytest
import yaml

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_pyramid_poles_nms import BuildPyramidPolesNmsProcessor
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.logic_enrich_gtfs_layer_res12 import EnrichGtfsLayerRes12Processor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


def _get_arc_14_perimeters() -> List[str]:
    specs_dir = Path(f"docs/{get_latest_doc_version()}/yaml/specs")
    for yf in sorted(specs_dir.rglob("*.yaml")) if specs_dir.exists() else []:
        for spec in (yaml.safe_load(yf.read_text(encoding="utf-8")) or {}).get("specifications", []):
            if spec.get("id") == "GLOBAL-ARC-14":
                return [str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL",)]
    return []


class TestGlobalArc14EmptyStates(BaseGeoETLTest):
    """[GLOBAL-ARC-14] & [GLOBAL-ARC-37] Empty State Resilience across all 7 lean ISO v3 DAG stages."""

    def test_GLOBAL_ARC_14_empty_state_resilience(self) -> None:
        v3 = ParquetContractValidator()
        EnrichGtfsLayerRes12Processor(self.db, config=self.config).process_enrich_gtfs_layer(
            None, None, None, "out_empty_15_feat", "out_empty_15_nuis",
        )
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12(
            None, None, None, None, None, None, None, {}, "out_empty_21_idx",
        )
        BuildPyramidPolesNmsProcessor(self.db, config=self.config).process_pyramid_poles_nms(
            None, None, None, "out_empty_25_scores", "out_empty_25_poles"
        )
        PrepTargets0dPointProcessor(self.db, config=self.config).process_targets_0d_point(
            None, None, None, "out_empty_31_0d"
        )
        BackpropTtEdgesRes12Processor(self.db, config=self.config).process_backprop_edges_res12(
            None, None, None, None, None, None, None, None, "out_empty_37_bp"
        )
        ComputeTtMatrixRes12Processor(self.db, config=self.config).process_tt_matrix(
            None, None, None, "out_empty_38"
        )
        WideFeatureTableRes12Processor(self.db, config=self.config).process_wide_tables_res12(
            None, None, None, "out_empty_52_bool", "out_empty_52_cnt"
        )

        desc_15_f = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_15_feat").fetchall()}
        desc_15_n = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_15_nuis").fetchall()}
        desc_21 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_21_idx").fetchall()}
        desc_38 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_38").fetchall()}
        assert len(desc_15_f) == 26 and desc_15_f["entity_role"] == "VARCHAR" and len(desc_15_n) == 11 and desc_15_n["dist_rail_track_m"] == "DOUBLE"
        assert desc_21["geometry"] == "GEOMETRY('EPSG:3035')" and desc_21["daas_confidence_score"] == "DOUBLE"
        assert (
            len(desc_38) == 75
            and desc_38["barrier_ratio_park_walk"] == "DOUBLE"
            and desc_38["barrier_ratio_campus_walk"] == "DOUBLE"
            and desc_38["disp_ratio_hospital_auto"] == "DOUBLE"
            and desc_38["modal_tc_vs_auto_n3_urban_core"] == "DOUBLE"
            and desc_38["barrier_ratio_n1_retail_walk"] == "DOUBLE"
            and desc_38["gravity_scale_ratio_n1_n2"] == "DOUBLE"
        )
        self.assert_count("out_empty_25_poles", 0)

        tested_stage_tables = {
            "enrich_gtfs_layer_res12": "out_empty_15_nuis",
            "build_daas_index_res12": "out_empty_21_idx",
            "build_pyramid_poles_nms": "out_empty_25_scores",
            "prep_targets_0d_point": "out_empty_31_0d",
            "backprop_tt_edges_res12": "out_empty_37_bp",
            "compute_tt_matrix_res12": "out_empty_38",
            "build_wide_feature_table_res12": "out_empty_52_bool",
        }
        for tbl in tested_stage_tables.values():
            self.assert_count(tbl, 0)
        for p in _get_arc_14_perimeters():
            assert p in tested_stage_tables, f"[GLOBAL-ARC-14] Stage '{p}' declared in YAML perimeters but not tested."

        # Partially empty rural/border territory: 1 road magnet & origin, 0 transit/highway/POI/NMS poles
        c12, c11, c9, c8 = 631195506436276223, 626691906808905727, 617684707554164735, 613181107926794239
        self.given_table("rur_idx", ParquetContractValidator.get_super_magnet_index_contract(), [{"h3_res12": c12, "h3_res11": c11, "h3_res9": c9, "h3_res8": c8}])
        self.given_table("rur_orig", v3.get_contract("ov_origins_res11"), [{"origin_res11": c11, "h3_res9": c9, "h3_res8": c8, "x_3812": 150000.0, "y_3812": 165000.0, "lon": 4.35, "lat": 50.81}])
        self.given_table("rur_omap", v3.get_contract("ov_origin_res12_to_res11_map"), [{"h3_res12": c12, "origin_res11": c11, "h3_res9": c9, "h3_res8": c8}])
        self.given_table("rur_feat", v3.get_contract("ov_super_magnet_features"), [])
        self.given_table("rur_hw", v3.get_contract("ov_highway_access_targets"), [])
        self.given_table("rur_mag", v3.get_contract("ov_road_magnets_res12"), [{"h3_res12": c12, "h3_res9": c9, "h3_res8": c8}])
        EnrichGtfsLayerRes12Processor(self.db, config=self.config).process_enrich_gtfs_layer("rur_mag", None, None, "rur_15_feat", "rur_15_nuis")
        BuildPyramidPolesNmsProcessor(self.db, config=self.config).process_pyramid_poles_nms("rur_feat", "rur_idx", "rur_orig", "rur_25_sc", "rur_25_pl")
        PrepTargets0dPointProcessor(self.db, config=self.config).process_targets_0d_point("rur_feat", "rur_orig", "rur_omap", "rur_31_0d", elected_poles_expr="rur_25_pl")
        BackpropTtEdgesRes12Processor(self.db, config=self.config).process_backprop_edges_res12("rur_orig", "rur_omap", "rur_31_0d", None, None, None, None, None, "rur_37_bp")
        ComputeTtMatrixRes12Processor(self.db, config=self.config).process_tt_matrix("rur_idx", "rur_feat", "rur_hw", "rur_38_tt", origins_res11_expr="rur_orig", origin_map_expr="rur_omap", targets_0d_expr="rur_31_0d", tt_edges_expr="rur_37_bp", pyramid_scores_expr="rur_25_sc", elected_poles_expr="rur_25_pl")
        WideFeatureTableRes12Processor(self.db, config=self.config).process_wide_tables_res12("rur_idx", "rur_feat", "rur_37_bp", "rur_52_bool", "rur_52_cnt", origins_res11_expr="rur_orig", targets_0d_expr="rur_31_0d", elected_poles_expr="rur_25_pl")
        for t in ("rur_25_pl", "rur_31_0d", "rur_37_bp"):
            self.assert_count(t, 0)
        self.assert_count("rur_15_feat", 0)
        self.assert_count("rur_15_nuis", 1)
        assert self.db.execute("SELECT dist_rail_track_m, dist_tram_track_m, dist_bus_route_m FROM rur_15_nuis").fetchone() == (2000.0, 1500.0, 1000.0)
        self.assert_count("rur_38_tt", 1)
        assert len(self.db.execute("DESCRIBE rur_38_tt").fetchall()) == 75
        self.assert_count("rur_52_bool", 1)
        self.assert_count("rur_52_cnt", 1)
        crs_cfg = dict(self.config, **{"global.metric_crs": "EPSG:3812"})
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            BuildDaasIndexRes12Processor(self.db, config=crs_cfg)
        empty_geom_pq = self.given_parquet("rur_empty_geom", v3.get_contract("ov_road_magnets_res12"), [], filename="empty_road_magnets.parquet")
        assert ParquetContractValidator.validate_file(self.db, empty_geom_pq, v3.get_contract("ov_road_magnets_res12"), require_misc=False, rule_tag="[GLOBAL-ARC-38]")
