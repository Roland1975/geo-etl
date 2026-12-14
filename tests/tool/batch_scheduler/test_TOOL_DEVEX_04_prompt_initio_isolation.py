# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_prompt_initio_isolation.py

import hashlib, subprocess, sys, time
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.agy_run import (
    _is_mission_deliverable_ready,
    build_arg_parser,
    build_consolidated_prompt,
    detect_latest_version,
    has_custom_mission_brief,
    prepare_isolated_prompt_initio,
    run_pty_session,
)
from tools.batch_scheduler import BatchSchedulerTool


class TestToolDevex04PromptInitioIsolation(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates strict immutability of docs/ssot/prompt_initio.txt (and legacy docs/v*) and capsule isolation."""

    def test_TOOL_DEVEX_04_prompt_initio_capsule_isolation(self) -> None:
        sim_root = self.tmp_path / "iso_prompt_repo"
        for sub in ("docs/v1.60", "docs/prompts", "docs/missions", "data/batches"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text(
            "INV V={VERSION}|OM={OM_SLUG}|PF={PROMPT_FILE}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8"
        )
        (sim_root / "docs/prompts/run.txt").write_text(
            "RUN V={VERSION}|OM={OM_SLUG}|PF={PROMPT_FILE}|RF={REPORT_FILE}|LOG={LOG_FILE}", encoding="utf-8"
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        draft_p = sim_root / "docs/missions/095_isolate_prompt.md"
        draft_p.write_text("# Mission 095 draft\n", encoding="utf-8")
        tpl_p = sim_root / "docs/v1.60/prompt_initio.txt"
        tpl_p.write_text(
            "# docs/v1.60/prompt_initio.txt\nSTATIC_HEADER\n"
            ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\nSTALE_TEMPLATE_RESIDUAL\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\nSTATIC_FOOTER\n",
            encoding="utf-8",
        )
        orig_sha = hashlib.sha256(tpl_p.read_bytes()).hexdigest()

        # 1. prepare_isolated_prompt_initio purges the capsule copy while leaving template byte-for-byte untouched
        capsule_prompt = sim_root / "data/batches/ISO_20261123_000001_lot1/01__095_isolate_prompt/prompt_initio.txt"
        out_p = prepare_isolated_prompt_initio(tpl_p, capsule_prompt)
        assert out_p == capsule_prompt and capsule_prompt.is_file()
        assert "STATIC_HEADER" in capsule_prompt.read_text(encoding="utf-8") and "STATIC_FOOTER" in capsule_prompt.read_text(encoding="utf-8")
        assert "STALE_TEMPLATE_RESIDUAL" not in capsule_prompt.read_text(encoding="utf-8")
        assert has_custom_mission_brief(capsule_prompt) is False
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 2. BatchSchedulerTool.plan_batch snapshots isolated prompt_initio.txt without touching template
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        tool = BatchSchedulerTool(root_dir=sim_root)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            batch_dir = tool.plan_batch("095", auto_start=False, materialize=True)
        step_prompt = batch_dir / "01__095_isolate_prompt/prompt_initio.txt"
        assert step_prompt.is_file() and has_custom_mission_brief(step_prompt) is False
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 3. Fail-Fast guardrails against writing/binding docs/v*/prompt_initio.txt, tmp/ paths, or missing mandatory args
        step_dir = batch_dir / "01__095_isolate_prompt"
        c_inv_log, c_inv_raw = step_dir / "inv_thinking.log", step_dir / "inv_raw.log"
        c_run_log, c_run_raw, c_report = step_dir / "run_thinking.log", step_dir / "run_raw.log", step_dir / "final_report.md"
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(tpl_p, tpl_p)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(tpl_p, sim_root / "docs/v1.99/prompt_initio.txt")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(tpl_p, sim_root / "docs/ssot/prompt_initio.txt")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(tpl_p, sim_root / "tmp/agy_logs/prompt_initio_x.txt")
        for m_mode in ("inv", "run"):
            for bad_pf in (None, "docs/v1.60/prompt_initio.txt", "docs/ssot/prompt_initio.txt", "tmp/agy_logs/prompt_initio_x.txt"):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                    build_consolidated_prompt(m_mode, "1.60", "om_test", "data/batches/x/l.log", draft_file=draft_p if m_mode == "inv" else None, prompts_dir=sim_root / "docs/prompts", prompt_file_rel=bad_pf)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                build_consolidated_prompt(m_mode, "1.60", "om_test", "data/batches/x/l.log", draft_file=draft_p if m_mode == "inv" else None, prompts_dir=sim_root / "docs/prompts", prompt_file_rel="data/batches/x/prompt_initio.txt", report_file_rel="tmp/audit_report_om_test.md")
            for bad_kw in (
                {"prompt_file": None, "log_file": c_inv_log, "raw_log_file": c_inv_raw},
                {"prompt_file": step_prompt, "log_file": None, "raw_log_file": c_inv_raw},
                {"prompt_file": step_prompt, "log_file": c_inv_log, "raw_log_file": None},
                {"prompt_file": Path("docs/v1.60/prompt_initio.txt"), "log_file": c_inv_log, "raw_log_file": c_inv_raw},
                {"prompt_file": Path("docs/ssot/prompt_initio.txt"), "log_file": c_inv_log, "raw_log_file": c_inv_raw},
                {"prompt_file": Path("tmp/agy_logs/prompt_initio_x.txt"), "log_file": c_inv_log, "raw_log_file": c_inv_raw},
                {"prompt_file": step_prompt, "log_file": Path("tmp/agy_logs/l.log"), "raw_log_file": c_inv_raw},
                {"prompt_file": step_prompt, "log_file": c_inv_log, "raw_log_file": c_inv_raw, "report_file": Path("tmp/audit_report_om.md")},
            ):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                    run_pty_session(m_mode, "om_test", draft_file=draft_p if m_mode == "inv" else None, root_dir=sim_root, agy_cmd=[sys.executable, "-c", "pass"], **bad_kw)  # type: ignore[arg-type]
        for bad_argv in (["run", "--om", "x", "--log-file", "a", "--raw-log-file", "b"], ["run", "--om", "x", "--prompt-file", "p", "--raw-log-file", "b"], ["run", "--om", "x", "--prompt-file", "p", "--log-file", "a"]):
            with pytest.raises(SystemExit) as exc_info:
                build_arg_parser().parse_args(bad_argv)
            assert exc_info.value.code == 2
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 4. PTY inv/run with explicit capsule paths; sim_root/tmp contains exclusively repo_tree.txt
        mock_cli = (
            "import sys\nsys.stdout.write('>\\n? for shortcuts')\nsys.stdout.flush()\n"
            "buf = ''\nwhile True:\n    ch = sys.stdin.read(1)\n    if not ch: break\n"
            "    if ch == '\\x1b': sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n"
            "    buf += ch\n    if ch in ('\\r', '\\n'):\n        ln, buf = buf.strip(), ''\n"
            "        if '/usage' in ln: sys.stdout.write('Models & Quota\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n"
            "        elif '/exit' in ln: break\n        elif ln: sys.stdout.write('○ Thought for 1s\\n[TÉLÉMÉTRIE FIN]\\n? for shortcuts'); sys.stdout.flush()\n"
        )
        inv_log = run_pty_session("inv", "om_cap", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.06, max_timeout=10.0, prompt_file=step_prompt, log_file=c_inv_log, raw_log_file=c_inv_raw)
        run_log = run_pty_session("run", "om_cap", root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.06, max_timeout=10.0, prompt_file=step_prompt, report_file=c_report, log_file=c_run_log, raw_log_file=c_run_raw)
        exp_pf, exp_rf = step_prompt.relative_to(sim_root).as_posix(), c_report.relative_to(sim_root).as_posix()
        assert f"PF={exp_pf}" in inv_log.read_text(encoding="utf-8") and f"PF={exp_pf}|RF={exp_rf}" in run_log.read_text(encoding="utf-8")
        assert sorted(p.name for p in (sim_root / "tmp").iterdir()) == ["repo_tree.txt"]
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 5. Isolated deliverable readiness independent of repo template & run_batch.sh cleanliness
        t0 = time.time() - 5.0
        assert _is_mission_deliverable_ready("inv", "om_cap", sim_root, "1.60", inv_log, t0, prompt_initio_path=step_prompt) is False
        step_prompt.write_text(
            ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n# Valid isolated brief\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        assert has_custom_mission_brief(step_prompt) is True
        assert _is_mission_deliverable_ready("inv", "om_cap", sim_root, "1.60", inv_log, t0, prompt_initio_path=step_prompt) is True
        sh_txt = (batch_dir / "run_batch.sh").read_text(encoding="utf-8")
        assert "make agy-inv" not in sh_txt and "make agy-run" not in sh_txt and "python3 tools/agy_run.py inv" in sh_txt and "python3 tools/agy_run.py run" in sh_txt

        # 6. Real repository template invariant: exists, has custom zone markers, and has zero residual brief
        repo_root = Path(__file__).resolve().parents[3]
        real_ver = detect_latest_version(repo_root / "docs")
        assert real_ver == "ssot"
        real_tpl = repo_root / "docs/ssot/prompt_initio.txt"
        assert real_tpl.is_file()
        real_txt = real_tpl.read_text(encoding="utf-8")
        assert "DÉBUT ZONE CUSTOM : MISSION BRIEF" in real_txt and "FIN ZONE CUSTOM : MISSION BRIEF" in real_txt
        assert has_custom_mission_brief(real_tpl) is False

        # 7. Makefile batch-plan origin command line guards on inv_model/run_model/model/effort (plan & resume)
        polluted_env = {**_isolated_batch_env(sim_root), "inv_model": "evil", "run_model": "evil", "model": "evil", "effort": "low"}
        for mk_args in (["make", "-n", "batch-plan", "ids=001"], ["make", "-n", "batch-plan", "resume=1"]):
            r_clean = subprocess.run(mk_args, cwd=str(repo_root), env=polluted_env, capture_output=True, text=True, check=True)
            assert all(flag not in r_clean.stdout for flag in ("--inv-model", "--run-model", "--model", "--effort"))
            r_cli = subprocess.run(mk_args + ["inv_model=neon-xhigh", "run_model=argon-medium", "model=claude-sonnet-5-5", "effort=xhigh"], cwd=str(repo_root), env=polluted_env, capture_output=True, text=True, check=True)
            assert all(tok in r_cli.stdout for tok in ('--inv-model "neon-xhigh"', '--run-model "argon-medium"', '--model "claude-sonnet-5-5"', '--effort "xhigh"'))

        # 8. Non-tautological post-run bash guard extracted from generated run_batch.sh (4 real cases)
        guard_line = next(ln for ln in sh_txt.splitlines() if "tools/agy_run.py run" in ln)
        assert "! grep -qE" not in guard_line and '[ ! -s "${STEP_DIR}/final_report.md" ]' in guard_line
        guard_tail = guard_line.split('|| [ ! -s "${STEP_DIR}/final_report.md" ] || ! ', 1)[1].rsplit("; then", 1)[0]
        guard_cmd = f'STEP_DIR="$1"; ! [ ! -s "${{STEP_DIR}}/final_report.md" ] && {guard_tail}'
        g_dir = self.tmp_path / "post_run_guard"; g_dir.mkdir()
        (g_dir / "final_report.md").write_text("# Report\n", encoding="utf-8")
        (g_dir / "run_thinking.log").write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=== RAPPORT DE CLÔTURE ===\n=================================\n=== [TÉLÉMÉTRIE FIN] END=2026-12-03 12:00:00 ===\n", encoding="utf-8")
        assert subprocess.run(["bash", "-c", guard_cmd, "_", g_dir.as_posix()], cwd=str(repo_root), capture_output=True, text=True).returncode != 0
        (g_dir / "final_report.md").write_text("   \n\t\n", encoding="utf-8")
        (g_dir / "run_thinking.log").write_text("header\n=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert subprocess.run(["bash", "-c", guard_cmd, "_", g_dir.as_posix()], cwd=str(repo_root), capture_output=True, text=True).returncode != 0
        (g_dir / "final_report.md").write_text("# Report\n", encoding="utf-8")
        (g_dir / "run_thinking.log").write_text("header\n=================================\n--- [AUTO-CONTINUATION #1/3] ---\nEmit === RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert subprocess.run(["bash", "-c", guard_cmd, "_", g_dir.as_posix()], cwd=str(repo_root), capture_output=True, text=True).returncode != 0
        for valid_body in ("=== RAPPORT DE CLÔTURE ===\n", "  === RAPPORT DE CLÔ\n"):
            (g_dir / "run_thinking.log").write_text(f"header\n=================================\n{valid_body}--- [USAGE FIN] ---\n=== [TÉLÉMÉTRIE FIN] END=2026-12-03 12:00:00 ===\n", encoding="utf-8")
            assert subprocess.run(["bash", "-c", guard_cmd, "_", g_dir.as_posix()], cwd=str(repo_root), capture_output=True, text=True).returncode == 0
