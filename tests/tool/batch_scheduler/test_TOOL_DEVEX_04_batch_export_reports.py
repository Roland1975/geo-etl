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
from tools.batch_scheduler import BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main


class TestToolDevex04BatchExportReports(BaseGeoETLTest):
    """[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates make batch-export-reports [N] and BatchReportsMixin."""

    def test_TOOL_DEVEX_04_batch_export_reports(self) -> None:
        sim_root = self.tmp_path / "export_reports_repo"
        batches_dir = sim_root / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        tool = BatchSchedulerTool(root_dir=sim_root)

        # 1. Fail-Fast on window < 1 + clean behavior on empty queue
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\].*window must be >= 1"):
            tool.export_batch_reports(window=0)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\].*window must be >= 1"):
            tool.export_batch_reports(window=-2)

        empty_res = tool.export_batch_reports(window=1)
        assert empty_res["lots_count"] == 0 and empty_res["missions_total"] == 0
        assert empty_res["reports_found"] == 0 and empty_res["reports_missing"] == 0
        assert empty_res["output_path"] == "tmp/batch_reports_last_1.txt"
        empty_txt = (sim_root / "tmp/batch_reports_last_1.txt").read_text(encoding="utf-8")
        assert "⚪ [BATCH STATUS] Batch worker IDLE | Queue: 0 lot(s) (0 QUEUED)" in empty_txt
        assert "⚪ [BATCH STATUS] No batch found in data/batches/ISO_*_lot*." in empty_txt

        # 2. Populate 4 chronological lots:
        #    lot1 (outside N=3 window), lot2 (2 missions: final_report.md + fallback audit_report.md),
        #    lot3 (2 missions: DONE with final_report.md + FAILED without report),
        #    lot4 (1 mission: RUNNING_INV without report)
        lot_specs: List[Dict[str, Any]] = [
            {
                "batch_id": "ISO_20261120_080000_lot1", "lot": 1, "status": "DONE", "queued_at": "2026-11-20 08:00:00",
                "started_at": "2026-11-20 08:00:05", "ended_at": "2026-11-20 08:10:05", "duration_s": 600.0, "exit_code": 0,
                "steps": [
                    {"seq": "01", "source_id": "01", "slug": "old_lot_mission", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-20 08:00:05", "ended_at": "2026-11-20 08:10:05", "duration_s": 600.0, "commit_sha": "111aaaa", "exit_code": 0},
                ],
                "reports": {"01__01_old_lot_mission": ("final_report.md", "# LOT1 OLD REPORT")},
            },
            {
                "batch_id": "ISO_20261121_090000_lot2", "lot": 2, "status": "DONE", "queued_at": "2026-11-21 09:00:00",
                "started_at": "2026-11-21 09:00:10", "ended_at": "2026-11-21 09:20:10", "duration_s": 1200.0, "exit_code": 0,
                "steps": [
                    {"seq": "01", "source_id": "10", "slug": "alpha_task", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-21 09:00:10", "ended_at": "2026-11-21 09:10:10", "duration_s": 600.0, "commit_sha": "222aaaa", "exit_code": 0},
                    {"seq": "02", "source_id": "11", "slug": "beta_fallback", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-21 09:10:10", "ended_at": "2026-11-21 09:20:10", "duration_s": 600.0, "commit_sha": "222bbbb", "exit_code": 0},
                ],
                "reports": {
                    "01__10_alpha_task": ("final_report.md", "# LOT2 SEQ01 FINAL REPORT"),
                    "02__11_beta_fallback": ("audit_report.md", "# LOT2 SEQ02 FALLBACK AUDIT REPORT"),
                },
            },
            {
                "batch_id": "ISO_20261122_100000_lot3", "lot": 3, "status": "FAILED", "queued_at": "2026-11-22 10:00:00",
                "started_at": "2026-11-22 10:00:10", "ended_at": "2026-11-22 10:15:10", "duration_s": 900.0, "exit_code": 2,
                "steps": [
                    {"seq": "01", "source_id": "12", "slug": "gamma_ok", "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-22 10:00:10", "ended_at": "2026-11-22 10:10:10", "duration_s": 600.0, "commit_sha": "333aaaa", "exit_code": 0},
                    {"seq": "02", "source_id": "13", "slug": "delta_fail", "status": "FAILED", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-22 10:10:10", "ended_at": "2026-11-22 10:15:10", "duration_s": 300.0, "commit_sha": "", "exit_code": 2},
                ],
                "reports": {"01__12_gamma_ok": ("final_report.md", "# LOT3 SEQ01 FINAL REPORT")},
            },
            {
                "batch_id": "ISO_20261123_110000_lot4", "lot": 4, "status": "RUNNING", "queued_at": "2026-11-23 11:00:00",
                "started_at": "2026-11-23 11:00:05", "ended_at": "", "duration_s": 0.0, "exit_code": 0,
                "steps": [
                    {"seq": "01", "source_id": "98", "slug": "epsilon_running", "status": "RUNNING_INV", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-11-23 11:00:05", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0},
                ],
                "reports": {},
            },
        ]

        q_rows: List[Dict[str, Any]] = []
        for spec in lot_specs:
            bdir = batches_dir / spec["batch_id"]
            bdir.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pylist(spec["steps"], schema=BATCH_STATE_SCHEMA), bdir / "batch_state.parquet", compression="ZSTD")
            plan_missions = [{"seq": s["seq"], "source_id": s["source_id"], "slug": s["slug"], "step_dir": f"{s['seq']}__{s['source_id']}_{s['slug']}"} for s in spec["steps"]]
            (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"batch_id": spec["batch_id"], "lot": spec["lot"], "missions": plan_missions}, sort_keys=False), encoding="utf-8")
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

        # 3. Default N=1 via CLI -> tmp/batch_reports_last_1.txt (only lot4)
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports"]) == 0
        out1 = sim_root / "tmp/batch_reports_last_1.txt"
        assert out1.is_file()
        txt1 = out1.read_text(encoding="utf-8")
        assert "[BATCH STATUS]" in txt1 and "ISO_20261123_110000_lot4" in txt1
        assert "📋 [BATCH DETAIL] ISO_20261123_110000_lot4" in txt1
        assert "ISO_20261122_100000_lot3" not in txt1
        assert "[LOT: lot4 | ISO_20261123_110000_lot4] | [SEQ 01 | OM 98 | epsilon_running]" in txt1
        assert "[RAPPORT INDISPONIBLE — STATUS: RUNNING_INV]" in txt1

        # 4. Window N=3 via CLI positional ("3") and negative ("-3") + strict chronological order & idempotent overwrite
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports", "3"]) == 0
        out3 = sim_root / "tmp/batch_reports_last_3.txt"
        txt3 = out3.read_text(encoding="utf-8")
        assert "ISO_20261120_080000_lot1" not in txt3 and "# LOT1 OLD REPORT" not in txt3
        assert "LOT" in txt3 and "BATCH_ID" in txt3 and "INV_MODEL" in txt3 and "RUN_MODEL" in txt3
        assert txt3.count("📋 [BATCH DETAIL] ") == 3
        assert ("=" * 80) in txt3
        ordered_markers = [
            "[LOT: lot2 | ISO_20261121_090000_lot2] | [SEQ 01 | OM 10 | alpha_task]",
            "STATUS: DONE | DURATION: 600.00s | COMMIT: 222aaaa | EXIT: 0",
            "# LOT2 SEQ01 FINAL REPORT",
            "[LOT: lot2 | ISO_20261121_090000_lot2] | [SEQ 02 | OM 11 | beta_fallback]",
            "# LOT2 SEQ02 FALLBACK AUDIT REPORT",
            "[LOT: lot3 | ISO_20261122_100000_lot3] | [SEQ 01 | OM 12 | gamma_ok]",
            "# LOT3 SEQ01 FINAL REPORT",
            "[LOT: lot3 | ISO_20261122_100000_lot3] | [SEQ 02 | OM 13 | delta_fail]",
            "STATUS: FAILED | DURATION: 300.00s | COMMIT: N/A | EXIT: 2",
            "[RAPPORT INDISPONIBLE — STATUS: FAILED]",
            "[LOT: lot4 | ISO_20261123_110000_lot4] | [SEQ 01 | OM 98 | epsilon_running]",
            "[RAPPORT INDISPONIBLE — STATUS: RUNNING_INV]",
        ]
        positions = [txt3.index(m) for m in ordered_markers]
        assert positions == sorted(positions)

        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports", "-3"]) == 0
        assert out3.read_text(encoding="utf-8") == txt3
        assert [p.name for p in (sim_root / "tmp").glob("batch_reports_last_3*")] == ["batch_reports_last_3.txt"]

        # 5. Custom --output path
        custom_rel = "tmp/custom_export.txt"
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["export-reports", "--last", "2", "--output", custom_rel]) == 0
        custom_txt = (sim_root / custom_rel).read_text(encoding="utf-8")
        assert "ISO_20261122_100000_lot3" in custom_txt and "ISO_20261123_110000_lot4" in custom_txt and "ISO_20261121_090000_lot2" not in custom_txt

        # 6. Makefile dry-run CLI surface & make help verification
        repo_root = Path(__file__).resolve().parents[3]
        r_def = subprocess.run(["make", "-n", "batch-export-reports"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        r_pos = subprocess.run(["make", "-n", "batch-export-reports", "5"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        r_n5 = subprocess.run(["make", "-n", "batch-export-reports", "n=5"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        r_neg = subprocess.run(["make", "-n", "batch-export-reports", "--", "-5"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        r_out = subprocess.run(["make", "-n", "batch-export-reports", "n=2", "out=tmp/custom.txt"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        r_help = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "batch_scheduler.py export-reports" in r_def.stdout
        assert "batch_scheduler.py export-reports" in r_pos.stdout and "5" in r_pos.stdout
        assert "batch_scheduler.py export-reports" in r_n5.stdout and '--last "5"' in r_n5.stdout
        assert "batch_scheduler.py export-reports" in r_neg.stdout and "-5" in r_neg.stdout
        assert '--last "2"' in r_out.stdout and '--output "tmp/custom.txt"' in r_out.stdout
        assert "make batch-export-reports [N]" in r_help.stdout
