# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_update_and_delete.py

import contextlib, io, os
from pathlib import Path
import subprocess
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import LEAKED_MAKE_ENV_KEYS, _isolated_batch_env, collect_unisolated_batch_make_calls
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL, BatchSchedulerTool, main as batch_main


class TestToolDevex07BatchUpdateAndDelete(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates atomic batch-update & batch-delete CLI/mixin operations on Parquet registry."""

    def test_TOOL_DEVEX_07_batch_update_and_delete(self) -> None:
        sim_root = self.tmp_path / "batch_admin_repo"
        batches_dir = sim_root / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        tool = BatchSchedulerTool(root_dir=sim_root)

        b41_id, b42_id, b43_id, b44_id = "ISO_20261124_100000_lot41", "ISO_20261124_110000_lot42", "ISO_20261124_120000_lot43", "ISO_20261124_130000_lot44"
        for bid in (b41_id, b42_id, b43_id, b44_id):
            (batches_dir / bid).mkdir(parents=True, exist_ok=True)
            (batches_dir / bid / "batch_master.log").write_text(f"log {bid}\n", encoding="utf-8")

        legacy_schema = pa.schema([
            ("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()),
            ("started_at", pa.string()), ("ended_at", pa.string()), ("duration_s", pa.float64()),
            ("commit_sha", pa.string()), ("exit_code", pa.int32()),
        ])
        pq.write_table(
            pa.Table.from_pylist([
                {"seq": "01", "source_id": "065", "slug": "audit_etape1", "status": "FAILED", "started_at": "2026-11-24 10:00:00", "ended_at": "2026-11-24 10:05:00", "duration_s": 300.0, "commit_sha": "", "exit_code": 1},
            ], schema=legacy_schema),
            batches_dir / b41_id / "batch_state.parquet",
            compression="ZSTD",
        )
        pq.write_table(
            pa.Table.from_pylist([
                {"seq": "01", "source_id": "066", "slug": "audit_etape2", "status": "DONE", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "started_at": "2026-11-24 11:00:00", "ended_at": "2026-11-24 11:04:00", "duration_s": 240.0, "commit_sha": "abc123", "exit_code": 0, "batch_path": f"data/batches/{b42_id}", "launch_command": ""},
                {"seq": "02", "source_id": "067", "slug": "cli_admin", "status": "FAILED", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "started_at": "2026-11-24 11:05:00", "ended_at": "2026-11-24 11:06:00", "duration_s": 60.0, "commit_sha": "", "exit_code": 1, "batch_path": f"data/batches/{b42_id}", "launch_command": ""},
            ], schema=BATCH_STATE_SCHEMA),
            batches_dir / b42_id / "batch_state.parquet",
            compression="ZSTD",
        )
        pq.write_table(
            pa.Table.from_pylist([
                {"seq": "01", "source_id": "068", "slug": "running_step", "status": "RUNNING_RUN", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "started_at": "2026-11-24 12:00:00", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0, "batch_path": f"data/batches/{b43_id}", "launch_command": ""},
            ], schema=BATCH_STATE_SCHEMA),
            batches_dir / b43_id / "batch_state.parquet",
            compression="ZSTD",
        )

        init_rows = [
            {"batch_id": b41_id, "lot": 41, "status": "FAILED", "missions_count": 1, "mission_ids": "065", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "2026-11-24 10:00:00", "started_at": "2026-11-24 10:00:00", "ended_at": "2026-11-24 10:05:00", "duration_s": 300.0, "pid": 0, "exit_code": 1, "error_reason": "batch_script_failed"},
            {"batch_id": b42_id, "lot": 42, "status": "FAILED", "missions_count": 2, "mission_ids": "066,067", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "2026-11-24 11:00:00", "started_at": "2026-11-24 11:00:00", "ended_at": "2026-11-24 11:06:00", "duration_s": 360.0, "pid": 0, "exit_code": 1, "error_reason": "batch_script_failed"},
            {"batch_id": b43_id, "lot": 43, "status": "RUNNING", "missions_count": 1, "mission_ids": "068", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "2026-11-24 12:00:00", "started_at": "2026-11-24 12:00:00", "ended_at": "", "duration_s": 0.0, "pid": os.getpid(), "exit_code": 0, "error_reason": ""},
            {"batch_id": b44_id, "lot": 44, "status": "QUEUED", "missions_count": 1, "mission_ids": "069", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "2026-11-24 13:00:00", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": ""},
        ]
        q_pq = tool.write_queue_parquet_atomic(init_rows)

        # 1. update_batch_status via N, lotN & full batch_id (FAILED->DONE + legacy 9-col upgrade, DONE->FAILED, FAILED->PENDING->QUEUED)
        upd_41 = tool.update_batch_status("41", "done")
        assert upd_41["old_status"] == "FAILED" and upd_41["status"] == "DONE" and upd_41["exit_code"] == 0 and upd_41["error_reason"] == "" and upd_41["build_id"] == "b1-lot41.0" and upd_41["commit_sha"] == ""
        assert pq.ParquetFile(q_pq).metadata.row_group(0).column(0).compression == "ZSTD"
        assert pq.read_table(q_pq).schema.equals(BATCH_QUEUE_SCHEMA)
        st41_tbl = pq.read_table(batches_dir / b41_id / "batch_state.parquet")
        assert st41_tbl.schema.equals(BATCH_STATE_SCHEMA)
        st41_rows = st41_tbl.to_pylist()
        assert st41_rows[0]["status"] == "DONE" and st41_rows[0]["exit_code"] == 0 and st41_rows[0]["inv_model"] == DEFAULT_AGY_INV_MODEL

        upd_41_fail = tool.update_batch_status("lot41", "FAILED")
        assert upd_41_fail["status"] == "FAILED" and upd_41_fail["exit_code"] == 1 and upd_41_fail["error_reason"] == "manual_status_update"

        upd_42_pend = tool.update_batch_status(b42_id, "PENDING")
        assert upd_42_pend["status"] == "QUEUED" and upd_42_pend["exit_code"] == 0 and upd_42_pend["started_at"] == "" and upd_42_pend["duration_s"] == 0.0
        st42_rows = pq.read_table(batches_dir / b42_id / "batch_state.parquet").to_pylist()
        assert [r["status"] for r in st42_rows] == ["DONE", "PENDING"]

        upd_41_abort = tool.update_batch_status("_lot41", "ABORTED")
        assert upd_41_abort["status"] == "ABORTED" and upd_41_abort["exit_code"] == 130

        # 2. Fail-Fast rejections: empty, missing, invalid status, RUNNING, QUEUED with live worker, ambiguous suffix
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
            tool.resolve_batch_target("")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*matched 0"):
            tool.resolve_batch_target("999")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Invalid target status"):
            tool.update_batch_status("41", "BOGUS")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Invalid target status"):
            tool.update_batch_status("41", "RUNNING")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*make batch-stop"):
            tool.update_batch_status("43", "DONE")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*make batch-stop"):
            tool.delete_batch("43")

        (batches_dir / "batch_active.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*active"):
            tool.delete_batch("44")
        (batches_dir / "batch_active.pid").unlink()

        ambig_rows = list(tool.read_queue_rows()) + [{**init_rows[0], "batch_id": "ISO_20261124_140000_lot41"}]
        tool.write_queue_parquet_atomic(ambig_rows)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Ambiguous"):
            tool.resolve_batch_target("41")
        tool.delete_batch("ISO_20261124_140000_lot41")

        # 3. delete_batch by N, lotN & CLI down to 0-row empty table with intact 29-col schema + replay_command
        deleted_41 = tool.delete_batch("41")
        assert deleted_41["batch_id"] == b41_id and not (batches_dir / b41_id).exists() and 'make batch-plan ids="065"' in deleted_41["replay_command"]
        deleted_42 = tool.delete_batch("lot42")
        assert deleted_42["batch_id"] == b42_id and not (batches_dir / b42_id).exists() and 'make batch-plan ids="066,067"' in deleted_42["replay_command"]
        deleted_44 = tool.delete_batch("44")
        assert deleted_44["batch_id"] == b44_id and not (batches_dir / b44_id).exists()

        # Reconcile b43 to FAILED (non-active) via CLI update after marking ABORTED, then delete via CLI -> empty 0-row Parquet
        tool.mutate_queue_row(b43_id, updates={"status": "ABORTED", "pid": 0, "exit_code": 130})
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["update", "--lot", "lot43", "--status", "DONE"]) == 0
            assert tool.read_queue_rows()[0]["status"] == "DONE" and tool.read_queue_rows()[0]["materialized"] is True
            assert batch_main(["delete", "--lot", "43"]) == 0
        empty_tbl = pq.read_table(q_pq)
        assert empty_tbl.num_rows == 0 and empty_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(empty_tbl.schema) == 29
        assert not (batches_dir / b43_id).exists()

        # 4. Makefile CLI dry-run checks (lot= & id= aliases + multi-lot ARCHIVED) under isolated env
        repo_root = Path(__file__).resolve().parents[3]
        iso_env = _isolated_batch_env(sim_root)
        r_up_lot = subprocess.run(["make", "-n", "batch-update", "lot=41", "status=DONE"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_up_arch = subprocess.run(["make", "-n", "batch-update", "lot=41,42", "status=ARCHIVED"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_up_id = subprocess.run(["make", "-n", "batch-update", "id=lot41", "status=DONE"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_del_lot = subprocess.run(["make", "-n", "batch-delete", "lot=41"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_del_id = subprocess.run(["make", "-n", "batch-delete", "id=41"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert 'batch_scheduler.py update --lot "$TARGET" --status "DONE"' in r_up_lot.stdout and 'TARGET="41"' in r_up_lot.stdout
        assert 'batch_scheduler.py update --lot "$TARGET" --status "ARCHIVED"' in r_up_arch.stdout and 'TARGET="41,42"' in r_up_arch.stdout
        assert 'batch_scheduler.py update --lot "$TARGET" --status "DONE"' in r_up_id.stdout and 'TARGET="lot41"' in r_up_id.stdout
        assert 'batch_scheduler.py delete --lot "$TARGET"' in r_del_lot.stdout and 'TARGET="41"' in r_del_lot.stdout
        assert 'batch_scheduler.py delete --lot "$TARGET"' in r_del_id.stdout and 'TARGET="41"' in r_del_id.stdout

        # 5. Real make batch-update/delete pinned to sim_root + in-process live worker masking & batch-archive dry-run
        b45_id = "ISO_20261124_150000_lot45"
        (batches_dir / b45_id).mkdir(parents=True, exist_ok=True)
        (batches_dir / b45_id / "run_batch.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        tool.write_queue_parquet_atomic([{**init_rows[0], "batch_id": b45_id, "lot": 45, "status": "FAILED"}])
        (batches_dir / "batch_active.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        buf_masked, buf_live = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, iso_env, clear=True), contextlib.redirect_stdout(buf_masked): assert batch_main(["status"]) == 0
        with patch.dict(os.environ, _isolated_batch_env(sim_root, ignore_live_worker=False), clear=True), contextlib.redirect_stdout(buf_live): assert batch_main(["status"]) == 0
        assert "⚪ [BATCH STATUS]" in buf_masked.getvalue() and b45_id in buf_masked.getvalue() and "🟢 [BATCH STATUS]" in buf_live.getvalue()
        (batches_dir / "batch_active.pid").unlink()
        subprocess.run(["make", "--no-print-directory", "batch-update", "id=lot45", "status=DONE"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert tool.read_queue_rows()[0]["status"] == "DONE"
        arc_dry_mk = subprocess.run(["make", "-n", "batch-archive", "lot=45", "dry_run=1"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert "batch_scheduler.py archive" in arc_dry_mk.stdout and "--dry-run" in arc_dry_mk.stdout
        buf_arc = io.StringIO()
        with patch.dict(os.environ, iso_env, clear=True), contextlib.redirect_stdout(buf_arc): assert batch_main(["archive", "--lot", "45", "--dry-run"]) == 0
        assert "[DRY-RUN]" in buf_arc.getvalue() and b45_id in buf_arc.getvalue()
        subprocess.run(["make", "--no-print-directory", "batch-delete", "lot=45"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert tool.read_queue_rows() == [] and not (batches_dir / b45_id).exists()

        # 6. Polluted worker environment isolation + BatchWorkerMixin env purge
        polluted = {"lot": "99", "ids": "111", "MAKEOVERRIDES": "lot=99", "MAKELEVEL": "2", "MAKEFLAGS": "w"}
        with patch.dict(os.environ, polluted, clear=False):
            clean_env = _isolated_batch_env(sim_root)
            assert all(k not in clean_env for k in LEAKED_MAKE_ENV_KEYS)
            assert clean_env["GEO_ETL_BATCH_ROOT"] == str(sim_root.resolve()) and clean_env["GEO_ETL_IGNORE_LIVE_WORKER"] == "1"
            r_poll = subprocess.run(["make", "-n", "batch-update", "id=lot41", "status=DONE"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True, check=True)
            assert 'TARGET="lot41"' in r_poll.stdout
            (batches_dir / b45_id).mkdir(parents=True, exist_ok=True)
            (batches_dir / b45_id / "run_batch.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            tool.write_queue_parquet_atomic([{**init_rows[0], "batch_id": b45_id, "lot": 45, "status": "QUEUED"}])
            fake_p = MagicMock(pid=54321); fake_p.wait.return_value = 0
            clean_git = MagicMock(returncode=0, stdout="", stderr="")
            with patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", return_value=fake_p) as m_pop, patch("tools.batch_scheduler.subprocess.run", return_value=clean_git):
                tool.spawn_detached_worker()
                assert all(k not in m_pop.call_args.kwargs["env"] for k in ("lot", "ids", "MAKEOVERRIDES", "MAKELEVEL"))
                assert tool.run_worker_loop() == 0
                assert all(k not in m_pop.call_args.kwargs["env"] for k in ("lot", "ids", "MAKEOVERRIDES", "MAKELEVEL"))

        # 7. AST guardrail self-check (full tests/** covered by test_GLOBAL_ARC_28_anti_blind_mocks) + positive/negative unit tests
        assert collect_unisolated_batch_make_calls([Path(__file__)]) == []
        bad_f, ok_f = self.tmp_path / "bad_make.py", self.tmp_path / "ok_make.py"
        bad_f.write_text('import os, subprocess\nsubprocess.run(["make", "-n", "batch-status"], check=True)\nsubprocess.run(["make", "-n", "batch-update", "id=lot41"], env=os.environ.copy())\nsubprocess.run(["make", "-n", "om-lint", "id=348"], check=True)\n', encoding="utf-8")
        ok_f.write_text('import subprocess\nfrom pathlib import Path\nfrom tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env\nsubprocess.run(["make", "-n", "batch-status"], env=_isolated_batch_env(Path(".")), check=True)\nsubprocess.run(["make", "-n", "om-lint", "id=348"], env=_isolated_batch_env(Path(".")), check=True)\n', encoding="utf-8")
        assert len(collect_unisolated_batch_make_calls([bad_f])) == 3 and collect_unisolated_batch_make_calls([ok_f]) == []
