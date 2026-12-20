# tests/tool/devex_cli/test_TOOL_DEVEX_11_v3_diagnostics.py

import contextlib, io, os, subprocess, sys, tempfile
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.audit_dead_refs import AuditDeadRefsTool, main as audit_dead_refs_main
from tools.audit_parquet_meta import AuditParquetMetaTool
from tools.base_tool import BaseCLITool
from tools.diff_brands_stratum import DiffBrandsStratumTool
from tools.make_help import MakeHelpTool


class TestToolDevex11V3Diagnostics(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-11] Validates AuditDeadRefsTool, AuditParquetMetaTool (double WKB guard) & DiffBrandsStratumTool."""

    def test_TOOL_DEVEX_11_v3_diagnostics(self) -> None:
        assert issubclass(AuditDeadRefsTool, BaseCLITool) and issubclass(AuditParquetMetaTool, BaseCLITool) and issubclass(DiffBrandsStratumTool, BaseCLITool)
        repo_root = Path(__file__).resolve().parents[3]

        # 1. AuditDeadRefsTool on isolated mini-repo (PY, INI, CSV, SQL, allowlist, bounds, EXIT 0/2)
        mini = self.tmp_path / "mini_repo"
        for sub in ("core/sql/mock_stage", "config/ini", "config/csv", "config/contracts", "tools", "tests"):
            (mini / sub).mkdir(parents=True, exist_ok=True)
        (mini / "core/logic_mock_stage.py").write_text(
            "def used_helper():\n    return 1\n"
            "def orphan_helper():\n    return orphan_helper()\n"
            "def tests_only_helper():\n    return 2\n"
            "def get_custom_contract():\n    return {}\n"
            "def execute():\n    return used_helper()\n"
            "def main():\n    return execute()\n",
            encoding="utf-8",
        )
        (mini / "tests/test_mini.py").write_text("from core.logic_mock_stage import tests_only_helper\n", encoding="utf-8")
        (mini / "config/ini/mock.ini").write_text("[mock_stage]\nenabled = true\nused_key = 1\norphan_ini_key = 99\n", encoding="utf-8")
        (mini / "tools/consumer.py").write_text("K = 'used_key'\nC = 'valid_cfg.csv'\n", encoding="utf-8")
        (mini / "config/contracts/contract_mock.yaml").write_text("contracts:\n  - contract_id: 'valid_c'\n", encoding="utf-8")
        (mini / "config/csv/valid_cfg.csv").write_text("# header\npk,enabled,code_entrypoint,source_stage,contract_ref\nr1,true,core/logic_mock_stage.py,prep_targets_0d_point,valid_c\nr2,true,core/missing_ep.py,unknown_stg_xyz,bad_contract_xyz\nr3,false,core/ignored_disabled.py,unknown_disabled,bad_disabled\n", encoding="utf-8")
        (mini / "config/csv/orphan_cfg.csv").write_text("pk,enabled\nx1,true\n", encoding="utf-8")
        sql_kw = "CREA" + "TE TEMP TAB" + "LE"
        (mini / "core/sql/mock_stage/01_step.sql").write_text(f"{sql_kw} tmp_used AS SELECT 1;\n{sql_kw} tmp_dead_rel AS SELECT 2;\nSELECT * FROM tmp_used;\n", encoding="utf-8")
        dead_tool = AuditDeadRefsTool(root_dir=mini, config=self.config)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-11\]"): dead_tool.execute(max_bytes=128)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-11\]"): dead_tool.execute(scope="invalid_scope")
        with contextlib.redirect_stdout(io.StringIO()):
            res_d0 = dead_tool.execute(scope="all", fail_on_dead=False)
            res_d2 = dead_tool.execute(scope="all", fail_on_dead=True)
            res_dex = dead_tool.execute(scope="all", fail_on_dead=False, exclude_tests_only=True)
        assert res_d0["exit_code"] == 0 and res_d2["exit_code"] == 2 and res_d0["bytes"] <= 4096
        assert res_d0["strict_dead"] >= 1 and res_d0["tests_only"] == 1 and res_d0["tests_only_contract"] == 0 and "strict_dead=" in res_d0["report"] and "tests_only=" in res_d0["report"]
        assert res_dex["exclude_tests_only"] is True and len(res_dex["dead_py_strict"]) == 1 and len(res_dex["dead_py_tests_only"]) == 1 and all("tests_only_helper" not in x for x in res_dex["dead_py"])
        cqrs = self.tmp_path / "mini_cqrs"
        for sub in ("core", "tests", "tools/mixins/build_transit_baseline"): (cqrs / sub).mkdir(parents=True, exist_ok=True)
        (cqrs / "core/logic_wide_query.py").write_text("def query_by_isochrone():\n    return 1\ndef query_by_polygon():\n    return 2\n", encoding="utf-8")
        (cqrs / "tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py").write_text("def inspect_cache_revisions():\n    return []\n", encoding="utf-8")
        (cqrs / "tests/test_cqrs.py").write_text("from core.logic_wide_query import query_by_isochrone, query_by_polygon\nfrom tools.mixins.build_transit_baseline.mixin_infra_cache_admin import inspect_cache_revisions\nquery_by_isochrone(); query_by_polygon(); inspect_cache_revisions()\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_cq2 = AuditDeadRefsTool(root_dir=cqrs, config=self.config).execute(scope="py", fail_on_dead=True, exclude_tests_only=False)
            res_cq0 = AuditDeadRefsTool(root_dir=cqrs, config=self.config).execute(scope="py", fail_on_dead=True, exclude_tests_only=True)
        assert res_cq2["exit_code"] == 2 and res_cq2["strict_dead"] == 0 and res_cq2["tests_only"] == 3 and res_cq2["tests_only_contract"] == 3
        assert all(x.endswith(" (tests-only:contract)") for x in res_cq2["dead_py"]) and "contract=3, review=0" in res_cq2["report"] and any("inspect_cache_revisions (tests-only:contract)" in x for x in res_cq2["dead_py"])
        assert res_cq0["exit_code"] == 0 and res_cq0["dead_py"] == [] and res_cq0["strict_dead"] == 0 and res_cq0["tests_only"] == 3 and res_cq0["tests_only_contract"] == 3
        assert any("orphan_helper" in x for x in res_d0["dead_py"]) and any("tests_only_helper (tests-only)" in x for x in res_d0["dead_py"])
        assert all(nm not in " ".join(res_d0["dead_py"]) for nm in ("used_helper", "execute", "main", "get_custom_contract"))
        assert any("orphan_ini_key" in x for x in res_d0["dead_ini"]) and all("used_key" not in x for x in res_d0["dead_ini"])
        assert any("missing_ep.py" in x for x in res_d0["dead_csv"]) and any("unknown_stg_xyz" in x for x in res_d0["dead_csv"])
        assert any("bad_contract_xyz" in x for x in res_d0["dead_csv"]) and any("orphan_cfg.csv" in x for x in res_d0["dead_csv"])
        assert all("ignored_disabled" not in x for x in res_d0["dead_csv"])
        assert any("tmp_dead_rel" in x for x in res_d0["dead_sql"]) and all("tmp_used" not in x for x in res_d0["dead_sql"])

        reexp = self.tmp_path / "mini_reexp"
        for sub in ("core/utils/execution", "tools", "tests"): (reexp / sub).mkdir(parents=True, exist_ok=True)
        (reexp / "core/utils/execution/mod.py").write_text(
            "__all__ = ['dead_fn', 'tests_only_fn', 'live_fn']\n"
            "def dead_fn():\n    return 1\n"
            "def tests_only_fn():\n    return 2\n"
            "def live_fn():\n    return 3\n",
            encoding="utf-8",
        )
        (reexp / "core/utils/execution/__init__.py").write_text(
            "from core.utils.execution.mod import dead_fn, tests_only_fn, live_fn\n"
            "__all__ = ['dead_fn', 'tests_only_fn', 'live_fn']\n",
            encoding="utf-8",
        )
        (reexp / "core/utils/utils_execution.py").write_text(
            "from core.utils.execution.mod import dead_fn, tests_only_fn, live_fn\n"
            "__all__ = ['dead_fn', 'tests_only_fn', 'live_fn']\n",
            encoding="utf-8",
        )
        (reexp / "tools/use_live.py").write_text("from core.utils.utils_execution import live_fn\nX = live_fn()\n", encoding="utf-8")
        (reexp / "tests/test_reexp.py").write_text("from core.utils.utils_execution import tests_only_fn\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_rx_all = AuditDeadRefsTool(root_dir=reexp, config=self.config).execute(scope="py", fail_on_dead=True, exclude_tests_only=False)
            res_rx_strict = AuditDeadRefsTool(root_dir=reexp, config=self.config).execute(scope="py", fail_on_dead=True, exclude_tests_only=True)
            res_repo_py = AuditDeadRefsTool(root_dir=repo_root, config=self.config).execute(scope="py", fail_on_dead=True, exclude_tests_only=True)
        assert res_rx_all["exit_code"] == 2 and res_rx_strict["exit_code"] == 2 and "[DEAD_REEXPORT]" in res_rx_strict["report"] and "reexp=" in res_rx_strict["report"]
        assert any("dead_fn" in x for x in res_rx_strict["dead_py_strict"]) and all("live_fn" not in x for x in res_rx_all["dead_py"])
        assert len(res_rx_strict["dead_reexport_strict"]) == 2 and len(res_rx_all["dead_reexport_tests_only"]) == 2
        assert all("dead_fn" in x for x in res_rx_strict["dead_reexport"]) and all("tests_only_fn" not in x for x in res_rx_strict["dead_reexport"])
        assert all("live_fn" not in x for x in res_rx_all["dead_reexport"])
        assert res_repo_py["exit_code"] == 0 and res_repo_py["strict_dead"] == 0 and res_repo_py["dead_reexport_strict"] == []

        # 2. AuditParquetMetaTool (double WKB guard QGIS vs Scalar/V3, ZSTD, Z-Order RG/Pyramid, WKB_MB, EXIT 0/2)
        for v3_stem in (
            "861948127ffffff__isochrones_res9__09449c39", "861948127ffffff__isochrones_shared__09449c39", "861948127ffffff__isochrones_transit__be503151",
            "861948127ffffff__edges_res11__09449c39", "861948127ffffff__macro_edges_res9__09449c39", "861948127ffffff__transit_probes_res9__be503151",
            "division_h3_res8_bridge", "division_h3_res9_bridge", "division_h3_res10_bridge", "overture_division_h3_res9_bridge",
            "infra_audit_drop_report", "run_metrics", "stage_metrics", "crescendo_matrix", "telemetry_heartbeats", "telemetry_events",
        ):
            assert AuditParquetMetaTool._classify_stem(v3_stem) == "SCALAR_WKB_FORBIDDEN"
        assert all(AuditParquetMetaTool._classify_stem(s) == "RAW_SPATIAL" for s in ("transit_stop_baseline", "transit_route_baseline", "road_topology_res12", "origins_res11", "sparse_edges_res11"))
        pq_ok_dir, pq_bad_dir = self.tmp_path / "pq_ok", self.tmp_path / "pq_bad"
        pq_ok_dir.mkdir(parents=True, exist_ok=True); pq_bad_dir.mkdir(parents=True, exist_ok=True)
        geo_meta = b'{"version":"1.0.0","primary_column":"geometry","columns":{"geometry":{"encoding":"WKB","geometry_types":["Point"]}}}'
        geo_schema = pa.schema([("h3_res12", pa.int64()), ("geometry", pa.binary())], metadata={b"geo": geo_meta})
        wkb_blob = bytes((i * 131 + 17) % 256 for i in range(2500))
        pq.write_table(pa.table({"h3_res12": [10, 20], "geometry": [wkb_blob, wkb_blob[::-1]]}, schema=geo_schema), pq_ok_dir / "super_magnet_index.parquet", compression="zstd")
        orig_pq = self.given_parquet(
            "tbl_meta_origins", ParquetContractValidator().get_contract("ov_origins_res11"),
            [{"origin_res11": 626625352842559487 + i, "h3_res9": 617618153587777535, "h3_res8": 613114553960407039} for i in range(2)],
            filename="origins_src.parquet",
        )
        (pq_ok_dir / "ov_origins_res11.parquet").write_bytes(orig_pq.read_bytes())
        pyr_schema = pa.schema([("origin_h3", pa.int64()), ("origin_res", pa.int16()), ("target_h3", pa.int64()), ("target_res", pa.int16()), ("mode", pa.string()), ("min_contour_min", pa.int16())])
        with pq.ParquetWriter(pq_ok_dir / "861948127ffffff__isochrones_shared__09449c39.parquet", pyr_schema, compression="zstd") as writer:
            writer.write_table(pa.table({"origin_h3": [10], "origin_res": [9], "target_h3": [100], "target_res": [9], "mode": ["auto"], "min_contour_min": [5]}, schema=pyr_schema))
            writer.write_table(pa.table({"origin_h3": [20], "origin_res": [9], "target_h3": [200], "target_res": [9], "mode": ["bicycle"], "min_contour_min": [10]}, schema=pyr_schema))
        pq.write_table(pa.table({"stop_id": ["s1"], "geometry": [wkb_blob]}, schema=pa.schema([("stop_id", pa.string()), ("geometry", pa.binary())])), pq_ok_dir / "transit_stop_baseline.parquet", compression="zstd")

        pq.write_table(pa.table({"h3_res12": [10, 20]}), pq_bad_dir / "super_magnet_index.parquet", compression="zstd")
        pq.write_table(pa.table({"origin_res11": [1, 2], "geometry": [b"\x01", b"\x02"], "bbox": [1.0, 2.0]}), pq_bad_dir / "ov_origins_res11.parquet", compression="snappy")
        pq.write_table(pa.table({"origin_res11": [1], "target_res11": [2], "mode": ["auto"], "geometry": [b"\x01"]}), pq_bad_dir / "861948127ffffff__edges_res11__09449c39.parquet", compression="zstd")
        pq.write_table(pa.table({"id": [1], "geom": [b"\x01"]}), pq_bad_dir / "telemetry_heartbeats.parquet", compression="zstd")
        with pq.ParquetWriter(pq_bad_dir / "861948127ffffff__isochrones_transit__be503151.parquet", pyr_schema, compression="zstd") as writer:
            writer.write_table(pa.table({"origin_h3": [10], "origin_res": [9], "target_h3": [100], "target_res": [9], "mode": ["transit"], "min_contour_min": [15]}, schema=pyr_schema))
            writer.write_table(pa.table({"origin_h3": [20], "origin_res": [9], "target_h3": [200], "target_res": [9], "mode": ["auto"], "min_contour_min": [5]}, schema=pyr_schema))
        z_schema = pa.schema([("h3_res12", pa.int64()), ("val", pa.int64())])
        with pq.ParquetWriter(pq_bad_dir / "res12_tt_matrix.parquet", z_schema, compression="zstd") as writer:
            writer.write_table(pa.table({"h3_res12": [100, 200], "val": [1, 2]}, schema=z_schema))
            writer.write_table(pa.table({"h3_res12": [50, 150], "val": [3, 4]}, schema=z_schema))

        meta_tool = AuditParquetMetaTool(root_dir=self.tmp_path, config=self.config)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-11\]"):
            meta_tool.execute(target_path=pq_ok_dir.as_posix(), max_bytes=128)
        with contextlib.redirect_stdout(io.StringIO()):
            res_mok = meta_tool.execute(target_path=pq_ok_dir.as_posix(), fail_on_error=True)
            res_mbad0 = meta_tool.execute(target_path=pq_bad_dir.as_posix(), fail_on_error=False)
            res_mbad2 = meta_tool.execute(target_path=pq_bad_dir.as_posix(), fail_on_error=True)
        assert res_mok["exit_code"] == 0 and not res_mok["violations"] and res_mok["total_wkb_mb"] > 0.0 and res_mok["bytes"] <= 4096
        ok_by_name = {Path(f["file"]).name: f for f in res_mok["files"]}
        assert ok_by_name["super_magnet_index.parquet"]["class"] == "QGIS_WKB_REQUIRED" and ok_by_name["super_magnet_index.parquet"]["wkb_mb"] > 0.0
        assert ok_by_name["861948127ffffff__isochrones_shared__09449c39.parquet"]["class"] == "SCALAR_WKB_FORBIDDEN" and ok_by_name["861948127ffffff__isochrones_shared__09449c39.parquet"]["z_key"] == "mode"
        assert ok_by_name["transit_stop_baseline.parquet"]["class"] == "RAW_SPATIAL"
        assert res_mbad0["exit_code"] == 0 and res_mbad2["exit_code"] == 2
        bad_by_name = {Path(f["file"]).name: f for f in res_mbad2["files"]}
        assert bad_by_name["861948127ffffff__isochrones_transit__be503151.parquet"]["class"] == "SCALAR_WKB_FORBIDDEN" and bad_by_name["861948127ffffff__isochrones_transit__be503151.parquet"]["z_key"] == "mode"
        bad_txt = "\n".join(res_mbad2["violations"])
        for tag in ("WKB_MISSING_QGIS", "WKB_FORBIDDEN_SCALAR", "CODEC_NOT_ZSTD", "ZORDER_RG_VIOLATION"):
            assert tag in bad_txt
        assert any("861948127ffffff__isochrones_transit__be503151.parquet" in v and "ZORDER_RG_VIOLATION" in v and "mode" in v for v in res_mbad2["violations"])
        assert any("861948127ffffff__edges_res11__09449c39.parquet" in v and "WKB_FORBIDDEN_SCALAR" in v for v in res_mbad2["violations"])
        assert any("telemetry_heartbeats.parquet" in v and "WKB_FORBIDDEN_SCALAR" in v for v in res_mbad2["violations"])

        # 3. DiffBrandsStratumTool (Overture 4 non-commercial families + ISO SMI/PYR/NMS drift > 2%)
        br_a = self.tmp_path / "poi_brand_chains_a.parquet"
        br_b = self.tmp_path / "poi_brand_catalog_full_b.parquet"
        pq.write_table(pa.table({
            "brand_key": ["bp:delhaize", "bp:old_shop"], "brand_name_primary": ["Delhaize", "Old Shop"],
            "norm_name": ["delhaize", "old shop"], "occurrence_count": [20, 5], "is_chain": [True, True],
        }), br_a, compression="zstd")
        pq.write_table(pa.table({
            "brand_key": ["bp:delhaize", "bp:carrefour", "bp:vinted", "bp:vianeo", "bp:photo", "bp:lotto"],
            "brand_name_primary": ["Delhaize", "Carrefour", "Vinted Go Locker", "Engie Vianeo", "Photomaton", "Westlotto"],
            "norm_name": ["delhaize", "carrefour", "vinted go locker", "engie vianeo", "photomaton", "westlotto"],
            "occurrence_count": [22, 15, 12, 8, 6, 4], "is_chain": [True] * 6,
            "inferred_brand_kind": [None, None, None, None, None, "BETTING_GAMBLING"],
        }), br_b, compression="zstd")

        runs_root = self.tmp_path / "iso_runs"
        stg_daas = get_stage_dir_name(self.config, "build_daas_index_res12", dag_name="iso")
        stg_pyr = get_stage_dir_name(self.config, "build_pyramid_poles_nms", dag_name="iso")
        run_a, run_b = runs_root / "ISO_20261205T010000_ref", runs_root / "ISO_20261205T020000_cand"
        for rdir, aff, ind, n1, n2, n3, nms_rows in (
            (run_a, [50.0, 60.0], [0.4, 0.6], [1.0, 2.0], [2.0, 3.0], [3.0, 4.0], [("pole_n1", "URBAN_ABS")] * 10 + [("pole_n2", "RURAL_REL_RES8")] * 10),
            (run_b, [55.0, 65.0], [0.5, 0.7], [1.5, 2.5], [2.5, 3.5], [3.5, 4.5], [("pole_n1", "URBAN_ABS")] * 12 + [("pole_n2", "RURAL_REL_RES8")] * 10),
        ):
            (rdir / stg_daas).mkdir(parents=True, exist_ok=True)
            (rdir / stg_pyr).mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({"h3_res12": [1, 2], "affluence_brand_score": aff, "independent_poi_ratio": ind}), rdir / stg_daas / "super_magnet_index.parquet", compression="zstd")
            pq.write_table(pa.table({"h3_res12": [1, 2], "score_n1_retail_loco": n1, "score_n2_commercial_loco": n2, "score_n3_core_loco": n3}), rdir / stg_pyr / "magnet_pyramid_scores_res12.parquet", compression="zstd")
            pq.write_table(pa.table({"pole_stratum_slug": [x[0] for x in nms_rows], "selection_regime": [x[1] for x in nms_rows]}), rdir / stg_pyr / "elected_nms_poles_res11.parquet", compression="zstd")

        diff_tool = DiffBrandsStratumTool(root_dir=repo_root, config=self.config)
        for bad_kwargs in ({}, {"rel_a": br_a.as_posix()}, {"rel_a": br_a.as_posix(), "rel_b": br_b.as_posix(), "max_bytes": 128}):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-11\]"):
                diff_tool.execute(**bad_kwargs)
        with contextlib.redirect_stdout(io.StringIO()):
            res_df0 = diff_tool.execute(rel_a=br_a.as_posix(), rel_b=br_b.as_posix(), run_a=run_a.as_posix(), run_b=run_b.as_posix(), fail_on_drift=False)
            res_df2 = diff_tool.execute(rel_a=br_a.as_posix(), rel_b=br_b.as_posix(), run_a=run_a.as_posix(), run_b=run_b.as_posix(), fail_on_drift=True)
        assert res_df0["exit_code"] == 0 and res_df2["exit_code"] == 2 and res_df0["bytes"] <= 4096
        nc_txt = "\n".join(res_df0["non_commercial_alerts"])
        for fam in ("PARCEL_LOCKER", "EV_CHARGING", "ATM_KIOSK", "BETTING_GAMBLING"):
            assert f"[NON_COMMERCIAL_NETWORK] {fam}" in nc_txt
        assert any("pole_n1" in a and "URBAN_ABS" in a and "[STRATUM_DRIFT_ALERT]" in a for a in res_df0["drift_alerts"])
        assert all("RURAL_REL_RES8" not in a for a in res_df0["drift_alerts"])

        # 4. Makefile dry-runs, make help & CLI --help portability without PYTHONPATH
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        for tgt, script in (
            ("audit-dead-refs", "tools/audit_dead_refs.py"),
            ("audit-parquet-meta", "tools/audit_parquet_meta.py"),
            ("diff-brands-stratum", "tools/diff_brands_stratum.py"),
        ):
            dry = subprocess.run(["make", "-n", tgt], cwd=str(repo_root), capture_output=True, text=True, check=True)
            assert script in dry.stdout
            cli_h = subprocess.run([sys.executable, script, "--help"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True, check=True)
            assert "TOOL-DEVEX-11" in cli_h.stdout
        help_txt = MakeHelpTool(root_dir=repo_root).render_help()
        assert all(tgt in help_txt for tgt in ("make audit-dead-refs", "make audit-parquet-meta", "make diff-brands-stratum"))
        no_arg = subprocess.run(["make", "diff-brands-stratum"], cwd=str(repo_root), capture_output=True, text=True)
        assert no_arg.returncode != 0 and "❌ Usage: make diff-brands-stratum" in no_arg.stdout and "Traceback" not in no_arg.stderr
        dry_ex = subprocess.run(["make", "-n", "audit-dead-refs", "exclude_tests_only=1", "fail_on_dead=1"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "--exclude-tests-only" in dry_ex.stdout and "--fail-on-dead" in dry_ex.stdout

        # 5. Portable root_dir / rules_path resolution outside cwd=/app & Fail-Fast guards
        with tempfile.TemporaryDirectory() as ext_tmp:
            ext_r = Path(ext_tmp)
            for sub in ("core", "tests", "config"): (ext_r / sub).mkdir(parents=True, exist_ok=True)
            (ext_r / "core/custom_mod.py").write_text("def custom_fn():\n    return 1\n", encoding="utf-8")
            (ext_r / "tests/test_custom.py").write_text("from core.custom_mod import custom_fn\ncustom_fn()\n", encoding="utf-8")
            local_rules, alt_rules, bad_rules = ext_r / "config/audit_rules.yaml", ext_r / "alt_rules.yaml", ext_r / "bad_rules.yaml"
            local_rules.write_text("dead_refs:\n  tests_only_contract_mods: ['core/custom_mod.py']\n  tests_only_contract_defs: []\n", encoding="utf-8")
            alt_rules.write_text("dead_refs:\n  tests_only_contract_mods: []\n  tests_only_contract_defs:\n    - {file: 'core/other.py', def: 'other_fn'}\n", encoding="utf-8")
            bad_rules.write_text("dead_refs:\n  tests_only_contract_mods: 'not_a_list'\n  tests_only_contract_defs: []\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                r_loc = AuditDeadRefsTool(root_dir=ext_r, config=self.config).execute(scope="py", fail_on_dead=True)
                r_alt = AuditDeadRefsTool(root_dir=ext_r, config=self.config, rules_path=alt_rules).execute(scope="py", fail_on_dead=True)
                assert audit_dead_refs_main(["--scope", "py", "--root-dir", ext_r.as_posix(), "--rules-path", alt_rules.as_posix(), "--exclude-tests-only", "--fail-on-dead"]) == 0
            assert r_loc["tests_only_contract"] == 1 and any("custom_fn (tests-only:contract)" in x for x in r_loc["dead_py"]) and r_alt["tests_only_contract"] == 0 and any("custom_fn (tests-only)" in x for x in r_alt["dead_py"])
            assert "contract=1" in subprocess.run([sys.executable, (repo_root / "tools/audit_dead_refs.py").as_posix(), "--scope", "py", "--root-dir", ext_r.as_posix(), "--rules-path", local_rules.as_posix(), "--exclude-tests-only", "--fail-on-dead"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True, check=True).stdout
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-11\]"): AuditDeadRefsTool(root_dir=ext_r, config=self.config, rules_path=ext_r / "missing.yaml").execute(scope="sql")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-11\]"): AuditDeadRefsTool(root_dir=ext_r, config=self.config, rules_path=bad_rules).execute(scope="sql")
