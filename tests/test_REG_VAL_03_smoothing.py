# tests/test_REG_VAL_03_smoothing.py
# VERSION ID: TRV36
import duckdb
import pytest
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor

@patch('requests.Session.post')
def test_REG_VAL_03_smoothing_profiles(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-03] Dynamic smoothing.
    Ensures costing and contour bounds inject the correct generalization parameters.
    """
    mock_post.return_value.json.return_value = {"features": [{"geometry": {"type": "Polygon", "coordinates": [[[0,0],[0,1],[1,1],[1,0],[0,0]]]}}]}
    memory_db.execute("CREATE TEMP TABLE mock_poi AS SELECT '1' AS id, 't' as theme, 't' as type, [613046197090779135]::BIGINT[] as h3_res8, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry")
    
    mock_profiles = {"auto": {15: {"denoise": 0.8, "generalize": 500.0}}}
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock", smoothing_profiles=mock_profiles)
    processor.process_isochrones("mock_poi", "out_smooth", "auto", [15])
    
    call_args = mock_post.call_args[1]['json']
    assert call_args['denoise'] == 0.8, "[REG-VAL-03] Smoothing Profile Violation."
    assert call_args['generalize'] == 500.0, "[REG-VAL-03] Smoothing Profile Violation."