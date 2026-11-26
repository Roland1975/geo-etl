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
        cases: List[Tuple[str, Dict[str, str], List[Dict[str, Any]], List[Dict[str, Any]], str]] = [
            (
                "h3_res12",
                ParquetContractValidator.get_magnet_nuisances_res12_contract(),
                [{"h3_res12": 100}, {"h3_res12": 200}],
                [{"h3_res12": 200}, {"h3_res12": 100}],
                "nuis_r12",
            ),
            (
                "origin_res11",
                ParquetContractValidator.get_origins_res11_contract(),
                [{"origin_res11": 10}, {"origin_res11": 20}],
                [{"origin_res11": 20}, {"origin_res11": 10}],
                "orig_r11",
            ),
            (
                "target_res11_0d",
                ParquetContractValidator.get_targets_0d_point_res11_contract(),
                [{"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'"}, {"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'"}],
                [{"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'"}, {"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'"}],
                "tgt_0d",
            ),
            (
                "target_res11_1d",
                ParquetContractValidator.get_targets_1d_line_res11_contract(),
                [
                    {"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'", "entry_strategy": "'S1'"},
                    {"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'", "entry_strategy": "'S1'"},
                ],
                [
                    {"target_res11": 10, "tuple_slug": "'b'", "entity_id": "'e2'", "entry_strategy": "'S1'"},
                    {"target_res11": 10, "tuple_slug": "'a'", "entity_id": "'e1'", "entry_strategy": "'S1'"},
                ],
                "tgt_1d",
            ),
            (
                "super_magnet_features",
                ParquetContractValidator.get_super_magnet_features_contract(),
                [
                    {"h3_res12": "NULL", "entity_role": "'building'", "entity_id": "'b1'"},
                    {"h3_res12": 100, "entity_role": "'address'", "entity_id": "'a1'"},
                    {"h3_res12": 100, "entity_role": "'poi'", "entity_id": "'p1'"},
                ],
                [
                    {"h3_res12": 100, "entity_role": "'poi'", "entity_id": "'p1'"},
                    {"h3_res12": 100, "entity_role": "'address'", "entity_id": "'a1'"},
                ],
                "mag_feat",
            ),
            (
                "target_node_id",
                ParquetContractValidator.get_targets_2d_single_street_contract(),
                [{"target_node_id": 100, "target_res11": 20}, {"target_node_id": 200, "target_res11": 10}],
                [{"target_node_id": 200, "target_res11": 10}, {"target_node_id": 100, "target_res11": 20}],
                "tgt_2d",
            ),
            (
                "parent_res9",
                ParquetContractValidator.get_macro_edges_res9_contract(),
                [{"parent_res9": 100}, {"parent_res9": 200}],
                [{"parent_res9": 200}, {"parent_res9": 100}],
                "macro_r9",
            ),
            (
                "div_bridge",
                ParquetContractValidator.get_division_bridge_contract(),
                [
                    {"h3_cell": 10, "hierarchy_level": 1, "division_id": "'a'"},
                    {"h3_cell": 10, "hierarchy_level": 2, "division_id": "'a'"},
                ],
                [
                    {"h3_cell": 10, "hierarchy_level": 2, "division_id": "'a'"},
                    {"h3_cell": 10, "hierarchy_level": 1, "division_id": "'a'"},
                ],
                "div_br",
            ),
            (
                "iso_res9",
                ParquetContractValidator.get_valhalla_isochrones_res9_contract(),
                [
                    {"mode": "'auto'", "origin_h3": 10, "target_res9": 100},
                    {"mode": "'auto'", "origin_h3": 10, "target_res9": 200},
                ],
                [
                    {"mode": "'auto'", "origin_h3": 10, "target_res9": 200},
                    {"mode": "'auto'", "origin_h3": 10, "target_res9": 100},
                ],
                "iso_r9",
            ),
        ]
        built_pairs: List[Tuple[str, Dict[str, str], Path, Path]] = []
        for label, contract, ok_rows, bad_rows, stem in cases:
            p_ok = self.given_parquet(f"{stem}_ok", contract, ok_rows, filename=f"{stem}_ok.parquet")
            p_bad = self.given_parquet(f"{stem}_bad", contract, bad_rows, filename=f"{stem}_bad.parquet")
            built_pairs.append((label, contract, p_ok, p_bad))

        tt_contract = ParquetContractValidator.get_tt_edges_res12_contract()
        p_tt_ok = self.given_parquet(
            "tt_ok",
            tt_contract,
            [
                {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"},
                {"origin_res12": 10, "target_res12": 100, "mode": "'walk'"},
                {"origin_res12": 10, "target_res12": 200, "mode": "'auto'"},
            ],
            filename="custom_edges_ok.parquet",
        )
        p_tt_bad_tgt = self.given_parquet(
            "tt_bad_tgt",
            tt_contract,
            [
                {"origin_res12": 10, "target_res12": 200, "mode": "'auto'"},
                {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"},
            ],
            filename="custom_edges_bad_tgt.parquet",
        )
        p_tt_bad_mode = self.given_parquet(
            "tt_bad_mode",
            tt_contract,
            [
                {"origin_res12": 10, "target_res12": 100, "mode": "'walk'"},
                {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"},
            ],
            filename="custom_edges_bad_mode.parquet",
        )
        p_tt_null = self.given_parquet(
            "tt_null",
            tt_contract,
            [
                {"origin_res12": "NULL", "target_res12": 100, "mode": "'auto'"},
                {"origin_res12": 10, "target_res12": 100, "mode": "'auto'"},
            ],
            filename="custom_edges_null.parquet",
        )
        p_r12_null = self.given_parquet(
            "r12_null",
            ParquetContractValidator.get_magnet_nuisances_res12_contract(),
            [{"h3_res12": "NULL"}, {"h3_res12": 100}],
            filename="r12_null.parquet",
        )

        self.db.execute("PRAGMA preserve_insertion_order=false")
        self.db.execute("PRAGMA threads=4")

        for label, contract, p_ok, p_bad in built_pairs:
            assert ParquetContractValidator.validate_file(self.db, p_ok, contract, require_misc=False), label
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
                ParquetContractValidator.validate_file(self.db, p_bad, contract, require_misc=False)

        assert ParquetContractValidator.validate_file(self.db, p_tt_ok, tt_contract, require_misc=False)
        for bad_tt in (p_tt_bad_tgt, p_tt_bad_mode, p_tt_null):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
                ParquetContractValidator.validate_file(self.db, bad_tt, tt_contract, require_misc=False)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            ParquetContractValidator.validate_file(
                self.db, p_r12_null, ParquetContractValidator.get_magnet_nuisances_res12_contract(), require_misc=False
            )

        restored = self.db.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
        assert restored is not None and str(restored[0]).lower() == "false"

        perims = self.get_spec_perimeters("GLOBAL-ARC-50")
        assert len(perims) >= 16
        for stage_id in perims:
            exec_path = Path(f"executors/exec_{stage_id}.py")
            tree = ast.parse(exec_path.read_text(encoding="utf-8"))
            export_calls = [
                n for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "export_and_validate"
            ]
            assert export_calls, f"[GLOBAL-ARC-50] No export_and_validate() call in {exec_path}"
            order_vals: List[str] = []
            for call in export_calls:
                ob_kw = [kw for kw in call.keywords if kw.arg == "order_by" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str) and kw.value.value.strip()]
                assert ob_kw, f"[GLOBAL-ARC-50] export_and_validate() without non-empty order_by= at {exec_path}:{call.lineno}"
                order_vals.append(str(ob_kw[0].value.value))  # type: ignore[attr-defined]
            if stage_id == "prep_targets_1d_line":
                assert all(v.strip().startswith("target_res11") for v in order_vals), (
                    f"[GLOBAL-ARC-50] exec_prep_targets_1d_line.py must order by target_res11 first, got {order_vals}"
                )
