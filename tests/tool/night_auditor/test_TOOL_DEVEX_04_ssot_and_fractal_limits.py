# tests/tool/night_auditor/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py
# VERSION ID: 16

import os
from pathlib import Path
import pty
import subprocess
import sys
from unittest.mock import patch
import pytest
import yaml

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.agy_run import (
    DEFAULT_AGY_MODEL as AGY_RUN_DEFAULT_MODEL,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_MAX_TIMEOUT,
    _read_until_prompt_ready,
    build_consolidated_prompt,
    clean_ansi,
    detect_latest_version,
    resolve_max_timeout,
    resolve_model_and_effort,
    run_pty_session,
)
from tools.mixins.night_auditor.mixin_night_pty_filter import NightPtyFilterMixin
from tools.night_auditor import (
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
    load_night_missions_contract,
)


class TestToolDevex04SsotAndFractalLimits(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04], [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Validates fractal night mission YAMLs, OOP mixin micro-modules, and PTY agy_run."""

    def test_TOOL_DEVEX_04_ssot_contract_and_fractal_limits(self) -> None:
        max_tools_lines = (
            int(CONFIG["global.fractal_max_lines_tools"])
            if "global.fractal_max_lines_tools" in CONFIG else 125
        )
        assert not Path("config/night_missions.yaml").exists()
        assert not Path("tools/utils_night_auditor.py").exists()
        assert DEFAULT_MISSIONS_DIR.exists() and DEFAULT_MISSIONS_DIR.is_dir()

        meta_doc = yaml.safe_load(Path("meta_prompt.yaml").read_text(encoding="utf-8"))
        assert "ast_symbol_tree_guide" in meta_doc
        assert "spec_routing_index" in meta_doc
        assert "run_audit_protocol" in meta_doc
        assert "known_pitfalls" in meta_doc and len(meta_doc["known_pitfalls"]) >= 9

        expected_files = {
            "00_defaults.yaml", "01_mission_1.yaml", "02_mission_2.yaml",
            "03_mission_3.yaml", "04_mission_4.yaml", "05_inbox.yaml",
        }
        assert expected_files.issubset({p.name for p in DEFAULT_MISSIONS_DIR.glob("*.yaml")})

        contract = load_night_missions_contract()
        assert contract["defaults"]["model"] == DEFAULT_AGY_MODEL and contract["defaults"]["effort"] == "high"
        assert set(contract["missions"].keys()) == {"mission_1", "mission_2", "mission_3", "mission_4", "inbox"}

        for m_id, m_cfg in contract["missions"].items():
            assert m_id in contract["_source_files"]
            for stage_id in m_cfg["stages"]:
                assert not stage_id[0].isdigit()

        night_modules = [
            Path("tools/night_auditor.py"),
            Path("tools/agy_run.py"),
            *sorted(Path("tools/mixins/night_auditor").glob("mixin_night_*.py")),
        ]
        assert len(night_modules) >= 9
        for mod_path in night_modules:
            assert mod_path.exists()
            line_count = len(mod_path.read_text(encoding="utf-8").splitlines())
            assert line_count <= max_tools_lines

        assert Path("docs/prompts/inv.txt").is_file()
        assert Path("docs/prompts/run.txt").is_file()
        devex_mk = Path("makefiles/01_pipeline_devex.mk").read_text(encoding="utf-8")
        root_mk = Path("Makefile").read_text(encoding="utf-8")
        assert "agy-inv:" in devex_mk and "agy-run:" in devex_mk and "--timeout" in devex_mk
        assert "agy-inv:" not in root_mk and "agy-run:" not in root_mk

        assert AGY_RUN_DEFAULT_MODEL == "gemini-4-argon-high"
        assert DEFAULT_IDLE_TIMEOUT == 600.0 and DEFAULT_MAX_TIMEOUT == 3600.0
        assert resolve_model_and_effort() == ("gemini-4-argon-high", "high")
        assert resolve_model_and_effort("gemini-4-argon-medium") == ("gemini-4-argon-medium", "medium")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_TIMEOUT", None)
            assert resolve_max_timeout() == 3600.0
            assert resolve_max_timeout(5400.0) == 5400.0
        with patch.dict(os.environ, {"AGY_TIMEOUT": "7200"}):
            assert resolve_max_timeout() == 7200.0
            assert resolve_max_timeout(1800.0) == 1800.0

        help_res = subprocess.run(
            [sys.executable, "tools/agy_run.py", "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "make agy-inv" in help_res.stdout and "gemini-4-argon-high" in help_res.stdout and "--timeout" in help_res.stdout

        ver = detect_latest_version(Path("docs"))
        assert not ver.startswith("v") and "." in ver
        assert clean_ansi("\x1bP>|xterm.js(6.1.0-beta.304)\x1b\\\x1b[?1;2c\x1b[32mOK\x1b[0m\r\n") == "OK\n"
        assert clean_ansi("^[P>|xterm.js(6.1.0-beta.304)^[\\^[[?1;2cOK\n") == "OK\n"
        assert (
            clean_ansi("mixin_stray_scanner.py\x1b[20;1Hutils_contract_validator.py")
            == "mixin_stray_scanner.py\nutils_contract_validator.py"
        )

        sim_root = self.tmp_path / "sim_repo"
        (sim_root / f"docs/v{ver}").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text(
            "V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}",
            encoding="utf-8",
        )
        draft_p = sim_root / "draft_om_test.md"
        draft_p.write_text("Test mission draft payload", encoding="utf-8")

        rendered = build_consolidated_prompt(
            mode="inv",
            version=ver,
            om_slug="om_test",
            log_rel_path="tmp/agy_logs/test.thinking.log",
            draft_file=draft_p,
            prompts_dir=sim_root / "docs/prompts",
        )
        assert f"V={ver}|OM=om_test|LOG=tmp/agy_logs/test.thinking.log|DRAFT=Test mission draft payload" == rendered

        mock_cli_code = (
            "import sys\n"
            "sys.stdout.write('>\\n? for shortcuts')\n"
            "sys.stdout.flush()\n"
            "in_modal = False\n"
            "buf = ''\n"
            "while True:\n"
            "    ch = sys.stdin.read(1)\n"
            "    if not ch:\n"
            "        break\n"
            "    if ch == '\\x1b':\n"
            "        in_modal = False\n"
            "        sys.stdout.write('\\n? for shortcuts')\n"
            "        sys.stdout.flush()\n"
            "        continue\n"
            "    buf += ch\n"
            "    if ch in ('\\r', '\\n'):\n"
            "        line = buf.strip()\n"
            "        buf = ''\n"
            "        if '/usage' in line:\n"
            "            in_modal = True\n"
            "            sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 89%\\nQuota: 99%\\nesc Close')\n"
            "            sys.stdout.flush()\n"
            "        elif '/exit' in line and not in_modal:\n"
            "            break\n"
            "        elif line and not in_modal:\n"
            "            sys.stdout.write("
            "'Antigravity CLI 1.4.7\\n⣷ Generating...\\n>\\nesc to cancel\\n'"
            "+ '○ Thought for 1s\\n● Ran command\\n● Explored 2 files\\nExecuted mission step.\\n'"
            "+ '└ Tip: To disable tips, toggle Show Tips in /settings.\\n⣽ Working...\\n? for shortcuts'"
            ")\n"
            "            sys.stdout.flush()\n"
        )
        log_path = run_pty_session(
            mode="inv",
            om_slug="om_test",
            draft_file=draft_p,
            root_dir=sim_root,
            agy_cmd=[sys.executable, "-u", "-c", mock_cli_code],
            idle_timeout=0.15,
            max_timeout=15.0,
        )
        sim_tree_file = sim_root / "tmp/repo_tree.txt"
        assert sim_tree_file.is_file()
        assert "draft_om_test.md [1 / -]" in sim_tree_file.read_text(encoding="utf-8")
        raw_log_path = Path(str(log_path).replace(".thinking.log", ".raw.log"))
        assert log_path.name.endswith(".thinking.log") and log_path.is_file() and raw_log_path.is_file()
        log_txt = log_path.read_text(encoding="utf-8")
        raw_txt = raw_log_path.read_text(encoding="utf-8")
        assert "Generating..." in raw_txt and "Working..." in raw_txt
        assert log_txt.count("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===") == 1
        assert "--- [USAGE DÉBUT] ---" in log_txt and "Weekly Limit Remaining 89%" in log_txt
        assert "○ Thought for 1s" in log_txt and "● Ran command" in log_txt and "● Explored 2 files" in log_txt
        assert "Executed mission step." in log_txt
        assert "Generating..." not in log_txt and "Working..." not in log_txt and "Antigravity CLI" not in log_txt
        assert "--- [USAGE FIN] ---" in log_txt
        assert "=== [TÉLÉMÉTRIE FIN] END=" in log_txt

        active_code = (
            "import sys, time\n"
            "for i in range(4):\n"
            "    sys.stdout.write(f'● Edited file_{i}.py\\nWorking...\\n')\n"
            "    sys.stdout.flush()\n"
            "    time.sleep(0.07)\n"
            "sys.stdout.write('? for shortcuts\\n')\n"
            "sys.stdout.flush()\n"
            "time.sleep(0.5)\n"
        )
        m_fd, s_fd = pty.openpty()
        proc = subprocess.Popen([sys.executable, "-u", "-c", active_code], stdin=s_fd, stdout=s_fd, stderr=s_fd, close_fds=True)
        os.close(s_fd)
        try:
            out = _read_until_prompt_ready(m_fd, proc, idle_timeout=0.18, max_timeout=5.0, wait_model_turn=True, settle_silence=0.05)
            assert "Edited file_3.py" in out and "? for shortcuts" in out
        finally:
            os.close(m_fd)
            proc.terminate()
            proc.wait(timeout=2.0)

        stalled_code = (
            "import sys, time\n"
            "sys.stdout.write('● Working...\\nesc to cancel\\n')\n"
            "sys.stdout.flush()\n"
            "time.sleep(2.0)\n"
        )
        m_fd2, s_fd2 = pty.openpty()
        proc2 = subprocess.Popen([sys.executable, "-u", "-c", stalled_code], stdin=s_fd2, stdout=s_fd2, stderr=s_fd2, close_fds=True)
        os.close(s_fd2)
        try:
            with pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-04\].*inactivity"):
                _read_until_prompt_ready(m_fd2, proc2, idle_timeout=0.15, max_timeout=5.0, wait_model_turn=True)
        finally:
            os.close(m_fd2)
            proc2.terminate()
            proc2.wait(timeout=2.0)

        bg_dock = "● Edited prompt_initio.txt\n>\n  ● [15:15:11] make etl... running\n? for shortcuts\nGemini 4 Argon · high · 1 task(s) · /tasks\n"
        assert not NightPtyFilterMixin.is_turn_or_prompt_ready(bg_dock, 5.0)
        done_dock = bg_dock + "● Ran make etl\n>\n? for shortcuts\nGemini 4 Argon · high\n"
        assert NightPtyFilterMixin.is_turn_or_prompt_ready(done_dock, 10.0)
