# tests/global_arc/test_GLOBAL_ARC_04_time_capsule.py
# VERSION ID: 02

import pytest
import shutil
from pathlib import Path
from unittest.mock import patch, MagicMock
from main import freeze_run_artifacts
from tests.conftest import get_mock_config

def test_GLOBAL_ARC_04_time_capsule_strict_enforcement(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-04] Time Capsule Consistency & Tollgate.
    Validates that exactly 3 YAMLs and 4 HTMLs are forced into the execution run folder.
    Ensures that missing data contracts violently crash the pipeline before execution starts.
    """
    run_dir = tmp_path / "runs" / "ISO_TEST"
    run_dir.mkdir(parents=True)
    
    config = get_mock_config()
    
    # 1. Simulate the extraction behavior by mocking the payload methods
    mock_pipeline = {"document": {"title": "Test Pipeline"}, "steps": []}
    mock_specs = {"document": {"title": "Test Specs"}, "specifications": []}
    mock_contracts = {"document": {"title": "Test Contracts"}, "contracts": []}
    
    with patch("main.build_consolidated_yaml", side_effect=[mock_pipeline, mock_specs]):
        with patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
            with patch("main._generate_docs") as mock_generate_docs:
                
                # Mock the behavior of _generate_docs to actually physically create the 4 expected HTML files
                def fake_generate_docs(r_dir: Path, ver: str) -> None:
                    html_dir = r_dir / "html"
                    html_dir.mkdir(exist_ok=True)
                    (html_dir / "pipeline.html").touch()
                    (html_dir / "specs.html").touch()
                    (html_dir / "parquet_contracts.html").touch()
                    (html_dir / "configuration.html").touch()
                
                mock_generate_docs.side_effect = fake_generate_docs
                
                # Execute the Time Capsule creation
                freeze_run_artifacts(run_dir, config, "v0.56")
                
                # Verify YAML generation (Tollgate 1)
                yaml_dir = run_dir / "yaml"
                assert (yaml_dir / "pipeline.yaml").exists(), "Missing pipeline.yaml"
                assert (yaml_dir / "specs.yaml").exists(), "Missing specs.yaml"
                assert (yaml_dir / "parquet_contracts.yaml").exists(), "Missing parquet_contracts.yaml"
                
                # Verify HTML generation (Tollgate 2)
                html_dir = run_dir / "html"
                assert (html_dir / "pipeline.html").exists(), "Missing pipeline.html"
                assert (html_dir / "specs.html").exists(), "Missing specs.html"
                assert (html_dir / "parquet_contracts.html").exists(), "Missing parquet_contracts.html"
                assert (html_dir / "configuration.html").exists(), "Missing configuration.html"

def test_GLOBAL_ARC_04_time_capsule_fail_fast(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-04] Time Capsule Consistency & Tollgate.
    Validates the Fail-Fast mechanism: if a required artifact fails to generate,
    the Time Capsule must abort with a FileNotFoundError.
    """
    run_dir = tmp_path / "runs" / "ISO_TEST_FAIL"
    run_dir.mkdir(parents=True)
    config = get_mock_config()
    
    # Intentionally empty the YAML load to break generation
    with patch("main.build_consolidated_yaml", return_value={}):
        with patch("main.ParquetContractValidator._load_yaml", return_value={}):
            
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\].*obligatoire"):
                freeze_run_artifacts(run_dir, config, "v0.56")