# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_stop_cascade_and_state_reconciliation.py

import os, subprocess, sys, time
from pathlib import Path
from typing import Any, List
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.batch_scheduler import BatchSchedulerTool, main as batch_main


class TestToolDevex07BatchStopCascadeAndStateReconciliation(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates hierarchical batch-stop/cancel cascade, atomic batch_state reconciliation, anti-deadlock SIGTERM & owner-worker guards."""

    def test_TOOL_DEVEX_07_batch_stop_cascade_and_state_reconciliation(self, capsys: Any) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        sim_root = self.tmp_path / "stop_cascade_repo"
        for sub in ("docs/v1.62", "docs/prompts", "docs/missions", "data/batches"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text("# prompt_initio\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        for mid, slug in (("001", "mission_alpha"), ("002", "mission_beta")):
            (sim_root / f"docs/missions/{mid}_{slug}.md").write_text(render_canonical_om(f"docs/missions/{mid}_{slug}.md", mid, title=slug), encoding="utf-8")
        tool, clean_proc = BatchSchedulerTool(root_dir=sim_root), MagicMock(returncode=0, stdout="", stderr="")
        spawned_procs: List[subprocess.Popen[Any]] = []
        try:
            # 1. reconcile_aborted_batch_state() + update_step_state(..., "ABORTED") + CLI update-state --status ABORTED
            b1_dir = sim_root / "data/batches/ISO_20261127_100000_lot1.0"; b1_dir.mkdir(parents=True)
            tool.write_state_parquet_atomic(b1_dir, [
                {"seq": "01", "source_id": "001", "slug": "done_s", "status": "DONE", "started_at": "2026-11-27 10:00:00", "ended_at": "2026-11-27 10:02:00", "duration_s": 120.0, "commit_sha": "aaa", "exit_code": 0},
                {"seq": "02", "source_id": "002", "slug": "run_s", "status": "RUNNING_RUN", "started_at": "2026-11-27 10:02:00", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                {"seq": "03", "source_id": "003", "slug": "pend_s", "status": "PENDING", "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                {"seq": "04", "source_id": "004", "slug": "fail_s", "status": "FAILED", "started_at": "2026-11-27 10:05:00", "ended_at": "2026-11-27 10:06:00", "duration_s": 60.0, "commit_sha": "", "exit_code": 1},
            ])
            assert tool.reconcile_aborted_batch_state(b1_dir, ended_at="2026-11-27 10:04:05", exit_code=-15) == 2
            s1 = {r["seq"]: r for r in pq.read_table(b1_dir / "batch_state.parquet").to_pylist()}
            assert s1["01"]["status"] == "DONE" and s1["01"]["exit_code"] == 0 and s1["04"]["status"] == "FAILED" and s1["04"]["exit_code"] == 1
            assert s1["02"]["status"] == "ABORTED" and s1["02"]["ended_at"] == "2026-11-27 10:04:05" and s1["02"]["duration_s"] == 125.0 and s1["02"]["exit_code"] == -15
            assert s1["03"]["status"] == "ABORTED" and s1["03"]["ended_at"] == "2026-11-27 10:04:05" and s1["03"]["duration_s"] == 0.0 and s1["03"]["exit_code"] == -15
            assert tool.reconcile_aborted_batch_state(b1_dir, ended_at="2026-11-27 10:04:05", exit_code=-15) == 0
            tool.update_step_state(b1_dir, "01", "ABORTED")
            assert {r["seq"]: r for r in pq.read_table(b1_dir / "batch_state.parquet").to_pylist()}["01"]["exit_code"] == -15
            with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
                assert batch_main(["update-state", "--batch-dir", b1_dir.as_posix(), "--seq", "04", "--status", "ABORTED"]) == 0
            assert {r["seq"]: r for r in pq.read_table(b1_dir / "batch_state.parquet").to_pylist()}["04"]["status"] == "ABORTED"

            # 2. Cascade stop_active_batch(lot_query="10.0"), leaf isolation "12.1" & Fail-Fast unknown "999"
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot10_0 = tool.plan_batch("001", lot_override=10, auto_start=False, materialize=True)
                lot10_1 = tool.plan_batch("002", auto_start=False, spawn_depth=1, parent_batch_id=lot10_0.name, materialize=True)
                lot10_2 = tool.plan_batch("001", auto_start=False, spawn_depth=1, parent_batch_id=lot10_0.name, materialize=True)
                lot11_0 = tool.plan_batch("002", lot_override=11, auto_start=False, materialize=True)
                lot12_0 = tool.plan_batch("001", lot_override=12, auto_start=False, materialize=True)
                lot12_1 = tool.plan_batch("002", auto_start=False, spawn_depth=1, parent_batch_id=lot12_0.name, materialize=True)
            p_w10 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True); spawned_procs.append(p_w10)
            (sim_root / "data/batches/batch_active.pid").write_text(f"{p_w10.pid}\n", encoding="utf-8")
            tool.mutate_queue_row(lot10_0.name, updates={"status": "RUNNING", "started_at": "2026-11-27 11:00:00", "pid": p_w10.pid})
            tool.update_step_state(lot10_0, "01", "RUNNING_RUN")
            capsys.readouterr()
            stopped_10 = tool.stop_active_batch(lot_query="10.0")
            p_w10.wait(timeout=5); out_10 = capsys.readouterr().out
            assert stopped_10 == p_w10.pid and not (sim_root / "data/batches/batch_active.pid").exists()
            q_map = {r["batch_id"]: r for r in tool.read_queue_rows()}
            assert q_map[lot10_0.name]["status"] == "ABORTED" and q_map[lot10_0.name]["exit_code"] == -15
            assert pq.read_table(lot10_0 / "batch_state.parquet").to_pylist()[0]["status"] == "ABORTED"
            assert q_map[lot10_1.name]["status"] == "CANCELLED" and q_map[lot10_2.name]["status"] == "CANCELLED"
            assert not lot10_1.exists() and not lot10_2.exists() and out_10.count("🔁 [REPLAY COMMAND]") == 2
            assert q_map[lot11_0.name]["status"] == "QUEUED" and lot11_0.is_dir()
            assert tool.stop_active_batch(lot_query="12.1") is None
            q_map = {r["batch_id"]: r for r in tool.read_queue_rows()}
            assert q_map[lot12_1.name]["status"] == "CANCELLED" and not lot12_1.exists()
            assert q_map[lot12_0.name]["status"] == "QUEUED" and lot12_0.is_dir()
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"): tool.stop_active_batch(lot_query="999")

            # 3. Third-party worker isolation + idempotent ABORTED reconciliation (exact lot106.0 / lot107.0 scenario)
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot106_0 = tool.plan_batch("001", lot_override=106, auto_start=False, materialize=True)
                lot107_0 = tool.plan_batch("002", lot_override=107, auto_start=False, materialize=True)
            tool.mutate_queue_row(lot106_0.name, updates={"status": "ABORTED", "started_at": "2026-11-27 20:12:20", "ended_at": "2026-11-27 20:19:26", "duration_s": 426.0, "pid": 0, "exit_code": -15})
            tool.write_state_parquet_atomic(lot106_0, [{"seq": "01", "source_id": "156", "slug": "alignement_polyfill", "status": "RUNNING_RUN", "started_at": "2026-11-27 20:12:21", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0}])
            p_w107 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True); spawned_procs.append(p_w107)
            (sim_root / "data/batches/batch_active.pid").write_text(f"{p_w107.pid}\n", encoding="utf-8")
            tool.mutate_queue_row(lot107_0.name, updates={"status": "RUNNING", "started_at": "2026-11-27 20:30:00", "pid": p_w107.pid})
            assert tool.stop_active_batch(lot_query="106") is None
            assert p_w107.poll() is None and (sim_root / "data/batches/batch_active.pid").read_text(encoding="utf-8").strip() == str(p_w107.pid)
            s106 = pq.read_table(lot106_0 / "batch_state.parquet").to_pylist()[0]
            assert s106["status"] == "ABORTED" and s106["ended_at"] == "2026-11-27 20:19:26" and s106["duration_s"] == 425.0 and s106["exit_code"] == -15

            # 4. Real worker SIGTERM anti-deadlock (< 2s graceful exit without SIGKILL) & dual Parquet reconciliation
            p_w107.terminate(); p_w107.wait(timeout=5); (sim_root / "data/batches/batch_active.pid").unlink(missing_ok=True)
            tool.mutate_queue_row(lot107_0.name, updates={"status": "DONE", "pid": 0})
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot15_0 = tool.plan_batch("001", lot_override=15, auto_start=False, materialize=True)
            ready_flag = lot15_0 / "ready.flag"
            (lot15_0 / "run_batch.sh").write_text(f"#!/usr/bin/env bash\npython3 {(repo_root / 'tools/batch_scheduler.py').as_posix()} update-state --batch-dir \"{lot15_0.as_posix()}\" --seq 01 --status RUNNING_RUN\ntouch \"{ready_flag.as_posix()}\"\nsleep 30\n", encoding="utf-8")
            os.chmod(lot15_0 / "run_batch.sh", 0o755)
            w_env = _isolated_batch_env(sim_root, ignore_live_worker=False)
            subprocess.run(["git", "init", "-q"], cwd=str(sim_root), check=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=str(sim_root), check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=str(sim_root), check=True)
            (sim_root / ".gitignore").write_text("data/\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(sim_root), check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(sim_root), check=True)
            w_proc = subprocess.Popen([sys.executable, (repo_root / "tools/batch_scheduler.py").as_posix(), "worker", "--start-id", lot15_0.name], cwd=str(sim_root), env=w_env, start_new_session=True); spawned_procs.append(w_proc)
            t0 = time.monotonic()
            while not ready_flag.is_file() and time.monotonic() - t0 < 8.0: time.sleep(0.05)
            assert ready_flag.is_file()
            t_stop = time.monotonic()
            stopped_15 = tool.stop_active_batch()
            rc_w = w_proc.wait(timeout=5)
            assert stopped_15 == w_proc.pid and (time.monotonic() - t_stop) < 2.0 and rc_w in (0, 130)
            q15 = {r["batch_id"]: r for r in tool.read_queue_rows()}[lot15_0.name]
            s15 = pq.read_table(lot15_0 / "batch_state.parquet").to_pylist()[0]
            assert q15["status"] == "ABORTED" and q15["exit_code"] == -15 and s15["status"] == "ABORTED" and s15["exit_code"] == -15

            # 5. Cascade cancel_batch("20.0") to QUEUED descendants + all-or-nothing rejection on lot21.0=DONE + lot21.1=QUEUED
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot20_0 = tool.plan_batch("001", lot_override=20, auto_start=False, materialize=True)
                lot20_1 = tool.plan_batch("002", auto_start=False, spawn_depth=1, parent_batch_id=lot20_0.name, materialize=True)
                lot20_2 = tool.plan_batch("001", auto_start=False, spawn_depth=1, parent_batch_id=lot20_0.name, materialize=True)
                lot21_0 = tool.plan_batch("001", lot_override=21, auto_start=False, materialize=True)
                lot21_1 = tool.plan_batch("002", auto_start=False, spawn_depth=1, parent_batch_id=lot21_0.name, materialize=True)
            can20 = tool.cancel_batch("20.0")
            assert can20["count"] == 3 and not lot20_0.exists() and not lot20_1.exists() and not lot20_2.exists()
            tool.mutate_queue_row(lot21_0.name, updates={"status": "DONE"})
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*only QUEUED"): tool.cancel_batch("21")
            assert lot21_1.is_dir()

            # 6. is_owner_worker guard in archive_batches, update_batch_status & delete_batch
            p_w30 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True); spawned_procs.append(p_w30)
            (sim_root / "data/batches/batch_active.pid").write_text(f"{p_w30.pid}\n", encoding="utf-8")
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot30_0 = tool.plan_batch("001", lot_override=30, auto_start=False, materialize=True)
                lot31_0 = tool.plan_batch("002", lot_override=31, auto_start=False, materialize=True)
            tool.mutate_queue_row(lot30_0.name, updates={"status": "ABORTED", "pid": 0})
            tool.update_step_state(lot30_0, "01", "RUNNING_RUN")
            tool.mutate_queue_row(lot31_0.name, updates={"status": "FAILED", "pid": p_w30.pid})
            tool.update_step_state(lot31_0, "01", "RUNNING_RUN")
            assert tool.archive_batches("30", dry_run=True)["batch_ids"] == [lot30_0.name]
            assert tool.update_batch_status("30", "FAILED")["status"] == "FAILED"
            assert tool.delete_batch("30")["batch_id"] == lot30_0.name
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*RUNNING_INV/RUNNING_RUN"): tool.archive_batches("31", dry_run=True)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*RUNNING_INV/RUNNING_RUN"): tool.update_batch_status("31", "DONE")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*RUNNING_INV/RUNNING_RUN"): tool.delete_batch("31")

            # 7. CLI batch_main(["stop", "--lot", ...]) & make -n batch-stop / lot=106 / id=106.0
            with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
                assert batch_main(["stop", "--lot", "106"]) == 0
            iso_env = _isolated_batch_env(sim_root)
            r_def = subprocess.run(["make", "-n", "batch-stop"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            r_lot = subprocess.run(["make", "-n", "batch-stop", "lot=106"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            r_id = subprocess.run(["make", "-n", "batch-stop", "id=106.0"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            assert 'TARGET=""' in r_def.stdout and "batch_scheduler.py stop" in r_def.stdout
            assert 'TARGET="106"' in r_lot.stdout and 'batch_scheduler.py stop --lot "$TARGET"' in r_lot.stdout
            assert 'TARGET="106.0"' in r_id.stdout and 'batch_scheduler.py stop --lot "$TARGET"' in r_id.stdout
            # 8. Real 3-PGID cascade (PGID1 worker -> PGID2 run_batch.sh -> PGID3 detached child ignoring SIGTERM): 0 orphan
            p_w30.terminate(); p_w30.wait(timeout=5); (sim_root / "data/batches/batch_active.pid").unlink(missing_ok=True)
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot40_0 = tool.plan_batch("001", lot_override=40, auto_start=False, materialize=True)
            pgid2_f, pgid3_f, spawner_py = lot40_0 / "pgid2.pid", lot40_0 / "pgid3.pid", lot40_0 / "spawn_pgid3.py"
            spawner_py.write_text(f"import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'import os, pathlib, signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)', {str(pgid3_f)!r}], start_new_session=True).wait()\n", encoding="utf-8")
            (lot40_0 / "run_batch.sh").write_text(f"#!/usr/bin/env bash\necho $$ > \"{pgid2_f.as_posix()}\"\npython3 \"{spawner_py.as_posix()}\"\nsleep 30\n", encoding="utf-8")
            os.chmod(lot40_0 / "run_batch.sh", 0o755)
            w_proc40 = subprocess.Popen([sys.executable, (repo_root / "tools/batch_scheduler.py").as_posix(), "worker", "--start-id", lot40_0.name], cwd=str(sim_root), env=w_env, start_new_session=True); spawned_procs.append(w_proc40)
            t40 = time.monotonic()
            while (not pgid2_f.is_file() or not pgid3_f.is_file()) and time.monotonic() - t40 < 8.0: time.sleep(0.05)
            assert pgid2_f.is_file() and pgid3_f.is_file()
            p2_id, p3_id = int(pgid2_f.read_text(encoding="utf-8").strip()), int(pgid3_f.read_text(encoding="utf-8").strip())
            assert tool.stop_active_batch() == w_proc40.pid
            w_proc40.wait(timeout=5); time.sleep(0.1)
            for dead_pid in (w_proc40.pid, p2_id, p3_id):
                with pytest.raises(ProcessLookupError, match=r"No such process"): os.kill(dead_pid, 0)
            # 9. Non-SIGTERM crash reconciliation: target_status="FAILED" preserves PENDING + run_worker_loop cleans batch.pid
            b_crash = sim_root / "data/batches/ISO_20261127_120000_lot41.0"; b_crash.mkdir(parents=True)
            tool.write_state_parquet_atomic(b_crash, [
                {"seq": "01", "source_id": "001", "slug": "done_s", "status": "DONE", "started_at": "2026-11-27 12:00:00", "ended_at": "2026-11-27 12:01:00", "duration_s": 60.0, "commit_sha": "aaa", "exit_code": 0},
                {"seq": "02", "source_id": "002", "slug": "inv_s", "status": "RUNNING_INV", "started_at": "2026-11-27 12:01:00", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                {"seq": "03", "source_id": "003", "slug": "run_s", "status": "RUNNING_RUN", "started_at": "2026-11-27 12:02:00", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                {"seq": "04", "source_id": "004", "slug": "pend_s", "status": "PENDING", "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                {"seq": "05", "source_id": "005", "slug": "fail_s", "status": "FAILED", "started_at": "2026-11-27 12:03:00", "ended_at": "2026-11-27 12:04:00", "duration_s": 60.0, "commit_sha": "", "exit_code": 1},
                {"seq": "06", "source_id": "006", "slug": "ab_s", "status": "ABORTED", "started_at": "2026-11-27 12:04:00", "ended_at": "2026-11-27 12:05:00", "duration_s": 60.0, "commit_sha": "", "exit_code": -15},
            ])
            assert tool.reconcile_aborted_batch_state(b_crash, ended_at="2026-11-27 12:03:00", exit_code=137, target_status="FAILED") == 2
            sc = {r["seq"]: r for r in pq.read_table(b_crash / "batch_state.parquet").to_pylist()}
            assert sc["02"]["status"] == "FAILED" and sc["02"]["exit_code"] == 137 and sc["02"]["duration_s"] == 120.0
            assert sc["03"]["status"] == "FAILED" and sc["03"]["exit_code"] == 137 and sc["03"]["duration_s"] == 60.0
            assert sc["04"]["status"] == "PENDING" and sc["01"]["status"] == "DONE" and sc["05"]["status"] == "FAILED" and sc["06"]["status"] == "ABORTED"
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"): tool.reconcile_aborted_batch_state(b_crash, target_status="INVALID")
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
                lot42_0 = tool.plan_batch("001,002", lot_override=42, auto_start=False, materialize=True)
            (lot42_0 / "run_batch.sh").write_text(f"#!/usr/bin/env bash\necho $$ > \"{ (lot42_0 / 'batch.pid').as_posix() }\"\npython3 {(repo_root / 'tools/batch_scheduler.py').as_posix()} update-state --batch-dir \"{lot42_0.as_posix()}\" --seq 01 --status RUNNING_RUN\nexit 137\n", encoding="utf-8")
            os.chmod(lot42_0 / "run_batch.sh", 0o755)
            assert tool.run_worker_loop(start_batch_id=lot42_0.name) == 137
            q42 = {r["batch_id"]: r for r in tool.read_queue_rows()}[lot42_0.name]
            s42 = {r["seq"]: r for r in pq.read_table(lot42_0 / "batch_state.parquet").to_pylist()}
            assert q42["status"] == "FAILED" and q42["exit_code"] == 137 and not (lot42_0 / "batch.pid").exists()
            assert s42["01"]["status"] == "FAILED" and s42["01"]["exit_code"] == 137 and s42["02"]["status"] == "PENDING"
        finally:
            for p in spawned_procs:
                if p.poll() is None:
                    try: p.terminate(); p.wait(timeout=3)
                    except OSError: pass
