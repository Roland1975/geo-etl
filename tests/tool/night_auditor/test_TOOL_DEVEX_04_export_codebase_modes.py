# tests/tool/night_auditor/test_TOOL_DEVEX_04_export_codebase_modes.py
# VERSION ID: 04

from pathlib import Path
import pytest

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.export_codebase import (
    build_active_exclusions,
    export_codebase,
    is_dynamically_excluded,
    is_dynamically_included,
)
from tools.sync_headers import validate_file_header


class TestToolDevex04ExportCodebaseModes(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates Lean, YAML, Full, and --inc / --excl modes of export_codebase.py."""

    def test_TOOL_DEVEX_04_export_codebase_modes_and_header_validation(self) -> None:
        lean_excl = build_active_exclusions("", include_yaml=False, include_all=False)
        assert is_dynamically_excluded("tools/templates/pipeline.html.j2", lean_excl) is True
        assert is_dynamically_excluded("README.md", lean_excl) is True
        assert is_dynamically_excluded("docs/guides/01_bare_metal_and_dood.md", lean_excl) is True
        assert is_dynamically_excluded("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", lean_excl) is True
        assert is_dynamically_excluded("config/contracts/contract_build_super_magnet_store.yaml", lean_excl) is True
        assert is_dynamically_excluded("core/engine.py", lean_excl) is False

        yaml_excl = build_active_exclusions("", include_yaml=True, include_all=False)
        assert is_dynamically_excluded("tools/templates/pipeline.html.j2", yaml_excl) is True
        assert is_dynamically_excluded("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", yaml_excl) is False

        all_excl = build_active_exclusions("", include_yaml=False, include_all=True)
        assert is_dynamically_excluded("tools/templates/pipeline.html.j2", all_excl) is False
        assert is_dynamically_excluded("README.md", all_excl) is False

        inc_pats = ["core/engine.py", "tests/reg/*"]
        assert is_dynamically_included("core/engine.py", inc_pats) is True
        assert is_dynamically_included("tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py", inc_pats) is True
        assert is_dynamically_included("executors/base_executor.py", inc_pats) is False

        with pytest.raises(ValueError, match="Fail-Fast Header Violation"):
            validate_file_header("core/dummy.py", "import os\nprint('missing header')\n")

        with pytest.raises(ValueError, match="Duplicate Header Violation"):
            validate_file_header("core/dummy.py", "# core/dummy.py\n# VERSION ID: 01\nx = 1\n# VERSION ID: 02\n")

        ver = get_latest_doc_version()
        export_codebase(ver, inc_str="core/engine.py")
        export_txt = Path(f"tmp/export_geo-etl_full_{ver}.txt").read_text(encoding="utf-8")
        assert f"{'=' * 40}\nFILE :" not in export_txt
        assert "# core/engine.py\n# VERSION ID:" in export_txt
