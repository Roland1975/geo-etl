# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_prompt_initio_isolation.py

import hashlib, subprocess, sys, time
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tools.agy_run import (
    _is_mission_deliverable_ready,
    build_consolidated_prompt,
    detect_latest_version,
    has_custom_mission_brief,
    prepare_isolated_prompt_initio,
    run_pty_session,
)
from tools.batch_scheduler import BatchSchedulerTool


class TestToolDevex04PromptInitioIsolation(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates strict immutability of docs/v*/prompt_initio.txt and capsule isolation."""

    def test_TOOL_DEVEX_04_prompt_initio_capsule_isolation(self) -> None:
        sim_root = self.tmp_path / "iso_prompt_repo"
        for sub in ("docs/v1.60", "docs/prompts", "docs/missions", "data/batches"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text(
            "INV V={VERSION}|OM={OM_SLUG}|PF={PROMPT_FILE}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8"
        )
        (sim_root / "docs/prompts/run.txt").write_text(
            "RUN V={VERSION}|OM={OM_SLUG}|PF={PROMPT_FILE}|LOG={LOG_FILE}", encoding="utf-8"
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        draft_p = sim_root / "docs/missions/95_isolate_prompt.md"
        draft_p.write_text("# Mission 95 draft\n", encoding="utf-8")
        tpl_p = sim_root / "docs/v1.60/prompt_initio.txt"
        tpl_p.write_text(
            "# docs/v1.60/prompt_initio.txt\nSTATIC_HEADER\n"
            ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\nSTALE_TEMPLATE_RESIDUAL\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\nSTATIC_FOOTER\n",
            encoding="utf-8",
        )
        orig_sha = hashlib.sha256(tpl_p.read_bytes()).hexdigest()

        # 1. prepare_isolated_prompt_initio purges the capsule copy while leaving template byte-for-byte untouched
        capsule_prompt = sim_root / "data/batches/ISO_20261123_000001_lot1/01__95_isolate_prompt/prompt_initio.txt"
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
            batch_dir = tool.plan_batch("95", auto_start=False)
        step_prompt = batch_dir / "01__95_isolate_prompt/prompt_initio.txt"
        assert step_prompt.is_file() and has_custom_mission_brief(step_prompt) is False
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 3. Fail-Fast guardrails against writing/binding docs/v*/prompt_initio.txt
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(tpl_p, tpl_p)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(tpl_p, sim_root / "docs/v1.99/prompt_initio.txt")
        for m_mode in ("inv", "run"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                build_consolidated_prompt(
                    m_mode, "1.60", "om_test", "tmp/agy_logs/l.log",
                    draft_file=draft_p if m_mode == "inv" else None,
                    prompts_dir=sim_root / "docs/prompts",
                    prompt_file_rel="docs/v1.60/prompt_initio.txt",
                )
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                run_pty_session(
                    m_mode, "om_test",
                    draft_file=draft_p if m_mode == "inv" else None,
                    root_dir=sim_root,
                    agy_cmd=[sys.executable, "-c", "pass"],
                    prompt_file=Path("docs/v1.60/prompt_initio.txt"),
                )
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 4. PTY inv/run with explicit capsule prompt_file and standalone fallback tmp/agy_logs/prompt_initio_<slug>.txt
        mock_cli = (
            "import sys\nsys.stdout.write('>\\n? for shortcuts')\nsys.stdout.flush()\n"
            "buf = ''\nwhile True:\n    ch = sys.stdin.read(1)\n    if not ch: break\n"
            "    if ch == '\\x1b': sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n"
            "    buf += ch\n    if ch in ('\\r', '\\n'):\n        ln, buf = buf.strip(), ''\n"
            "        if '/usage' in ln: sys.stdout.write('Models & Quota\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n"
            "        elif '/exit' in ln: break\n        elif ln: sys.stdout.write('○ Thought for 1s\\n[TÉLÉMÉTRIE FIN]\\n? for shortcuts'); sys.stdout.flush()\n"
        )
        inv_log = run_pty_session("inv", "om_cap", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.15, max_timeout=10.0, prompt_file=step_prompt)
        run_log = run_pty_session("run", "om_cap", root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.15, max_timeout=10.0, prompt_file=step_prompt)
        exp_rel = step_prompt.relative_to(sim_root).as_posix()
        assert f"PF={exp_rel}" in inv_log.read_text(encoding="utf-8") and f"PF={exp_rel}" in run_log.read_text(encoding="utf-8")
        inv_fb = run_pty_session("inv", "om_standalone", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.15, max_timeout=10.0)
        run_fb = run_pty_session("run", "om_standalone", root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.15, max_timeout=10.0)
        assert (sim_root / "tmp/agy_logs/prompt_initio_om_standalone.txt").is_file()
        assert "PF=tmp/agy_logs/prompt_initio_om_standalone.txt" in inv_fb.read_text(encoding="utf-8")
        assert "PF=tmp/agy_logs/prompt_initio_om_standalone.txt" in run_fb.read_text(encoding="utf-8")
        assert hashlib.sha256(tpl_p.read_bytes()).hexdigest() == orig_sha

        # 5. Isolated deliverable readiness independent of repo template
        t0 = time.time() - 5.0
        assert _is_mission_deliverable_ready("inv", "om_cap", sim_root, "1.60", inv_log, t0, prompt_initio_path=step_prompt) is False
        step_prompt.write_text(
            ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n# Valid isolated brief\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        assert has_custom_mission_brief(step_prompt) is True
        assert _is_mission_deliverable_ready("inv", "om_cap", sim_root, "1.60", inv_log, t0, prompt_initio_path=step_prompt) is True

        # 6. Makefile dry-run propagation of prompt_file -> --prompt-file (bg=0 & bg=1)
        repo_root = Path(__file__).resolve().parents[3]
        for bg_flag in ("0", "1"):
            inv_mk = subprocess.run(["make", "-n", "agy-inv", "om=om95", "draft=tmp/d.md", "prompt_file=data/batches/x/prompt_initio.txt", f"bg={bg_flag}"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            run_mk = subprocess.run(["make", "-n", "agy-run", "om=om95", "prompt_file=data/batches/x/prompt_initio.txt", f"bg={bg_flag}"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            assert '--prompt-file "data/batches/x/prompt_initio.txt"' in inv_mk
            assert '--prompt-file "data/batches/x/prompt_initio.txt"' in run_mk

        # 7. Real repository template invariant: exists, has custom zone markers, and has zero residual brief
        real_ver = detect_latest_version(repo_root / "docs")
        real_tpl = repo_root / f"docs/v{real_ver}/prompt_initio.txt"
        assert real_tpl.is_file()
        real_txt = real_tpl.read_text(encoding="utf-8")
        assert "DÉBUT ZONE CUSTOM : MISSION BRIEF" in real_txt and "FIN ZONE CUSTOM : MISSION BRIEF" in real_txt
        assert has_custom_mission_brief(real_tpl) is False
