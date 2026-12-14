# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_auto_queue_and_cancel.py

import os, subprocess, sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main


class TestToolDevex07BatchAutoQueueAndCancel(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates batch_queue.parquet, auto-queue, FIFO Fail-Fast supervisor, resume, cancel, stop & sliding-window status."""

    def test_TOOL_DEVEX_07_batch_auto_queue_worker_cancel_stop_and_status(self) -> None:
        sim_root = self.tmp_path / "auto_queue_repo"
        for sub in ("docs/v1.59", "docs/prompts", "docs/missions", "data/batches"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        m01 = sim_root / "docs/missions/001_first_mission.md"
        m02 = sim_root / "docs/missions/002_second_mission.md"
        m01.write_text(render_canonical_om("docs/missions/001_first_mission.md", "001", title="First", note="ORIGINAL"), encoding="utf-8")
        m02.write_text(render_canonical_om("docs/missions/002_second_mission.md", "002", title="Second", note="ORIGINAL"), encoding="utf-8")

        # 1. Bootstrap legacy (9-col) & modern (11-col) lots, dead PID -> ABORTED
        leg_dir = sim_root / "data/batches/ISO_20261118_090000_lot1"
        mod_dir = sim_root / "data/batches/ISO_20261119_100000_lot2"
        leg_dir.mkdir(parents=True); mod_dir.mkdir(parents=True)
        legacy_schema = pa.schema([("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()), ("duration_s", pa.float64()), ("commit_sha", pa.string()), ("exit_code", pa.int32())])
        pq.write_table(pa.Table.from_pylist([{"seq": "01", "source_id": "01", "slug": "first_mission", "status": "DONE", "started_at": "2026-11-18 09:00:00", "ended_at": "2026-11-18 09:05:00", "duration_s": 300.0, "commit_sha": "aaa111", "exit_code": 0}], schema=legacy_schema), leg_dir / "batch_state.parquet", compression="ZSTD")
        pq.write_table(pa.Table.from_pylist([{"seq": "01", "source_id": "02", "slug": "second_mission", "status": "RUNNING_RUN", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-19 10:00:00", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0, "batch_path": f"data/batches/{mod_dir.name}", "launch_command": ""}], schema=BATCH_STATE_SCHEMA), mod_dir / "batch_state.parquet", compression="ZSTD")
        (mod_dir / "batch.pid").write_text("999999\n", encoding="utf-8")

        tool = BatchSchedulerTool(root_dir=sim_root)
        boot_rows = tool.read_queue_rows(ensure_exists=True)
        q_pq = sim_root / "data/batches/batch_queue.parquet"
        assert q_pq.is_file() and pq.read_table(q_pq).schema.equals(BATCH_QUEUE_SCHEMA)
        assert pq.ParquetFile(q_pq).metadata.row_group(0).column(0).compression == "ZSTD"
        assert [(r["lot"], r["status"], r["error_reason"]) for r in boot_rows] == [(1, "DONE", ""), (2, "ABORTED", "interrupted_stale_pid")]

        # 2. Implicit launch when idle (Fail-Fast on dirty git) + dynamic enqueue while RUNNING (even dirty git, zero double worker) + snapshot isolation
        dirty_proc = MagicMock(returncode=0, stdout=" M dirty.py\n", stderr="")
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=dirty_proc):
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-04\].*not clean"):
                tool.plan_batch("01", auto_start=True, bg=True)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch.object(tool, "spawn_detached_worker", return_value=42424) as mock_spawn:
            lot3_dir = tool.plan_batch("01", auto_start=True, bg=True, materialize=True)
            assert mock_spawn.call_count == 1
        orig_sha = yaml.safe_load((lot3_dir / "batch_plan.yaml").read_text(encoding="utf-8"))["missions"][0]["draft_sha256"]
        m01.write_text(render_canonical_om("docs/missions/001_first_mission.md", "001", title="First", note="MUTATED AFTER PLAN"), encoding="utf-8")
        assert "ORIGINAL" in (lot3_dir / "01__001_first_mission/draft.md").read_text(encoding="utf-8")
        assert yaml.safe_load((lot3_dir / "batch_plan.yaml").read_text(encoding="utf-8"))["missions"][0]["draft_sha256"] == orig_sha

        (sim_root / "data/batches/batch_active.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        tool.mutate_queue_row(lot3_dir.name, updates={"status": "RUNNING", "pid": os.getpid()})
        with patch("tools.batch_scheduler.subprocess.run", return_value=dirty_proc), patch.object(tool, "spawn_detached_worker") as mock_spawn2:
            lot4_dir = tool.plan_batch("02", auto_start=True, bg=True, materialize=True)
            lot5_dir = tool.plan_batch("01", auto_start=True, bg=True, materialize=True)
            assert mock_spawn2.call_count == 0
        assert lot4_dir.name.endswith("_lot4.0") and lot5_dir.name.endswith("_lot5.0")

        # 3. Cancel QUEUED + reject RUNNING/DONE + monotonic lot numbering skips CANCELLED
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*make batch-stop"):
            tool.cancel_batch("lot3")
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*only QUEUED"):
            tool.cancel_batch("1")
        cancelled = tool.cancel_batch("lot5")
        assert cancelled["status"] == "CANCELLED" and not lot5_dir.exists()
        assert 'make batch-plan ids="001"' in cancelled["replay_command"]
        assert tool.detect_next_lot_number() == 6

        # 4. Deterministic resolve-log (RUNNING beats newer-mtime QUEUED, explicit lotN/N/batch_id, rejects CANCELLED/unknown) + Multi-lot & default status
        os.utime(lot3_dir / "batch_master.log", (1700000000, 1700000000))
        os.utime(lot4_dir / "batch_master.log", (1900000000, 1900000000))
        assert tool.resolve_batch_log_path() == lot3_dir / "batch_master.log"
        assert tool.resolve_batch_log_path("lot4") == lot4_dir / "batch_master.log"
        assert tool.resolve_batch_log_path("4") == lot4_dir / "batch_master.log"
        assert tool.resolve_batch_log_path(lot4_dir.name) == lot4_dir / "batch_master.log"
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\].*CANCELLED"):
            tool.resolve_batch_log_path("lot5")
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\].*not found"):
            tool.resolve_batch_log_path("lot999")
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["resolve-log"]) == 0 and batch_main(["resolve-log", "--id", "lot4"]) == 0
        lot6_dir = tool.plan_batch("02", auto_start=False, materialize=True)
        st_txt = tool.render_batch_status(default_window=4)
        assert "🟢 [BATCH STATUS]" in st_txt and "DURATION_M" in st_txt and "DURATION_S" not in st_txt
        assert "lot2.0" in st_txt and "lot3.0" in st_txt and "lot4.0" in st_txt and "lot5.0" in st_txt and "lot1.0" not in st_txt
        tool.mutate_queue_row(lot3_dir.name, updates={"status": "DONE", "pid": 0})
        tool.mutate_queue_row(lot6_dir.name, updates={"status": "RUNNING", "pid": os.getpid()})
        st_end = tool.render_batch_status(default_window=4)
        assert "lot3.0" in st_end and "lot4.0" in st_end and "lot5.0" in st_end and "lot6.0" in st_end and "lot2.0" not in st_end
        st_filt = tool.render_batch_status(lot_query="lot3,6")
        assert "lot3.0" in st_filt and "lot6.0" in st_filt and "lot4.0" not in st_filt and st_filt.count("📋 [BATCH DETAIL] ") == 2
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["status", "--lot", "3,6"]) == 0
        (sim_root / "data/batches/batch_active.pid").unlink()
        tool.mutate_queue_row(lot6_dir.name, updates={"status": "QUEUED", "pid": 0})
        assert tool.resolve_batch_log_path() == lot6_dir / "batch_master.log"

        # 5. FIFO worker drainage (2 batches -> DONE), Fail-Fast on script failure, Fail-Fast on dirty git, resume + auto-drain
        (lot4_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"LOT4_OK RES=$BATCH_RESUME SUP=$BATCH_SUPERVISED\"\n", encoding="utf-8")
        (lot6_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"LOT6_OK RES=$BATCH_RESUME SUP=$BATCH_SUPERVISED\"\n", encoding="utf-8")
        os.chmod(lot4_dir / "run_batch.sh", 0o755); os.chmod(lot6_dir / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.run_worker_loop() == 0
        q_by_lot = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_by_lot[4]["status"] == "DONE" and q_by_lot[6]["status"] == "DONE"
        assert "LOT4_OK RES=0 SUP=1" in (lot4_dir / "batch_master.log").read_text(encoding="utf-8")
        assert "LOT6_OK RES=0 SUP=1" in (lot6_dir / "batch_master.log").read_text(encoding="utf-8")

        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            lot7_dir = tool.plan_batch("01", auto_start=False, materialize=True)
            lot8_dir = tool.plan_batch("02", auto_start=False, materialize=True)
        (lot7_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho FAIL7; exit 2\n", encoding="utf-8")
        (lot8_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"LOT8_OK RES=$BATCH_RESUME\"\n", encoding="utf-8")
        os.chmod(lot7_dir / "run_batch.sh", 0o755); os.chmod(lot8_dir / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.run_worker_loop() == 2
        q_by_lot = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_by_lot[7]["status"] == "FAILED" and q_by_lot[8]["status"] == "QUEUED"

        (lot7_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"LOT7_RESUMED RES=$BATCH_RESUME\"\n", encoding="utf-8")
        os.chmod(lot7_dir / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(bg=False) == 0
        q_by_lot = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_by_lot[7]["status"] == "DONE" and q_by_lot[8]["status"] == "DONE"
        assert "LOT7_RESUMED RES=1" in (lot7_dir / "batch_master.log").read_text(encoding="utf-8")
        assert "LOT8_OK RES=0" in (lot8_dir / "batch_master.log").read_text(encoding="utf-8")

        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            lot9_dir = tool.plan_batch("01", auto_start=False, materialize=True)
        with patch("tools.batch_scheduler.subprocess.run", return_value=dirty_proc):
            assert tool.run_worker_loop() == 1
        q_by_lot = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_by_lot[9]["status"] == "FAILED" and q_by_lot[9]["error_reason"] == "git_dirty"

        # 6. stop_active_batch kills mock worker, cleans PID & marks RUNNING -> ABORTED
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        (sim_root / "data/batches/batch_active.pid").write_text(f"{sleeper.pid}\n", encoding="utf-8")
        tool.mutate_queue_row(lot9_dir.name, updates={"status": "RUNNING", "pid": sleeper.pid})
        stopped_pid = tool.stop_active_batch()
        sleeper.wait(timeout=5)
        assert stopped_pid == sleeper.pid and not (sim_root / "data/batches/batch_active.pid").exists()
        assert {r["lot"]: r for r in tool.read_queue_rows()}[9]["status"] == "ABORTED"

        # 7. Makefile CLI surface dry-run checks (lot="...", resume=1, zero batch-run, zero --last)
        repo_root = Path(__file__).resolve().parents[3]
        mk_files = sorted((repo_root / "makefiles").glob("*.mk"))
        assert mk_files and all("batch-run" not in p.read_text(encoding="utf-8") for p in mk_files)
        iso_env = _isolated_batch_env(sim_root)
        r_st_def = subprocess.run(["make", "-n", "batch-status"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_st_lot = subprocess.run(["make", "-n", "batch-status", "lot=3,4"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_res = subprocess.run(["make", "-n", "batch-plan", "resume=1"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_tail = subprocess.run(["make", "-n", "batch-tail"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_tail_id = subprocess.run(["make", "-n", "batch-tail", "id=lot4"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert 'TARGET=""' in r_st_def.stdout and "batch_scheduler.py status" in r_st_def.stdout and "--last" not in r_st_def.stdout
        assert 'TARGET="3,4"' in r_st_lot.stdout and 'batch_scheduler.py status --lot "$TARGET"' in r_st_lot.stdout
        assert "batch_scheduler.py resume" in r_res.stdout
        assert "batch_scheduler.py resolve-log" in r_tail.stdout and "ls -1t" not in r_tail.stdout
        assert 'batch_scheduler.py resolve-log --id "lot4"' in r_tail_id.stdout

        # 8. Suffix _lotN resolution in resume_batch + Fail-Fast ambiguity guard in cancel_batch, resolve_batch_log_path & resume_batch
        (lot9_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho LOT9_OK\n", encoding="utf-8")
        os.chmod(lot9_dir / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(batch_id="_lot9", bg=False) == 0
        q_rows_dup = tool.read_queue_rows()
        dup_a = {**q_rows_dup[0], "lot": 99, "batch_id": "ISO_20261120_010000_lot99", "status": "QUEUED"}
        dup_b = {**q_rows_dup[0], "lot": 99, "batch_id": "ISO_20261121_010000_lot99", "status": "QUEUED"}
        tool.write_queue_parquet_atomic(q_rows_dup + [dup_a, dup_b])
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\] Ambiguous"):
            tool.cancel_batch("_lot99")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\] Ambiguous"):
            tool.resolve_batch_log_path("lot99")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\] Ambiguous"):
            tool.resume_batch(batch_id="_lot99", bg=False)

        # 9. Open-ended lot=<N>, parity on cancel_batch, resolve_batch_log_path, resume_batch & make -n
        tool.write_queue_parquet_atomic(q_rows_dup)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            lot10_dir, lot11_dir, lot12_dir = [tool.plan_batch("01", auto_start=False, materialize=True) for _ in range(3)]
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*only QUEUED"):
            tool.cancel_batch("9,")
        assert lot10_dir.is_dir() and lot11_dir.is_dir() and lot12_dir.is_dir()
        can_open = tool.cancel_batch("11,")
        assert can_open["count"] == 2 and not lot11_dir.exists() and not lot12_dir.exists() and lot10_dir.is_dir()
        assert tool.resolve_batch_log_path("9,") == lot10_dir / "batch_master.log"
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\].*not found"):
            tool.resolve_batch_log_path("9999,")
        (lot10_dir / "run_batch.sh").write_text("#!/usr/bin/env bash\necho LOT10_RESUMED\n", encoding="utf-8")
        os.chmod(lot10_dir / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(batch_id="9,", bg=False) == 0
        assert {r["lot"]: r["status"] for r in tool.read_queue_rows()}[10] == "DONE"
        r_st_open = subprocess.run(["make", "-n", "batch-status", "lot=91,"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_tl_open = subprocess.run(["make", "-n", "batch-tail", "lot=91,"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert 'TARGET="91,"' in r_st_open.stdout and 'resolve-log --id "91,"' in r_tl_open.stdout
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            lot10_1 = tool.plan_batch("01", auto_start=False, spawn_depth=1, parent_batch_id=lot10_dir.name, materialize=True)
        assert lot10_1.name.endswith("_lot10.1") and tool.resolve_batch_log_path("10") == lot10_1 / "batch_master.log"
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*only QUEUED"): tool.cancel_batch("10")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Single batch target"): tool.resolve_batch_target("10")
        assert lot10_1.is_dir() and tool.resolve_batch_target("10.1")["batch_id"] == lot10_1.name and tool.cancel_batch("10.1")["status"] == "CANCELLED"
