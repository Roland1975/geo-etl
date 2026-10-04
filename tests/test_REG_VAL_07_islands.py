# tests/test_REG_VAL_07_islands.py
# VERSION ID: 01
import duckdb
import pytest
import h3
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

@patch('requests.Session.post')
def test_REG_VAL_07_island_detection_true(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-07] Topological Island Detection - Positive Case (Is an Island).
    Simule un polygone microscopique (approx 10x10m) pour 5 minutes d'auto,
    forçant le ratio km²/min sous le seuil configuré de 0.005.
    """
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.3400, 50.8000], [4.3401, 50.8000], [4.3401, 50.8001], [4.3400, 50.8001], [4.3400, 50.8000]]]}}]
    }
    mock_post.return_value.raise_for_status.return_value = None

    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    cell_hex = h3.latlng_to_cell(50.8, 4.34, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 8)
    
    rows = [{
        "id": "'road_tiny'",
        "theme": "'transportation'",
        "type": "'segment'",
        "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649010 665010)'))",
        "h3_res8": f"[{int(cell_hex, 16)}]::BIGINT[]",
        "misc": "{'class': 'primary'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_road_tiny", contract, rows)

    config = get_mock_config()
    config["step_4.island_area_ratio_thresholds"] = {"auto": 0.005}

    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock", config=config)
    processor.process_isochrones("mock_road_tiny", "out_iso_tiny", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})

    res = memory_db.execute("SELECT is_island FROM out_iso_tiny LIMIT 1").fetchone()
    assert res is not None, "La table de sortie est vide."
    assert res[0] is True, "[REG-VAL-07] Island Detection Violation: Le micro-polygone n'a pas été flaggué comme Island."

@patch('requests.Session.post')
def test_REG_VAL_07_island_detection_false(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-07] Topological Island Detection - Negative Case (Valid Network).
    Simule un isochrone large et valide (approx 1x1km) pour 5 minutes d'auto,
    maintenant le ratio km²/min largement au-dessus du seuil de 0.005.
    """
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.80], [4.35, 50.80], [4.35, 50.81], [4.34, 50.81], [4.34, 50.80]]]}}]
    }
    mock_post.return_value.raise_for_status.return_value = None

    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    cell_hex = h3.latlng_to_cell(50.8, 4.34, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 8)
    
    rows = [{
        "id": "'road_large'",
        "theme": "'transportation'",
        "type": "'segment'",
        "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))",
        "h3_res8": f"[{int(cell_hex, 16)}]::BIGINT[]",
        "misc": "{'class': 'primary'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_road_large", contract, rows)

    config = get_mock_config()
    config["step_4.island_area_ratio_thresholds"] = {"auto": 0.005}

    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock", config=config)
    processor.process_isochrones("mock_road_large", "out_iso_large", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})

    res = memory_db.execute("SELECT is_island FROM out_iso_large LIMIT 1").fetchone()
    assert res is not None, "La table de sortie est vide."
    assert res[0] is False, "[REG-VAL-07] Island Detection Violation: Le polygone normal a été faussement flaggué comme Island."