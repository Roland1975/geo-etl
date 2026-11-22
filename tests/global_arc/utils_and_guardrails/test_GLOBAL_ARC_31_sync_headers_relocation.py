# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_sync_headers_relocation.py

import pytest

from tests.base_test import BaseGeoETLTest
from tools.sync_headers import sync_all_headers, validate_file_header


class TestGlobalArc31SyncHeadersRelocation(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Validates 1-line header sync, empty __init__.py hydration, obsolete VERSION ID stripping & Fail-Fast rejection."""

    def test_GLOBAL_ARC_31_sync_headers_empty_init_and_relocation(self) -> None:
        suite_dir = self.tmp_path / "tests" / "reg" / "super_entity"
        suite_dir.mkdir(parents=True)

        empty_init = suite_dir / "__init__.py"
        empty_init.write_text("", encoding="utf-8")

        relocated_test = suite_dir / "test_REG_SUPER_01_bilingual_ingest.py"
        relocated_test.write_text(
            "# tests/reg/test_REG_SUPER_01_bilingual_ingest.py\n"
            "# VERSION ID: 01\n\n"
            "def test_dummy() -> None:\n"
            "    assert True\n",
            encoding="utf-8",
        )

        tools_dir = self.tmp_path / "tools"
        tools_dir.mkdir(parents=True)
        sh_file = tools_dir / "sample.sh"
        sh_file.write_text(
            "#!/bin/bash\n# tools/sample.sh\n# VERSION ID: 03\necho ok\n",
            encoding="utf-8",
        )

        tpl_dir = tools_dir / "templates"
        tpl_dir.mkdir(parents=True)
        j2_file = tpl_dir / "sample.html.j2"
        j2_file.write_text(
            "<!-- tools/templates/sample.html.j2 -->\n<!-- VERSION ID: TPL01 -->\n<p>ok</p>\n",
            encoding="utf-8",
        )

        ov_dir = self.tmp_path / "override"
        ov_dir.mkdir(parents=True)
        ov_ver = ov_dir / "ISO_test_override.ini"
        ov_ver.write_text(
            "; override/ISO_test_override.ini\n; VERSION ID: 01\n[global]\nactive_toi = brussels\n",
            encoding="utf-8",
        )
        ov_nohdr = ov_dir / "ISO_nohdr_override.ini"
        ov_nohdr.write_text("[global]\nactive_toi = brussels\n", encoding="utf-8")

        legit_comment = tools_dir / "legit_comment.py"
        legit_comment.write_text(
            "# tools/legit_comment.py\n# Normal comment line 2\nx = 1\n",
            encoding="utf-8",
        )

        updated_first = sync_all_headers(root_dir=self.tmp_path)
        assert updated_first == 6

        init_content = empty_init.read_text(encoding="utf-8")
        assert init_content == "# tests/reg/super_entity/__init__.py\n"
        validate_file_header("tests/reg/super_entity/__init__.py", init_content)

        relocated_content = relocated_test.read_text(encoding="utf-8")
        assert relocated_content == (
            "# tests/reg/super_entity/test_REG_SUPER_01_bilingual_ingest.py\n\n"
            "def test_dummy() -> None:\n"
            "    assert True\n"
        )
        validate_file_header("tests/reg/super_entity/test_REG_SUPER_01_bilingual_ingest.py", relocated_content)

        assert sh_file.read_text(encoding="utf-8") == "#!/bin/bash\n# tools/sample.sh\necho ok\n"
        validate_file_header("tools/sample.sh", sh_file.read_text(encoding="utf-8"))

        assert j2_file.read_text(encoding="utf-8") == "<!-- tools/templates/sample.html.j2 -->\n<p>ok</p>\n"
        validate_file_header("tools/templates/sample.html.j2", j2_file.read_text(encoding="utf-8"))

        assert ov_ver.read_text(encoding="utf-8") == "; override/ISO_test_override.ini\n[global]\nactive_toi = brussels\n"
        validate_file_header("override/ISO_test_override.ini", ov_ver.read_text(encoding="utf-8"))

        assert ov_nohdr.read_text(encoding="utf-8") == "; override/ISO_nohdr_override.ini\n[global]\nactive_toi = brussels\n"
        validate_file_header("override/ISO_nohdr_override.ini", ov_nohdr.read_text(encoding="utf-8"))

        assert legit_comment.read_text(encoding="utf-8") == "# tools/legit_comment.py\n# Normal comment line 2\nx = 1\n"
        validate_file_header("tools/legit_comment.py", legit_comment.read_text(encoding="utf-8"))

        with pytest.raises(ValueError, match="Obsolete VERSION ID Header Violation"):
            validate_file_header("core/bad.py", "# core/bad.py\n# VERSION ID: 01\nx = 1\n")
        with pytest.raises(ValueError, match="Obsolete VERSION ID Header Violation"):
            validate_file_header("core/bad.py", "# core/bad.py\nx = 1\n# VERSION ID: 02\n")

        assert sync_all_headers(root_dir=self.tmp_path) == 0