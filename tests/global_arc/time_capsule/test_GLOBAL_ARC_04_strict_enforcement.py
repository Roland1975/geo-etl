# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_strict_enforcement.py
# VERSION ID: 01

from unittest.mock import patch

from main import freeze_run_artifacts
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin


class TestGlobalArc04StrictEnforcement(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-04] Validates that 3 YAMLs and all mandatory HTMLs are frozen into the run directory."""

    def test_GLOBAL_ARC_04_time_capsule_strict_enforcement(self) -> None:
        run_dir = self.make_run_dir("ISO_TEST")
        mock_pipeline, mock_specs, mock_contracts = self.mock_yaml_payloads()

        with patch("main.build_consolidated_yaml", side_effect=[mock_pipeline, mock_specs]):
            with patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
                freeze_run_artifacts(run_dir, self.config, "v1.10")

        yaml_dir = run_dir / "yaml"
        assert (yaml_dir / "pipeline.yaml").exists()
        assert (yaml_dir / "specs.yaml").exists()
        assert (yaml_dir / "parquet_contracts.yaml").exists()

        html_dir = run_dir / "html"
        for expected_html in self.EXPECTED_HTML_FILES:
            assert (html_dir / expected_html).exists(), f"Missing {expected_html} in Time Capsule html/"

        readme_html = (html_dir / "README.html").read_text(encoding="utf-8")
        assert "01_bare_metal_and_dood.html" in readme_html
        assert "<table" in readme_html