# tests/global_arc/empty_parquet/test_GLOBAL_ARC_14_empty_states.py

from pathlib import Path
from typing import List
import yaml

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_division_store import DivisionStoreProcessor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_pyramid_poles_nms import BuildPyramidPolesNmsProcessor
from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.logic_compute_local_nuisances_res12 import ComputeLocalNuisancesRes12Processor
from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.logic_prep_origins_res11 import PrepOriginsRes11Processor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.logic_prep_targets_1d_line import PrepTargets1dLineProcessor
from core.logic_prep_targets_2d_multi_street import PrepTargets2dMultiStreetProcessor
from core.logic_prep_targets_2d_single_street import PrepTargets2dSingleStreetProcessor
from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.logic_route_valhalla_sparse_res11 import RouteValhallaSparseRes11Processor
from core.logic_snap_facade_entities_res12 import SnapFacadeEntitiesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


def _get_arc_14_perimeters() -> List[str]:
    specs_dir = Path(f"docs/{get_latest_doc_version()}/yaml/specs")
    for yf in sorted(specs_dir.rglob("*.yaml")) if specs_dir.exists() else []:
        for spec in (yaml.safe_load(yf.read_text(encoding="utf-8")) or {}).get("specifications", []):
            if spec.get("id") == "GLOBAL-ARC-14":
                return [str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL", "ingest_overture_transit")]
    return []


class TestGlobalArc14EmptyStates(BaseGeoETLTest):
    """[GLOBAL-ARC-14] & [GLOBAL-ARC-37] Empty State Resilience across all declared DAG stages."""

    def test_GLOBAL_ARC_14_empty_state_resilience(self) -> None:
        raw_empty_pq = self.given_parquet(
            "raw_empty_places",
            {"id": "VARCHAR", "version": "INTEGER", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "categories": "STRUCT(primary VARCHAR, alternate VARCHAR[])", "confidence": "DOUBLE", "brand": "STRUCT(names STRUCT(primary VARCHAR))", "addresses": "STRUCT(freeform VARCHAR, postcode VARCHAR, locality VARCHAR)[]"},
            [],
            filename="raw_empty_places.parquet",
        )
        places_contract = yaml.safe_load(Path("config/contracts/ingest_overture_transit/04_places_place.yaml").read_text(encoding="utf-8"))["contracts"][0]
        out_00_pq = self.tmp_path / "out_empty_00.parquet"
        assert SemanticMappingProcessor(self.db, config=self.config).process_raw_download(raw_empty_pq, out_00_pq, places_contract) == 0
        assert out_00_pq.is_file()
        self.given_table("mock_empty_0", ParquetContractValidator._get_contract("exec_ingest_overture_transit"), rows=[])
        SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.82], [10], config=self.config).process_feature(
            "mock_empty_0", "out_empty_10", "places", "place"
        )
        EntityClippedStoreProcessor(self.db, [10], 10, config=self.config).process_feature(
            "out_empty_10", "out_empty_11", "places", "place", stream_view=True
        )
        SemanticFilteringProcessor(self.db, config=self.config).process_feature("out_empty_11", "out_empty_12", "places", "place")

        empty_div_levels = {
            lvl: f"out_empty_15_{lbl}"
            for lvl, lbl, _ in DivisionStoreProcessor.resolve_division_level_specs(self.config)
        }
        DivisionStoreProcessor(self.db, config=self.config).process_divisions(None, None, empty_div_levels, "out_empty_15_bridge")
        RoadMagnetsRes12Processor(self.db, config=self.config).process_road_magnets_res12(
            None, None, {},
            "out_empty_18_topo", "out_empty_18_mag", "out_empty_18_rm_div", "out_empty_18_rm_hw",
        )
        SnapFacadeEntitiesRes12Processor(self.db, config=self.config).process_snap_facade_entities_res12(
            {}, None, None, None,
            "out_empty_19_feat", "out_empty_19_stats", "out_empty_19_bld3d",
        )
        ComputeLocalNuisancesRes12Processor(self.db, config=self.config).process_local_nuisances_res12(
            None, None, None, {}, None, "out_empty_20_nuis",
        )
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12(
            None, None, None, None, None, None, None, {}, "out_empty_21_idx",
        )
        PrepOriginsRes11Processor(self.db, config=self.config).process_origins_res11(
            None, None, "out_empty_30_orig", "out_empty_30_map"
        )
        BuildPyramidPolesNmsProcessor(self.db, config=self.config).process_pyramid_poles_nms(
            None, None, None, "out_empty_25_scores", "out_empty_25_poles"
        )
        PrepTargets0dPointProcessor(self.db, config=self.config).process_targets_0d_point(
            None, None, None, "out_empty_31_0d"
        )
        PrepTargets1dLineProcessor(self.db, config=self.config).process_targets_1d_line(
            None, None, None, "out_empty_32_1d"
        )
        PrepTargets2dSingleStreetProcessor(self.db, config=self.config).process_targets_2d_single_street(
            None, {}, None, None, None, "out_empty_33_2d_s1"
        )
        PrepTargets2dMultiStreetProcessor(self.db, config=self.config).process_targets_2d_multi_street(
            None, {}, None, None, None, "out_empty_34_2d_sn"
        )
        RouteValhallaSparseRes11Processor(self.db, config=self.config).process_sparse_valhalla_res11(
            None, None, None, None, None, "out_empty_35_sparse"
        )
        ProbeRegionalMacroRoutesProcessor(self.db, config=self.config).process_regional_macro_routes(
            None, None, None, None, None, "out_empty_36_macro", "out_empty_36_probes"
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

        desc_10 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_10").fetchall()}
        desc_18_rm = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_18_mag").fetchall()}
        desc_19_b3d = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_19_bld3d").fetchall()}
        desc_20_nuis = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_20_nuis").fetchall()}
        desc_21 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_21_idx").fetchall()}
        desc_30 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_30_orig").fetchall()}
        desc_33 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_33_2d_s1").fetchall()}
        desc_38 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_38").fetchall()}
        assert desc_10["geometry"] == "GEOMETRY('EPSG:3812')" and desc_10["has_name"] == "BOOLEAN"
        assert desc_18_rm["geometry"] == "GEOMETRY('EPSG:3812')" and desc_18_rm["flow_direction"] == "VARCHAR"
        assert desc_19_b3d["geometry"] == "GEOMETRY('EPSG:3812')" and desc_19_b3d["is_residential_locked"] == "BOOLEAN"
        assert desc_20_nuis["dist_park_perim_m"] == "DOUBLE" and desc_20_nuis["dist_aerodrome_perim_m"] == "DOUBLE"
        assert desc_21["geometry"] == "GEOMETRY('EPSG:3812')" and desc_21["daas_confidence_score"] == "DOUBLE"
        assert desc_30["origin_res11"] == "BIGINT" and desc_33["target_node_id"] == "BIGINT"
        assert (
            len(desc_38) == 75
            and desc_38["barrier_ratio_park_walk"] == "DOUBLE"
            and desc_38["barrier_ratio_campus_walk"] == "DOUBLE"
            and desc_38["disp_ratio_hospital_auto"] == "DOUBLE"
            and desc_38["modal_tc_vs_auto_n3_urban_core"] == "DOUBLE"
            and desc_38["barrier_ratio_n1_retail_walk"] == "DOUBLE"
            and desc_38["gravity_scale_ratio_n1_n2"] == "DOUBLE"
        )
        self.assert_count("out_empty_30_map", 0)
        self.assert_count("out_empty_25_poles", 0)
        self.assert_count("out_empty_36_probes", 0)

        tested_stage_tables = {
            "build_entity_store": "out_empty_10",
            "build_entity_clipped_store": "out_empty_11",
            "filter_entity_store": "out_empty_12",
            "build_division_store": "out_empty_15_bridge",
            "build_road_magnets_res12": "out_empty_18_mag",
            "snap_facade_entities_res12": "out_empty_19_bld3d",
            "compute_local_nuisances_res12": "out_empty_20_nuis",
            "build_daas_index_res12": "out_empty_21_idx",
            "prep_origins_res11": "out_empty_30_orig",
            "build_pyramid_poles_nms": "out_empty_25_scores",
            "prep_targets_0d_point": "out_empty_31_0d",
            "prep_targets_1d_line": "out_empty_32_1d",
            "prep_targets_2d_single_street": "out_empty_33_2d_s1",
            "prep_targets_2d_multi_street": "out_empty_34_2d_sn",
            "route_valhalla_sparse_res11": "out_empty_35_sparse",
            "probe_regional_macro_routes": "out_empty_36_macro",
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
        self.given_table("rur_orig", ParquetContractValidator.get_origins_res11_contract(), [{"origin_res11": c11, "h3_res9": c9, "h3_res8": c8, "x_3812": 150000.0, "y_3812": 165000.0, "lon": 4.35, "lat": 50.81}])
        self.given_table("rur_omap", ParquetContractValidator.get_origin_res12_to_res11_map_contract(), [{"h3_res12": c12, "origin_res11": c11, "h3_res9": c9, "h3_res8": c8}])
        self.given_table("rur_feat", ParquetContractValidator.get_super_magnet_features_contract(), [])
        self.given_table("rur_hw", ParquetContractValidator.get_highway_access_targets_contract(), [])
        self.given_table("rur_topo", ParquetContractValidator.get_road_topology_res12_contract(), [])
        self.given_table("rur_mag", ParquetContractValidator.get_road_magnets_res12_contract(), [{"h3_res12": c12, "h3_res9": c9, "h3_res8": c8}])
        rur_div_levels = {lvl: f"rur_15_{lbl}" for lvl, lbl, _ in DivisionStoreProcessor.resolve_division_level_specs(self.config)}
        DivisionStoreProcessor(self.db, config=self.config).process_divisions(None, None, rur_div_levels, "rur_15_bridge")
        ComputeLocalNuisancesRes12Processor(self.db, config=self.config).process_local_nuisances_res12("rur_mag", None, None, {}, None, "rur_20_nuis")
        BuildPyramidPolesNmsProcessor(self.db, config=self.config).process_pyramid_poles_nms("rur_feat", "rur_idx", "rur_orig", "rur_25_sc", "rur_25_pl")
        PrepTargets0dPointProcessor(self.db, config=self.config).process_targets_0d_point("rur_feat", "rur_orig", "rur_omap", "rur_31_0d", elected_poles_expr="rur_25_pl")
        PrepTargets1dLineProcessor(self.db, config=self.config).process_targets_1d_line("rur_topo", "rur_hw", "rur_orig", "rur_32_1d")
        PrepTargets2dSingleStreetProcessor(self.db, config=self.config).process_targets_2d_single_street(None, {}, "rur_topo", "rur_feat", "rur_orig", "rur_33_s1")
        PrepTargets2dMultiStreetProcessor(self.db, config=self.config).process_targets_2d_multi_street(None, {}, "rur_topo", "rur_feat", "rur_orig", "rur_34_sn")
        RouteValhallaSparseRes11Processor(self.db, config=self.config).process_sparse_valhalla_res11("rur_orig", "rur_31_0d", "rur_32_1d", "rur_33_s1", "rur_34_sn", "rur_35_sp")
        ProbeRegionalMacroRoutesProcessor(self.db, config=self.config).process_regional_macro_routes("rur_orig", "rur_31_0d", "rur_32_1d", "rur_33_s1", "rur_34_sn", "rur_36_mac", "rur_36_prb")
        BackpropTtEdgesRes12Processor(self.db, config=self.config).process_backprop_edges_res12("rur_orig", "rur_omap", "rur_31_0d", "rur_32_1d", "rur_33_s1", "rur_34_sn", "rur_35_sp", "rur_36_mac", "rur_37_bp")
        ComputeTtMatrixRes12Processor(self.db, config=self.config).process_tt_matrix("rur_idx", "rur_feat", "rur_hw", "rur_38_tt", origins_res11_expr="rur_orig", origin_map_expr="rur_omap", targets_0d_expr="rur_31_0d", targets_1d_expr="rur_32_1d", tt_edges_expr="rur_37_bp", pyramid_scores_expr="rur_25_sc", elected_poles_expr="rur_25_pl")
        WideFeatureTableRes12Processor(self.db, config=self.config).process_wide_tables_res12("rur_idx", "rur_feat", "rur_37_bp", "rur_52_bool", "rur_52_cnt", origins_res11_expr="rur_orig", targets_0d_expr="rur_31_0d", targets_1d_expr="rur_32_1d", elected_poles_expr="rur_25_pl")
        for t in ("rur_15_bridge", "rur_25_pl", "rur_31_0d", "rur_32_1d", "rur_33_s1", "rur_34_sn", "rur_35_sp", "rur_36_mac", "rur_37_bp", "rur_38_tt"):
            self.assert_count(t, 0)
        self.assert_count("rur_20_nuis", 1)
        assert len(self.db.execute("DESCRIBE rur_38_tt").fetchall()) == 75
        self.assert_count("rur_52_bool", 1)
        self.assert_count("rur_52_cnt", 1)
        crs_cfg = dict(self.config)
        crs_cfg["global.metric_crs"] = "EPSG:3035"
        SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.82], [10], config=crs_cfg).process_feature("mock_empty_0", "out_empty_3035", "places", "place")
        desc_3035 = {r[0]: r[1] for r in self.db.execute("DESCRIBE out_empty_3035").fetchall()}
        assert desc_3035["geometry"] == "GEOMETRY('EPSG:3035')"
        empty_geom_pq = self.given_parquet("rur_empty_geom", ParquetContractValidator.get_road_magnets_res12_contract(), [], filename="empty_road_magnets.parquet")
        assert ParquetContractValidator.validate_file(self.db, empty_geom_pq, ParquetContractValidator.get_road_magnets_res12_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-38]")
