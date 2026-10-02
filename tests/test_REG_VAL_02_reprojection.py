# tests/test_REG_VAL_02_reprojection.py
# VERSION ID: 03
import duckdb
import pytest
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

@patch('requests.Session.post')
def test_REG_VAL_02_reprojection(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-02] Isochrone Reprojection.
    Ensures Valhalla WGS84 outputs are forcibly reprojected to EPSG:3812 on the geom_valhalla field.
    Strictly utilizes SSOT Mocks [GLOBAL-ARC-28].
    """
    # Valid Brussels WGS84 coordinates from Valhalla JSON mock
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    
    # Strictly valid Belgian Lambert 2008 coordinates (EPSG:3812) with habitable road class
    rows = [{
        "id": "'1'", 
        "theme": "'transportation'", 
        "type": "'segment'", 
        "h3_res8": "[613046197090779135]::BIGINT[]", 
        "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))",
        "misc": "{'class': 'primary'}"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_poi", contract, rows)
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock", config=get_mock_config())
    processor.process_isochrones("mock_poi", "out_iso", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})
    
    res = memory_db.execute("SELECT ST_XMin(geom_valhalla) FROM out_iso").fetchone()
    xmin = float(res[0]) if res and res[0] is not None else 0.0
    
    # Valid X coordinates in Lambert 2008 are around 649000. If reprojection failed, it would remain around 4.34.
    assert xmin > 600000, "[REG-VAL-02] Reprojection Failure: Valhalla output was not successfully transformed to EPSG:3812."