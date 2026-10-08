# tests/test_TOOL_AUDIT_02_semantic.py
# VERSION ID: 05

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
                "executor": "exec_semantic_mapping",
                "theme": "places",
                "type": "place",
                "filter_in": "misc.categories.primary"
            },
            {
                "executor": "exec_semantic_mapping",
                "theme": "buildings",
                "type": "building",
                "filter_in": "class"
            }
        ]
    }
    
    with patch.object(ParquetContractValidator, '_load_yaml', return_value=mock_yaml):
        mappings = get_dynamic_filter_mappings()
        
        assert "places_place" in mappings
        assert mappings["places_place"] == "categories.primary", "Prefix 'misc.' should be stripped."
        assert "buildings_building" in mappings
        assert mappings["buildings_building"] == "class"

def test_TOOL_AUDIT_02_mvc_pruning_step_2(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-02] & [UI-PORTAL-01] MVC Pruning validation.
    [DAG-ARCHITECTURE] Targets the 'semantic_filtering' role dynamically.
    """
    run_name = "test_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    
    role_dirs = {"semantic_filtering": run_dir / "alias_filtering"}
    role_dirs["semantic_filtering"].mkdir(parents=True, exist_ok=True)
    
    mock_step2_data = {
        "places_place": {
            "step": "semantic_filtering",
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
            "contextual": {"random_tag": None, "categories.primary": None},
            "misc_all": {"random_tag": {"pct": 100.0, "unique": 1}, "categories.primary": {"pct": 100.0, "unique": 1}},
            "distributions": {"theme": {"null_pct": 0.0, "values": []}, "type": {"null_pct": 0.0, "values": []}, "cat_primary": {"null_pct": 0.0, "values": []}, "confidence": {"null_pct": 0.0, "values": []}},
            "spatial": {}
        }
    }
    
    yaml_path = role_dirs["semantic_filtering"] / "audit_alias_filtering.yaml"
    with open(yaml_path, 'w', encoding='utf-8') as f:
        yaml.dump(mock_step2_data, f)
        
    filter_mappings = {"places_place": "categories.primary"}
    
    results = load_and_prune_semantic_audits(run_dir, filter_mappings, role_dirs)
    
    assert "semantic_filtering_places_place" in results, "Aggregated key was not correctly re-injected."
    data = results["semantic_filtering_places_place"]
    
    assert "categories.primary" in data["root_columns"]
    assert "random_root" not in data["root_columns"]
    
    semantic = data["semantic"]
    assert "cat_primary" in semantic, "Target filter must survive the MVC pruning."
    assert "confidence" not in semantic, "Non-target semantic field should be pruned."