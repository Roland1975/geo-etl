# tests/test_REG_VAL_02_reprojection.py
# VERSION ID: TRV36
import duckdb
import pytest
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor

@patch('requests.Session.post')
def test_REG_VAL_02_reprojection(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-02] Isochrone Reprojection.
    Ensures Valhalla WGS84 outputs are forcibly reprojected to EPSG:3812.
    """
    mock_post.return_value.json.return_value = {"features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]}
    memory_db.execute("CREATE TEMP TABLE mock_poi AS SELECT '1' AS id, 't' as theme, 't' as type, [613046197090779135]::BIGINT[] as h3_res8, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    processor.process_isochrones("mock_poi", "out_iso", "auto", [5])
    
    res = memory_db.execute("SELECT ST_XMin(isochrone_geom) FROM out_iso").fetchone()
    xmin = float(res[0]) if res and res[0] is not None else 0.0
    assert xmin > 10000, "[REG-VAL-02] Reprojection Failure to EPSG:3812."