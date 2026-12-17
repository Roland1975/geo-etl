# tests/global_arc/config/test_GLOBAL_ARC_28_test_override_delta.py

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
import pytest

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
import tests.conftest as conftest_mod
from tests.conftest import get_mock_config
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc28TestOverrideDelta(ConfigSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-28] Validates that test configuration dynamically overrides config/ini/*.ini
    via a generated tmp/test_override.ini file, prints the delta table, and forbids static mock fragments.
    """

    def test_GLOBAL_ARC_28_dynamic_test_override_ini_and_console_delta(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        mock_cfg_dir = Path("tests/mock_config")
        static_fragments = [
            p.name for p in mock_cfg_dir.glob("*.py") if p.name != "__init__.py"
        ]
        assert static_fragments == [], (
            f"[GLOBAL-ARC-28] Static mock config fragments must be deleted: {static_fragments}"
        )

        custom_override_dir = self.tmp_path / "test_override"
        cfg = get_mock_config(override_dir=custom_override_dir)
        override_file = custom_override_dir / "test_override.ini"

        assert override_file.exists()
        override_content = override_file.read_text(encoding="utf-8")
        assert "[engine]\nmode = memory" in override_content
        assert "[global]" in override_content and "active_toi = test_toi" in override_content

        captured = capsys.readouterr().out
        assert "TEST CONFIG OVERRIDE DELTA" in captured
        assert "[engine] mode" in captured and "memory" in captured
        assert "[global] active_toi" in captured and "test_toi" in captured

        assert cfg["engine.mode"] == "memory"
        assert cfg["global.active_toi"] == "test_toi"
        assert cfg["global.toi_name"] == "test_toi"
        assert cfg["global.cpu_max_workers"] == 2
        assert (
            cfg["global.export_validation_max_lines_subreports"]
            == CONFIG["global.export_validation_max_lines_subreports"]
        )

        # Verify atexit.register registration for default PID override dir (unit check)
        prev_cache, prev_printed = conftest_mod._CACHED_TEST_CONFIG, conftest_mod._DELTA_PRINTED
        expected_pid_dir = Path(tempfile.gettempdir()) / f"geo_etl_test_override_{os.getpid()}"
        try:
            conftest_mod._CACHED_TEST_CONFIG = None
            with patch("tests.conftest.atexit.register") as mock_reg:
                get_mock_config(override_dir=None)
            mock_reg.assert_called_once_with(shutil.rmtree, expected_pid_dir, True)
        finally:
            conftest_mod._CACHED_TEST_CONFIG = prev_cache
            conftest_mod._DELTA_PRINTED = prev_printed

        # Verify real process-exit cleanup of /tmp/geo_etl_test_override_<pid> (end-to-end check)
        proc = subprocess.run(
            [sys.executable, "-c", "import os; from tests.conftest import get_mock_config; get_mock_config(); print(os.getpid())"],
            capture_output=True,
            text=True,
            check=True,
        )
        sub_pid = proc.stdout.strip().splitlines()[-1].strip()
        assert sub_pid.isdigit()
        assert not (Path(tempfile.gettempdir()) / f"geo_etl_test_override_{sub_pid}").exists()