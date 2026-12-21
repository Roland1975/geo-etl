# tests/tool/devex_cli/test_TOOL_DEVEX_06_capsule_forensics_and_sql_probe.py

import contextlib, io, logging, shutil, subprocess, sys
from pathlib import Path
from unittest.mock import patch
import pyarrow as pa, pyarrow.parquet as pq, pytest, yaml

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.telemetry_docker import record_heartbeat_parquet
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.logging.cli_dag_audit_lines import setup_run_logger, write_execution_summary_txt
from core.utils.logging.docker_cgroup_stats import R1_COMPACT_HEADERS
from core.utils.logging.parquet_telemetry_sink import _HEARTBEAT_SCHEMA, append_heartbeat_row
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.audit_fractal import main as audit_fractal_main, run_fractal_audit
from tools.inspect_capsule import InspectCapsuleTool, _ALERT_LINE_RE
from tools.sql_probe import SqlProbeTool, _DEFAULT_EXPLAIN_SAMPLE_BLOCKS


class TestToolDevex06CapsuleForensicsAndSqlProbe(DevexCliSuiteMixin, BaseGeoETLTest):
    """
    [TOOL-DEVEX-06] & [GLOBAL-ARC-46] Validates InspectCapsuleTool on ZSTD Parquet telemetry
    (R1/R2/R4, --compare, --logs, anomaly alerts), SqlProbeTool, and make budget (--dirty).
    """

    def test_TOOL_DEVEX_06_inspect_capsule_sql_probe_and_dirty_budget(self) -> None:
        meta_doc = yaml.safe_load(Path("meta_prompt.yaml").read_text(encoding="utf-8"))
        assert "telemetry_parquet_contracts" in meta_doc
        t_contracts = meta_doc["telemetry_parquet_contracts"]
        assert t_contracts["contract_file"] == "config/contracts/contract_telemetry.yaml"
        assert "telemetry_heartbeats" in t_contracts["tables"] and "telemetry_events" in t_contracts["tables"]

        runs_root = self.tmp_path / "runs"
        run_ref = runs_root / "ISO_20261119T150000_2026-10-21.0_uccle_churchill_uccle_churchill"
        run_new = runs_root / "ISO_20261119T160000_2026-10-21.0_uccle_churchill_uccle_churchill"

        prev_root_level = logging.getLogger().level
        try:
            for r_dir, n_rows in ((run_ref, 2), (run_new, 3)):
                stg_dir = r_dir / get_stage_dir_name(self.config, "prep_targets_0d_point")
                rep_dir = stg_dir / "reports"
                rep_dir.mkdir(parents=True, exist_ok=True)
                setup_run_logger(r_dir)
                logging.getLogger("test_capsule").info(f"▶ [{stg_dir.name}] START ({n_rows} rows)")
                record_heartbeat_parquet("prep_targets_0d_point", "prep_targets_0d_point", "STAGE_START", 0.0, run_dir=r_dir)
                record_heartbeat_parquet("prep_targets_0d_point", "prep_targets_0d_point", "31.1 Build Targets 0D", 0.45, run_dir=r_dir)
                record_heartbeat_parquet("prep_targets_0d_point", "prep_targets_0d_point", "STAGE_END", 0.50, run_dir=r_dir)

                rows = [{"entity_id": f"'e_{i}'", "target_res11": 626625352842559487 + i, "target_res9": 617618153587777535, "target_res8": 613114553960407039} for i in range(n_rows)]
                pq_tmp = self.given_parquet(f"tbl_t0d_{n_rows}", ParquetContractValidator.get_targets_0d_point_res11_contract(), rows, filename=f"t0d_{n_rows}.parquet")
                (stg_dir / "targets_0d_point_res11.parquet").write_bytes(pq_tmp.read_bytes())
                (rep_dir / "01_report_targets_0d_point.txt").write_text(f"=== STAGE 31 REPORT ===\n| [WARN] synthetic offset threshold alert{' ' * 260}| WARN   |\n", encoding="utf-8")
                (stg_dir / "audit_samples_prep_targets_0d_point.txt").write_text("Record 1: POI name = '[ERROR] Fake Sample Should Be Ignored'\n", encoding="utf-8")

            tool = InspectCapsuleTool(root_dir=self.tmp_path, config=self.config)
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\]"): tool.resolve_run_dir("ISO_NONEXISTENT", runs_base_dir=runs_root)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-06\]"): tool.execute(run_override=run_new.name, stage_filter="unknown_stage", runs_base_dir=runs_root)
            with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"): tool.execute(run_override=run_new.name, dag_name="invalid_dag", runs_base_dir=runs_root)
            buf_compact, buf_def, buf_full, buf_stg = io.StringIO(), io.StringIO(), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_compact): res_ok = tool.execute(run_override=run_new.name, compare_override=run_ref.name, runs_base_dir=runs_root, include_logs=True)
            with contextlib.redirect_stdout(buf_def): res_def = tool.execute(run_override=run_new.name, runs_base_dir=runs_root)
            with contextlib.redirect_stdout(buf_full): tool.execute(run_override=run_new.name, runs_base_dir=runs_root, full=True)
            with contextlib.redirect_stdout(buf_stg): tool.execute(run_override=run_new.name, stage_filter="prep_targets_0d_point", runs_base_dir=runs_root)
            out_compact, out_def, out_full, out_stg = buf_compact.getvalue(), buf_def.getvalue(), buf_full.getvalue(), buf_stg.getvalue()
            assert res_ok["exit_code"] == 0 and len(res_ok["r1_stages"]) == 1 and len(res_ok["r2_substeps"]) == 1
            assert "R2_SubSteps: 1 rows omitted (use stage=<id> or full=1)" in out_compact and "31.1 Build Targets 0D" not in out_compact
            assert len(res_def["r1_stages"][0]) == 30 and len(R1_COMPACT_HEADERS) + 2 <= 16 and len(out_def.encode("utf-8")) < 6000
            assert all(k in out_def for k in ("3C_RAM_MB", "Tmp_MB", "ETL_Anon", "DDB_MB", "App_MB", "Rows", "Size_MB", "R4_Parquets:")) and all(k not in out_def for k in ("ETL_Cache", "V1_PIDs", "Stage_Dir", "DDB_F", "App_F"))
            assert all(len(ln) < 180 for ln in out_def.splitlines() if ln.startswith(("+", "|")))
            assert "31.1 Build Targets 0D" in out_full and "rows omitted" not in out_full and all(k in out_full for k in ("ETL_Cache", "V1_PIDs", "Stage_Dir", "DDB_F", "DDB_MB", "App_F", "App_MB"))
            assert "31.1 Build Targets 0D" in out_stg and "rows omitted" not in out_stg and all(k in out_stg for k in ("ETL_Cache", "V1_PIDs", "Stage_Dir", "DDB_F", "DDB_MB", "App_F", "App_MB"))
            dry_full = subprocess.run(["make", "-n", "capsule-inspect", "full=1"], cwd=str(Path(__file__).resolve().parents[3]), capture_output=True, text=True, check=True)
            assert "--full" in dry_full.stdout
            assert res_ok["r4_parquets"][0][2] == "3" and len(res_ok["events"]) >= 1
            assert len(res_ok["ascii_alerts"]) == 1 and "  " not in res_ok["ascii_alerts"][0] and "[WARN] synthetic offset threshold alert | WARN |" in res_ok["ascii_alerts"][0]
            assert not any("Fake Sample Should Be Ignored" in a for a in res_ok["ascii_alerts"])
            assert len(res_ok["comparison"]) == 1 and len(res_ok["comparison"][0]) == 15 and res_ok["comparison"][0][9] == "+1"
            assert all(x.startswith(("+", "-")) for x in res_ok["comparison"][0][10:15])
            assert "3C_RAM_MB" in out_compact and "Tmp_MB" in out_compact and "ETL_Anon" in out_compact
            assert _ALERT_LINE_RE.search("| PROBE_DEAD_OR_SATURATED_COLUMNS | DEAD_ZERO_COL=0 (none) | BOOL_SAT_100PCT=0 (none) | SATURATED_RADIUS_COL(>99%)=0 (none) | OK |") is None
            assert _ALERT_LINE_RE.search("| PROBE_DEAD_OR_SATURATED_COLUMNS | DEAD_ZERO_COL=1 (foo) | BOOL_SAT_100PCT=0 (none) | SATURATED_RADIUS_COL(>99%)=0 (none) | WARN |") is not None
            assert _ALERT_LINE_RE.search("| PROBE_DEAD_OR_SATURATED_COLUMNS | DEAD_ZERO_COL=0 (none) | BOOL_SAT_100PCT=20 (bar) | SATURATED_RADIUS_COL(>99%)=0 (none) | OK |") is not None
            assert _ALERT_LINE_RE.search("| PROBE_DEAD_OR_SATURATED_COLUMNS | DEAD_ZERO_COL=0 (none) | SATURATED_RADIUS_COL(>99%)=1 (bar) | WARN |") is not None

            run_18c = runs_root / "ISO_20261119T140000_2026-10-21.0_uccle_churchill_uccle_churchill"
            (run_18c / "logs").mkdir(parents=True, exist_ok=True)
            row_18c = {"id": 1, "ts_utc": "2026-11-19T14:00:00Z", "elapsed_s": 0.4, "stage_id": "prep_targets_0d_point", "stage_name": "prep_targets_0d_point", "sub_step": "STAGE_END", "etl_cpu_pct": 10.0, "etl_ram_mb": 100.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 1000.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 1000.0, "temp_spill_files": 0, "temp_spill_mb": 42.0, "stage_out_files": 1, "progress_done": None, "progress_total": None, "rate_req_s": None}
            pq.write_table(pa.Table.from_pylist([row_18c], schema=pa.schema(list(_HEARTBEAT_SCHEMA)[:18])), run_18c / "logs" / "telemetry_heartbeats.parquet")
            run_29c = runs_root / "ISO_20261119T143000_2026-10-21.0_uccle_churchill_uccle_churchill"
            (run_29c / "logs").mkdir(parents=True, exist_ok=True)
            row_29c = {**row_18c, "etl_ram_anon_mb": 80.0, "etl_ram_cache_mb": 20.0, "valhalla1_ram_anon_mb": 0.0, "valhalla1_ram_cache_mb": 0.0, "valhalla2_ram_anon_mb": 0.0, "valhalla2_ram_cache_mb": 0.0, "etl_pids": 5, "valhalla1_pids": 0, "valhalla2_pids": 0, "tmp_dir_files": 0, "tmp_dir_mb": 0.0}
            pq.write_table(pa.Table.from_pylist([row_29c], schema=pa.schema(list(_HEARTBEAT_SCHEMA)[:29])), run_29c / "logs" / "telemetry_heartbeats.parquet")
            run_33c = runs_root / "ISO_20261119T144500_2026-10-21.0_uccle_churchill_uccle_churchill"
            (run_33c / "logs").mkdir(parents=True, exist_ok=True)
            row_33c = {**row_29c, "temp_spill_files": 4, "temp_spill_mb": 100.0, "duckdb_spill_files": 1, "duckdb_spill_mb": 12.5, "app_chunks_files": 3, "app_chunks_mb": 87.5, "sub_step": "31.1 Spill"}
            pq.write_table(pa.Table.from_pylist([row_33c, {**row_29c, "id": 2, "temp_spill_files": 0, "temp_spill_mb": 0.0, "duckdb_spill_files": 0, "duckdb_spill_mb": 0.0, "app_chunks_files": 0, "app_chunks_mb": 0.0}], schema=_HEARTBEAT_SCHEMA), run_33c / "logs" / "telemetry_heartbeats.parquet")
            with contextlib.redirect_stdout(io.StringIO()):
                res_18c = tool.execute(run_override=run_new.name, compare_override=run_18c.name, runs_base_dir=runs_root)
                res_18_only = tool.execute(run_override=run_18c.name, runs_base_dir=runs_root)
                res_29_only = tool.execute(run_override=run_29c.name, runs_base_dir=runs_root)
                res_33_only = tool.execute(run_override=run_33c.name, runs_base_dir=runs_root)
            assert res_18c["exit_code"] == 0 and len(res_18c["r1_stages"][0]) == 30 and len(res_18c["comparison"]) >= 1
            assert res_18_only["r1_stages"][0][26:30] == (0, 0.0, 0, 0.0) and res_29_only["r1_stages"][0][26:30] == (0, 0.0, 0, 0.0)
            assert res_33_only["r1_stages"][0][26:30] == (1, 12.5, 3, 87.5)
            for c_dir, exp_ddb, exp_app in ((run_18c, "0.00 MB", "0.00 MB"), (run_29c, "0.00 MB", "0.00 MB"), (run_33c, "12.50 MB", "87.50 MB")):
                sum_txt = write_execution_summary_txt(c_dir, self.config, status="SUCCESS", wall_duration_s=1.0, dag_name="iso").read_text(encoding="utf-8")
                assert "DuckDB Spill (MB)" in sum_txt and "App Chunks (MB)" in sum_txt
                assert f"  - DuckDB Spill       : {exp_ddb}" in sum_txt and f"  - App Chunks         : {exp_app}" in sum_txt
                box_lns = sum_txt.splitlines()[sum_txt.splitlines().index("+" + "=" * 78 + "+"):]
                assert box_lns and all(len(ln) == 80 for ln in box_lns)

            logging.getLogger("valhalla_client").warning("Synthetic Valhalla retry warning")
            append_heartbeat_row({"ts_utc": "2026-11-19T16:00:05Z", "elapsed_s": 2.0, "stage_id": "route_valhalla_sparse_res11", "stage_name": "route_valhalla_sparse_res11", "sub_step": "35.2 Parallel Sparse Valhalla", "etl_cpu_pct": 100.0, "etl_ram_mb": 5000.0, "valhalla1_cpu_pct": 95.0, "valhalla1_ram_mb": 16000.0, "valhalla2_cpu_pct": 5.0, "valhalla2_ram_mb": 16000.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 1, "progress_done": 10, "progress_total": 20, "rate_req_s": 5.0}, run_dir=run_new, force_flush=True)
            append_heartbeat_row({"ts_utc": "2026-11-19T16:00:06Z", "elapsed_s": 2.5, "stage_id": "route_valhalla_sparse_res11", "stage_name": "route_valhalla_sparse_res11", "sub_step": "STAGE_END", "etl_cpu_pct": 50.0, "etl_ram_mb": 5000.0, "valhalla1_cpu_pct": 10.0, "valhalla1_ram_mb": 16000.0, "valhalla2_cpu_pct": 10.0, "valhalla2_ram_mb": 16000.0, "temp_spill_files": 2, "temp_spill_mb": 0.5, "duckdb_spill_files": 1, "duckdb_spill_mb": 0.15, "app_chunks_files": 1, "app_chunks_mb": 0.35, "stage_out_files": 1, "progress_done": 20, "progress_total": 20, "rate_req_s": 8.0}, run_dir=run_new, force_flush=True)

            buf_fail = io.StringIO()
            with contextlib.redirect_stdout(buf_fail):
                res_fail = tool.execute(run_override=run_new.name, runs_base_dir=runs_root, include_logs=True)
            out_fail = buf_fail.getvalue()
            assert res_fail["exit_code"] == 1
            assert "[WARN-VALHALLA-ASYMMETRY]" in out_fail and "[FAIL-TEMP-SPILL-LEAK]" in out_fail and "duckdb=0.15 MB, app_chunks=0.35 MB" in out_fail
            assert any("[WARN-VALHALLA-ASYMMETRY]" in a for a in res_fail["anomalies"])
            assert any("[FAIL-TEMP-SPILL-LEAK]" in a and "duckdb=0.15 MB, app_chunks=0.35 MB" in a for a in res_fail["anomalies"])
            assert any("[EVENT-WARNING]" in a and "Synthetic Valhalla retry warning" in a for a in res_fail["anomalies"])

            run_tmp = runs_root / "ISO_20261119T170000_2026-10-21.0_uccle_churchill_uccle_churchill"
            setup_run_logger(run_tmp)
            _base_hb = {"ts_utc": "2026-11-19T17:00:00Z", "stage_id": "prep_targets_0d_point", "stage_name": "prep_targets_0d_point", "etl_cpu_pct": 10.0, "etl_ram_mb": 100.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 1000.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 1000.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 1, "progress_done": None, "progress_total": None, "rate_req_s": None}
            append_heartbeat_row({**_base_hb, "elapsed_s": 0.0, "sub_step": "STAGE_START", "tmp_dir_files": 1, "tmp_dir_mb": 1.0}, run_dir=run_tmp, force_flush=True)
            append_heartbeat_row({**_base_hb, "elapsed_s": 1.0, "sub_step": "STAGE_END", "tmp_dir_files": 3, "tmp_dir_mb": 9.5}, run_dir=run_tmp, force_flush=True)
            with contextlib.redirect_stdout(io.StringIO()):
                res_tmp = tool.execute(run_override=run_tmp.name, runs_base_dir=runs_root)
            assert res_tmp["exit_code"] == 0 and any("[WARN-TMP-DIR-GROWTH]" in a for a in res_tmp["anomalies"])
        finally:
            self.reset_telemetry_singletons(prev_root_level)

        sql_probe = SqlProbeTool(root_dir=Path("."), config=self.config)
        assert sql_probe.audit_static_sql_joins() == []
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-06\]"): sql_probe.probe_sql_explain(stage_id="unknown_stage")
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\]"): sql_probe.probe_sql_explain(sql_path=self.tmp_path / "missing.sql")
        bad_sql = self.tmp_path / "02_ov_targets_2d_and_nms_masses.sql"
        bad_sql.write_text("SELECT * FROM a CROSS JOIN b;", encoding="utf-8")
        bad_violations = sql_probe.audit_static_sql_joins([bad_sql])
        assert len(bad_violations) == 2 and all("[GLOBAL-ARC-51]" in v for v in bad_violations)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\]"): sql_probe.probe_sql_explain(stage_id="prep_targets_0d_point", run_override="ISO_DOES_NOT_EXIST")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-06\]"): sql_probe.probe_sql_explain(stage_id="prep_targets_0d_point", sample_blocks=-1)
        summaries, plan_violations = sql_probe.probe_sql_explain(stage_id="backprop_tt_edges_res12", run_override=str(run_new), sample_blocks=2)
        assert len(summaries) >= 1 and plan_violations == []
        tt_dir = run_new / get_stage_dir_name(self.config, "backprop_tt_edges_res12")
        tt_dir.mkdir(parents=True, exist_ok=True)
        tt_pq = self.given_parquet("tbl_tte_prb", ParquetContractValidator.get_tt_edges_res12_contract(), [{"origin_res12": 631060208100000100, "origin_res11": 626625352842559487, "origin_res8": 613114553960407039, "target_entity_id": "'t1'", "tuple_slug": "'walk_10m'", "mode_name": "'pedestrian'", "tt_sec": 120, "dist_m": 150.0, "is_exact": True}, {"origin_res12": 631060208100000500, "origin_res11": 626625352842559487, "origin_res8": 613114553960407039, "target_entity_id": "'t2'", "tuple_slug": "'walk_10m'", "mode_name": "'pedestrian'", "tt_sec": 180, "dist_m": 220.0, "is_exact": True}], filename="tte_prb.parquet")
        (tt_dir / "res12_tt_edges.parquet").write_bytes(tt_pq.read_bytes())
        h_conn = get_duckdb_connection(self.config, context_id="sql_probe_bounds_test")
        try:
            h_proc = BaseProcessor(h_conn, config=self.config, load_spatial=True)
            h_params = sql_probe._hydrate_stage_context(h_conn, h_proc, "compute_tt_matrix_res12", run_new, sample_blocks=5)
            assert h_params["tt_edges_expr"] == "v_sampled_tt_edges" and h_params["r12_lo"] == 631060208100000100 and h_params["r12_hi"] == 631060208100000500
            h_proc.cleanup()
        finally:
            h_conn.close()
        with patch.object(sql_probe, "_hydrate_stage_context", wraps=sql_probe._hydrate_stage_context) as spy_hyd:
            m_sum, m_viol = sql_probe.probe_sql_explain(stage_id="compute_tt_matrix_res12", run_override=str(run_new), sample_blocks=0, analyze=False)
            assert len(m_sum) >= 1 and m_viol == [] and spy_hyd.call_args.kwargs["sample_blocks"] == _DEFAULT_EXPLAIN_SAMPLE_BLOCKS
            an_sum, an_viol = sql_probe.probe_sql_explain(stage_id="prep_targets_0d_point", run_override=str(run_new), sample_blocks=0, analyze=True)
            assert len(an_sum) >= 1 and an_viol == [] and all("ops=[]" not in s for s in an_sum) and spy_hyd.call_args.kwargs["sample_blocks"] == 0

        all_rows = run_fractal_audit(root_dir=Path("."), include_all=True)
        assert len(all_rows) >= 400 and all(r[6] == "OK" and "/" in r[7] for r in all_rows)
        conftest_rows = [r for r in all_rows if r[1] == "tests/conftest.py"]
        assert len(conftest_rows) == 1 and conftest_rows[0][0] == "CONFTEST" and conftest_rows[0][3] == 60
        assert any(r[0] == "YAML_SPEC" and r[3] == 45 for r in all_rows)
        captured_budget: list[tuple[str, str, int, int, int, int, str, str]] = []
        def _cap_fractal(*a: object, **kw: object) -> list[tuple[str, str, int, int, int, int, str, str]]:
            res = run_fractal_audit(*a, **kw)  # type: ignore[arg-type]
            captured_budget.extend(res); return res
        with patch("tools.audit_fractal.run_fractal_audit", side_effect=_cap_fractal):
            assert audit_fractal_main(["--dirty", "--prod", "300"]) == 0
        assert any(r[6] == "NEAR" and "/" in str(r[7]) for r in captured_budget)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"): run_fractal_audit(root_dir=Path("."), dirty_only=True, prod_sim=0)

        assert audit_fractal_main(["--dirty", "--files", "tools/audit_fractal.py"]) == 0
        assert audit_fractal_main(["--files", "tools/audit_fractal.py"]) == 0
        assert audit_fractal_main(["--prod", "80", "--files", "core/base_processor.py"]) == 1
        repo_root = Path(__file__).resolve().parents[3]
        assert subprocess.run([sys.executable, "tools/audit_fractal.py", "--prod", "80", "--files", "core/base_processor.py"], cwd=str(repo_root), capture_output=True, text=True).returncode == 1

        tree_txt = Path("tmp/repo_tree.txt").read_text(encoding="utf-8")
        assert "L | def=" in tree_txt
        assert "tools/mixins/audit_fractal/mixin_workspace_scanner.py [" in tree_txt and "def=4/4]" in tree_txt

        infra_run = runs_root / "INFRA_20261120T120000_2026-09-09_20261002_uccle_churchill"
        infra_run.mkdir(parents=True, exist_ok=True)
        (infra_run / "settings.ini").write_text("[global]\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_inf = tool.execute(dag_name="infra", runs_base_dir=runs_root)
        assert res_inf["run_dir"] == infra_run
        assert any("[WARN-CAPSULE-ARTIFACT-MISSING]" in a and "csv/*_cfg.csv" in a for a in res_inf["ascii_alerts"])

        mock_specs = self.tmp_path / "docs" / "v1.61" / "yaml" / "specs" / "tool"
        mock_specs.mkdir(parents=True, exist_ok=True)
        (mock_specs / "MOCK_35.yaml").write_text("\n".join(f"# L{i}" for i in range(35)) + "\n", encoding="utf-8")
        (mock_specs / "MOCK_39.yaml").write_text("\n".join(f"# L{i}" for i in range(39)) + "\n", encoding="utf-8")
        mock_rows = {r[1].split("/")[-1]: r[6] for r in run_fractal_audit(root_dir=self.tmp_path, include_all=True)}
        assert mock_rows["MOCK_35.yaml"] == "OK" and mock_rows["MOCK_39.yaml"] == "NEAR"

        iso_probe_root = self.tmp_path / "probe_iso_pref"
        for src_r in (run_new, infra_run):
            dst_r = iso_probe_root / "data" / "runs" / src_r.name
            dst_r.mkdir(parents=True, exist_ok=True)
        assert InspectCapsuleTool(root_dir=iso_probe_root, config=self.config).resolve_run_dir(None, dag_name="iso").name == run_new.name
        p_sum, p_viol = SqlProbeTool(root_dir=iso_probe_root, config=self.config).probe_sql_explain(
            stage_id="prep_targets_0d_point",
            sql_path=(repo_root / "core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql").resolve(),
        )
        assert len(p_sum) >= 1 and p_viol == []
        with contextlib.redirect_stdout(io.StringIO()):
            res_ws = tool.execute(run_override=run_new.name, stage_filter="  prep_targets_0d_point  ", runs_base_dir=runs_root)
        assert len(res_ws["r1_stages"]) == 1
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-06\].*\[GLOBAL-ARC-27\]"):
            tool.execute(run_override=run_new.name, runs_base_dir=runs_root, sample_size=-1)
        q_root = self.tmp_path / "runs_o'reilly"
        shutil.copytree(run_ref, q_root / run_ref.name)
        with contextlib.redirect_stdout(io.StringIO()):
            res_q = tool.execute(run_override=run_ref.name, runs_base_dir=q_root, include_logs=True)
        assert res_q["exit_code"] == 0 and len(res_q["r1_stages"]) == 1 and res_q["r4_parquets"][0][2] == "2" and len(res_q["events"]) >= 1
