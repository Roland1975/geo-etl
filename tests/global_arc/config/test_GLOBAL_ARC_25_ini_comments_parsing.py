# tests/global_arc/config/test_GLOBAL_ARC_25_ini_comments_parsing.py
# VERSION ID: 01

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25IniCommentsParsing(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Validates that inline comments (; or #) are stripped by load_config without type corruption."""

    def test_GLOBAL_ARC_25_ini_inline_comments_parsing(self) -> None:
        ini_file = self.tmp_path / "00_test_comments.ini"
        ini_file.write_text(
            "[stage_test]\n"
            "# Full comment line\n"
            "enabled = True ; Activated parameter with space\n"
            "is_valid = False#Deactivated parameter attached to hash\n"
            "max_threads = 8 ; Resolution with 8 threads\n"
            "resolutions = [8, 9, 10] ; Array with comment\n"
            'name = "Uccle" # Comment after quotes\n',
            encoding="utf-8",
        )

        config = load_config(ini_dir_name=self.tmp_path.as_posix())
        assert config["stage_test.enabled"] is True
        assert config["stage_test.is_valid"] is False
        assert config["stage_test.max_threads"] == 8
        assert config["stage_test.resolutions"] == [8, 9, 10]
        assert config["stage_test.name"] == "Uccle"