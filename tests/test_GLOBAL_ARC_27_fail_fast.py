# tests/test_GLOBAL_ARC_27_fail_fast.py
# VERSION ID: TGA27
import duckdb
import pytest
import requests
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor

@patch('requests.Session.post')
def test_GLOBAL_ARC_27_fail_fast_routing(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling (Fail-Fast).
    Validates that network interruptions are explicitly bubbled up.
    """
    mock_post.side_effect = requests.exceptions.ConnectionError("API Down")
    memory_db.execute("CREATE TEMP TABLE mock_rout AS SELECT '1' AS id, ST_Multi(ST_GeomFromText('POINT(148 169)')) AS geometry")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    with pytest.raises(duckdb.InvalidInputException, match=r"API Down"):
        processor.process_isochrones("mock_rout", "out_fail", "auto", [5])