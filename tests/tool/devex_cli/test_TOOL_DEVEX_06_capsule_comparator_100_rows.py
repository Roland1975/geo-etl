# tests/tool/devex_cli/test_TOOL_DEVEX_06_capsule_comparator_100_rows.py

import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.utils.dag.dag_stage_paths import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.inspect_capsule import (
    LineageComparatorMixin,
    PARQUET_DISCOVERY_EXTS,
    PARQUET_SKIP_PARTS,
    RELEASE_DIR_RE,
    ValueSampleComparatorMixin,
)


class TestToolDevex06CapsuleComparator100Rows(BaseGeoETLTest):
    """[TOOL-DEVEX-06] & [GLOBAL-ARC-4] Hermetic tests for v2 inter-run lineage, Delta_Tables O(1), and 100-row h3_res12 comparator."""

    def test_TOOL_DEVEX_06_capsule_comparator_100_rows(self) -> None:
        assert InspectCapsuleTool.__bases__ == (ValueSampleComparatorMixin, LineageComparatorMixin, BaseCLITool)
        runs_root = self.tmp_path / "runs"
        run_ref = runs_root / "ISO_20261128T100000_2026-10-21.0_brussels_brussels"
        run_new = runs_root / "ISO_20261128T110000_2026-10-21.0_brussels_brussels"
        run_leg = runs_root / "ISO_20261127T100000_2026-10-21.0_brussels_brussels"

        stg_tt = get_stage_dir_name(self.config, "compute_tt_matrix_res12")
        stg_bp = get_stage_dir_name(self.config, "backprop_tt_edges_res12")
        stg_or = get_stage_dir_name(self.config, "prep_targets_0d_point")

        base_lineage: Dict[str, Any] = {
            "schema_version": "lineage_v1",
            "overture_release": "2026-10-21.0",
            "drop_date": "20261002",
            "osm_pbf_hash": "aaaa1111bbbb2222",
            "gtfs_bundle_hash": "cccc3333dddd4444",
            "valhalla_graph_hash": "eeee5555ffff6666",
            "cache_res6_hash": "1111222233334444",
            "profile": "be_brussels",
            "res6_scope": ["861fa4047ffffff", "861fa4077ffffff"],
        }

        h3_ids: List[int] = [631129297885500000 + i for i in range(150)]
        expected_100 = sorted(h3_ids, key=lambda v: (hashlib.md5(str(v).encode("utf-8")).hexdigest(), v))[:100]

        for r_dir in (run_ref, run_new):
            (r_dir / stg_tt).mkdir(parents=True, exist_ok=True)
            (r_dir / stg_bp).mkdir(parents=True, exist_ok=True)
            (r_dir / stg_or).mkdir(parents=True, exist_ok=True)
            (r_dir / "lineage_manifest.json").write_text(json.dumps(base_lineage), encoding="utf-8")

            tt_tbl = pa.table({
                "h3_res12": pa.array(h3_ids, type=pa.int64()),
                "tt_walk_s": pa.array([10.0 + float(i % 5) for i in range(150)], type=pa.float64()),
                "score_idx": pa.array([100 + i for i in range(150)], type=pa.int32()),
                "is_central": pa.array([i % 2 == 0 for i in range(150)], type=pa.bool_()),
                "zone_label": pa.array([f"Z_{i % 3}" for i in range(150)], type=pa.string()),
                "geometry": pa.array([b"\x01\x01" for _ in range(150)], type=pa.binary()),
            })
            pq.write_table(tt_tbl, (r_dir / stg_tt / "res12_tt_matrix.parquet").as_posix())

            ed_o, ed_t, ed_m, ed_v = [], [], [], []
            for cid in h3_ids[:120]:
                for mode, val in (("walk", 60.0), ("bike", 25.0)):
                    ed_o.append(cid)
                    ed_t.append(cid + 1000)
                    ed_m.append(mode)
                    ed_v.append(val)
            pq.write_table(
                pa.table({
                    "origin_res12": pa.array(ed_o, type=pa.int64()),
                    "target_res12": pa.array(ed_t, type=pa.int64()),
                    "mode": pa.array(ed_m, type=pa.string()),
                    "tt_sec": pa.array(ed_v, type=pa.float64()),
                }),
                (r_dir / stg_bp / "res12_tt_edges.parquet").as_posix(),
            )
            empty_tbl = pa.table({"origin_res11": pa.array([], type=pa.int64())})
            pq.write_table(empty_tbl, (r_dir / stg_or / "empty_zero_rows.parquet").as_posix())

        # Legacy settings.ini capsule without lineage_manifest.json
        run_leg.mkdir(parents=True, exist_ok=True)
        (run_leg / "settings.ini").write_text(
            "[global]\nactive_infra_drop = 20261002\nactive_gtfs_profile = be_brussels\n"
            "pinned_graph_hash = eeee5555ffff6666\npinned_res6_scope = 861fa4077ffffff,861fa4047ffffff\n"
            "[ingest_overture_transit]\noverture_release = 2026-10-21.0\n",
            encoding="utf-8",
        )

        tool = InspectCapsuleTool(root_dir=self.tmp_path, config=self.config)

        # Scenario 1 & 3: Identical runs with strict_lineage=True and deterministic N=100 sample
        buf_id = io.StringIO()
        with contextlib.redirect_stdout(buf_id):
            res_id = tool.execute(run_override=run_new.name, compare_override=run_ref.name, runs_base_dir=runs_root, sample_size=100, strict_lineage=True)
        assert res_id["exit_code"] == 0
        assert res_id["lineage_drifts"] == []
        s_rep = res_id["sample_comparison"]
        assert s_rep["spine_table"] == "compute_tt_matrix_res12/res12_tt_matrix.parquet"
        assert s_rep["sample_size_actual"] == 100
        assert s_rep["sample_h3_res12"] == expected_100
        assert len(s_rep["tables"]) == 2
        assert all(t["exact_match_pct"] == 100.0 and t["null_rate_delta_pct"] == 0.0 for t in s_rep["tables"])
        assert all(t["max_abs_diff"] == 0.0 and t["max_rel_diff"] == 0.0 for t in s_rep["tables"])
        assert s_rep["divergent_columns"] == []

        # Scenario 1b: Legacy settings.ini fallback
        leg_lin = tool.load_capsule_lineage(run_leg)
        assert leg_lin["lineage_source"] == "legacy_settings_ini"
        assert leg_lin["overture_release"] == "2026-10-21.0" and leg_lin["drop_date"] == "20261002"
        assert leg_lin["profile"] == "be_brussels" and leg_lin["res6_scope"] == ["861fa4047ffffff", "861fa4077ffffff"]

        # Scenario 1c: Lineage drift + strict_lineage exit_code=1 vs non-strict exit_code=0
        drifted_lin = dict(base_lineage, valhalla_graph_hash="9999888877776666")
        (run_new / "lineage_manifest.json").write_text(json.dumps(drifted_lin), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_nonstrict = tool.execute(run_override=run_new.name, compare_override=run_ref.name, runs_base_dir=runs_root, sample_size=0, strict_lineage=False)
            res_strict = tool.execute(run_override=run_new.name, compare_override=run_ref.name, runs_base_dir=runs_root, sample_size=0, strict_lineage=True)
        assert res_nonstrict["exit_code"] == 0 and any("[WARN-LINEAGE-DRIFT] valhalla_graph_hash" in d for d in res_nonstrict["lineage_drifts"])
        assert res_strict["exit_code"] == 1

        # Scenario 2: Delta_Tables O(1) — MISSING_IN_NEW, ADDED_IN_NEW, ROW_DRIFT, MATCH & 0-row resilience
        pq.write_table(pa.table({"x": pa.array([1, 2], type=pa.int64())}), (run_ref / stg_or / "only_ref.parquet").as_posix())
        pq.write_table(pa.table({"x": pa.array([1, 2, 3], type=pa.int64())}), (run_new / stg_or / "only_new.parquet").as_posix())
        pq.write_table(pa.table({"x": pa.array([1], type=pa.int64())}), (run_ref / stg_or / "drift_tbl.parquet").as_posix())
        pq.write_table(pa.table({"x": pa.array([1, 2, 3], type=pa.int64())}), (run_new / stg_or / "drift_tbl.parquet").as_posix())
        delta_rows, _ = tool.compare_stage_tables(run_new, run_ref)
        d_map = {r[0]: r for r in delta_rows}
        assert d_map["prep_targets_0d_point/only_ref.parquet"][4] == "MISSING_IN_NEW" and d_map["prep_targets_0d_point/only_ref.parquet"][3] == "-2"
        assert d_map["prep_targets_0d_point/only_new.parquet"][4] == "ADDED_IN_NEW" and d_map["prep_targets_0d_point/only_new.parquet"][3] == "+3"
        assert d_map["prep_targets_0d_point/drift_tbl.parquet"][4] == "ROW_DRIFT" and d_map["prep_targets_0d_point/drift_tbl.parquet"][3] == "+2"
        assert d_map["prep_targets_0d_point/empty_zero_rows.parquet"] == ("prep_targets_0d_point/empty_zero_rows.parquet", "0", "0", "+0", "MATCH")

        # Scenario 4: Perturb sampled cells (numeric delta, value->NULL, bool/string flip) + Fail-Fast sample_size=-1
        target_c0, target_c1, target_c2 = expected_100[0], expected_100[1], expected_100[2]
        idx0 = h3_ids.index(target_c0)
        tt_vals: List[Any] = [10.0 + float(i % 5) for i in range(150)]
        tt_vals[idx0] = float(tt_vals[idx0]) + 2.5
        ref_v0 = 10.0 + float(idx0 % 5)
        score_vals: List[Any] = [100 + i for i in range(150)]
        score_vals[h3_ids.index(target_c1)] = None
        score_vals[h3_ids.index(target_c2)] = None
        bool_vals = [i % 2 == 0 for i in range(150)]
        bool_vals[idx0] = not bool_vals[idx0]
        lbl_vals = [f"Z_{i % 3}" for i in range(150)]
        lbl_vals[idx0] = "Z_DRIFT"
        pq.write_table(
            pa.table({
                "h3_res12": pa.array(h3_ids, type=pa.int64()),
                "tt_walk_s": pa.array(tt_vals, type=pa.float64()),
                "score_idx": pa.array(score_vals, type=pa.int32()),
                "is_central": pa.array(bool_vals, type=pa.bool_()),
                "zone_label": pa.array(lbl_vals, type=pa.string()),
                "geometry": pa.array([b"\x01\x01" for _ in range(150)], type=pa.binary()),
            }),
            (run_new / stg_tt / "res12_tt_matrix.parquet").as_posix(),
        )
        buf_drift = io.StringIO()
        with contextlib.redirect_stdout(buf_drift):
            res_drift = tool.execute(run_override=run_new.name, compare_override=run_ref.name, runs_base_dir=runs_root, sample_size=100, strict_lineage=False)
        out_drift = buf_drift.getvalue()
        assert "Sample Value Diff (N=100 h3_res12" in out_drift and "tt_walk_s" in out_drift and "score_idx" in out_drift
        div_by_col = {d["column"]: d for d in res_drift["sample_comparison"]["divergent_columns"]}
        assert set(div_by_col.keys()) == {"tt_walk_s", "score_idx", "is_central", "zone_label"}
        assert div_by_col["tt_walk_s"]["exact_match_pct"] == pytest.approx(99.0)
        assert div_by_col["tt_walk_s"]["max_abs_diff"] == pytest.approx(2.5)
        assert div_by_col["tt_walk_s"]["max_rel_diff"] == pytest.approx(2.5 / ref_v0)
        assert div_by_col["score_idx"]["exact_match_pct"] == pytest.approx(98.0)
        assert div_by_col["score_idx"]["null_rate_delta_pct"] == pytest.approx(2.0)
        assert div_by_col["is_central"]["max_abs_diff"] is None and div_by_col["zone_label"]["max_abs_diff"] is None

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-06\]"):
            tool.execute(run_override=run_new.name, compare_override=run_ref.name, runs_base_dir=runs_root, sample_size=-1)

        # Scenario 5: Makefile surface dry-run
        repo_root = Path(__file__).resolve().parents[3]
        dry_cmd = subprocess.run(
            ["make", "-n", "capsule-inspect", "run=A", "compare=B", "sample_size=50", "strict_lineage=1"],
            cwd=str(repo_root), capture_output=True, text=True, check=True,
        )
        assert '--sample-size "50"' in dry_cmd.stdout and "--strict-lineage" in dry_cmd.stdout

        # Scenario 6: Recursive EXPORTS rglob (*.parquet + *.geoparquet), skip parts, and release_v* -> release pairing
        assert PARQUET_DISCOVERY_EXTS == ("*.parquet", "*.geoparquet")
        assert {"logs", "reports", "validation_out", "_delta_log", "iceberg"}.issubset(PARQUET_SKIP_PARTS)
        assert RELEASE_DIR_RE.match("release_v1.0") and RELEASE_DIR_RE.match("release_v1.01") and not RELEASE_DIR_RE.match("10_exp_build")
        exp_ref = runs_root / "EXP_20261219T210432_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.0"
        exp_new = runs_root / "EXP_20261221T000011_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.01"
        decoy_tbl = pa.table({"x": pa.array([1], type=pa.int64())})
        for e_dir, rel_dir, n_grid in ((exp_ref, "release_v1.0", 3), (exp_new, "release_v1.01", 4)):
            lot_dir = e_dir / rel_dir / "datarade" / "data" / "public" / "be_national" / "PRO_FULL"
            lot_dir.mkdir(parents=True, exist_ok=True)
            pq.write_table(
                pa.table({"h3_res12": pa.array(h3_ids[:n_grid], type=pa.int64()), "score": pa.array([float(i) for i in range(n_grid)], type=pa.float64())}),
                (lot_dir / "pro_full_01_address_grid_res12.parquet").as_posix(),
            )
            pq.write_table(
                pa.table({"h3_res9": pa.array([617618153587777535, 617618153587777536], type=pa.int64()), "geometry": pa.array([b"\x01\x01", b"\x01\x02"], type=pa.binary())}),
                (lot_dir / "pro_full_06_neighborhood_res9.geoparquet").as_posix(),
            )
            for decoy_rel in (
                "10_exp_build_canonical_packs/reports/audit_exp_canonical.parquet",
                "40_exp_validate_sandbox_and_publish/validation_out/tmp.parquet",
                f"{rel_dir}/datarade/data/public/be_national/_delta_log/000.parquet",
                f"{rel_dir}/datarade/data/public/be_national/iceberg/snap.parquet",
                "reports/root_audit.parquet",
            ):
                dp = e_dir / decoy_rel
                dp.parent.mkdir(parents=True, exist_ok=True)
                pq.write_table(decoy_tbl, dp.as_posix())
        r4_exp, _ = tool.inspect_parquets_and_reports(exp_new)
        assert len(r4_exp) == 1 and r4_exp[0][0] == "release_v1.01" and r4_exp[0][1] == "2" and r4_exp[0][2] == "6"
        r4_exp_flt, _ = tool.inspect_parquets_and_reports(exp_new, stage_filter="release")
        assert r4_exp_flt == r4_exp
        exp_delta, exp_common = tool.compare_stage_tables(exp_new, exp_ref)
        k_pq = "release/datarade/data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"
        k_gpq = "release/datarade/data/public/be_national/PRO_FULL/pro_full_06_neighborhood_res9.geoparquet"
        assert set(exp_common.keys()) == {k_pq, k_gpq}
        exp_dmap = {r[0]: r for r in exp_delta}
        assert set(exp_dmap.keys()) == {k_pq, k_gpq}
        assert exp_dmap[k_pq] == (k_pq, "4", "3", "+1", "ROW_DRIFT")
        assert exp_dmap[k_gpq] == (k_gpq, "2", "2", "+0", "MATCH")
        exp_comp = tool.compare_capsules(exp_new, exp_ref)
        assert len(exp_comp) == 1 and exp_comp[0][0] == "release" and exp_comp[0][7:10] == ("6", "5", "+1")
        with contextlib.redirect_stdout(io.StringIO()):
            res_exp = tool.execute(run_override=exp_new.name, compare_override=exp_ref.name, runs_base_dir=runs_root, full=True)
        assert res_exp["exit_code"] == 0
        assert res_exp["sample_comparison"]["spine_table"] == k_pq
        assert res_exp["sample_comparison"]["sample_size_actual"] == 3
        assert len(res_exp["sample_comparison"]["tables"]) == 1 and res_exp["sample_comparison"]["tables"][0]["exact_match_pct"] == 100.0
