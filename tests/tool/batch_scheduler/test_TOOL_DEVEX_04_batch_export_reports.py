# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_batch_export_reports.py

import subprocess
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.batch_scheduler import BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main


class TestToolDevex04BatchExportReports(BaseGeoETLTest):
    """[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates make batch-export-reports [lot=...] and BatchReportsMixin."""

    def test_TOOL_DEVEX_04_batch_export_reports(self) -> None:
        sim_root = self.tmp_path / "export_reports_repo"
        batches_dir = sim_root / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        tool = BatchSchedulerTool(root_dir=sim_root)

        # 1. Clean behavior on empty queue & Fail-Fast on unknown lot_query
        empty_res = tool.export_batch_reports()
        assert empty_res["lots_count"] == 0 and empty_res["missions_total"] == 0
        assert empty_res["reports_found"] == 0 and empty_res["reports_missing"] == 0
        assert empty_res["output_path"] == "tmp/batch_reports_last_1.txt"
        empty_txt = (sim_root / "tmp/batch_reports_last_1.txt").read_text(encoding="utf-8")
        assert "⚪ [BATCH STATUS] Batch worker IDLE | Queue: 0 QUEUED" in empty_txt and "lot(s)" not in empty_txt
        assert "⚪ [BATCH STATUS] No batch found in data/batches/ISO_*_lot*." in empty_txt
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*matched 0"):
            tool.export_batch_reports(lot_query="999")

        # 2. Populate 4 chronological lots:
        #    lot1 (DONE), lot2 (DONE, 2 missions: final_report.md + fallback audit_report.md),
        #    lot3 (FAILED, 2 missions: DONE + FAILED without report -> last finished lot),
        #    lot4 (RUNNING, 1 mission: RUNNING_INV without report)
        lot_specs: List[Dict[str, Any]] = [
            {
                "batch_id": "ISO_20261120_080000_lot1", "lot": 1, "status": "DONE", "queued_at": "2026-11-20 08:00:00",
                "started_at": "2026-11-20 08:00:05", "ended_at": "2026-11-20 08:10:05", "duration_s": 600.0, "exit_code": 0,
                "steps": [
                    {"seq": "01", "source_id": "001", "slug": "old_lot_mission", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-20 08:00:05", "ended_at": "2026-11-20 08:10:05", "duration_s": 600.0, "commit_sha": "111aaaa", "exit_code": 0},
                ],
                "reports": {"01__001_old_lot_mission": ("final_report.md", "# LOT1 OLD REPORT")},
            },
            {
                "batch_id": "ISO_20261121_090000_lot2", "lot": 2, "status": "DONE", "queued_at": "2026-11-21 09:00:00",
                "started_at": "2026-11-21 09:00:10", "ended_at": "2026-11-21 09:20:10", "duration_s": 1200.0, "exit_code": 0,
                "steps": [
                    {"seq": "01", "source_id": "010", "slug": "alpha_task", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-21 09:00:10", "ended_at": "2026-11-21 09:10:10", "duration_s": 600.0, "commit_sha": "222aaaa", "exit_code": 0},
                    {"seq": "02", "source_id": "011", "slug": "beta_fallback", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-21 09:10:10", "ended_at": "2026-11-21 09:20:10", "duration_s": 600.0, "commit_sha": "222bbbb", "exit_code": 0},
                ],
                "reports": {
                    "01__010_alpha_task": ("final_report.md", "# LOT2 SEQ01 FINAL REPORT"),
                    "02__011_beta_fallback": ("audit_report.md", "# LOT2 SEQ02 FALLBACK AUDIT REPORT"),
                },
            },
            {
                "batch_id": "ISO_20261122_100000_lot3", "lot": 3, "status": "FAILED", "queued_at": "2026-11-22 10:00:00",
                "started_at": "2026-11-22 10:00:10", "ended_at": "2026-11-22 10:15:10", "duration_s": 900.0, "exit_code": 2,
                "steps": [
                    {"seq": "01", "source_id": "012", "slug": "gamma_ok", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-22 10:00:10", "ended_at": "2026-11-22 10:10:10", "duration_s": 600.0, "commit_sha": "333aaaa", "exit_code": 0},
                    {"seq": "02", "source_id": "013", "slug": "delta_fail", "status": "FAILED", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-22 10:10:10", "ended_at": "2026-11-22 10:15:10", "duration_s": 300.0, "commit_sha": "", "exit_code": 2},
                ],
                "reports": {"01__012_gamma_ok": ("final_report.md", "# LOT3 SEQ01 FINAL REPORT")},
            },
            {
                "batch_id": "ISO_20261123_110000_lot4", "lot": 4, "status": "RUNNING", "queued_at": "2026-11-23 11:00:00",
                "started_at": "2026-11-23 11:00:05", "ended_at": "", "duration_s": 0.0, "exit_code": 0,
                "steps": [
                    {"seq": "01", "source_id": "098", "slug": "epsilon_running", "status": "RUNNING_INV", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-23 11:00:05", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                ],
                "reports": {},
            },
        ]

        q_rows: List[Dict[str, Any]] = []
        for spec in lot_specs:
            bdir = batches_dir / spec["batch_id"]
            bdir.mkdir(parents=True, exist_ok=True)
            steps_norm = [{**s, "batch_path": f"data/batches/{spec['batch_id']}", "launch_command": ""} for s in spec["steps"]]
            pq.write_table(pa.Table.from_pylist(steps_norm, schema=BATCH_STATE_SCHEMA), bdir / "batch_state.parquet", compression="ZSTD")
            plan_missions = [{"seq": s["seq"], "source_id": s["source_id"], "slug": s["slug"], "om_type": ("om-plan" if (spec["lot"] == 1 or (spec["lot"] == 2 and s["seq"] == "01")) else ("om-read" if spec["lot"] == 2 else "om-write")), "step_dir": f"{s['seq']}__{s['source_id']}_{s['slug']}"} for s in spec["steps"]]
            lot_om_type = ",".join(dict.fromkeys(m["om_type"] for m in plan_missions))
            (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"batch_id": spec["batch_id"], "lot": spec["lot"], "om_type": lot_om_type, "missions": plan_missions}, sort_keys=False), encoding="utf-8")
            for step_name, (fname, body) in spec["reports"].items():
                sdir = bdir / step_name
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / fname).write_text(body + "\n", encoding="utf-8")
            q_rows.append({
                "batch_id": spec["batch_id"], "lot": spec["lot"], "status": spec["status"],
                "missions_count": len(spec["steps"]), "mission_ids": ",".join(s["source_id"] for s in spec["steps"]),
                "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium",
                "queued_at": spec["queued_at"], "started_at": spec["started_at"], "ended_at": spec["ended_at"],
                "duration_s": spec["duration_s"], "pid": 0, "exit_code": spec["exit_code"], "error_reason": "",
            })
        tool.write_queue_parquet_atomic(q_rows)

        # 3. Default via CLI -> last finished lot (lot3 FAILED, skipping lot4 RUNNING) -> tmp/batch_reports_last_1.txt
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports"]) == 0
        out1 = sim_root / "tmp/batch_reports_last_1.txt"
        assert out1.is_file()
        txt1 = out1.read_text(encoding="utf-8")
        assert "[BATCH STATUS]" in txt1 and "Queue: 0 QUEUED" in txt1 and "lot(s)" not in txt1 and "ISO_20261122_100000_lot3" in txt1 and "lot3.0" in txt1
        assert "| RANK | LOT" in txt1 and "| TYPE" in txt1 and "| SEQ" in txt1 and "om-write" in txt1
        assert "DURATION_M" in txt1 and "DURATION_S" not in txt1 and "15.00" in txt1
        assert "📋 [BATCH DETAIL] ISO_20261122_100000_lot3" in txt1
        assert "ISO_20261123_110000_lot4" not in txt1
        assert "# LOT3 SEQ01 FINAL REPORT" in txt1 and "[RAPPORT INDISPONIBLE — STATUS: FAILED]" in txt1

        # 4. Multi-lot --lot "4,2,3" -> chronological order, global 1-based RANK (2,3,4) & tmp/batch_reports_lots_2.0_3.0_4.0.txt
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports", "--lot", "4,2,3"]) == 0
        out_multi = sim_root / "tmp/batch_reports_lots_2.0_3.0_4.0.txt"
        txt3 = out_multi.read_text(encoding="utf-8")
        assert "ISO_20261120_080000_lot1" not in txt3 and "# LOT1 OLD REPORT" not in txt3
        assert "| RANK | LOT" in txt3 and "BATCH_ID" in txt3 and "TYPE" in txt3 and "DURATION_M" in txt3 and "DURATION_S" not in txt3
        hdr_lot = next(ln for ln in txt3.splitlines() if ln.startswith("| RANK "))
        hdr_det = next(ln for ln in txt3.splitlines() if ln.startswith("| SEQ "))
        assert [c.strip() for c in hdr_lot.strip("|").split("|")][:4] == ["RANK", "LOT", "BATCH_ID", "TYPE"]
        assert [c.strip() for c in hdr_det.strip("|").split("|")][:4] == ["SEQ", "ID", "SLUG", "TYPE"]
        assert "om-plan,om-read" in txt3 and "om-plan" in txt3 and "om-read" in txt3 and "om-write" in txt3
        rank_lines = {ln.split("|")[2].strip(): ln.split("|")[1].strip() for ln in txt3.splitlines() if "| lot" in ln}
        assert rank_lines == {"lot2.0": "2", "lot3.0": "3", "lot4.0": "4"}
        assert txt3.count("📋 [BATCH DETAIL] ") == 3 and ("=" * 80) in txt3
        ordered_markers = [
            "[LOT: lot2.0 | ISO_20261121_090000_lot2] | [SEQ 01 | OM 010 | alpha_task]",
            "STATUS: DONE | DURATION: 10.00m | COMMIT: 222aaaa | EXIT: 0",
            "# LOT2 SEQ01 FINAL REPORT",
            "[LOT: lot2.0 | ISO_20261121_090000_lot2] | [SEQ 02 | OM 011 | beta_fallback]",
            "# LOT2 SEQ02 FALLBACK AUDIT REPORT",
            "[LOT: lot3.0 | ISO_20261122_100000_lot3] | [SEQ 01 | OM 012 | gamma_ok]",
            "# LOT3 SEQ01 FINAL REPORT",
            "[LOT: lot3.0 | ISO_20261122_100000_lot3] | [SEQ 02 | OM 013 | delta_fail]",
            "STATUS: FAILED | DURATION: 5.00m | COMMIT: N/A | EXIT: 2",
            "[RAPPORT INDISPONIBLE — STATUS: FAILED]",
            "[LOT: lot4.0 | ISO_20261123_110000_lot4] | [SEQ 01 | OM 098 | epsilon_running]",
            "[RAPPORT INDISPONIBLE — STATUS: RUNNING_INV]",
        ]
        positions = [txt3.index(m) for m in ordered_markers]
        assert positions == sorted(positions)
        assert [p.name for p in (sim_root / "tmp").glob("batch_reports_lots_2.0_3.0_4.0*")] == ["batch_reports_lots_2.0_3.0_4.0.txt"]

        # 4b. 1-to-N family export (lot3.0, lot3.1, lot3.2 inserted out of order -> sorted 3.0 -> 3.1 -> 3.2)
        for minor, bid, q_at, sid, rep_body in (
            (2, "ISO_20261122_103000_lot3.2", "2026-11-22 10:30:00", "015", "# LOT3.2 CHILD REPORT"),
            (1, "ISO_20261122_102000_lot3.1", "2026-11-22 10:20:00", "014", "# LOT3.1 CHILD REPORT"),
        ):
            sub_d = batches_dir / bid
            (sub_d / f"01__{sid}_sub_{minor}").mkdir(parents=True, exist_ok=True)
            (sub_d / f"01__{sid}_sub_{minor}/final_report.md").write_text(rep_body + "\n", encoding="utf-8")
            pq.write_table(pa.Table.from_pylist([{"seq": "01", "source_id": sid, "slug": f"sub_{minor}", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": q_at, "ended_at": q_at, "duration_s": 60.0, "commit_sha": f"33{minor}aaaa", "exit_code": 0, "batch_path": f"data/batches/{bid}", "launch_command": ""}], schema=BATCH_STATE_SCHEMA), sub_d / "batch_state.parquet", compression="ZSTD")
            q_rows.append({"batch_id": bid, "lot": 3, "lot_minor": minor, "parent_lot": 3, "spawn_depth": 1, "parent_batch_id": "ISO_20261122_100000_lot3", "status": "DONE", "missions_count": 1, "mission_ids": sid, "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": q_at, "started_at": q_at, "ended_at": q_at, "duration_s": 60.0, "pid": 0, "exit_code": 0, "error_reason": ""})
        tool.write_queue_parquet_atomic(q_rows)
        fam_res = tool.export_batch_reports(lot_query="3")
        assert fam_res["output_path"] == "tmp/batch_reports_lots_3.0_3.1_3.2.txt"
        fam_txt = (sim_root / fam_res["output_path"]).read_text(encoding="utf-8")
        fam_pos = [fam_txt.index(m) for m in ("[LOT: lot3.0 | ISO_20261122_100000_lot3]", "[LOT: lot3.1 | ISO_20261122_102000_lot3.1]", "[LOT: lot3.2 | ISO_20261122_103000_lot3.2]")]
        assert fam_pos == sorted(fam_pos) and "# LOT3.1 CHILD REPORT" in fam_txt and "# LOT3.2 CHILD REPORT" in fam_txt

        # 4c. Parity with render_batch_status() on physically shuffled Parquet with inverted queue_rank
        q_pq = batches_dir / "batch_queue.parquet"
        raw_q = pq.read_table(q_pq).to_pylist()
        rank_map = {"ISO_20261123_110000_lot4": 10.0, "ISO_20261121_090000_lot2": 20.0, "ISO_20261122_100000_lot3": 30.0, "ISO_20261122_102000_lot3.1": 40.0, "ISO_20261122_103000_lot3.2": 50.0, "ISO_20261120_080000_lot1": 60.0}
        for r in raw_q: r["queue_rank"] = rank_map[r["batch_id"]]
        pq.write_table(pa.Table.from_pylist(list(reversed(raw_q)), schema=pq.read_table(q_pq).schema), q_pq, compression="ZSTD")
        st_par = tool.render_batch_status(lot_query="1,2,4")
        exp_par = tool.export_batch_reports(lot_query="1,2,4", output_path="tmp/parity_rank.txt")
        par_txt = (sim_root / exp_par["output_path"]).read_text(encoding="utf-8")
        st_ranks = [(ln.split("|")[1].strip(), ln.split("|")[2].strip()) for ln in st_par.splitlines() if "| lot" in ln]
        ex_ranks = [(ln.split("|")[1].strip(), ln.split("|")[2].strip()) for ln in par_txt.splitlines() if "| lot" in ln]
        assert st_ranks == ex_ranks == [("1", "lot4.0"), ("2", "lot2.0"), ("6", "lot1.0")]
        det_pos = [par_txt.index(f"📋 [BATCH DETAIL] {b}") for b in ("ISO_20261123_110000_lot4", "ISO_20261121_090000_lot2", "ISO_20261120_080000_lot1")]
        ban_pos = [par_txt.index(f"[LOT: {lbl} |") for lbl in ("lot4.0", "lot2.0", "lot1.0")]
        assert det_pos == sorted(det_pos) and ban_pos == sorted(ban_pos)

        # 5. Custom --output path
        custom_rel = "tmp/custom_export.txt"
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports", "--lot", "3,4", "--output", custom_rel]) == 0
        custom_txt = (sim_root / custom_rel).read_text(encoding="utf-8")
        assert "ISO_20261122_100000_lot3" in custom_txt and "ISO_20261123_110000_lot4" in custom_txt and "ISO_20261121_090000_lot2" not in custom_txt

        # 6. Makefile dry-run CLI surface & make help verification
        repo_root = Path(__file__).resolve().parents[3]
        iso_env = _isolated_batch_env(sim_root)
        r_def = subprocess.run(["make", "-n", "batch-export-reports"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_lot = subprocess.run(["make", "-n", "batch-export-reports", "lot=2,3"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_out = subprocess.run(["make", "-n", "batch-export-reports", "lot=2,3", "out=tmp/custom.txt"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_help = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "batch_scheduler.py export-reports" in r_def.stdout and "--last" not in r_def.stdout and "--lot" not in r_def.stdout
        assert '--lot "2,3"' in r_lot.stdout
        assert '--lot "2,3"' in r_out.stdout and '--output "tmp/custom.txt"' in r_out.stdout
        assert "make batch-export-reports" in r_help.stdout and "DURATION_M" in r_help.stdout
