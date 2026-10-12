# tests/test_REG_VAL_07_islands.py
# VERSION ID: 03
import duckdb
import pytest
import h3
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_07_island_detection_true(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-07] Topological Island Detection - Positive Case (Is an Island).
    Simule un polygone microscopique (approx 10x10m) pour 5 minutes d'auto,
    forçant le ratio km²/min sous le seuil configuré de 0.005.
    [GLOBAL-ARC-28] Utilizes ContractMockBuilder strictly via ValhallaMockFactory.
    """
    # Custom micro-coordinates for the island test
    coords = [[[4.3400, 50.8000], [4.3401, 50.8000], [4.3401, 50.8001], [4.3400, 50.8001], [4.3400, 50.8000]]]
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post, coords=coords)

    cell_hex = h3.latlng_to_cell(50.8, 4.34, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 8)
    
    table_name = ValhallaMockFactory.create_mock_transportation_segment(
        memory_db, "mock_road_tiny", h3_res=8, h3_index=int(cell_hex, 16), include_siblings=True,
        geometry="ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649010 665010)'))"
    )

    config = get_mock_config()
    config["alias_25__build_isochrones.island_area_ratio_thresholds"] = {"auto": 0.005}

    processor = ValhallaRoutingProcessor(memory_db, api_url="http://mock", config=config)
    processor.process_isochrones(table_name, "out_iso_tiny", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})

    res = memory_db.execute("SELECT is_island FROM out_iso_tiny LIMIT 1").fetchone()
    assert res is not None, "La table de sortie est vide."
    assert res[0] is True, "[REG-VAL-07] Island Detection Violation: Le micro-polygone n'a pas été flaggué comme Island."

@patch('requests.Session.post')
def test_REG_VAL_07_island_detection_false(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-07] Topological Island Detection - Negative Case (Valid Network).
    Simule un isochrone large et valide (approx 1x1km) pour 5 minutes d'auto,
    maintenant le ratio km²/min largement au-dessus du seuil de 0.005.
    [GLOBAL-ARC-28] Utilizes ContractMockBuilder strictly via ValhallaMockFactory.
    """
    # Custom macro-coordinates for the valid network test
    coords = [[[4.34, 50.80], [4.35, 50.80], [4.35, 50.81], [4.34, 50.81], [4.34, 50.80]]]
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post, coords=coords)

    cell_hex = h3.latlng_to_cell(50.8, 4.34, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 8)
    
    table_name = ValhallaMockFactory.create_mock_transportation_segment(
        memory_db, "mock_road_large", h3_res=8, h3_index=int(cell_hex, 16), include_siblings=True,
        geometry="ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))"
    )

    config = get_mock_config()
    config["alias_25__build_isochrones.island_area_ratio_thresholds"] = {"auto": 0.005}

    processor = ValhallaRoutingProcessor(memory_db, api_url="http://mock", config=config)
    processor.process_isochrones(table_name, "out_iso_large", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})

    res = memory_db.execute("SELECT is_island FROM out_iso_large LIMIT 1").fetchone()
    assert res is not None, "La table de sortie est vide."
    assert res[0] is False, "[REG-VAL-07] Island Detection Violation: Le polygone normal a été faussement flaggué comme Island."