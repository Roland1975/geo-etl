# tests/global_arc/scale_up/test_GLOBAL_ARC_46_no_psutil_telemetry.py

import ast
import logging
from pathlib import Path
import time
from unittest.mock import patch
import yaml

from core.parquet_contracts import ParquetContractValidator
import core.telemetry_docker as td
from core.telemetry_docker import (
    format_dual_docker_telemetry,
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    reset_docker_peaks,
)
from core.utils.logging.cli_dag_audit_lines import setup_run_logger
from core.utils.logging.docker_cgroup_stats import extract_cgroup_container_metrics, scan_dir_footprint
from core.utils.logging.parquet_telemetry_sink import _EVENT_SCHEMA, _HEARTBEAT_SCHEMA
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor, log_perf
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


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
        telemetry_str = format_dual_docker_telemetry()
        assert (
            "c, peak:" in telemetry_str
            and "geo-etl:" in telemetry_str
            and "valhalla:" in telemetry_str
            and "valhalla-2:" in telemetry_str
        )

        tracker = ProgressTracker(total=6, in_flight=2, unit="blk")
        tracker.step(3)
        prog_str = tracker.format_progress()
        assert "Done: 3/6 (50.0%)" in prog_str and "In-flight: 2" in prog_str and "ETA:" in prog_str

        dc_txt = Path("docker-compose.yml").read_text(encoding="utf-8")
        assert "MALLOC_ARENA_MAX=2" in dc_txt and "GLIBC_TUNABLES=" in dc_txt

        v2_m = extract_cgroup_container_metrics({"memory_stats": {"usage": 500 * 1048576, "stats": {"anon": 300 * 1048576, "file": 200 * 1048576, "inactive_file": 100 * 1048576}}, "pids_stats": {"current": 42}})
        assert v2_m == {"ram_mb": 400.0, "ram_anon_mb": 300.0, "ram_cache_mb": 200.0, "pids": 42.0}
        v1_m = extract_cgroup_container_metrics({"memory_stats": {"usage": 400 * 1048576, "stats": {"rss": 250 * 1048576, "cache": 150 * 1048576}}, "pids_stats": {"current": 7}})
        assert v1_m == {"ram_mb": 250.0, "ram_anon_mb": 250.0, "ram_cache_mb": 150.0, "pids": 7.0}
        scan_root = self.tmp_path / "scan_tmp"
        (scan_root / "sub").mkdir(parents=True, exist_ok=True)
        (scan_root / "a.bin").write_bytes(b"x" * 1048576)
        (scan_root / "sub" / "b.bin").write_bytes(b"y" * 524288)
        assert scan_dir_footprint(scan_root) == (2, 1.5) and scan_dir_footprint(self.tmp_path / "missing_dir") == (0, 0.0)

        sim_run = self.tmp_path / "ISO_20261119T153000_test"
        prev_root_level = logging.getLogger().level
        setup_run_logger(sim_run)
        try:
            with patch.object(td, "_TMP_DIR_ROOT", scan_root):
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
                root_log.info("✅ [00_ingest_overture_transit] DONE (0.20s | geo-etl peak 120.0 MB | v1/v2 avg 0.0%)")
            assert "row_group_size=100000" in Path("core/utils/logging/parquet_telemetry_sink.py").read_text(encoding="utf-8") and "def record_heartbeat_parquet(" in Path("core/telemetry_docker.py").read_text(encoding="utf-8")
            assert "[TELEMETRY SUMMARY] [ingest_overture_transit]" in summary_block and all(f"- {c}" in summary_block for c in ("geo-etl", "valhalla", "valhalla-2"))
            assert "min=" in summary_block and "max=" in summary_block and "mean=" in summary_block and "std=" in summary_block

            assert not list(logs_dir.glob("*.sqlite*")) and len(_HEARTBEAT_SCHEMA) == 29
            assert ParquetContractValidator.validate_file(self.db, hb_path, ParquetContractValidator.get_telemetry_heartbeats_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            assert ParquetContractValidator.validate_file(self.db, ev_path, ParquetContractValidator.get_telemetry_events_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            cg_row = self.db.execute(f"SELECT etl_ram_anon_mb, etl_ram_cache_mb, etl_pids, tmp_dir_files, tmp_dir_mb FROM read_parquet('{hb_path.as_posix()}') LIMIT 1").fetchone()
            assert cg_row is not None and all(v is not None for v in cg_row) and int(cg_row[3]) == 2 and float(cg_row[4]) == 1.5

            exec_log = sim_run / f"execution_{sim_run.name}.log"
            assert exec_log.is_file()
            exec_txt = exec_log.read_text(encoding="utf-8")
            assert "🚀 STARTING GEO ETL DAG DISPATCHER" in exec_txt
            assert "▶ [00_ingest_overture_transit] START" in exec_txt
            assert "✅ [00_ingest_overture_transit] DONE" in exec_txt
            assert "⚠️ Synthetic stage telemetry warning" in exec_txt
            assert "🔗 Routing" not in exec_txt
            assert "📊" not in exec_txt
            assert "[TELEMETRY SUMMARY]" not in exec_txt
            assert "[HEARTBEAT" not in exec_txt
            assert "peak:" not in exec_txt
            assert not (logs_dir / "stage_io_watchdog.log").exists()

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
            meta_tbls = (yaml.safe_load(Path("meta_prompt.yaml").read_text(encoding="utf-8")) or {})["telemetry_parquet_contracts"]["tables"]
            ctr_tbls = {c["contract_id"]: [(col["name"], col["type"]) for col in c["columns"]] for c in (yaml.safe_load(Path("config/contracts/contract_telemetry.yaml").read_text(encoding="utf-8")) or {})["contracts"]}
            for tid, pa_schema in (("telemetry_heartbeats", _HEARTBEAT_SCHEMA), ("telemetry_events", _EVENT_SCHEMA)):
                meta_cols = [(str(k), str(v)) for k, v in meta_tbls[tid]["columns"].items()]
                pa_cols = [(f.name, pa_map[str(f.type)]) for f in pa_schema]
                assert meta_cols == ctr_tbls[tid] == pa_cols, f"[GLOBAL-ARC-46] Telemetry SSOT drift on {tid}"
        finally:
            self.reset_telemetry_singletons(prev_root_level)
