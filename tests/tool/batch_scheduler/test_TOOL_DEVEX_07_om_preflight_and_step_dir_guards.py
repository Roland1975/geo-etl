# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_om_preflight_and_step_dir_guards.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates terminal-lot PENDING guards, _NA_ONLY_RE, PTY manifest fence scanner & STEP_DIR export."""

from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
from tools.agy_run import _is_mission_deliverable_ready
from tools.batch_scheduler import BatchSchedulerTool
from tools.om_manager import OmManagerTool


class TestToolDevex07OmPreflightAndStepDirGuards(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Guards OM pre-flight PENDING queue parity, _NA_ONLY_RE, PTY manifest scanner & STEP_DIR export."""

    def test_TOOL_DEVEX_07_om_preflight_and_step_dir_guards(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        sim_root = self.tmp_path / "om_preflight_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        for p_rel in ("docs/prompts/inv.txt", "docs/prompts/run.txt", "docs/prompts/om_write.txt", "meta_prompt.yaml"):
            (sim_root / p_rel).write_text((repo_root / p_rel).read_text(encoding="utf-8"), encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text(
            "# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        om_tool, sched = OmManagerTool(root_dir=sim_root), BatchSchedulerTool(root_dir=sim_root)

        # 1. Queue-absent fallback & batch_queue.parquet status matrix for resolve_from_lot_reports()
        lot_specs = [
            (201, "QUEUED"), (202, "RUNNING"), (203, None), (204, "FAILED"),
            (205, "ABORTED"), (206, "CANCELLED"), (207, "DONE"), (208, "ARCHIVED"),
        ]
        step_by_lot: Dict[int, Path] = {}
        for lot_n, _st in lot_specs:
            sd = sim_root / f"data/batches/ISO_20261212_10000{lot_n - 200}_lot{lot_n}.0/01__400_step_{lot_n}"
            sd.mkdir(parents=True, exist_ok=True)
            step_by_lot[lot_n] = sd
        # Without batch_queue.parquet, active capsule without final_report.md resolves as PENDING
        assert om_tool.resolve_from_lot_reports("204.0")[0]["status"] == "PENDING"

        # Multi-step FAILED lot209: step 01 has final_report.md (DONE), step 02 has none (excluded)
        bid_209 = "ISO_20261212_100009_lot209.0"
        s209_1 = sim_root / f"data/batches/{bid_209}/01__401_step_one"
        s209_2 = sim_root / f"data/batches/{bid_209}/02__402_step_two"
        s209_1.mkdir(parents=True, exist_ok=True)
        s209_2.mkdir(parents=True, exist_ok=True)
        (s209_1 / "final_report.md").write_text("# Step 1 done\n", encoding="utf-8")

        q_base: Dict[str, Any] = {
            "missions_count": 1, "mission_ids": "400", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium",
            "queued_at": "2026-12-12 10:00:00", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "",
        }
        q_rows: List[Dict[str, Any]] = []
        for idx, (lot_n, st) in enumerate(lot_specs, start=1):
            if st is None:
                continue
            bid = step_by_lot[lot_n].parent.name
            q_rows.append({**q_base, "batch_id": bid, "lot": lot_n, "lot_minor": 0, "status": st, "queue_rank": float(idx * 100)})
        q_rows.append({**q_base, "batch_id": bid_209, "lot": 209, "lot_minor": 0, "status": "FAILED", "missions_count": 2, "mission_ids": "401,402", "queue_rank": 900.0})
        sched.write_queue_parquet_atomic(q_rows)

        for ok_lot in (201, 202, 203):
            res_p = om_tool.resolve_from_lot_reports(f"{ok_lot}.0")
            assert len(res_p) == 1 and res_p[0]["status"] == "PENDING"
        for term_lot in (204, 205, 206, 207, 208):
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\]"):
                om_tool.resolve_from_lot_reports(f"{term_lot}.0")
        res_209 = om_tool.resolve_from_lot_reports("209.0")
        assert res_209 == [{"lot": "lot209.0", "batch_id": bid_209, "report_path": f"data/batches/{bid_209}/01__401_step_one/final_report.md", "status": "DONE"}]

        # 2. _NA_ONLY_RE cleaning during assemble_mission_markdown & lint_mission_text parity
        for idx, na_line in enumerate(("- N/A (aucun rapport préalable).", "- N/A (mission générique)"), start=1):
            bp = self.tmp_path / f"body_na_{idx}.md"
            bp.write_text(
                "## Contexte\nTest NA.\n\n## Faits & Mesures\nBaseline ok.\n\n"
                f"## Rapports Sources\n{na_line}\n\n## Objectif & Invariants\nZero drift.\n\n"
                "## Pistes d'Exploration\nCheck mixins.\n\n## Validation\n- `make check-q`\n",
                encoding="utf-8",
            )
            asm = om_tool.assemble_mission_markdown("write", f"na_clean_{idx}", body_path=bp, from_lot="201.0", dryrun=True)
            rs_block = asm["content"].split("## Rapports Sources\n", 1)[1].split("\n\n## ", 1)[0]
            assert "N/A" not in rs_block and step_by_lot[201].parent.name in rs_block

        om_base = render_canonical_om("docs/missions/410_na_guard.md", "410", mode="WRITE_COMMIT", title="NA Guard")
        assert om_tool.lint_mission_text("docs/missions/410_na_guard.md", om_base.replace("- N/A", "- N/A (mission générique récurrente — aucun rapport préalable).")) == []
        missing_rp = f"data/batches/{step_by_lot[204].parent.name}/01__400_step_204/final_report.md"
        multi_issues = om_tool.lint_mission_text("docs/missions/410_na_guard.md", om_base.replace("- N/A", f"- N/A (note).\n- `{missing_rp}`"))
        assert any("missing source report on disk" in m for m in multi_issues)
        comp_issues = om_tool.lint_mission_text("docs/missions/410_na_guard.md", om_base.replace("- N/A", f"- N/A (note) `{missing_rp}` (lot204)"))
        assert any("missing source report on disk" in m for m in comp_issues)

        # 3. OmLinterMixin.lint_mission_text() & BatchSchedulerTool.plan_batch() pre-flight parity
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        for ok_lot in (201, 202, 203):
            rp_ok = f"data/batches/{step_by_lot[ok_lot].parent.name}/01__400_step_{ok_lot}/final_report.md"
            assert om_tool.lint_mission_text("docs/missions/410_na_guard.md", om_base.replace("- N/A", f"- `{rp_ok}`"), preflight=True) == []
        before_dirs = {p.name for p in (sim_root / "data/batches").iterdir()}
        for term_lot, term_st in ((204, "FAILED"), (205, "ABORTED"), (206, "CANCELLED"), (207, "DONE"), (208, "ARCHIVED")):
            rp_bad = f"data/batches/{step_by_lot[term_lot].parent.name}/01__400_step_{term_lot}/final_report.md"
            bad_txt = om_base.replace("- N/A", f"- `{rp_bad}`")
            iss = om_tool.lint_mission_text("docs/missions/410_na_guard.md", bad_txt, preflight=True)
            assert any(f"missing source report on disk: '{rp_bad}' (terminal batch status: {term_st})" in m for m in iss)
            mf = sim_root / f"docs/missions/{420 + term_lot - 204}_term_{term_st.lower()}.md"
            mf.write_text(bad_txt.replace("docs/missions/410_na_guard.md", mf.relative_to(sim_root).as_posix()).replace("Mission 410", f"Mission {420 + term_lot - 204}"), encoding="utf-8")
            with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*terminal batch status"):
                sched.plan_batch(str(420 + term_lot - 204), auto_start=False)
        assert {p.name for p in (sim_root / "data/batches").iterdir()} == before_dirs
        # Once final_report.md physically exists on a terminal lot, lint & plan_batch succeed
        (step_by_lot[204] / "final_report.md").write_text("# Present on FAILED lot\n", encoding="utf-8")
        assert om_tool.lint_mission_text("docs/missions/410_na_guard.md", om_base.replace("- N/A", f"- `{missing_rp}`"), preflight=True) == []

        # 4. AgyPromptContractMixin._is_mission_deliverable_ready() line/fence scanner (MODE: READ_ONLY_PLAN)
        cap = sim_root / "data/batches/ISO_20261212_110000_lot210.0/01__430_ro_plan"
        cap.mkdir(parents=True, exist_ok=True)
        d_p, p_p, r_p, l_p = cap / "draft.md", cap / "prompt_initio.txt", cap / "final_report.md", cap / "run_thinking.log"
        d_p.write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        p_p.write_text("# prompt\n", encoding="utf-8")
        l_p.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        s_mk, e_mk = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->", "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
        bad_reports = [
            f"Prose inline mention {s_mk} and {e_mk}.\n",
            f"```markdown\n{s_mk}\nmode: WRITE_COMMIT\n{e_mk}\n```\n",
            f"````markdown\n{s_mk}\n```yaml\nmode: WRITE_COMMIT\n```\n{e_mk}\n````\n",
            f"~~~\n{s_mk}\nmode: WRITE_COMMIT\n{e_mk}\n~~~\n",
            f"# Unclosed\n{s_mk}\nmode: WRITE_COMMIT\n",
            f"# Nested\n{s_mk}\n{s_mk}\nmode: WRITE_COMMIT\n{e_mk}\n",
            f"# Empty\n{s_mk}\n   \n\t\n{e_mk}\n",
            f"# Multi\n{s_mk}\nmode: WRITE_COMMIT\n{e_mk}\n{s_mk}\nmode: WRITE_COMMIT\n{e_mk}\n",
        ]
        for body in bad_reports:
            r_p.write_text(body, encoding="utf-8")
            assert _is_mission_deliverable_ready("run", "ro_plan", sim_root, "ssot", l_p, 0.0, prompt_initio_path=p_p, report_path=r_p) is False
        ok_reports = [
            f"# Report\n{s_mk}\nmode: WRITE_COMMIT\n{e_mk}\n",
            f"Mention {s_mk}..{e_mk} in prose.\n````md\n{s_mk}\n```yaml\nmode: WRITE_COMMIT\n```\n{e_mk}\n````\n{s_mk}\n```yaml\nmode: WRITE_COMMIT\nmissions: []\n```\n{e_mk}\n",
        ]
        for body in ok_reports:
            r_p.write_text(body, encoding="utf-8")
            assert _is_mission_deliverable_ready("run", "ro_plan", sim_root, "ssot", l_p, 0.0, prompt_initio_path=p_p, report_path=r_p) is True

        # 5. BatchRunsMixin.render_run_batch_script(): bash -n, export STEP_DIR & real subshell inheritance
        b_dir = sim_root / "data/batches/ISO_20261212_120000_lot211.0"
        b_dir.mkdir(parents=True, exist_ok=True)
        m_demo = sim_root / "docs/missions/431_step_dir_demo.md"
        m_demo.write_text(render_canonical_om("docs/missions/431_step_dir_demo.md", "431", title="Step Dir Demo"), encoding="utf-8")
        sh_path = sched.render_run_batch_script(b_dir, "ssot", [("01", "431", "step_dir_demo", m_demo)])
        subprocess.run(["bash", "-n", sh_path.as_posix()], check=True)
        sh_txt = sh_path.read_text(encoding="utf-8")
        assert 'export STEP_DIR="${BATCH_DIR}/$1__$2_$3"' in sh_txt
        assert re.search(r"\blocal\b[^\n;]*\bSTEP_DIR=", sh_txt) is None
        probe_line = next(ln.strip() for ln in sh_txt.splitlines() if 'export STEP_DIR="${BATCH_DIR}/$1__$2_$3"' in ln)
        bash_probe = f'set -euo pipefail; BATCH_DIR="data/batches/{b_dir.name}"; f() {{ {probe_line}; python3 -c "import os; print(os.environ[\'STEP_DIR\'])"; }}; f "01" "431" "step_dir_demo"'
        proc_env = subprocess.run(["bash", "-c", bash_probe], capture_output=True, text=True, check=True)
        assert proc_env.stdout.strip() == f"data/batches/{b_dir.name}/01__431_step_dir_demo"
