# tests/tool/test_TOOL_AUDIT_02_semantic.py
# VERSION ID: 05
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path
from steps.qa_40_semantic import run_semantic_matrix_audit, load_and_prune_semantic_audits

@patch("steps.qa_40_semantic.generate_step_html")
@patch("steps.qa_40_semantic.generate_compare_html")
@patch("steps.qa_40_semantic.get_ini_filters")
@patch("steps.qa_40_semantic.get_dynamic_filter_mappings")
@patch("steps.qa_40_semantic.load_and_prune_semantic_audits")
def test_TOOL_AUDIT_02_semantic_matrix_orchestration(
    mock_load_prune: MagicMock,
    mock_mappings: MagicMock,
    mock_ini: MagicMock,
    mock_gen_comp: MagicMock,
    mock_gen_step: MagicMock,
    tmp_path: Path
) -> None:
    """
    [TOOL-AUDIT-02] Semantic Matrix Generation.
    Validates that the decoupled MVC controller correctly orchestrates
    the HTML generation without requiring a DuckDB connection.
    """
    mock_mappings.return_value = {"places_place": "categories.primary"}
    mock_ini.return_value = {"places_place": ["cafe", "restaurant"]}
    
    mock_load_prune.return_value = {
        "semantic_mapping_places_place": {"step": "semantic_mapping", "root_columns": {}},
        "semantic_filtering_places_place": {"step": "semantic_filtering", "root_columns": {}}
    }
    
    role_dirs = {
        "semantic_mapping": tmp_path / "semantic_mapping",
        "semantic_filtering": tmp_path / "semantic_filtering"
    }
    
    run_semantic_matrix_audit("test_run", tmp_path, role_dirs, tmp_path)
    
    assert mock_gen_step.call_count == 3, "Expected generate_step_html to be called exactly 3 times (mapping, indexing, filtering)."
    assert mock_gen_comp.call_count == 1, "Expected generate_compare_html to be called exactly once."