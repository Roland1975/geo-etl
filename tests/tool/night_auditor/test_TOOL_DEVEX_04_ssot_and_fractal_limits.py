# tests/tool/night_auditor/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py
# VERSION ID: 06

from pathlib import Path

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.night_auditor import (
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
    load_night_missions_contract,
)


class TestToolDevex04SsotAndFractalLimits(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04], [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Validates fractal night mission YAMLs and OOP mixin micro-modules."""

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
            *sorted(Path("tools/mixins/night_auditor").glob("mixin_night_*.py")),
        ]
        assert len(night_modules) >= 7
        for mod_path in night_modules:
            assert mod_path.exists()
            line_count = len(mod_path.read_text(encoding="utf-8").splitlines())
            assert line_count <= max_tools_lines