# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_archive_and_3digit_om.py

import gzip, json, os, subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.batch_scheduler import (
    BATCH_QUEUE_SCHEMA,
    BATCH_STATE_SCHEMA,
    DEFAULT_AGY_INV_MODEL,
    DEFAULT_AGY_RUN_MODEL,
    BatchSchedulerTool,
    main as batch_main,
)


class TestToolDevex07BatchArchiveAnd3DigitOm(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates make batch-archive (multi-status, dry-run, strict docs/missions/ immutability) & 3-digit OM migration."""

    def test_TOOL_DEVEX_07_batch_archive_and_3digit_om(self, capsys: pytest.CaptureFixture[str]) -> None:
        sim_root = self.tmp_path / "archive_3d_repo"
        for sub in ("docs/v1.62", "docs/prompts", "docs/missions", "data/batches"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text(
            "# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        tool = BatchSchedulerTool(root_dir=sim_root)

        # 1. parse_lot_selection valid syntaxes & Fail-Fast rejections
        assert tool.parse_lot_selection("1-5") == [1, 2, 3, 4, 5]
        assert tool.parse_lot_selection("10,12,15-17") == [10, 12, 15, 16, 17]
        assert tool.parse_lot_selection("lot01-lot03") == [1, 2, 3]
        assert tool.parse_lot_selection("_lot1-_lot2, lot4, 2") == [1, 2, 4]
        for bad_q in ("", "  ", "0", "-1", "5-2", "1-2-3", "lot0", "abc", "1,,2"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                tool.parse_lot_selection(bad_q)

        # 2. 3-digit resolve_mission_queue accepting 1..999 CLI tokens ("1,94,100" -> 001, 094, 100)
        expected_missions = {fn: render_canonical_om(f"docs/missions/{fn}", fn[:3], title=fn[4:-3]) for fn in ("001_alpha_one.md", "094_beta_ninetyfour.md", "100_gamma_hundred.md")}
        for fn, content in expected_missions.items():
            (sim_root / "docs/missions" / fn).write_text(content, encoding="utf-8")
        q3 = tool.resolve_mission_queue("1,94,100")
        assert [(s, sid, slg) for s, sid, slg, _ in q3] == [
            ("01", "001", "alpha_one"),
            ("02", "094", "beta_ninetyfour"),
            ("03", "100", "gamma_hundred"),
        ]
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            lot1_dir = tool.plan_batch("1,94,100", lot_override=1, auto_start=False, materialize=True)
            lot2_dir = tool.plan_batch("94", lot_override=2, auto_start=False, materialize=True)
            lot3_dir = tool.plan_batch("100", lot_override=3, auto_start=False, materialize=True)
            lot4_dir = tool.plan_batch("1", lot_override=4, auto_start=False, materialize=True)
            lot5_dir = tool.plan_batch("94", lot_override=5, auto_start=False, materialize=True)
            lot6_dir = tool.plan_batch("100", lot_override=6, auto_start=False, materialize=True)
        assert (lot1_dir / "01__001_alpha_one").is_dir() and (lot1_dir / "02__094_beta_ninetyfour").is_dir() and (lot1_dir / "03__100_gamma_hundred").is_dir()

        # Assign diverse non-active statuses to lots 1..5, and RUNNING + live PID to lot 6
        tool.mutate_queue_row(lot1_dir.name, updates={"status": "DONE"})
        tool.mutate_queue_row(lot2_dir.name, updates={"status": "FAILED", "exit_code": 1})
        tool.mutate_queue_row(lot3_dir.name, updates={"status": "ABORTED", "exit_code": 130})
        tool.mutate_queue_row(lot4_dir.name, updates={"status": "QUEUED"})
        tool.mutate_queue_row(lot5_dir.name, updates={"status": "CANCELLED"})
        tool.mutate_queue_row(lot6_dir.name, updates={"status": "RUNNING", "pid": os.getpid()})
        (lot6_dir / "batch.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")

        # 3. All-or-nothing Fail-Fast when selection includes RUNNING / live PID lot (zero partial moves)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Cannot archive"):
            tool.archive_batches("1-6", dry_run=False)
        assert lot1_dir.is_dir() and not (sim_root / "data/batches/_archive").exists()

        # Populate realistic raw/thinking/report files on lot1 to verify atomic *_raw.log.gz compression
        l1_step = lot1_dir / "01__001_alpha_one"
        raw_payload = ("ANSI_TUI_REDRAW_LINE " * 200 + "\n") * 80
        (l1_step / "inv_raw.log").write_text(raw_payload, encoding="utf-8")
        (l1_step / "run_raw.log").write_text(raw_payload, encoding="utf-8")
        (l1_step / "run_thinking.log").write_text("KEEP_PLAINTEXT_THINKING\n", encoding="utf-8")
        (l1_step / "final_report.md").write_text("<!-- final_report.md -->\n# KEEP_REPORT\n", encoding="utf-8")

        # 4. dry_run=True produces table + MiB summary with ZERO disk mutations, ZERO compression, and strict docs/missions/ immutability
        capsys.readouterr()
        dry_res = tool.archive_batches("1-5", dry_run=True)
        dry_out = capsys.readouterr().out
        assert dry_res["dry_run"] is True and dry_res["lots_archived"] == [1, 2, 3, 4, 5] and dry_res["lot_labels_archived"] == ["lot1.0", "lot2.0", "lot3.0", "lot4.0", "lot5.0"] and dry_res["compressed_raw_logs"] == 0 and dry_res["saved_mib"] == 0.0
        assert "missions_archived" not in dry_res and "docs/missions/_archive" not in dry_out and "lot1.0" in dry_out
        assert "[DRY-RUN]" in dry_out and "SIZE_MIB" in dry_out and "SAVED_MIB" in dry_out
        assert (l1_step / "inv_raw.log").is_file() and not (l1_step / "inv_raw.log.gz").exists()
        assert not (sim_root / "data/batches/_archive").exists() and not (sim_root / "docs/missions/_archive").exists()
        assert sorted(p.name for p in (sim_root / "docs/missions").iterdir()) == sorted(expected_missions)
        assert all((sim_root / "docs/missions" / fn).read_text(encoding="utf-8") == c for fn, c in expected_missions.items())

        # 5. Real multi-status archive (lots 1-5): archives data/batches/ only, atomically compresses *_raw.log -> *_raw.log.gz, plaintext artifacts intact
        res_arc = tool.archive_batches("1-5", dry_run=False)
        arc_out = capsys.readouterr().out
        assert res_arc["dry_run"] is False and res_arc["lots_archived"] == [1, 2, 3, 4, 5] and res_arc["lot_labels_archived"] == ["lot1.0", "lot2.0", "lot3.0", "lot4.0", "lot5.0"] and res_arc["compressed_raw_logs"] >= 2 and res_arc["saved_mib"] > 0.0
        assert "missions_archived" not in res_arc and "docs/missions/_archive" not in arc_out and "SAVED_MIB" in arc_out and "gzipped" in arc_out and "lot1.0" in arc_out
        for ld in (lot1_dir, lot2_dir, lot3_dir, lot4_dir, lot5_dir):
            assert not ld.exists() and (sim_root / "data/batches/_archive" / ld.name).is_dir()
            assert list((sim_root / "data/batches/_archive" / ld.name).rglob("*_raw.log")) == []
        arch_l1_step = sim_root / "data/batches/_archive" / lot1_dir.name / "01__001_alpha_one"
        for rn in ("inv_raw.log", "run_raw.log"):
            assert not (arch_l1_step / rn).exists() and (arch_l1_step / f"{rn}.gz").is_file()
            with gzip.open(arch_l1_step / f"{rn}.gz", "rt", encoding="utf-8") as gzf:
                assert gzf.read() == raw_payload
        assert (arch_l1_step / "run_thinking.log").read_text(encoding="utf-8") == "KEEP_PLAINTEXT_THINKING\n"
        assert (arch_l1_step / "final_report.md").read_text(encoding="utf-8") == "<!-- final_report.md -->\n# KEEP_REPORT\n"
        assert not (sim_root / "docs/missions/_archive").exists()
        assert sorted(p.name for p in (sim_root / "docs/missions").iterdir()) == sorted(expected_missions)
        assert all((sim_root / "docs/missions" / fn).read_text(encoding="utf-8") == c for fn, c in expected_missions.items())
        q_by_lot = {r["lot"]: r for r in tool.read_queue_rows()}
        assert all(q_by_lot[i]["status"] == "ARCHIVED" and q_by_lot[i]["batch_path"].startswith("data/batches/_archive/") and q_by_lot[i]["build_id"] == f"b{i}-lot{i}.0" for i in range(1, 6))
        assert pq.read_table(sim_root / "data/batches/_archive" / lot1_dir.name / "batch_state.parquet").to_pylist()[0]["batch_path"] == f"data/batches/_archive/{lot1_dir.name}"

        # 6. Archive remaining lot6 (100% lots archived) -> docs/missions/ stays 100% intact, monotone lot counter stays 7
        (lot6_dir / "batch.pid").unlink()
        tool.mutate_queue_row(lot6_dir.name, updates={"status": "DONE", "pid": 0})
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["--archive-lots", "6", "--dry-run"]) == 0
            assert lot6_dir.is_dir()
            assert batch_main(["archive", "--lot", "6"]) == 0
        assert not lot6_dir.exists() and (sim_root / "data/batches/_archive" / lot6_dir.name).is_dir()
        assert not (sim_root / "docs/missions/_archive").exists()
        assert sorted(p.name for p in (sim_root / "docs/missions").iterdir()) == sorted(expected_missions)
        assert all((sim_root / "docs/missions" / fn).read_text(encoding="utf-8") == c for fn, c in expected_missions.items())
        assert tool.detect_next_lot_number() == 7

        # 7. Idempotent 2->3 digit migration + skip_active_lot=True protection
        mig_root = self.tmp_path / "mig_repo"
        (mig_root / "docs/missions").mkdir(parents=True)
        (mig_root / "data/batches").mkdir(parents=True)
        (mig_root / "docs/missions/07_old_audit.md").write_text("# docs/missions/07_old_audit.md\n# M07\n", encoding="utf-8")
        (mig_root / "docs/missions/95_local_om.md").write_text("# docs/missions/95_local_om.md\n# M95\n", encoding="utf-8")
        b_hist = mig_root / "data/batches/ISO_20261124_100000_lot11"
        b_live = mig_root / "data/batches/ISO_20261125_194616_lot61"
        (b_hist / "01__07_old_audit").mkdir(parents=True)
        (b_live / "01__95_local_om").mkdir(parents=True)
        (b_live / "batch.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        (b_hist / "batch_plan.yaml").write_text(yaml.safe_dump({"batch_id": b_hist.name, "lot": 11, "launch_command": 'make batch-plan ids="07"', "missions": [{"seq": "01", "source_id": "07", "slug": "old_audit", "step_dir": "01__07_old_audit", "source_file": "docs/missions/07_old_audit.md", "prompt_file": f"data/batches/{b_hist.name}/01__07_old_audit/prompt_initio.txt", "report_file": f"data/batches/{b_hist.name}/01__07_old_audit/final_report.md"}]}, sort_keys=False), encoding="utf-8")
        (b_hist / "batch_plan_command.txt").write_text('make batch-plan ids="07"\n', encoding="utf-8")
        (b_hist / "run_batch.sh").write_text('#!/usr/bin/env bash\nSTEP_DIR="01__07_old_audit"\n', encoding="utf-8")
        os.chmod(b_hist / "run_batch.sh", 0o755)
        (b_hist / "meta.json").write_text(json.dumps({"source_id": "07", "step": "01__07_old_audit"}), encoding="utf-8")
        pq.write_table(pa.Table.from_pylist([{"seq": "01", "source_id": "07", "slug": "old_audit", "status": "DONE", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "started_at": "", "ended_at": "", "duration_s": 1.0, "commit_sha": "abc", "exit_code": 0, "batch_path": f"data/batches/{b_hist.name}", "launch_command": 'make batch-plan ids="07"'}], schema=BATCH_STATE_SCHEMA), b_hist / "batch_state.parquet", compression="ZSTD")
        pq.write_table(pa.Table.from_pylist([
            {"batch_id": b_hist.name, "lot": 11, "status": "DONE", "missions_count": 1, "mission_ids": "07", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "", "started_at": "", "ended_at": "", "duration_s": 1.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": f"data/batches/{b_hist.name}", "launch_command": 'make batch-plan ids="07"', "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "commit_sha": "abc", "build_id": "b1-lot11.0"},
            {"batch_id": b_live.name, "lot": 61, "status": "RUNNING", "missions_count": 1, "mission_ids": "95", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": os.getpid(), "exit_code": 0, "error_reason": "", "batch_path": f"data/batches/{b_live.name}", "launch_command": 'make batch-plan ids="95"', "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "commit_sha": "", "build_id": "b2-lot61.0"},
        ], schema=BATCH_QUEUE_SCHEMA), mig_root / "data/batches/batch_queue.parquet", compression="ZSTD")
        assert len(pq.read_table(mig_root / "data/batches/batch_queue.parquet").schema) == 29

        mig_tool = BatchSchedulerTool(root_dir=mig_root)
        m1 = mig_tool.migrate_om_ids_to_3_digits(dry_run=False, skip_active_lot=True)
        assert m1 == {"missions_renamed": 2, "step_dirs_renamed": 1, "plans_updated": 1, "state_parquets_updated": 1, "queue_rows_updated": 2, "skipped_active_lots": [b_live.name]}
        assert (mig_root / "docs/missions/007_old_audit.md").read_text(encoding="utf-8").startswith("# docs/missions/007_old_audit.md\n")
        assert (b_hist / "01__007_old_audit").is_dir() and (b_live / "01__95_local_om").is_dir()
        assert os.access(b_hist / "run_batch.sh", os.X_OK) and "01__007_old_audit" in (b_hist / "run_batch.sh").read_text(encoding="utf-8")
        assert json.loads((b_hist / "meta.json").read_text(encoding="utf-8")) == {"source_id": "007", "step": "01__007_old_audit"}
        assert pq.read_table(b_hist / "batch_state.parquet").to_pylist()[0]["source_id"] == "007"
        q_mig_tbl = pq.read_table(mig_root / "data/batches/batch_queue.parquet")
        assert len(q_mig_tbl.schema) == 29 and {r["lot"]: (r["mission_ids"], r["commit_sha"], r["build_id"]) for r in q_mig_tbl.to_pylist()} == {11: ("007", "abc", "b1-lot11.0"), 61: ("095", "", "b2-lot61.0")}

        # Second pass is strictly idempotent (0 changes)
        m2 = mig_tool.migrate_om_ids_to_3_digits(dry_run=False, skip_active_lot=True)
        assert m2 == {"missions_renamed": 0, "step_dirs_renamed": 0, "plans_updated": 0, "state_parquets_updated": 0, "queue_rows_updated": 0, "skipped_active_lots": [b_live.name]}

        # 8. Open-ended lot=<N>, archiving parity + Makefile dry-run CLI surface
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d7, d8, d9, d10 = [tool.plan_batch("1", lot_override=n, auto_start=False, materialize=True) for n in (7, 8, 9, 10)]
        for ld in (d7, d8, d9, d10):
            tool.mutate_queue_row(ld.name, updates={"status": "DONE"})
        assert tool.archive_batches("8,", dry_run=True)["lots_archived"] == [8, 9, 10] and d8.is_dir()
        res_mix = tool.archive_batches("7-7,9,", dry_run=False)
        assert res_mix["lots_archived"] == [7, 9, 10] and not d7.exists() and d8.is_dir() and not d9.exists() and not d10.exists()
        assert tool.archive_batches("8,", dry_run=False)["lots_archived"] == [8] and not d8.exists()
        for bad_open in ("0,", "abc,", "9999,"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                tool.archive_batches(bad_open, dry_run=True)
        repo_root = Path(__file__).resolve().parents[3]
        r_mk = subprocess.run(["make", "-n", "batch-archive", "lot=1-55", "dry_run=1"], cwd=str(repo_root), env=_isolated_batch_env(sim_root), capture_output=True, text=True, check=True)
        assert 'batch_scheduler.py archive --lot "$TARGET" --dry-run' in r_mk.stdout and 'TARGET="1-55"' in r_mk.stdout
        r_mk_open = subprocess.run(["make", "-n", "batch-archive", "lot=91,", "dry_run=1"], cwd=str(repo_root), env=_isolated_batch_env(sim_root), capture_output=True, text=True, check=True)
        assert 'TARGET="91,"' in r_mk_open.stdout and 'batch_scheduler.py archive --lot "$TARGET" --dry-run' in r_mk_open.stdout
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d11_0 = tool.plan_batch("1", lot_override=11, auto_start=False, materialize=True)
            d11_1 = tool.plan_batch("94", auto_start=False, spawn_depth=1, parent_batch_id=d11_0.name, materialize=True)
            d11_2 = tool.plan_batch("100", auto_start=False, spawn_depth=1, parent_batch_id=d11_0.name, materialize=True)
        for ld in (d11_0, d11_1, d11_2):
            tool.mutate_queue_row(ld.name, updates={"status": "DONE"})
        assert tool.archive_batches("11.0", dry_run=False)["lot_labels_archived"] == ["lot11.0"]
        assert tool.archive_batches("11", dry_run=False)["lot_labels_archived"] == ["lot11.1", "lot11.2"]
        untracked_sub = sim_root / "data/batches/ISO_20261127_120000_lot12.1"
        untracked_sub.mkdir(parents=True)
        assert tool.archive_batches("12.1", dry_run=False)["lot_labels_archived"] == ["lot12.1"]
        ign_probe = subprocess.run(
            ["git", "check-ignore", "-v", "--no-index", "--stdin", "-z"],
            cwd=str(repo_root), input="\0".join(["docs/missions/001_generic_probe.md", "docs/missions/049_generic_probe.md", "docs/missions/050_oneshot_probe.md", "docs/missions/094_oneshot_probe.md", "docs/missions/278_oneshot_probe.md"]) + "\0", capture_output=True, text=True, check=False,
        )
        ign_toks = ign_probe.stdout.split("\0")
        assert ign_probe.returncode == 0 and sorted(ign_toks[i + 3] for i in range(0, len(ign_toks) - 3, 4) if ign_toks[i + 3] and not ign_toks[i + 2].startswith("!")) == ["docs/missions/050_oneshot_probe.md", "docs/missions/094_oneshot_probe.md", "docs/missions/278_oneshot_probe.md"]
