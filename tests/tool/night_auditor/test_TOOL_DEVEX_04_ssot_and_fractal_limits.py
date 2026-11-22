# tests/tool/night_auditor/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py
# VERSION ID: 22

import io, os, pty, signal, subprocess, sys, time
from pathlib import Path
from typing import Set
from unittest.mock import patch
import pytest
import yaml
from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.agy_run import (
    DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL as AGY_RUN_DEFAULT_MODEL, DEFAULT_AGY_RUN_MODEL, DEFAULT_IDLE_TIMEOUT, DEFAULT_MAX_TIMEOUT,
    _emit_dual, _is_mission_deliverable_ready, _read_until_prompt_ready, build_consolidated_prompt,
    clean_ansi, detect_latest_version, extract_clean_turn_lines, install_sighup_shield,
    resolve_idle_timeout, resolve_max_timeout, resolve_model_and_effort, resolve_phase_models, run_pty_session,
)
from tools.mixins.night_auditor.mixin_night_pty_filter import NightPtyFilterMixin
from tools.night_auditor import DEFAULT_AGY_MODEL, DEFAULT_MISSIONS_DIR, load_night_missions_contract


class TestToolDevex04SsotAndFractalLimits(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04], [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Validates fractal night mission YAMLs, OOP mixin micro-modules, and PTY agy_run."""

    def test_TOOL_DEVEX_04_ssot_contract_and_fractal_limits(self) -> None:
        max_tools_lines = int(CONFIG["global.fractal_max_lines_tools"]) if "global.fractal_max_lines_tools" in CONFIG else 125
        assert not Path("config/night_missions.yaml").exists() and not Path("tools/utils_night_auditor.py").exists()
        assert DEFAULT_MISSIONS_DIR.exists() and DEFAULT_MISSIONS_DIR.is_dir()
        meta_doc = yaml.safe_load(Path("meta_prompt.yaml").read_text(encoding="utf-8"))
        assert all(k in meta_doc for k in ("ast_symbol_tree_guide", "spec_routing_index", "run_audit_protocol", "known_pitfalls"))
        assert len(meta_doc["known_pitfalls"]) >= 10
        expected_files = {"00_defaults.yaml", "01_mission_1.yaml", "02_mission_2.yaml", "03_mission_3.yaml", "04_mission_4.yaml", "05_inbox.yaml"}
        assert expected_files.issubset({p.name for p in DEFAULT_MISSIONS_DIR.glob("*.yaml")})
        contract = load_night_missions_contract()
        defs = contract["defaults"]
        assert defs["model"] == DEFAULT_AGY_MODEL == "gemini-4-neon-high" and defs["inv_model"] == "gemini-4-neon-high" and defs["run_model"] == "gemini-4-neon-medium" and defs["effort"] == "high"
        assert defs["pty_idle_timeout_sec"] == 1800.0 and defs["pty_max_timeout_sec"] == 14400.0 and defs["pty_max_auto_continuations"] == 3
        assert set(contract["missions"].keys()) == {"mission_1", "mission_2", "mission_3", "mission_4", "inbox"}
        for m_id, m_cfg in contract["missions"].items():
            assert m_id in contract["_source_files"]
            for stage_id in m_cfg["stages"]:
                assert not stage_id[0].isdigit()
        night_modules = [Path("tools/night_auditor.py"), Path("tools/agy_run.py"), *sorted(Path("tools/mixins/night_auditor").glob("mixin_night_*.py"))]
        assert len(night_modules) >= 9
        for mod_path in night_modules:
            assert mod_path.exists() and len(mod_path.read_text(encoding="utf-8").splitlines()) <= max_tools_lines
        assert Path("docs/prompts/inv.txt").is_file() and Path("docs/prompts/run.txt").is_file()
        devex_mk = Path("makefiles/01_pipeline_devex.mk").read_text(encoding="utf-8")
        root_mk = Path("Makefile").read_text(encoding="utf-8")
        assert "agy-inv:" in devex_mk and "agy-run:" in devex_mk and "--timeout" in devex_mk and "--idle-timeout" in devex_mk
        assert "agy-inv:" not in root_mk and "agy-run:" not in root_mk and "DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high" in root_mk and "DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium" in root_mk
        assert AGY_RUN_DEFAULT_MODEL == DEFAULT_AGY_INV_MODEL == "gemini-4-neon-high" and DEFAULT_AGY_RUN_MODEL == "gemini-4-neon-medium"
        assert DEFAULT_IDLE_TIMEOUT == 1800.0 and DEFAULT_MAX_TIMEOUT == 14400.0
        assert resolve_model_and_effort() == ("gemini-4-neon-high", "high")
        assert resolve_model_and_effort("gemini-4-argon-medium") == ("gemini-4-argon-medium", "medium")
        assert resolve_model_and_effort("argon-high") == ("gemini-4-argon-high", "high") and resolve_model_and_effort("neon-xhigh") == ("gemini-4-neon-xhigh", "xhigh")
        assert resolve_phase_models() == ("gemini-4-neon-high", "high", "gemini-4-neon-medium", "medium")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_TIMEOUT", None); os.environ.pop("AGY_IDLE_TIMEOUT", None)
            assert resolve_max_timeout() == 14400.0 and resolve_max_timeout(5400.0) == 5400.0
            assert resolve_idle_timeout() == 1800.0 and resolve_idle_timeout(300.0) == 300.0
        with patch.dict(os.environ, {"AGY_TIMEOUT": "10800", "AGY_IDLE_TIMEOUT": "1200"}):
            assert resolve_max_timeout() == 10800.0 and resolve_max_timeout(1800.0) == 1800.0
            assert resolve_idle_timeout() == 1200.0 and resolve_idle_timeout(450.0) == 450.0
        help_res = subprocess.run([sys.executable, "tools/agy_run.py", "--help"], capture_output=True, text=True, check=True)
        assert "make agy-inv" in help_res.stdout and "gemini-4-neon-high" in help_res.stdout and "gemini-4-neon-medium" in help_res.stdout and "--inv-model" in help_res.stdout and "--run-model" in help_res.stdout and "--idle-timeout" in help_res.stdout
        ver = detect_latest_version(Path("docs"))
        assert not ver.startswith("v") and "." in ver
        assert clean_ansi("\x1bP>|xterm.js(6.1.0-beta.304)\x1b\\\x1b[?1;2c\x1b[32mOK\x1b[0m\r\n") == "OK\n"
        assert clean_ansi("^[P>|xterm.js(6.1.0-beta.304)^[\\^[[?1;2cOK\n") == "OK\n"
        assert clean_ansi("mixin_stray_scanner.py\x1b[20;1Hutils_contract_validator.py") == "mixin_stray_scanner.py\nutils_contract_validator.py"
        assert clean_ansi("│col1\x1b[38X\x1b[38C│col2\t│\r\n") == "│col1 │col2 │\n"
        seen_tui: Set[str] = set()
        raw_tui = clean_ansi(
            "● Ran\n● Ran make check-q (ctrl+o to expand)\n● Editing 1 file\n\t(Analyzing tools/agy_run.py)\n"
            "│\t\t│\n│ tools/agy_run.py │ [FULL FILE\n│ tools/agy_run.py │ [FULL FILE | MODIFY] │ Factorisation │\n"
            "└ Tip: \x1b[7CUse /help to see all commands\n? for shortcuts\n"
        )
        assert extract_clean_turn_lines(raw_tui, False, seen_tui) == ["● Ran make check-q"]
        assert extract_clean_turn_lines(raw_tui, True, seen_tui) == ["│ tools/agy_run.py │ [FULL FILE | MODIFY] │ Factorisation │"]
        sim_root = self.tmp_path / "sim_repo"
        (sim_root / f"docs/v{ver}").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        draft_p = sim_root / "draft_om_test.md"
        draft_p.write_text("Test mission draft payload", encoding="utf-8")
        rendered = build_consolidated_prompt("inv", ver, "om_test", "tmp/agy_logs/test.thinking.log", draft_file=draft_p, prompts_dir=sim_root / "docs/prompts")
        assert f"V={ver}|OM=om_test|LOG=tmp/agy_logs/test.thinking.log|DRAFT=Test mission draft payload" == rendered
        mock_cli_code = (
            "import sys\n"
            "sys.stdout.write('>\\n? for shortcuts')\n"
            "sys.stdout.flush()\n"
            "in_modal, buf = False, ''\n"
            "while True:\n"
            "    ch = sys.stdin.read(1)\n"
            "    if not ch: break\n"
            "    if ch == '\\x1b':\n"
            "        in_modal = False\n"
            "        sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n"
            "    buf += ch\n"
            "    if ch in ('\\r', '\\n'):\n"
            "        line, buf = buf.strip(), ''\n"
            "        if '/usage' in line:\n"
            "            in_modal = True\n"
            "            sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 89%\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n"
            "        elif '/exit' in line and not in_modal: break\n"
            "        elif line and not in_modal:\n"
            "            sys.stdout.write('Antigravity CLI 1.4.7\\n⣷ Generating...\\n>\\nesc to cancel\\n'"
            " + '○ Thought for 1s\\n● Ran command\\n● Explored 2 files\\nExecuted mission step.\\n'"
            " + '└ Tip: To disable tips, toggle Show Tips in /settings.\\n⣽ Working...\\n? for shortcuts'); sys.stdout.flush()\n"
        )
        session_start_epoch = time.time()
        log_path = run_pty_session("inv", "om_test", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli_code], idle_timeout=0.15, max_timeout=15.0)
        sim_tree_file = sim_root / "tmp/repo_tree.txt"
        assert sim_tree_file.is_file() and "draft_om_test.md [1 / -]" in sim_tree_file.read_text(encoding="utf-8")
        raw_log_path = Path(str(log_path).replace(".thinking.log", ".raw.log"))
        assert log_path.name.endswith(".thinking.log") and log_path.is_file() and raw_log_path.is_file()
        log_txt, raw_txt = log_path.read_text(encoding="utf-8"), raw_log_path.read_text(encoding="utf-8")
        assert "Generating..." in raw_txt and "Working..." in raw_txt
        assert log_txt.count("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===") == 1
        assert "--- [USAGE DÉBUT] ---" in log_txt and "Weekly Limit Remaining 89%" in log_txt
        assert "○ Thought for 1s" in log_txt and "● Ran command" in log_txt and "Executed mission step." in log_txt
        assert "Generating..." not in log_txt and "Working..." not in log_txt and "Antigravity CLI" not in log_txt
        assert "--- [USAGE FIN] ---" in log_txt and "=== [TÉLÉMÉTRIE FIN] END=" in log_txt
        active_code = (
            "import subprocess, sys, time\n"
            "sys.stdout.write('● Edited file_0.py\\n>\\n  ● [15:15:11] make etl... running\\n? for shortcuts\\nGemini 4 Argon · high · 1 task(s) · /tasks\\n')\n"
            "sys.stdout.flush()\n"
            "p = subprocess.Popen(['sleep', '0.24'])\n"
            "p.wait()\n"
            "sys.stdout.write('● Ran make etl\\n>\\n? for shortcuts\\nGemini 4 Argon · high\\n')\n"
            "sys.stdout.flush()\n"
            "time.sleep(0.4)\n"
        )
        m_fd, s_fd = pty.openpty()
        proc = subprocess.Popen([sys.executable, "-u", "-c", active_code], stdin=s_fd, stdout=s_fd, stderr=s_fd, close_fds=True)
        os.close(s_fd)
        try:
            out = _read_until_prompt_ready(m_fd, proc, idle_timeout=0.14, max_timeout=5.0, wait_model_turn=True, settle_silence=0.05)
            assert "Ran make etl" in out and "? for shortcuts" in out
        finally:
            os.close(m_fd); proc.terminate(); proc.wait(timeout=2.0)
        stalled_code = "import sys, time\nsys.stdout.write('● Working...\\nesc to cancel\\n')\nsys.stdout.flush()\ntime.sleep(2.0)\n"
        m_fd2, s_fd2 = pty.openpty()
        proc2 = subprocess.Popen([sys.executable, "-u", "-c", stalled_code], stdin=s_fd2, stdout=s_fd2, stderr=s_fd2, close_fds=True)
        os.close(s_fd2)
        try:
            with pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-04\].*inactivity"):
                _read_until_prompt_ready(m_fd2, proc2, idle_timeout=0.15, max_timeout=5.0, wait_model_turn=True)
        finally:
            os.close(m_fd2); proc2.terminate(); proc2.wait(timeout=2.0)
        bg_dock = "● Edited prompt_initio.txt\n>\n  ● [15:15:11] make etl... running\n? for shortcuts\nGemini 4 Argon · high · 1 task(s) · /tasks\n"
        assert not NightPtyFilterMixin.is_turn_or_prompt_ready(bg_dock, 5.0)
        partial_redraw = bg_dock + "○ Thought for 4m 0s (Generating SQL and Loading CSV)\n● Ran mkdir -p tmp\n>\n────────────\n? for shortcuts\n"
        assert NightPtyFilterMixin.has_active_background_or_child_task(partial_redraw) is True
        assert NightPtyFilterMixin.is_turn_or_prompt_ready(partial_redraw, 12.0) is False
        done_dock = partial_redraw + "● Ran make etl\n>\n? for shortcuts\nGemini 4 Argon · high\n"
        assert NightPtyFilterMixin.has_active_background_or_child_task(done_dock) is False
        assert NightPtyFilterMixin.is_turn_or_prompt_ready(done_dock, 15.0) is True
        thought_after_sc = ">\n? for shortcuts\n○ Thought for 15s (Working on SQL, Loading CSV and Generating report)\n>\nGemini 4 Argon · high\n"
        assert NightPtyFilterMixin.is_turn_or_prompt_ready(thought_after_sc, 5.0) is True
        assert NightPtyFilterMixin.is_turn_or_prompt_ready("? for shortcuts\n⣽ Generating...\n", 5.0) is False
        run_log_p = sim_root / "tmp/agy_logs/run_deliverable.thinking.log"
        run_log_p.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=== RAPPORT DE CLÔTURE ===\n=================================\n● Ran pytest\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_test", sim_root, ver, run_log_p, session_start_epoch) is False
        rep_p = sim_root / "tmp/audit_report_om_test.md"
        rep_p.write_text("<!-- tmp/audit_report_om_test.md -->\n<!-- VERSION ID: 01 -->\n# Report\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_test", sim_root, ver, run_log_p, session_start_epoch) is False
        run_log_p.write_text(run_log_p.read_text(encoding="utf-8") + "=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_test", sim_root, ver, run_log_p, session_start_epoch) is True
        agy_run_src = Path("tools/agy_run.py").read_text(encoding="utf-8")
        assert "signal.signal(signal.SIGHUP, signal.SIG_IGN)" in agy_run_src and "start_new_session=True" in agy_run_src
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_DFL); install_sighup_shield()
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
            os.kill(os.getpid(), signal.SIGHUP)
        buf_log, buf_raw = io.StringIO(), io.StringIO()
        with patch.object(sys.stdout, "write", side_effect=OSError(5, "Input/output error")):
            _emit_dual(buf_log, "resilient line\n", buf_raw)
        assert buf_log.getvalue() == "resilient line\n" and buf_raw.getvalue() == "resilient line\n"
        inv_bg = subprocess.run(["make", "-n", "agy-inv", "om=lot10a_test", "draft=tmp/draft.md", "bg=1", "inv_model=argon-high"], capture_output=True, text=True, check=True).stdout
        assert 'nohup python3 tools/agy_run.py inv --om "lot10a_test" --draft-file "tmp/draft.md" --inv-model "argon-high"' in inv_bg and "</dev/null >/dev/null 2>&1 &" in inv_bg
        inv_fg = subprocess.run(["make", "-n", "agy-inv", "om=lot10a_test", "draft=tmp/draft.md"], capture_output=True, text=True, check=True).stdout
        assert "nohup" not in inv_fg and 'python3 tools/agy_run.py inv --om "lot10a_test" --draft-file "tmp/draft.md"' in inv_fg
        run_bg = subprocess.run(["make", "-n", "agy-run", "om=lot10a_test", "bg=1", "run_model=argon-medium"], capture_output=True, text=True, check=True).stdout
        assert 'nohup python3 tools/agy_run.py run --om "lot10a_test" --run-model "argon-medium"' in run_bg and "tmp/agy_logs/agy_active.pid" in run_bg
        run_fg = subprocess.run(["make", "-n", "agy-run", "om=lot10a_test"], capture_output=True, text=True, check=True).stdout
        assert "nohup" not in run_fg and 'python3 tools/agy_run.py run --om "lot10a_test"' in run_fg
        tail_n = subprocess.run(["make", "-n", "agy-tail"], capture_output=True, text=True, check=True).stdout
        assert "tmp/agy_logs/agy_active.pid" in tail_n and "tmp/agy_logs/*.thinking.log" in tail_n and "tail -f" in tail_n
        stop_n = subprocess.run(["make", "-n", "agy-stop"], capture_output=True, text=True, check=True).stdout
        assert "tmp/agy_logs/agy_active.pid" in stop_n and "kill" in stop_n and "rm -f tmp/agy_logs/agy_active.pid" in stop_n
