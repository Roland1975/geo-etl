# tests/global_arc/scale_up/test_GLOBAL_ARC_46_no_psutil_telemetry.py
# VERSION ID: 08

import logging
from pathlib import Path
import sqlite3
import time

from core.telemetry_docker import (
    format_dual_docker_telemetry,
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    reset_docker_peaks,
)
from core.utils.logging.cli_dag_audit_lines import setup_run_logger
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc46NoPsutilTelemetry(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-46] Real-Time 3-Container Docker Socket Telemetry, SQLite WAL Heartbeats & Stage Summaries."""

    def test_GLOBAL_ARC_46_no_psutil_in_telemetry(self) -> None:
        checked_files = [
            Path("core/utils/utils_execution.py"),
            Path("core/utils/utils_dag_routing.py"),
            Path("main.py"),
            Path("core/base_processor.py"),
            Path("core/logic_build_entity_store.py"),
            Path("core/logic_build_entity_clipped_store.py"),
            Path("core/logic_snap_facade_entities_res12.py"),
            Path("core/logic_compute_local_nuisances_res12.py"),
            Path("core/logic_build_daas_index_res12.py"),
            Path("core/logic_compute_tt_matrix_res12.py"),
            Path("core/logic_build_wide_feature_table_res12.py"),
        ]
        for fpath in checked_files:
            clean_content = read_code_without_comments(fpath)
            assert "import psutil" not in clean_content, (
                f"[GLOBAL-ARC-46] Architectural Violation: 'psutil' import found in {fpath.name}."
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

        sim_run = self.tmp_path / "ISO_20261119T153000_test"
        setup_run_logger(sim_run)
        try:
            db_path = sim_run / "logs" / "telemetry.sqlite"
            assert db_path.is_file()

            init_line = format_stage_initial_telemetry("ingest_overture_transit", run_dir=sim_run)
            logging.getLogger().info(init_line)
            assert "[TELEMETRY START] [ingest_overture_transit]" in init_line
            assert "geo-etl:" in init_line and "valhalla:" in init_line and "valhalla-2:" in init_line

            with heartbeat_monitor(
                "sub_step_test",
                "ingest_overture_transit",
                interval_sec=0.05,
                tracker=tracker,
                run_dir=sim_run,
            ):
                time.sleep(0.12)

            summary_block = format_stage_summary_telemetry("ingest_overture_transit", run_dir=sim_run)
            logging.getLogger().info(summary_block)
            assert "[TELEMETRY SUMMARY] [ingest_overture_transit]" in summary_block
            for cname in ("geo-etl", "valhalla", "valhalla-2"):
                assert f"- {cname}" in summary_block
            assert "min=" in summary_block and "max=" in summary_block and "mean=" in summary_block and "std=" in summary_block

            exec_log = sim_run / f"execution_{sim_run.name}.log"
            assert exec_log.is_file()
            exec_txt = exec_log.read_text(encoding="utf-8")
            assert "[HEARTBEAT" not in exec_txt
            assert not (sim_run / "logs" / "stage_io_watchdog.log").exists()

            conn = sqlite3.connect(db_path.as_posix())
            try:
                j_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                assert str(j_mode).lower() == "wal"
                cols = [r[1] for r in conn.execute("PRAGMA table_info(heartbeats);").fetchall()]
                expected_cols = [
                    "id", "ts_utc", "elapsed_s", "stage_id", "stage_name", "sub_step",
                    "etl_cpu_pct", "etl_ram_mb", "valhalla1_cpu_pct", "valhalla1_ram_mb",
                    "valhalla2_cpu_pct", "valhalla2_ram_mb", "temp_spill_files", "temp_spill_mb",
                    "stage_out_files", "progress_done", "progress_total", "rate_req_s",
                ]
                assert cols == expected_cols
                idxs = [r[1] for r in conn.execute("PRAGMA index_list(heartbeats);").fetchall()]
                assert "idx_heartbeats_stage_ts" in idxs
                rows = conn.execute(
                    "SELECT stage_id, sub_step, progress_done, progress_total, rate_req_s "
                    "FROM heartbeats WHERE stage_id = 'ingest_overture_transit'"
                ).fetchall()
                assert len(rows) >= 4
                sub_rows = [r for r in rows if r[1] == "sub_step_test"]
                assert len(sub_rows) >= 2 and sub_rows[0][2] == 3 and sub_rows[0][3] == 6 and sub_rows[0][4] is not None
            finally:
                conn.close()
        finally:
            root_logger = logging.getLogger()
            for h in list(root_logger.handlers):
                if isinstance(h, logging.FileHandler):
                    root_logger.removeHandler(h)
                    h.close()
