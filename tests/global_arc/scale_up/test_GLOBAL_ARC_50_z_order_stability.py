# tests/global_arc/scale_up/test_GLOBAL_ARC_50_z_order_stability.py

import ast
from pathlib import Path
from typing import Any, Dict, List, Tuple
import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc50ZOrderStability(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-50] Verifies deterministic Z-Order validation under preserve_insertion_order=false and AST executor enforcement."""

    def test_GLOBAL_ARC_50_z_order_stability_and_composite_keys(self) -> None:
        self.db.execute("PRAGMA preserve_insertion_order=true")
        V, v3 = ParquetContractValidator, ParquetContractValidator()
        cases: List[Tuple[str, Dict[str, str], List[Dict[str, Any]], List[Dict[str, Any]], str]] = [
            ("h3_res12", v3.get_contract("ov_magnet_nuisances_res12"), [{"h3_res12": 100}, {"h3_res12": 200}], [{"h3_res12": 200}, {"h3_res12": 100}], "nuis_r12"),
            ("origin_res11", v3.get_contract("ov_origins_res11"), [{"origin_res11": 10}, {"origin_res11": 20}], [{"origin_res11": 20}, {"origin_res11": 10}], "orig_r11"),
            ("target_res11_0d", V.get_targets_0d_point_res11_contract(), [{"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'"}, {"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'"}], [{"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'"}, {"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'"}], "tgt_0d"),
            ("target_res11_1d", v3.get_contract("ov_targets_1d_line_res11"), [{"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'", "entry_strategy": "'S1'"}, {"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'", "entry_strategy": "'S1'"}], [{"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'", "entry_strategy": "'S1'"}, {"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'", "entry_strategy": "'S1'"}], "tgt_1d"),
            ("super_magnet_features", v3.get_contract("ov_super_magnet_features"), [{"h3_res12": "NULL", "entity_role": "'building'", "entity_id": "'b1'"}, {"h3_res12": 100, "entity_role": "'address'", "entity_id": "'a1'"}, {"h3_res12": 100, "entity_role": "'poi'", "entity_id": "'p1'"}], [{"h3_res12": 100, "entity_role": "'poi'", "entity_id": "'p1'"}, {"h3_res12": 100, "entity_role": "'address'", "entity_id": "'a1'"}], "mag_feat"),
            ("targets_2d_s1", v3.get_contract("ov_targets_2d_single_street"), [{"target_node_id": 100, "tuple_slug": "'a'", "entity_id": "'e1'"}, {"target_node_id": 100, "tuple_slug": "'b'", "entity_id": "'e2'"}], [{"target_node_id": 100, "tuple_slug": "'b'", "entity_id": "'e2'"}, {"target_node_id": 100, "tuple_slug": "'a'", "entity_id": "'e1'"}], "tgt_2d_s1"),
            ("targets_2d_sn", v3.get_contract("ov_targets_2d_multi_street"), [{"target_node_id": 100, "tuple_slug": "'a'", "entity_id": "'e1'"}, {"target_node_id": 100, "tuple_slug": "'a'", "entity_id": "'e2'"}], [{"target_node_id": 100, "tuple_slug": "'a'", "entity_id": "'e2'"}, {"target_node_id": 100, "tuple_slug": "'a'", "entity_id": "'e1'"}], "tgt_2d_sn"),
            ("sparse_edges_r11", V.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": 10, "target_res11": 20, "mode": "'auto'"}, {"origin_res11": 10, "target_res11": 20, "mode": "'walk'"}], [{"origin_res11": 10, "target_res11": 20, "mode": "'walk'"}, {"origin_res11": 10, "target_res11": 20, "mode": "'auto'"}], "sparse_r11"),
            ("macro_edges_r9", V.get_valhalla_macro_edges_res9_cache_contract(), [{"parent_res9": 100, "target_res11": 10, "mode": "'auto'"}, {"parent_res9": 100, "target_res11": 10, "mode": "'walk'"}], [{"parent_res9": 100, "target_res11": 10, "mode": "'walk'"}, {"parent_res9": 100, "target_res11": 10, "mode": "'auto'"}], "macro_r9"),
            ("road_topo_r12", v3.get_contract("ov_road_topology_res12"), [{"h3_res12": 10, "class_prio": 1, "segment_id": "'s1'"}, {"h3_res12": 10, "class_prio": 2, "segment_id": "'s0'"}], [{"h3_res12": 10, "class_prio": 2, "segment_id": "'s0'"}, {"h3_res12": 10, "class_prio": 1, "segment_id": "'s1'"}], "rtopo_r12"),
            ("elected_nms_poles", V.get_elected_nms_poles_res11_contract(), [{"target_res11": 10, "pole_stratum_slug": "'n1'", "pole_id": "'p1'"}, {"target_res11": 10, "pole_stratum_slug": "'n1'", "pole_id": "'p2'"}], [{"target_res11": 10, "pole_stratum_slug": "'n1'", "pole_id": "'p2'"}, {"target_res11": 10, "pole_stratum_slug": "'n1'", "pole_id": "'p1'"}], "nms_poles"),
            ("bld_3d_bosa", v3.get_contract("ov_building_3d_bosa_res12"), [{"h3_res12": 10, "h3_res9": 5, "entity_id": "'b1'"}, {"h3_res12": 10, "h3_res9": 5, "entity_id": "'b2'"}], [{"h3_res12": 10, "h3_res9": 5, "entity_id": "'b2'"}, {"h3_res12": 10, "h3_res9": 5, "entity_id": "'b1'"}], "bld3d"),
            ("hw_targets", v3.get_contract("ov_highway_access_targets"), [{"target_slug": "'a'", "target_res12": 10}, {"target_slug": "'a'", "target_res12": 20}], [{"target_slug": "'a'", "target_res12": 20}, {"target_slug": "'a'", "target_res12": 10}], "hw_tgt"),
            ("div_lookup", v3.get_contract("ov_division_lookup"), [{"div_hash_id": 10}, {"div_hash_id": 20}], [{"div_hash_id": 20}, {"div_hash_id": 10}], "div_lkp"),
            ("div_contour", V.get_overture_division_contour_contract(), [{"division_id": "'d1'", "hierarchy_level": 1}, {"division_id": "'d2'", "hierarchy_level": 1}], [{"division_id": "'d2'", "hierarchy_level": 1}, {"division_id": "'d1'", "hierarchy_level": 1}], "div_cnt"),
            ("probe_cache", V.get_valhalla_transit_probes_res9_cache_contract(), [{"parent_res9": 10, "hub_res11": 100}, {"parent_res9": 10, "hub_res11": 200}], [{"parent_res9": 10, "hub_res11": 200}, {"parent_res9": 10, "hub_res11": 100}], "prb_cache"),
            ("div_bridge", V.get_overture_division_bridge_contract(), [{"h3_cell": 10, "hierarchy_level": 1, "division_id": "'a'"}, {"h3_cell": 10, "hierarchy_level": 2, "division_id": "'a'"}], [{"h3_cell": 10, "hierarchy_level": 2, "division_id": "'a'"}, {"h3_cell": 10, "hierarchy_level": 1, "division_id": "'a'"}], "div_br"),
            ("iso_res9", V.get_valhalla_isochrones_res9_contract(), [{"mode": "'auto'", "origin_h3": 10, "target_res9": 100}, {"mode": "'auto'", "origin_h3": 10, "target_res9": 200}], [{"mode": "'auto'", "origin_h3": 10, "target_res9": 200}, {"mode": "'auto'", "origin_h3": 10, "target_res9": 100}], "iso_r9"),
            ("iso_pyramid", V().get_contract("valhalla_isochrones_pyramid"), [{"mode": "'auto'", "origin_res": 8, "origin_h3": 10, "target_h3": 100, "target_res": 9}, {"mode": "'auto'", "origin_res": 9, "origin_h3": 10, "target_h3": 100, "target_res": 9}], [{"mode": "'auto'", "origin_res": 9, "origin_h3": 10, "target_h3": 100, "target_res": 9}, {"mode": "'auto'", "origin_res": 8, "origin_h3": 10, "target_h3": 100, "target_res": 9}], "iso_pyr"),
            ("country_envelopes", V.get_country_envelopes_contract(), [{"country_iso2": "'BE'"}, {"country_iso2": "'FR'"}], [{"country_iso2": "'FR'"}, {"country_iso2": "'BE'"}], "ctry_env"),
            ("addr_prof", V.get_address_profile_by_cell_contract(), [{"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "source_dataset": "'brussels'"}, {"country_iso2": "'FR'", "region_scope": "'FR-HDF'", "language_zone": "'FR'", "source_dataset": "'brussels'"}], [{"country_iso2": "'FR'", "region_scope": "'FR-HDF'", "language_zone": "'FR'", "source_dataset": "'brussels'"}, {"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "source_dataset": "'brussels'"}], "addr_prof"),
            ("addr_res", V.get_address_unmatched_residuals_contract(), [{"country_iso2": "'BE'", "language_zone": "'FR_NL'", "field_name": "'street'", "row_count": 10}, {"country_iso2": "'BE'", "language_zone": "'FR_NL'", "field_name": "'street'", "row_count": 20}], [{"country_iso2": "'BE'", "language_zone": "'FR_NL'", "field_name": "'street'", "row_count": 20}, {"country_iso2": "'BE'", "language_zone": "'FR_NL'", "field_name": "'street'", "row_count": 10}], "addr_res"),
            ("bld_cal", V.get_building_3d_calibration_contract(), [{"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'a'", "class": "'a'"}, {"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'b'", "class": "'a'"}], [{"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'b'", "class": "'a'"}, {"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'a'", "class": "'a'"}], "bld_cal"),
            ("poi_chains", V.get_poi_brand_chains_contract(), [{"brand_key": "'action'"}, {"brand_key": "'delhaize'"}], [{"brand_key": "'delhaize'"}, {"brand_key": "'action'"}], "poi_ch"),
            ("places_qual", V.get_places_quality_calibration_contract(), [{"country_iso2": "'BE'", "basic_category": "'bakery'"}, {"country_iso2": "'BE'", "basic_category": "'pharmacy'"}], [{"country_iso2": "'BE'", "basic_category": "'pharmacy'"}, {"country_iso2": "'BE'", "basic_category": "'bakery'"}], "plc_q"),
            ("ov_road_canopy_res9", v3.get_contract("ov_road_canopy_res9"), [{"h3_res9": 100}, {"h3_res9": 200}], [{"h3_res9": 200}, {"h3_res9": 100}], "rcan_r9"),
        ]
        built_pairs: List[Tuple[str, Dict[str, str], Path, Path]] = []
        for label, contract, ok_rows, bad_rows, stem in cases:
            p_ok = self.given_parquet(f"{stem}_ok", contract, ok_rows, filename=f"{stem}_ok.parquet")
            p_bad = self.given_parquet(f"{stem}_bad", contract, bad_rows, filename=f"{stem}_bad.parquet")
            built_pairs.append((label, contract, p_ok, p_bad))

        tt_contract = V.get_tt_edges_res12_contract()
        p_tt_ok = self.given_parquet("tt_ok", tt_contract, [{"origin_res12": 10, "target_res12": 100, "mode": "'auto'"}, {"origin_res12": 10, "target_res12": 100, "mode": "'walk'"}, {"origin_res12": 10, "target_res12": 200, "mode": "'auto'"}], filename="custom_edges_ok.parquet")
        p_tt_bad_tgt = self.given_parquet("tt_bad_tgt", tt_contract, [{"origin_res12": 10, "target_res12": 200, "mode": "'auto'"}, {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"}], filename="custom_edges_bad_tgt.parquet")
        p_tt_bad_mode = self.given_parquet("tt_bad_mode", tt_contract, [{"origin_res12": 10, "target_res12": 100, "mode": "'walk'"}, {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"}], filename="custom_edges_bad_mode.parquet")
        p_tt_null = self.given_parquet("tt_null", tt_contract, [{"origin_res12": "NULL", "target_res12": 100, "mode": "'auto'"}, {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"}], filename="custom_edges_null.parquet")
        p_r12_null = self.given_parquet("r12_null", v3.get_contract("ov_magnet_nuisances_res12"), [{"h3_res12": "NULL"}, {"h3_res12": 100}], filename="r12_null.parquet")

        self.db.execute("PRAGMA preserve_insertion_order=false")
        self.db.execute("PRAGMA threads=4")

        for label, contract, p_ok, p_bad in built_pairs:
            assert V.validate_file(self.db, p_ok, contract, require_misc=False), label
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
                V.validate_file(self.db, p_bad, contract, require_misc=False)

        assert V.validate_file(self.db, p_tt_ok, tt_contract, require_misc=False)
        for bad_tt in (p_tt_bad_tgt, p_tt_bad_mode, p_tt_null):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
                V.validate_file(self.db, bad_tt, tt_contract, require_misc=False)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            V.validate_file(self.db, p_r12_null, v3.get_contract("ov_magnet_nuisances_res12"), require_misc=False)

        restored = self.db.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
        assert restored is not None and str(restored[0]).lower() == "false"

        perims = self.get_spec_perimeters("GLOBAL-ARC-50")
        assert len(perims) >= 13
        delegated_iso_stages: List[str] = []
        for stage_id in perims:
            exec_path = Path(f"executors/exec_{stage_id}.py")
            tree = ast.parse(exec_path.read_text(encoding="utf-8"))
            logic_path = Path(f"core/logic_{stage_id}.py")
            logic_tree = ast.parse(logic_path.read_text(encoding="utf-8")) if logic_path.is_file() else None
            delegates_iso_tool = logic_tree is not None and any(
                isinstance(n, ast.Call) and (
                    (isinstance(n.func, ast.Name) and n.func.id in ("ValhallaIsochronesTool", "execute_valhalla_isochrones"))
                    or (isinstance(n.func, ast.Attribute) and n.func.attr in ("ValhallaIsochronesTool", "execute_valhalla_isochrones"))
                )
                for n in ast.walk(logic_tree)
            )
            if delegates_iso_tool:
                val_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "validate_file"]
                assert val_calls, f"[GLOBAL-ARC-50] No validate_file() call in {exec_path}"
                exp_path = Path("core/mixins/infra_build_isochrones_res9/mixin_iso_exporter.py")
                exp_txt = exp_path.read_text(encoding="utf-8")
                assert (
                    "ORDER BY mode ASC, origin_h3 ASC, target_res9 ASC" in exp_txt
                    or "ORDER BY mode ASC, origin_res ASC, origin_h3 ASC, target_h3 ASC" in exp_txt
                ), f"[GLOBAL-ARC-50] Missing Z-Order clause in {exp_path}"
                exp_val_calls = [n for n in ast.walk(ast.parse(exp_txt)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "validate_file"]
                assert exp_val_calls, f"[GLOBAL-ARC-50] No validate_file() call in {exp_path}"
                pyr_path = Path("core/mixins/infra_build_isochrones_res9/mixin_iso_pyramid.py")
                pyr_txt = pyr_path.read_text(encoding="utf-8")
                assert "ORDER BY mode ASC, origin_res ASC, origin_h3 ASC, target_h3 ASC" in pyr_txt, f"[GLOBAL-ARC-50] Missing pyramid Z-Order clause in {pyr_path}"
                pyr_val_calls = [n for n in ast.walk(ast.parse(pyr_txt)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "validate_file"]
                assert pyr_val_calls, f"[GLOBAL-ARC-50] No validate_file() call in {pyr_path}"
                delegated_iso_stages.append(stage_id)
                continue
            export_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "export_and_validate"]
            assert export_calls, f"[GLOBAL-ARC-50] No export_and_validate() call in {exec_path}"
            order_vals: List[str] = []
            for call in export_calls:
                ob_kw = [kw for kw in call.keywords if kw.arg == "order_by" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str) and kw.value.value.strip()]
                assert ob_kw, f"[GLOBAL-ARC-50] export_and_validate() without non-empty order_by= at {exec_path}:{call.lineno}"
                order_vals.append(str(ob_kw[0].value.value))  # type: ignore[attr-defined]
        assert "infra_build_isochrones_res9" in delegated_iso_stages
