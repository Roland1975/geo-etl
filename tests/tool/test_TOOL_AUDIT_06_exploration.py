# tests/tool/test_TOOL_AUDIT_06_exploration.py
# VERSION ID: 05
import duckdb
from pathlib import Path
from unittest.mock import patch, MagicMock

from steps.qa_40_exploration import run_exploration_audit
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder


@patch("steps.qa_40_exploration.Environment")
def test_TOOL_AUDIT_06_exploration_resilience(
    mock_jinja_env: MagicMock,
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [TOOL-AUDIT-06] Data Exploration Resilience.
    Validates that the SQL exploration safely handles missing files or sparse schemas
    [GLOBAL-ARC-15] without crashing the pipeline.
    [GLOBAL-ARC-28] Imports ContractMockBuilder strictly from tests.utils_mock.
    """
    mock_template = MagicMock()
    mock_jinja_env.return_value.get_template.return_value = mock_template
    mock_template.render.return_value = "<html>Mock</html>"

    filtered_dir = tmp_path / "semantic_filtering"
    filtered_dir.mkdir()

    # Generate a valid but sparse POI Parquet to test [GLOBAL-ARC-15]
    contract_places = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    rows_places = [{"id": "'poi-1'", "misc": "{'name': 'sparse_cafe'}"}]
    ContractMockBuilder.create_table(memory_db, "mock_sparse_places", contract_places, rows_places)

    pq_places = filtered_dir / "places_place_test.parquet"
    memory_db.execute(f"COPY mock_sparse_places TO '{pq_places.as_posix()}' (FORMAT PARQUET)")

    role_dirs = {"semantic_filtering": filtered_dir}

    # Should not raise any exceptions despite the sparse schema missing expected nested JSON keys
    run_exploration_audit("test_run", tmp_path, memory_db, role_dirs, tmp_path)

    assert mock_template.render.call_count == 1

    call_kwargs = mock_template.render.call_args[1]
    assert "Sparse" in call_kwargs["poi_html"] or "Error" not in call_kwargs["poi_html"], (
        "POI Exploration did not handle sparse schema gracefully."
    )
    assert "No transportation segment data found" in call_kwargs["net_html"], (
        "Network missing state wasn't handled."
    )