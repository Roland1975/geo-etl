# tests/global_arc/scale_up/test_GLOBAL_ARC_46_no_psutil_telemetry.py

import logging
from pathlib import Path
import time
import yaml

from core.parquet_contracts import ParquetContractValidator
from core.telemetry_docker import (
    format_dual_docker_telemetry,
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    reset_docker_peaks,
)
from core.utils.logging.cli_dag_audit_lines import setup_run_logger
from core.utils.logging.parquet_telemetry_sink import (
    _EVENT_SCHEMA,
    _HEARTBEAT_SCHEMA,
    ParquetRunEventHandler,
)
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor, log_perf
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc46NoPsutilTelemetry(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-46] Real-Time 3-Container Docker Socket Telemetry, ZSTD Parquet Heartbeats/Events & Compact Logs."""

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

        no_sqlite_files = (
            [Path("core/telemetry_docker.py"), Path("tools/inspect_capsule.py")]
            + sorted(Path("core/utils/execution").glob("*.py"))
            + sorted(Path("core/utils/logging").glob("*.py"))
        )
        for fpath in no_sqlite_files:
            clean_src = read_code_without_comments(fpath)
            assert "import sqlite3" not in clean_src, (
                f"[GLOBAL-ARC-46] SQLite import forbidden in {fpath.as_posix()}."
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

        sim_run = self.tmp_path / "ISO_20261119T153000_test"
        setup_run_logger(sim_run)
        try:
            logs_dir = sim_run / "logs"
            hb_path = logs_dir / "telemetry_heartbeats.parquet"
            ev_path = logs_dir / "telemetry_events.parquet"
            assert hb_path.is_file() and ev_path.is_file()
            assert not list(logs_dir.glob("*.sqlite*"))

            root_log = logging.getLogger()
            root_log.info("🚀 STARTING GEO ETL DAG DISPATCHER | Run: ISO_20261119T153000_test | Active stages: 1")
            root_log.info("▶ [00_ingest_overture_transit] START")
            root_log.info("   🔗 Routing [ingest_overture_transit]: CURRENT RUN -> data/runs/ISO_test")

            init_line = format_stage_initial_telemetry("ingest_overture_transit", run_dir=sim_run)
            root_log.info(init_line)
            assert "[TELEMETRY START] [ingest_overture_transit]" in init_line
            assert "geo-etl:" in init_line and "valhalla:" in init_line and "valhalla-2:" in init_line

            with heartbeat_monitor(
                "sub_step_test",
                "ingest_overture_transit",
                interval_sec=0.05,
                tracker=tracker,
                run_dir=sim_run,
            ):
                time.sleep(0.08)
                with heartbeat_monitor(
                    "nested_child_step",
                    "ingest_overture_transit",
                    interval_sec=0.04,
                    tracker=tracker,
                    run_dir=sim_run,
                ):
                    time.sleep(0.06)
            log_perf("sub_step_test", time.time() - 0.14, "ingest_overture_transit")
            root_log.warning("⚠️ Synthetic stage telemetry warning")

            summary_block = format_stage_summary_telemetry("ingest_overture_transit", run_dir=sim_run)
            root_log.info(summary_block)
            root_log.info("✅ [00_ingest_overture_transit] DONE (0.20s | geo-etl peak 120.0 MB | v1/v2 avg 0.0%)")
            assert "[TELEMETRY SUMMARY] [ingest_overture_transit]" in summary_block
            for cname in ("geo-etl", "valhalla", "valhalla-2"):
                assert f"- {cname}" in summary_block
            assert "min=" in summary_block and "max=" in summary_block and "mean=" in summary_block and "std=" in summary_block

            assert not list(logs_dir.glob("*.sqlite*"))
            assert ParquetContractValidator.validate_file(
                self.db,
                hb_path,
                ParquetContractValidator.get_telemetry_heartbeats_contract(),
                require_misc=False,
                rule_tag="[GLOBAL-ARC-46]",
            )
            assert ParquetContractValidator.validate_file(
                self.db,
                ev_path,
                ParquetContractValidator.get_telemetry_events_contract(),
                require_misc=False,
                rule_tag="[GLOBAL-ARC-46]",
            )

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
            root_logger = logging.getLogger()
            for h in list(root_logger.handlers):
                if isinstance(h, (logging.FileHandler, ParquetRunEventHandler)):
                    root_logger.removeHandler(h)
                    h.close()
