# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_status_telemetry.py

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool
from tools.mixins.batch_scheduler import BatchTelemetryMixin


class TestToolDevex07BatchStatusTelemetry(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates BatchTelemetryMixin, PASSES/EST_TOK columns, Stop-Loss & CLI parity."""

    def test_TOOL_DEVEX_07_batch_status_telemetry_passes_and_est_tok(self) -> None:
        assert issubclass(BatchSchedulerTool, BatchTelemetryMixin)
        assert len(BATCH_QUEUE_SCHEMA) == 29 and len(BATCH_STATE_SCHEMA) == 13
        sim_root = self.tmp_path / "sim_telemetry"
        batches_dir = sim_root / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        tool = BatchSchedulerTool(root_dir=sim_root)

        # 1. scan_thinking_log_telemetry: missing, empty 0B, preamble/footer exclusion, bullet normalization & dedup
        assert BatchTelemetryMixin.scan_thinking_log_telemetry(sim_root / "missing.log") == (0, 0)
        empty_log = sim_root / "empty.log"
        empty_log.write_text("", encoding="utf-8")
        assert BatchTelemetryMixin.scan_thinking_log_telemetry(empty_log) == (0, 0)
        sample_log = sim_root / "sample_run.log"
        sample_txt = (
            "=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n"
            "● Ran preamble_ignored_cmd\n"
            "=================================\n"
            "○ Thought for 2s\n"
            "● Ran make check-fast\n"
            "○ Ran make check-fast\n"
            "• Ran make check-fast\n"
            "  ● Ran make budget\n"
            "● Explored 3 files\n"
            "--- [USAGE FIN] ---\n"
            "● Ran footer_ignored_cmd\n"
        )
        sample_log.write_text(sample_txt, encoding="utf-8")
        assert BatchTelemetryMixin.scan_thinking_log_telemetry(sample_log) == (2, len(sample_txt))

        # 2. format_est_tokens thresholds & <=7-char width
        assert BatchTelemetryMixin.format_est_tokens(None) == "—"
        assert BatchTelemetryMixin.format_est_tokens(0) == "~0"
        assert BatchTelemetryMixin.format_est_tokens(420) == "~420"
        assert BatchTelemetryMixin.format_est_tokens(7300) == "~7.3k"
        assert BatchTelemetryMixin.format_est_tokens(99999) == "~100.0k"
        assert BatchTelemetryMixin.format_est_tokens(118000) == "~118k"
        for sample_val in (None, 0, 420, 7300, 99999, 118000, 999999):
            assert len(BatchTelemetryMixin.format_est_tokens(sample_val)) <= 7

        # 3. summarize_step_telemetry & summarize_batch_telemetry (multi-step + heal_attempt* + 0B + fallback glob + missing/JIT/PENDING)
        b_multi = batches_dir / "ISO_20261217_200000_lot10.0"
        s1_dir = b_multi / "01__501_alpha_step"
        s2_dir = b_multi / "02__502_beta_custom_dir"
        s1_dir.mkdir(parents=True, exist_ok=True)
        s2_dir.mkdir(parents=True, exist_ok=True)
        inv_txt = "=================================\n● Ran git status\n" + ("a" * 3950)
        run_txt = "=================================\n● Ran pytest\n○ Ran make budget\n" + ("b" * 3950)
        heal1_txt = "=================================\n• Ran make check-q\n" + ("c" * 1950)
        (s1_dir / "inv_thinking.log").write_text(inv_txt, encoding="utf-8")
        (s1_dir / "run_thinking.log").write_text(run_txt, encoding="utf-8")
        (s1_dir / "heal_attempt1.log").write_text(heal1_txt, encoding="utf-8")
        (s1_dir / "heal_attempt2.log").write_text("", encoding="utf-8")
        s2_run_txt = "=================================\n● Ran make tree\n" + ("d" * 1950)
        (s2_dir / "run_thinking.log").write_text(s2_run_txt, encoding="utf-8")

        s1_expected_tok = (len(inv_txt) + len(run_txt) + len(heal1_txt)) // 4
        s2_expected_tok = len(s2_run_txt) // 4
        assert BatchTelemetryMixin.summarize_step_telemetry(s1_dir) == (4, s1_expected_tok)
        assert BatchTelemetryMixin.summarize_step_telemetry(s2_dir) == (1, s2_expected_tok)
        assert tool.summarize_batch_telemetry(b_multi) == (
            "5",
            BatchTelemetryMixin.format_est_tokens(s1_expected_tok + s2_expected_tok),
        )
        assert tool.summarize_batch_telemetry(b_multi, step_row={"seq": "01", "source_id": "501", "slug": "alpha_step"}) == (
            "4",
            BatchTelemetryMixin.format_est_tokens(s1_expected_tok),
        )
        # Fallback glob("{seq}__*") when slug differs from directory suffix
        assert tool.summarize_batch_telemetry(b_multi, step_row={"seq": "02", "source_id": "502", "slug": "different_slug"}) == (
            "1",
            BatchTelemetryMixin.format_est_tokens(s2_expected_tok),
        )
        # Missing dir (archived purged / JIT), empty dir, and PENDING 0B step -> neutral ("—", "—")
        assert tool.summarize_batch_telemetry(batches_dir / "ISO_20261217_100000_lot1.0") == ("—", "—")
        b_pending = batches_dir / "ISO_20261217_200500_lot11.0"
        p_step = b_pending / "01__503_pending_step"
        p_step.mkdir(parents=True, exist_ok=True)
        (p_step / "inv_thinking.log").write_text("", encoding="utf-8")
        (p_step / "run_thinking.log").write_text("", encoding="utf-8")
        assert tool.summarize_batch_telemetry(b_pending) == ("—", "—")
        assert tool.summarize_batch_telemetry(b_pending, step_row={"seq": "01", "source_id": "503", "slug": "pending_step"}) == ("—", "—")

        # 4. Build 10-lot queue (mix of archived purged, materialized with logs + self-heal event, PENDING 0B, and JIT unmaterialized)
        (b_multi / "self_heal_events.jsonl").write_text(
            json.dumps({"lot": "lot10.0", "seq": "01", "tier": 1, "category": "QA_STAMP", "status": "RECOVERED"}) + "\n",
            encoding="utf-8",
        )
        tool.write_state_parquet_atomic(
            b_multi,
            [
                {"seq": "01", "source_id": "501", "slug": "alpha_step", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-12-17 20:00:00", "ended_at": "2026-12-17 20:03:00", "duration_s": 180.0, "commit_sha": "abc12345", "exit_code": 0, "batch_path": "data/batches/ISO_20261217_200000_lot10.0", "launch_command": ""},
                {"seq": "02", "source_id": "502", "slug": "beta_custom_dir", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-12-17 20:03:00", "ended_at": "2026-12-17 20:05:00", "duration_s": 120.0, "commit_sha": "def67890", "exit_code": 0, "batch_path": "data/batches/ISO_20261217_200000_lot10.0", "launch_command": ""},
            ],
        )
        tool.write_state_parquet_atomic(
            b_pending,
            [{"seq": "01", "source_id": "503", "slug": "pending_step", "status": "PENDING", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0, "batch_path": "data/batches/ISO_20261217_200500_lot11.0", "launch_command": ""}],
        )
        q_rows: List[Dict[str, Any]] = []
        for idx in range(1, 9):
            bid = f"ISO_20261217_19000{idx}_lot{idx}.0"
            q_rows.append({"batch_id": bid, "lot": idx, "status": "ARCHIVED", "missions_count": 1, "mission_ids": f"{400 + idx}", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": f"2026-12-17 19:00:0{idx}", "started_at": f"2026-12-17 19:00:0{idx}", "ended_at": f"2026-12-17 19:01:0{idx}", "duration_s": 60.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": f"data/batches/_archive/{bid}", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "queue_rank": float(idx * 100), "commit_sha": "deadbeef", "build_id": f"b{idx}-lot{idx}.0", "enqueued_paths": "", "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": ""})
        q_rows.extend([
            {"batch_id": "ISO_20261217_200000_lot10.0", "lot": 10, "status": "DONE", "missions_count": 2, "mission_ids": "501,502", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": "2026-12-17 20:00:00", "started_at": "2026-12-17 20:00:00", "ended_at": "2026-12-17 20:05:00", "duration_s": 300.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": "data/batches/ISO_20261217_200000_lot10.0", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "queue_rank": 900.0, "commit_sha": "def67890", "build_id": "b9-lot10.0", "enqueued_paths": "", "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": ""},
            {"batch_id": "ISO_20261217_200500_lot11.0", "lot": 11, "status": "QUEUED", "missions_count": 1, "mission_ids": "503", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": "2026-12-17 20:05:00", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": "data/batches/ISO_20261217_200500_lot11.0", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "queue_rank": 1000.0, "commit_sha": "", "build_id": "b10-lot11.0", "enqueued_paths": "docs/missions/503_pending.md", "enqueued_sha256": "abc", "materialized": False, "parent_report": "", "parent_seq": ""},
        ])
        pq.write_table(pa.Table.from_pylist(q_rows, schema=BATCH_QUEUE_SCHEMA), batches_dir / "batch_queue.parquet", compression="ZSTD")

        # 5. Stop-Loss (<= 4096 B), latency (< 1.0 s), header order & SELF-HEAL preservation
        t0 = time.monotonic()
        st = tool.render_batch_status()
        elapsed_s = time.monotonic() - t0
        assert len(st.encode("utf-8")) <= 4096 and elapsed_s < 1.0
        st_detail = tool.render_batch_status(lot_query="10.0")
        assert "🔧 [SELF-HEAL]" in st_detail
        q_hdr = next(ln for ln in st_detail.splitlines() if "RANK" in ln and "BATCH_ID" in ln)
        s_hdr = next(ln for ln in st_detail.splitlines() if "SEQ" in ln and "SLUG" in ln)
        assert [c.strip() for c in q_hdr.strip("| ").split("|")] == ["RANK", "LOT", "BATCH_ID", "TYPE", "STATUS", "MISSIONS", "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "EXIT"]
        assert [c.strip() for c in s_hdr.strip("| ").split("|")] == ["SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "COMMIT", "EXIT"]
        assert "—" in st and "~2.5k" in st_detail and "~3.0k" in st_detail

        # 6. Parity in export_batch_reports()
        exp = tool.export_batch_reports(lot_query="10.0")
        exp_txt = Path(exp["output_file"]).read_text(encoding="utf-8")
        exp_q_hdr = next(ln for ln in exp_txt.splitlines() if "RANK" in ln and "BATCH_ID" in ln)
        exp_s_hdr = next(ln for ln in exp_txt.splitlines() if "SEQ" in ln and "SLUG" in ln)
        assert [c.strip() for c in exp_q_hdr.strip("| ").split("|")] == ["RANK", "LOT", "BATCH_ID", "TYPE", "STATUS", "MISSIONS", "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "EXIT"]
        assert [c.strip() for c in exp_s_hdr.strip("| ").split("|")] == ["SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "COMMIT", "EXIT"]

        # 7. Isolated CLI make batch-status execution
        iso_env = _isolated_batch_env(sim_root)
        cli_res = subprocess.run(["make", "--no-print-directory", "batch-status"], env=iso_env, capture_output=True, text=True, check=True)
        assert "PASSES" in cli_res.stdout and "EST_TOK" in cli_res.stdout and len(cli_res.stdout.encode("utf-8")) <= 4096
