# tests/test_TOOL_AUDIT_02_semantic.py
# VERSION ID: 04

import pytest
import yaml
from pathlib import Path
from unittest.mock import patch

from steps.step_99_semantic import get_dynamic_filter_mappings, load_and_prune_semantic_audits
from core.parquet_contracts import ParquetContractValidator

def test_TOOL_AUDIT_02_dynamic_filter_extraction() -> None:
    """
    [REG-DL-01] Validates that get_dynamic_filter_mappings correctly extracts 
    the 'filter_in' attributes from the SSOT YAML without the 'misc.' prefix.
    """
    mock_yaml = {
        "contracts": [
            {
                "step": "Step 0: Raw Network Extraction",
                "theme": "places",
                "type": "place",
                "filter_in": "misc.categories.primary"
            },
            {
                "step": "Step 0: Raw Network Extraction",
                "theme": "buildings",
                "type": "building",
                "filter_in": "class"
            },
            {
                "step": "Step 1: Other",
                "theme": "ignore",
                "type": "me",
                "filter_in": "misc.invalid"
            }
        ]
    }
    
    with patch.object(ParquetContractValidator, '_load_yaml', return_value=mock_yaml):
        mappings = get_dynamic_filter_mappings()
        
        assert "places_place" in mappings
        assert mappings["places_place"] == "categories.primary", "Prefix 'misc.' should be stripped."
        assert "buildings_building" in mappings
        assert mappings["buildings_building"] == "class"
        assert "ignore_me" not in mappings, "Should only parse Step 0 contracts as the SSOT root."

def test_TOOL_AUDIT_02_mvc_pruning_step_2(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-02] & [UI-PORTAL-01] MVC Pruning validation.
    Ensures that Python rigorously prunes the dictionaries for Step 2 datasets,
    dropping any semantic attribute not matching the SSOT filter_in target to keep
    the UI perfectly legible. Decoupled from DuckDB, it now tests the YAML loader natively.
    """
    run_name = "test_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    step2_dir = run_dir / "step_2"
    step2_dir.mkdir(parents=True, exist_ok=True)
    
    # 1. Build a mock YAML audit file simulating Step 2 output with clean 'theme_type' key
    mock_step2_data = {
        "places_place": {
            "step": "step_2",
            "theme": "places",
            "type": "place",
            "total_rows": 1,
            "root_columns": {
                "categories.primary": {"pct": 100.0, "unique": 1},
                "random_root": {"pct": 100.0, "unique": 1}
            },
            "common": {
                "id": {"pct": 100.0, "unique": 1},
                "geometry": {"pct": 100.0, "unique": 1}
            },
            "semantic": {
                "cat_primary": {"pct": 100.0, "unique": 1},
                "confidence": {"pct": 100.0, "unique": 1},
                "cat_alternate": {"pct": 100.0, "unique": 1}
            },
            "contextual": {
                "random_tag": None,
                "categories.primary": None
            },
            "misc_all": {
                "random_tag": {"pct": 100.0, "unique": 1},
                "categories.primary": {"pct": 100.0, "unique": 1}
            },
            "distributions": {
                "theme": {"null_pct": 0.0, "values": []},
                "type": {"null_pct": 0.0, "values": []},
                "cat_primary": {"null_pct": 0.0, "values": []},
                "confidence": {"null_pct": 0.0, "values": []}
            },
            "spatial": {}
        }
    }
    
    yaml_path = step2_dir / "audit_step_2.yaml"
    with open(yaml_path, 'w', encoding='utf-8') as f:
        yaml.dump(mock_step2_data, f)
        
    # Targeting specific primary categories
    filter_mappings = {"places_place": "categories.primary"}
    step_dirs = {"step_2": step2_dir}
    
    # 2. Execute the MVC pruner
    results = load_and_prune_semantic_audits(run_dir, filter_mappings, step_dirs)
    
    assert "step_2_places_place" in results, "Aggregated key was not correctly re-injected."
    
    data = results["step_2_places_place"]
    
    # Assertion 1: Root Dictionary Pruning
    assert "categories.primary" in data["root_columns"]
    assert "random_root" not in data["root_columns"]
    
    # Assertion 2: Semantic Dictionary Pruning
    semantic = data["semantic"]
    assert "cat_primary" in semantic, "Target filter must survive the MVC pruning."
    assert "confidence" not in semantic, "Non-target semantic field 'confidence' should be pruned."
    assert "cat_alternate" not in semantic, "Non-target semantic field 'cat_alternate' should be pruned."
    
    # Assertion 3: Contextual / Misc_all Pruning
    assert "categories.primary" in data["contextual"]
    assert "random_tag" not in data["contextual"], "Contextual fields must be pruned if they don't match."
    
    # Assertion 4: Distribution Pruning
    distributions = data["distributions"]
    assert "theme" in distributions, "Base structural distribution must survive."
    assert "type" in distributions, "Base structural distribution must survive."
    assert "cat_primary" in distributions, "Target distribution must survive."
    assert "confidence" not in distributions, "Non-target distribution must be pruned."