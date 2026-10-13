# tests/test_REG_VAL_04_adaptative.py
# VERSION ID: 09
import duckdb
from pathlib import Path
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.logic_26_polyfill_isochrones import IsochronePolyfillProcessor
from core.logic_27_smooth_isochrones import IsochroneSmoothingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory


@patch('requests.Session.post')
def test_REG_VAL_04_strict_res10_scission_schemas(
    mock_post: MagicMock,
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [REG-VAL-04] & [GLOBAL-ARC-47] Strict Res 10 Schema across the 3-Way Isochrone Scission.
    Validates that:
    - Alias 25 outputs strictly (origin_h3_res10, costing, contour, geom_valhalla, is_island).
    - Alias 26 outputs strictly (origin_h3_res10, costing, contour, isochrone_h3_cell, parent_h3_res9).
    - Alias 27 outputs strictly (origin_h3_res10, costing, contour, geom_h3_hull).
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    table_name = ValhallaMockFactory.create_mock_routing_origins(memory_db, "mock_origins")

    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    profile = {"mode": "pedestrian", "contour": 5, "origin_res": 10, "target_res": 10}

    # 1. Alias 25: Raw WKB Extraction
    proc_25 = ValhallaRoutingProcessor(memory_db, config=config_mock)
    proc_25.process_isochrones(
        source_expression=table_name,
        output_table_name="out_iso_25",
        profile=profile
    )
    cols_25 = [r[0] for r in memory_db.execute("DESCRIBE out_iso_25").fetchall()]
    assert cols_25 == ["origin_h3_res10", "costing", "contour", "geom_valhalla", "is_island"]

    raw_pq = tmp_path / "raw_25.parquet"
    memory_db.sql("FROM out_iso_25").write_parquet(raw_pq.as_posix())

    # 2. Alias 26: Flat H3 Polyfill
    proc_26 = IsochronePolyfillProcessor(memory_db, config=config_mock)
    proc_26.process_polyfill(
        raw_iso_expr=f"read_parquet('{raw_pq.as_posix()}')",
        output_table_name="out_iso_26",
        target_res=10
    )
    cols_26 = [r[0] for r in memory_db.execute("DESCRIBE out_iso_26").fetchall()]
    assert cols_26 == ["origin_h3_res10", "costing", "contour", "isochrone_h3_cell", "parent_h3_res9"]

    flat_pq = tmp_path / "flat_26.parquet"
    memory_db.sql("FROM out_iso_26").write_parquet(flat_pq.as_posix())

    # 3. Alias 27: Adaptive Hull Smoothing
    proc_27 = IsochroneSmoothingProcessor(memory_db, config=config_mock)
    proc_27.process_smoothing(
        flat_h3_expr=f"read_parquet('{flat_pq.as_posix()}')",
        output_table_name="out_iso_27",
        profile=profile
    )
    cols_27 = [r[0] for r in memory_db.execute("DESCRIBE out_iso_27").fetchall()]
    assert cols_27 == ["origin_h3_res10", "costing", "contour", "geom_h3_hull"]

    proc_25.cleanup()
    proc_26.cleanup()
    proc_27.cleanup()