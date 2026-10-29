# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_sync_headers_relocation.py
# VERSION ID: 01

from tests.base_test import BaseGeoETLTest
from tools.sync_headers import sync_all_headers, validate_file_header


class TestGlobalArc31SyncHeadersRelocation(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Validates auto-hydration of empty __init__.py and header path relocation in sync_all_headers()."""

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

        updated_first = sync_all_headers(root_dir=self.tmp_path)
        assert updated_first == 2

        init_content = empty_init.read_text(encoding="utf-8")
        assert init_content == "# tests/reg/super_entity/__init__.py\n# VERSION ID: 01\n"
        validate_file_header("tests/reg/super_entity/__init__.py", init_content)

        relocated_content = relocated_test.read_text(encoding="utf-8")
        assert relocated_content.startswith(
            "# tests/reg/super_entity/test_REG_SUPER_01_bilingual_ingest.py\n# VERSION ID: 01\n"
        )
        validate_file_header("tests/reg/super_entity/test_REG_SUPER_01_bilingual_ingest.py", relocated_content)

        assert sync_all_headers(root_dir=self.tmp_path) == 0