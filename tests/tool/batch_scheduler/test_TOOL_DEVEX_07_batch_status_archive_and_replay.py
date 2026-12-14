# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_status_archive_and_replay.py

import os
from datetime import datetime
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from core.utils.utils_logging_cli import BRUSSELS_TZ
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main


class TestToolDevex07BatchStatusArchiveAndReplay(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates ARCHIVED lifecycle, multi-lot targeting, DURATION_M & batch_plan_command.txt replay."""

    def test_TOOL_DEVEX_07_batch_status_archive_and_replay(self, capsys: pytest.CaptureFixture[str]) -> None:
        sim_root = self.tmp_path / "ergo_repo"
        for sub in ("docs/v1.62", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text(
            "# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        for mid, slug in (("001", "alpha"), ("002", "beta"), ("003", "gamma")):
            (sim_root / f"docs/missions/{mid}_{slug}.md").write_text(render_canonical_om(f"docs/missions/{mid}_{slug}.md", mid, title=slug), encoding="utf-8")
        r1 = sim_root / "data/runs/ISO_20261124T090000_2026-10-21.0_uccle_churchill_uccle_churchill"
        r2 = sim_root / "data/runs/ISO_20261124T100000_2026-10-21.0_brussels_brussels"
        r1.mkdir(); r2.mkdir()

        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")

        # 1. plan_batch immediately writes batch_plan_command.txt and persists batch_path & launch_command
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d48 = tool.plan_batch("001", lot_override=48, auto_start=False, materialize=True)
            d49 = tool.plan_batch("001,002", lot_override=49, inv_model="neon-xhigh", run_model="argon-medium", runs_str=f"{r1.name},{r2.name}", effort="xhigh", auto_start=False, materialize=True)
            d50 = tool.plan_batch("003", lot_override=50, auto_start=False, materialize=True)
            d51 = tool.plan_batch("002", lot_override=51, auto_start=False, materialize=True)

        expected_48 = 'make batch-plan ids="001" inv_model="gemini-4-neon-high" run_model="gemini-4-neon-medium"'
        expected_49 = f'make batch-plan ids="001,002" inv_model="gemini-4-neon-xhigh" run_model="gemini-4-argon-medium" runs="{r1.name},{r2.name}" effort="xhigh"'
        assert (d48 / "batch_plan_command.txt").read_text(encoding="utf-8") == expected_48 + "\n"
        assert (d49 / "batch_plan_command.txt").read_text(encoding="utf-8") == expected_49 + "\n"
        p48 = yaml.safe_load((d48 / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert d48.name.endswith("_lot48.0") and p48["launch_command"] == expected_48 and p48["lot_minor"] == 0 and p48["parent_lot"] == 0 and p48["build_id"] == "b1-lot48.0"
        assert p48["om_type"] == "om-write" and p48["missions"][0]["om_type"] == "om-write"

        q_tbl = pq.read_table(sim_root / "data/batches/batch_queue.parquet")
        assert q_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(q_tbl.schema) == 29
        st_tbl = pq.read_table(d48 / "batch_state.parquet")
        assert st_tbl.schema.equals(BATCH_STATE_SCHEMA) and len(st_tbl.schema) == 13
        q_map = {r["lot"]: r for r in q_tbl.to_pylist()}
        assert q_map[48]["batch_path"] == f"data/batches/{d48.name}" and q_map[48]["launch_command"] == expected_48 and q_map[48]["build_id"] == "b1-lot48.0" and q_map[48]["commit_sha"] == ""
        assert q_map[49]["launch_command"] == expected_49

        # Populate durations (2784.0s -> 46.40m) and reports for lots 48, 49, 50
        for bdir, lot_n, dur_s, rep_txt in ((d48, 48, 2784.0, "# REP 48"), (d49, 49, 1200.0, "# REP 49"), (d50, 50, 600.0, "# REP 50")):
            s_rows = pq.read_table(bdir / "batch_state.parquet").to_pylist()
            for sr in s_rows:
                sr["status"], sr["duration_s"], sr["exit_code"] = "DONE", dur_s, 0
                (bdir / f"{sr['seq']}__{sr['source_id']}_{sr['slug']}" / "final_report.md").write_text(rep_txt + "\n", encoding="utf-8")
            tool.write_state_parquet_atomic(bdir, s_rows)
            tool.mutate_queue_row(bdir.name, updates={"status": "DONE", "duration_s": dur_s, "exit_code": 0})

        # 2. All-or-nothing Fail-Fast rejection when any targeted lot is RUNNING
        tool.mutate_queue_row(d50.name, updates={"status": "RUNNING", "pid": os.getpid()})
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Cannot update active batch"):
            tool.update_batch_status("48,50", "ARCHIVED")
        assert d48.is_dir() and not (sim_root / "data/batches/_archive" / d48.name).exists()
        tool.mutate_queue_row(d50.name, updates={"status": "DONE", "pid": 0})

        # 3. Multi-lot ARCHIVED move to data/batches/_archive/ + Parquet sync + monotonic numbering + bootstrap + resume reject
        upd_arch = tool.update_batch_status("48,49", "ARCHIVED")
        assert upd_arch["count"] == 2 and upd_arch["status"] == "ARCHIVED"
        arch_48 = sim_root / "data/batches/_archive" / d48.name
        arch_49 = sim_root / "data/batches/_archive" / d49.name
        assert not d48.exists() and arch_48.is_dir() and (arch_48 / "batch_plan_command.txt").is_file()
        assert not d49.exists() and arch_49.is_dir() and (arch_49 / "batch_plan_command.txt").is_file()
        q_by_lot = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_by_lot[48]["status"] == "ARCHIVED" and q_by_lot[48]["batch_path"] == f"data/batches/_archive/{d48.name}"
        assert pq.read_table(arch_48 / "batch_state.parquet").to_pylist()[0]["batch_path"] == f"data/batches/_archive/{d48.name}"
        assert tool.detect_next_lot_number() == 52
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*ARCHIVED"):
            tool.resume_batch("lot48", bg=False)

        # Verify bootstrap_queue_from_batches detects archived lots under data/batches/_archive/
        boot_by_lot = {r["lot"]: r for r in tool.bootstrap_queue_from_batches()}
        assert boot_by_lot[48]["status"] == "ARCHIVED" and boot_by_lot[48]["batch_path"] == f"data/batches/_archive/{d48.name}"
        assert boot_by_lot[48]["launch_command"] == expected_48

        # 4. Multi-suffix targeting (l48,ot49,50) in render_batch_status & export_batch_reports with DURATION_M
        st_multi = tool.render_batch_status(lot_query="l48,ot49,50")
        assert "DURATION_M" in st_multi and "DURATION_S" not in st_multi and "46.40" in st_multi
        assert st_multi.count("📋 [BATCH DETAIL] ") == 3
        assert d48.name in st_multi and d49.name in st_multi and d50.name in st_multi and d51.name not in st_multi
        assert tool.resolve_batch_log_path("48") == arch_48 / "batch_master.log"

        exp_res = tool.export_batch_reports(lot_query="48,49,50")
        assert exp_res["lots_count"] == 3 and exp_res["output_path"] == "tmp/batch_reports_lots_48.0_49.0_50.0.txt"
        exp_txt = (sim_root / exp_res["output_path"]).read_text(encoding="utf-8")
        assert "DURATION_M" in exp_txt and "DURATION_S" not in exp_txt and "46.40" in exp_txt and "DURATION: 46.40m" in exp_txt
        assert "# REP 48" in exp_txt and "# REP 49" in exp_txt and "# REP 50" in exp_txt

        # Verify default render_batch_status() displays up to 10 lots
        st_def = tool.render_batch_status()
        assert "DURATION_M" in st_def and "lot48.0" in st_def and "lot51.0" in st_def and "Queue: 1 QUEUED" in st_def and "lot(s)" not in st_def
        assert [c.strip() for c in next(ln for ln in st_def.splitlines() if ln.startswith("| RANK ")).strip("|").split("|")][:4] == ["RANK", "LOT", "BATCH_ID", "TYPE"]
        assert [c.strip() for c in next(ln for ln in st_def.splitlines() if ln.startswith("| SEQ ")).strip("|").split("|")][:4] == ["SEQ", "ID", "SLUG", "TYPE"]

        # 5. Reversible unarchive (ARCHIVED -> DONE)
        unarch_49 = tool.update_batch_status("lot49", "DONE")
        assert unarch_49["old_status"] == "ARCHIVED" and unarch_49["status"] == "DONE"
        assert unarch_49["batch_path"] == f"data/batches/{d49.name}" and d49.is_dir() and not arch_49.exists()

        # 6. Replay command on cancel_batch, delete_batch (archived lot) & legacy lot without batch_plan_command.txt
        capsys.readouterr(); can_51 = tool.cancel_batch("51"); out_can = capsys.readouterr().out
        assert can_51["replay_command"] == 'make batch-plan ids="002" inv_model="gemini-4-neon-high" run_model="gemini-4-neon-medium"' and f"🔁 [REPLAY COMMAND] {can_51['replay_command']}" in out_can
        capsys.readouterr(); del_48 = tool.delete_batch("48"); out_del48 = capsys.readouterr().out
        assert not arch_48.exists() and del_48["replay_command"] == expected_48 and f"🔁 [REPLAY COMMAND] {expected_48}" in out_del48

        # Legacy lot without batch_plan_command.txt and without launch_command -> deterministic reconstruction
        (d50 / "batch_plan_command.txt").unlink(); tool.mutate_queue_row(d50.name, updates={"launch_command": ""})
        s50 = pq.read_table(d50 / "batch_state.parquet").to_pylist()
        for r in s50: r["launch_command"] = ""
        tool.write_state_parquet_atomic(d50, s50); capsys.readouterr(); del_50 = tool.delete_batch("50"); out_del50 = capsys.readouterr().out
        expected_50 = 'make batch-plan ids="003" inv_model="gemini-4-neon-high" run_model="gemini-4-neon-medium"'
        assert del_50["replay_command"] == expected_50 and f"🔁 [REPLAY COMMAND] {expected_50}" in out_del50

        # 7. CLI status --lot and legacy 14/16/19/21/22/24-column batch_queue.parquet backward compatibility
        jit5 = ("enqueued_paths", "enqueued_sha256", "materialized", "parent_report", "parent_seq")
        for drop_cols in (
            ("batch_path", "launch_command", "spawn_depth", "fail_fast_lot", "parent_batch_id", "lot_minor", "parent_lot", "queue_rank", "commit_sha", "build_id", *jit5),
            ("spawn_depth", "fail_fast_lot", "parent_batch_id", "lot_minor", "parent_lot", "queue_rank", "commit_sha", "build_id", *jit5),
            ("lot_minor", "parent_lot", "queue_rank", "commit_sha", "build_id", *jit5),
            ("queue_rank", "commit_sha", "build_id", *jit5),
            ("commit_sha", "build_id", *jit5),
            jit5,
        ):
            leg_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in drop_cols])
            q_cur = [{k: v for k, v in r.items() if k not in drop_cols} for r in tool.read_queue_rows()]
            pq.write_table(pa.Table.from_pylist(q_cur, schema=leg_schema), sim_root / "data/batches/batch_queue.parquet", compression="ZSTD")
            compat = tool.read_queue_rows()
            assert all(r["spawn_depth"] == 0 and r["fail_fast_lot"] is True and r["parent_batch_id"] == "" and r["lot_minor"] == 0 and r["parent_lot"] == 0 and r["queue_rank"] == float((idx + 1) * 100) and r["commit_sha"] == "" and r["build_id"] == f"b{idx + 1}-lot{r['lot']}.{r['lot_minor']}" and r["materialized"] is True and r["enqueued_paths"] == "" and r["enqueued_sha256"] == "" and r["parent_report"] == "" and r["parent_seq"] == "" and "batch_path" in r and "launch_command" in r for idx, r in enumerate(compat))
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["status", "--lot", "49"]) == 0

        # 8. Open-ended lot=<N>, selector, ranges, Depth-First ordering, Fail-Fast rejections & parity across status/export/update/delete
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d52 = tool.plan_batch("001", lot_override=52, auto_start=False, materialize=True)
            d53 = tool.plan_batch("002", lot_override=53, auto_start=False, materialize=True)
            d54 = tool.plan_batch("003", lot_override=54, auto_start=False, spawn_depth=1, parent_batch_id=d49.name, materialize=True)
        for bdir, txt in ((d52, "# REP 52"), (d53, "# REP 53"), (d54, "# REP 54")):
            (bdir / f"01__{pq.read_table(bdir / 'batch_state.parquet').to_pylist()[0]['source_id']}_{pq.read_table(bdir / 'batch_state.parquet').to_pylist()[0]['slug']}" / "final_report.md").write_text(txt + "\n", encoding="utf-8")
        # Depth-First order: 49 -> 54 (child of 49) -> 51 -> 52 -> 53
        assert [r["lot"] for r in tool.resolve_batch_targets("49,")] == [49, 54, 51, 52, 53]
        assert [r["lot"] for r in tool.resolve_batch_targets("lot49,")] == [49, 54, 51, 52, 53]
        assert [r["lot"] for r in tool.resolve_batch_targets("_lot49,")] == [49, 54, 51, 52, 53]
        assert [r["lot"] for r in tool.resolve_batch_targets("01,")] == [49, 54, 51, 52, 53]
        assert [r["lot"] for r in tool.resolve_batch_targets("49-51,53,")] == [49, 51, 54, 53]
        assert [r["lot"] for r in tool.resolve_batch_targets("53,52,")] == [53, 54, 52]
        for bad_sel in ("0,", "lot0,", "-5,", "abc,", "abc49,", "9999,", ",", "49,,", "48-49,", "50-48", "0-50", "1,,2", ",49"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                tool.resolve_batch_targets(bad_sel)
        st_open = tool.render_batch_status(lot_query="52,")
        assert d52.name in st_open and d53.name in st_open and d54.name in st_open and d49.name not in st_open
        exp_open = tool.export_batch_reports(lot_query="52,")
        assert exp_open["lots_count"] == 3 and "# REP 52" in (sim_root / exp_open["output_path"]).read_text(encoding="utf-8")
        upd_open = tool.update_batch_status("52,", "DONE")
        assert upd_open["count"] == 3 and all({r["lot"]: r["status"] for r in tool.read_queue_rows()}[i] == "DONE" for i in (52, 53, 54))
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["status", "--lot", "52,"]) == 0
        del_open = tool.delete_batch("53,")
        assert del_open["count"] == 2 and not d53.exists() and not d54.exists() and d52.is_dir()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d49_1 = tool.plan_batch("001", auto_start=False, spawn_depth=1, parent_batch_id=d49.name, materialize=True)
        p49_1 = yaml.safe_load((d49_1 / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert d49_1.name.endswith("_lot49.1") and p49_1["lot_minor"] == 1 and p49_1["parent_lot"] == 49
        st_fam = tool.render_batch_status(lot_query="49")
        assert "lot49.0" in st_fam and "lot49.1" in st_fam
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Single batch target"):
            tool.resolve_batch_target("49")
        assert tool.resolve_batch_target("49.1")["batch_id"] == d49_1.name

        # 9. Brussels CET/CEST timestamps (plan/update_step/cancel/stop) & resolve_om_type 5-level fallback + mixed lot
        cest_dt = datetime(2026, 7, 15, 14, 30, 0, tzinfo=BRUSSELS_TZ)
        (sim_root / "docs/missions/004_plan_m.md").write_text(render_canonical_om("docs/missions/004_plan_m.md", "004", mode="READ_ONLY_PLAN", title="plan_m"), encoding="utf-8")
        (sim_root / "docs/missions/005_read_m.md").write_text(render_canonical_om("docs/missions/005_read_m.md", "005", mode="READ_ONLY", title="read_m"), encoding="utf-8")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.batch_scheduler.now_brussels", return_value=cest_dt), patch("tools.mixins.batch_scheduler.mixin_batch_control.now_brussels", return_value=cest_dt):
            d55 = tool.plan_batch("004,005", lot_override=55, auto_start=False, materialize=True)
            assert d55.name == "ISO_20260715_143000_lot55.0" and tool.resolve_om_type(d55) == "om-plan,om-read"
            capsys.readouterr(); tool.update_step_state(d55, "01", "RUNNING_INV"); upd_out = capsys.readouterr().out
            assert [c.strip() for c in next(ln for ln in upd_out.splitlines() if ln.startswith("| SEQ ")).strip("|").split("|")][:4] == ["SEQ", "ID", "SLUG", "TYPE"] and "om-plan" in upd_out and "om-read" in upd_out
            assert pq.read_table(d55 / "batch_state.parquet").to_pylist()[0]["started_at"] == "2026-07-15 14:30:00" and tool.cancel_batch("55")["ended_at"] == "2026-07-15 14:30:00"
            assert tool.resolve_om_type(d55, row={"mission_ids": "004,005", "commit_sha": ""}) == "om-plan,om-read"
            tool.mutate_queue_row(d52.name, updates={"status": "RUNNING", "started_at": "2026-07-15 14:20:00"}); tool.stop_active_batch(lot_query="52")
            assert next(r for r in tool.read_queue_rows() if r["batch_id"] == d52.name)["ended_at"] == "2026-07-15 14:30:00"
        fb_dir = sim_root / "data/batches/ISO_20260715_143000_lot99.0"; (fb_dir / "01__099_fb").mkdir(parents=True, exist_ok=True)
        (fb_dir / "01__099_fb/prompt_initio.txt").write_text("<!-- MODE: READ_ONLY_PLAN -->\n", encoding="utf-8")
        assert tool.resolve_om_type(fb_dir) == "om-plan"
        (fb_dir / "01__099_fb/prompt_initio.txt").unlink()
        assert tool.resolve_om_type(fb_dir, row={"commit_sha": "READ_ONLY"}) == "om-read" and tool.resolve_om_type(fb_dir, row={"commit_sha": ""}) == "om-write"
