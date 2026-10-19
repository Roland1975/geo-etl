# tests/global_arc/test_GLOBAL_ARC_04_time_capsule.py
# VERSION ID: 04

import pytest
from pathlib import Path
from unittest.mock import patch
from main import freeze_run_artifacts
from tools.generate_docs import generate_html_docs
from tests.conftest import get_mock_config


def test_GLOBAL_ARC_04_time_capsule_strict_enforcement(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-04] Time Capsule Consistency & Tollgate.
    Validates that 3 YAMLs and all mandatory HTMLs (4 YAML dashboards + README.html + guides/*.html)
    are forced into the execution run folder.
    """
    run_dir = tmp_path / "runs" / "ISO_TEST"
    run_dir.mkdir(parents=True)

    config = get_mock_config()

    mock_pipeline = {"document": {"title": "Test Pipeline"}, "steps": []}
    mock_specs = {"document": {"title": "Test Specs"}, "specifications": []}
    mock_contracts = {"document": {"title": "Test Contracts"}, "contracts": []}

    with patch("main.build_consolidated_yaml", side_effect=[mock_pipeline, mock_specs]):
        with patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
            freeze_run_artifacts(run_dir, config, "v1.10")

            yaml_dir = run_dir / "yaml"
            assert (yaml_dir / "pipeline.yaml").exists(), "Missing pipeline.yaml"
            assert (yaml_dir / "specs.yaml").exists(), "Missing specs.yaml"
            assert (yaml_dir / "parquet_contracts.yaml").exists(), "Missing parquet_contracts.yaml"

            html_dir = run_dir / "html"
            for expected_html in [
                "pipeline.html",
                "specs.html",
                "parquet_contracts.html",
                "configuration.html",
                "README.html",
                "01_bare_metal_and_dood.html",
                "02_concurrency_and_scale_up.html",
                "03_valhalla_and_gtfs_baseline.html",
            ]:
                assert (html_dir / expected_html).exists(), f"Missing {expected_html} in Time Capsule html/"

            readme_html = (html_dir / "README.html").read_text(encoding="utf-8")
            assert "01_bare_metal_and_dood.html" in readme_html, "Relative guide links in README.html must point to .html"
            assert "<table" in readme_html, "Markdown tables in README.md must render as HTML tables."


def test_GLOBAL_ARC_04_time_capsule_fail_fast(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-04] Time Capsule Consistency & Tollgate.
    Validates the Fail-Fast mechanism: if a required artifact fails to generate,
    the Time Capsule must abort with a FileNotFoundError.
    """
    run_dir = tmp_path / "runs" / "ISO_TEST_FAIL"
    run_dir.mkdir(parents=True)
    config = get_mock_config()

    with patch("main.build_consolidated_yaml", return_value={}):
        with patch("main.ParquetContractValidator._load_yaml", return_value={}):
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\].*obligatoire"):
                freeze_run_artifacts(run_dir, config, "v1.10")


def test_GLOBAL_ARC_04_generate_html_docs_standalone(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-04] Validates standalone CLI mode (refresh_yaml=True) on a fresh run directory
    without pre-existing yaml/ files.
    """
    run_dir = tmp_path / "run_standalone"
    generate_html_docs(run_dir, "v1.10", refresh_yaml=True)

    assert (run_dir / "yaml" / "parquet_contracts.yaml").exists()
    assert (run_dir / "yaml" / "pipeline.yaml").exists()
    assert (run_dir / "yaml" / "specs.yaml").exists()
    assert (run_dir / "html" / "README.html").exists()
    assert (run_dir / "md" / "README.md").exists()