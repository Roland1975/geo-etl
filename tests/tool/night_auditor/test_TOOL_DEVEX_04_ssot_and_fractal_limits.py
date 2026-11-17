# tests/tool/night_auditor/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py
# VERSION ID: 07

from pathlib import Path
import subprocess
import sys

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.agy_run import (
    build_consolidated_prompt,
    clean_ansi,
    detect_latest_version,
    run_pty_session,
)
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
        assert len(night_modules) >= 8
        for mod_path in night_modules:
            assert mod_path.exists()
            line_count = len(mod_path.read_text(encoding="utf-8").splitlines())
            assert line_count <= max_tools_lines

        assert Path("docs/prompts/inv.txt").is_file()
        assert Path("docs/prompts/run.txt").is_file()

        help_res = subprocess.run(
            [sys.executable, "tools/agy_run.py", "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "make agy-inv" in help_res.stdout and "make agy-run" in help_res.stdout

        ver = detect_latest_version(Path("docs"))
        assert not ver.startswith("v") and "." in ver
        assert clean_ansi("\x1b[32mOK\x1b[0m\r\n") == "OK\n"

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
            log_rel_path="tmp/agy_logs/test.log",
            draft_file=draft_p,
            prompts_dir=sim_root / "docs/prompts",
        )
        assert f"V={ver}|OM=om_test|LOG=tmp/agy_logs/test.log|DRAFT=Test mission draft payload" == rendered

        mock_cli_code = (
            "import sys\n"
            "sys.stdout.write('Welcome >')\n"
            "sys.stdout.flush()\n"
            "for raw in sys.stdin:\n"
            "    line = raw.strip()\n"
            "    if '/usage' in line:\n"
            "        sys.stdout.write('Quota: 99%\\n>')\n"
            "        sys.stdout.flush()\n"
            "    elif '/exit' in line:\n"
            "        break\n"
            "    elif line:\n"
            "        sys.stdout.write('Executed mission step.\\n>')\n"
            "        sys.stdout.flush()\n"
        )
        log_path = run_pty_session(
            mode="inv",
            om_slug="om_test",
            draft_file=draft_p,
            root_dir=sim_root,
            agy_cmd=[sys.executable, "-u", "-c", mock_cli_code],
            idle_timeout=0.15,
            max_timeout=10.0,
        )
        assert log_path.is_file() and f"v{ver}_om_test_inv_" in log_path.name
        log_txt = log_path.read_text(encoding="utf-8")
        assert "=== [PROMPT CONSOLIDÉ ENVOYÉ] ===" in log_txt
        assert "--- [USAGE DÉBUT] ---" in log_txt
        assert "--- [USAGE FIN] ---" in log_txt
        assert "=== [TÉLÉMÉTRIE FIN] END=" in log_txt
