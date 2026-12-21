# tests/global_arc/scale_up/test_GLOBAL_ARC_46_no_psutil_telemetry.py

import ast
from datetime import datetime
import logging
from pathlib import Path
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from config.settings import CONFIG
from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
import core.telemetry_docker as td
from core.telemetry_docker import (
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    reset_docker_peaks,
    scan_temp_spill_breakdown,
)
from core.utils.logging.cli_dag_audit_lines import setup_run_logger, write_execution_summary_txt
from core.utils.logging.docker_cgroup_stats import extract_cgroup_container_metrics, scan_dir_footprint
from core.utils.logging.parquet_telemetry_sink import (
    _EVENT_SCHEMA,
    _HEARTBEAT_SCHEMA,
    append_heartbeat_row,
    flush_telemetry_parquets,
)
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor, log_perf
from core.utils.utils_logging_cli import BRUSSELS_TZ, ColorConsoleFormatter, StripANSIFormatter, now_brussels
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from tools.check_qa import CheckQaTool


class TestGlobalArc46NoPsutilTelemetry(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-46] Real-Time 3-Container Docker Socket Telemetry, ZSTD Parquet Heartbeats/Events & Compact Logs."""

    def test_GLOBAL_ARC_46_no_psutil_in_telemetry(self) -> None:
        all_prod_files = [Path("main.py")]
        for folder in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                all_prod_files.extend(sorted(folder.rglob("*.py")))
        assert len(all_prod_files) >= 100
        for fpath in all_prod_files:
            rel = fpath.as_posix()
            raw_src = fpath.read_text(encoding="utf-8")
            assert "record_heartbeat_sqlite" not in raw_src, f"[GLOBAL-ARC-46] Legacy record_heartbeat_sqlite in {rel}."
            tree = ast.parse(raw_src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name.split(".")[0] not in ("psutil", "sqlite3"), (
                            f"[GLOBAL-ARC-46] Forbidden '{alias.name}' import in {rel}:{node.lineno}."
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert node.module.split(".")[0] not in ("psutil", "sqlite3"), (
                        f"[GLOBAL-ARC-46] Forbidden 'from {node.module}' import in {rel}:{node.lineno}."
                    )

        no_inline_telemetry_files = (
            sorted(Path("executors").glob("exec_*.py"))
            + sorted(Path("core").glob("logic_*.py"))
            + [
                Path("main.py"),
                Path("core/utils/dag/dag_dispatcher_runner.py"),
                Path("core/utils/execution/exec_perf_logger.py"),
            ]
        )
        for fpath in no_inline_telemetry_files:
            clean_src = read_code_without_comments(fpath)
            assert "format_dual_docker_telemetry" not in clean_src, (
                f"[GLOBAL-ARC-46] Inline format_dual_docker_telemetry() forbidden in {fpath.as_posix()}."
            )

        reset_docker_peaks()
        assert not hasattr(td, "format_dual_docker_telemetry") and not hasattr(td, "_fmt_container_stat")

        tracker = ProgressTracker(total=6, in_flight=2, unit="blk")
        tracker.step(3)
        prog_str = tracker.format_progress()
        assert "Done: 3/6 (50.0%)" in prog_str and "In-flight: 2" in prog_str and "ETA:" in prog_str

        dc_txt = Path("docker-compose.yml").read_text(encoding="utf-8")
        assert "MALLOC_ARENA_MAX=${VALHALLA_MALLOC_ARENA_MAX:-4}" in dc_txt and "GLIBC_TUNABLES=" in dc_txt

        v2_m = extract_cgroup_container_metrics({"memory_stats": {"usage": 500 * 1048576, "stats": {"anon": 300 * 1048576, "file": 200 * 1048576, "inactive_file": 100 * 1048576}}, "pids_stats": {"current": 42}})
        assert v2_m == {"ram_mb": 400.0, "ram_anon_mb": 300.0, "ram_cache_mb": 200.0, "pids": 42.0}
        v1_m = extract_cgroup_container_metrics({"memory_stats": {"usage": 400 * 1048576, "stats": {"rss": 250 * 1048576, "cache": 150 * 1048576}}, "pids_stats": {"current": 7}})
        assert v1_m == {"ram_mb": 250.0, "ram_anon_mb": 250.0, "ram_cache_mb": 150.0, "pids": 7.0}
        scan_root = self.tmp_path / "scan_tmp"
        (scan_root / "sub").mkdir(parents=True, exist_ok=True)
        (scan_root / "a.bin").write_bytes(b"x" * 1048576)
        (scan_root / "sub" / "b.bin").write_bytes(b"y" * 524288)
        assert scan_dir_footprint(scan_root) == (2, 1.5) and scan_dir_footprint(self.tmp_path / "missing_dir") == (0, 0.0)

        custom_spill = self.tmp_path / "spill_breakdown"
        proc = BaseProcessor(self.db, config={**self.config, "engine.temp_dir": custom_spill.as_posix()}, load_spatial=False)
        ws_root, ws_chunks = proc.create_temp_workspace("p2_spill")
        assert (ws_root / ".app_workspace").is_file() and ws_root.parent == custom_spill and ws_chunks.is_dir()
        (ws_chunks / "chunk_0.parquet").write_bytes(b"a" * 1048576)
        (custom_spill / "gtfs_patched_stage_01").mkdir(parents=True, exist_ok=True)
        (custom_spill / "gtfs_patched_stage_01" / "patched.bin").write_bytes(b"b" * 524288)
        (custom_spill / "infra_prep_osm_01").mkdir(parents=True, exist_ok=True)
        (custom_spill / "infra_prep_osm_01" / "osm.bin").write_bytes(b"c" * 262144)
        (custom_spill / "gtfs_patch").mkdir(parents=True, exist_ok=True)
        (custom_spill / "gtfs_patch" / "duckdb_tmp.tmp").write_bytes(b"d" * 524288)
        (custom_spill / "root_spill.tmp").write_bytes(b"e" * 262144)
        tot_f, tot_mb, ddb_f, ddb_mb, app_f, app_mb = scan_temp_spill_breakdown(custom_spill)
        assert (tot_f, tot_mb, ddb_f, ddb_mb, app_f, app_mb) == (5, 2.5, 2, 0.75, 3, 1.75)
        assert tot_f == ddb_f + app_f and tot_mb == round(ddb_mb + app_mb, 2)
        assert scan_temp_spill_breakdown(self.tmp_path / "missing_dir") == (0, 0.0, 0, 0.0, 0, 0.0)

        sim_run = self.tmp_path / "ISO_20261119T153000_test"
        prev_root_level = logging.getLogger().level
        setup_run_logger(sim_run)
        try:
            with patch.object(td, "_TMP_DIR_ROOT", scan_root), patch.dict(CONFIG, {"engine.temp_dir": custom_spill.as_posix()}):
                logs_dir = sim_run / "logs"
                hb_path = logs_dir / "telemetry_heartbeats.parquet"
                ev_path = logs_dir / "telemetry_events.parquet"
                assert hb_path.is_file() and ev_path.is_file() and not list(logs_dir.glob("*.sqlite*"))

                root_log = logging.getLogger()
                root_log.info("🚀 STARTING GEO ETL DAG DISPATCHER | Run: ISO_20261119T153000_test | Active stages: 1")
                root_log.info("▶ [00_ingest_overture_transit] START")
                root_log.info("   🔗 Routing [ingest_overture_transit]: CURRENT RUN -> data/runs/ISO_test")

                init_line = format_stage_initial_telemetry("ingest_overture_transit", run_dir=sim_run)
                root_log.info(init_line)
                assert "[TELEMETRY START] [ingest_overture_transit]" in init_line
                assert "geo-etl:" in init_line and "valhalla:" in init_line and "valhalla-2:" in init_line

                with heartbeat_monitor("sub_step_test", "ingest_overture_transit", interval_sec=0.05, tracker=tracker, run_dir=sim_run):
                    time.sleep(0.08)
                    with heartbeat_monitor("nested_child_step", "ingest_overture_transit", interval_sec=0.04, tracker=tracker, run_dir=sim_run):
                        time.sleep(0.06)
                log_perf("sub_step_test", time.time() - 0.14, "ingest_overture_transit")
                ev_before_warn = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{ev_path.as_posix()}')").fetchone()
                root_log.warning("⚠️ Synthetic stage telemetry warning")
                ev_after_warn = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{ev_path.as_posix()}')").fetchone()
                assert ev_before_warn == ev_after_warn, "[GLOBAL-ARC-46] Simple WARNING must not force immediate Parquet rewrite"

                summary_block = format_stage_summary_telemetry("ingest_overture_transit", run_dir=sim_run)
                root_log.info(summary_block)
                root_log.info("✅ [00_ingest_overture_transit] DONE (0.20s | geo-etl 120.0 MB | valhalla 10.0 MB | valhalla-2 11.0 MB | spill 0.50 MB)")
            assert "row_group_size=100000" in Path("core/utils/logging/parquet_telemetry_sink.py").read_text(encoding="utf-8") and "def record_heartbeat_parquet(" in Path("core/telemetry_docker.py").read_text(encoding="utf-8")
            assert "[TELEMETRY SUMMARY] [ingest_overture_transit]" in summary_block and all(f"- {c}" in summary_block for c in ("geo-etl", "valhalla", "valhalla-2"))
            assert "min=" in summary_block and "max=" in summary_block and "mean=" in summary_block and "std=" in summary_block

            assert not list(logs_dir.glob("*.sqlite*")) and len(_HEARTBEAT_SCHEMA) == 33
            assert ParquetContractValidator.validate_file(self.db, hb_path, ParquetContractValidator.get_telemetry_heartbeats_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            assert ParquetContractValidator.validate_file(self.db, ev_path, ParquetContractValidator.get_telemetry_events_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            cg_row = self.db.execute(
                f"SELECT etl_ram_anon_mb, etl_ram_cache_mb, etl_pids, tmp_dir_files, tmp_dir_mb, temp_spill_files, temp_spill_mb, duckdb_spill_files, duckdb_spill_mb, app_chunks_files, app_chunks_mb FROM read_parquet('{hb_path.as_posix()}') LIMIT 1"
            ).fetchone()
            assert cg_row is not None and all(v is not None for v in cg_row) and int(cg_row[3]) == 2 and float(cg_row[4]) == 1.5
            assert (int(cg_row[5]), float(cg_row[6]), int(cg_row[7]), float(cg_row[8]), int(cg_row[9]), float(cg_row[10])) == (5, 2.5, 2, 0.75, 3, 1.75)
            proc.cleanup()
            assert not ws_root.exists()

            exec_txt_path = sim_run / f"execution_{sim_run.name}.txt"
            assert exec_txt_path.is_file() and not (sim_run / f"execution_{sim_run.name}.log").exists()
            exec_txt = exec_txt_path.read_text(encoding="utf-8")
            assert all(tok in exec_txt for tok in ("🚀 STARTING GEO ETL DAG DISPATCHER", "▶ [00_ingest_overture_transit] START", "✅ [00_ingest_overture_transit] DONE", "⚠️ Synthetic stage telemetry warning"))
            assert all(tok not in exec_txt for tok in ("🔗 Routing", "📊", "[TELEMETRY SUMMARY]", "[HEARTBEAT", "peak:"))
            assert not (logs_dir / "stage_io_watchdog.log").exists()

            stg0_dir = sim_run / "00_ingest_overture_transit"
            stg0_dir.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({"id": [1, 2, 3]}), stg0_dir / "sample.parquet")
            flush_telemetry_parquets(sim_run, force=True)
            out_ok = write_execution_summary_txt(sim_run, self.config, status="SUCCESS", wall_duration_s=137.31, dag_name="iso")
            ok_txt = out_ok.read_text(encoding="utf-8")
            assert all(c in ok_txt for c in ("Stage", "Name", "Status", "Dur (s)", "Rows", "RAM geo-etl (MB)", "RAM valhalla (MB)", "RAM valhalla-2 (MB)", "Spill (MB)"))
            assert all(t in ok_txt for t in ("+-", "|", "PEAK / TOTAL", "ingest_overture_transit", "3", "WARNINGS & ERRORS", "Synthetic stage telemetry warning", "FINAL EXECUTION SUMMARY", "GLOBAL STATUS", "SUCCESS", "137.31 s (00:02:17)", "PEAK 3-CONTAINER RAM"))
            assert not list(sim_run.glob(".execution_*.tmp.*"))
            out_fail = write_execution_summary_txt(sim_run, self.config, status="FAILED", wall_duration_s=42.5, dag_name="iso", error_reason="[GLOBAL-ARC-14] Synthetic abort")
            fail_txt = out_fail.read_text(encoding="utf-8")
            assert "FAILED" in fail_txt and "00:00:42" in fail_txt and "Synthetic abort" in fail_txt

            rows = self.db.execute(
                f"SELECT stage_id, sub_step, progress_done, progress_total, rate_req_s, elapsed_s "
                f"FROM read_parquet('{hb_path.as_posix()}') WHERE stage_id = 'ingest_overture_transit' ORDER BY id ASC"
            ).fetchall()
            assert len(rows) >= 5
            assert rows[0][1] == "STAGE_START" and rows[-1][1] == "STAGE_END"
            sub_rows = [r for r in rows if r[1] == "sub_step_test"]
            assert len(sub_rows) >= 2 and sub_rows[0][2] == 3 and sub_rows[0][3] == 6 and float(sub_rows[0][4]) > 0.0
            nested_rows = [r for r in rows if r[1] == "nested_child_step"]
            assert len(nested_rows) >= 2 and max(float(r[5]) for r in nested_rows) < 0.12

            ev_rows = self.db.execute(
                f"SELECT id, stage_id, level, message FROM read_parquet('{ev_path.as_posix()}')"
            ).fetchall()
            hb_ids = [int(r[0]) for r in self.db.execute(f"SELECT id FROM read_parquet('{hb_path.as_posix()}')").fetchall()]
            ev_ids = [int(r[0]) for r in ev_rows]
            assert hb_ids and all(a < b for a, b in zip(hb_ids, hb_ids[1:]))
            assert ev_ids and all(a < b for a, b in zip(ev_ids, ev_ids[1:]))
            ev_msgs = "\n".join(str(r[3]) for r in ev_rows)
            assert "🔗 Routing" in ev_msgs and "📊" in ev_msgs and "[TELEMETRY START]" in ev_msgs and "[TELEMETRY SUMMARY]" in ev_msgs
            assert any(r[2] == "WARNING" and "Synthetic stage telemetry warning" in str(r[3]) for r in ev_rows)

            pa_map = {"int64": "BIGINT", "string": "VARCHAR", "double": "DOUBLE"}
            meta_t = (yaml.safe_load(Path("meta_prompt.yaml").read_text(encoding="utf-8")) or {})["telemetry_parquet_contracts"]
            assert meta_t["contract_file"] == "config/contracts/contract_telemetry.yaml"
            ctr_tbls = {c["contract_id"]: [(col["name"], col["type"]) for col in c["columns"]] for c in (yaml.safe_load(Path("config/contracts/contract_telemetry.yaml").read_text(encoding="utf-8")) or {})["contracts"]}
            assert "33c" in str(meta_t["tables"]["telemetry_heartbeats"]["role"])
            for tid, pa_schema in (("telemetry_heartbeats", _HEARTBEAT_SCHEMA), ("telemetry_events", _EVENT_SCHEMA)):
                assert tid in meta_t["tables"] and "columns" not in meta_t["tables"][tid]
                pa_cols = [(f.name, pa_map[str(f.type)]) for f in pa_schema]
                assert ctr_tbls[tid] == pa_cols, f"[GLOBAL-ARC-46] Telemetry SSOT drift on {tid}"

            mig_run = self.tmp_path / "ISO_20261119T160000_mig29"
            (mig_run / "logs").mkdir(parents=True, exist_ok=True)
            leg29_schema = pa.schema(list(_HEARTBEAT_SCHEMA)[:29])
            leg29_row = {f.name: (1 if f.name == "id" else ("2026-11-19T16:00:00Z" if f.name == "ts_utc" else ("ingest_overture_transit" if f.name in ("stage_id", "stage_name") else ("STAGE_START" if f.name == "sub_step" else (0 if str(f.type) == "int64" else 0.0))))) for f in leg29_schema}
            pq.write_table(pa.Table.from_pylist([leg29_row], schema=leg29_schema), mig_run / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
            append_heartbeat_row({**leg29_row, "sub_step": "STAGE_END", "elapsed_s": 1.0}, run_dir=mig_run, force_flush=True)
            mig_tbl = pq.read_table(mig_run / "logs" / "telemetry_heartbeats.parquet")
            assert len(mig_tbl.schema) == 33 and mig_tbl.num_rows == 2
            assert all(r[c] == dv for r in mig_tbl.to_pylist() for c, dv in (("duckdb_spill_files", 0), ("duckdb_spill_mb", 0.0), ("app_chunks_files", 0), ("app_chunks_mb", 0.0)))
            assert ParquetContractValidator.validate_file(self.db, mig_run / "logs" / "telemetry_heartbeats.parquet", ParquetContractValidator.get_telemetry_heartbeats_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")

            assert all(str(r[0]).endswith("Z") for r in self.db.execute(f"SELECT ts_utc FROM read_parquet('{hb_path.as_posix()}')").fetchall())
            assert all(str(r[0]).endswith("Z") for r in self.db.execute(f"SELECT ts_utc FROM read_parquet('{ev_path.as_posix()}')").fetchall())
            assert BRUSSELS_TZ == ZoneInfo("Europe/Brussels") and now_brussels().tzinfo == BRUSSELS_TZ
            assert now_brussels(1736942400.0).isoformat() == "2025-01-15T13:00:00+01:00"
            assert now_brussels(1752580800.0).isoformat() == "2025-07-15T14:00:00+02:00"
            c_fmt, s_fmt = ColorConsoleFormatter(), StripANSIFormatter()
            for ep, exp_hms in ((1736942400.0, "13:00:00"), (1752580800.0, "14:00:00")):
                rec = logging.LogRecord("tz_probe", logging.INFO, __file__, 1, "brussels", (), None)
                rec.created = ep
                assert exp_hms in c_fmt.format(rec) and exp_hms in s_fmt.format(rec)
            with patch("tools.check_qa.now_brussels", return_value=datetime(2025, 1, 15, 13, 0, 0, tzinfo=BRUSSELS_TZ)):
                err_rep = CheckQaTool.write_error_diagnostic_report(self.tmp_path, [("MYPY", "boom")], report_path=self.tmp_path / "err_tz.txt")
            assert "Timestamp: 2025-01-15 13:00:00" in err_rep.read_text(encoding="utf-8")
            assert 'now_brussels().strftime("%Y-%m-%d %H:%M:%S")' in Path("tools/check_qa.py").read_text(encoding="utf-8") and "timezone.utc" not in Path("tools/check_qa.py").read_text(encoding="utf-8")
        finally:
            self.reset_telemetry_singletons(prev_root_level)
