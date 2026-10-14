# tests/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: 08
import duckdb
import h3
from pathlib import Path
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.utils_assertions import verify_survival, verify_elimination
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder


def test_REG_FLT_SEM_01_semantic(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-SEM-01] Semantic Filter natively exploiting the STRUCT.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {
            "id": "'valid'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'category': 'restaurant', 'confidence': 0.9}",
            "h3_res8": "[123]::BIGINT[]"
        },
        {
            "id": "'bad'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'category': 'shop', 'confidence': 0.9}",
            "h3_res8": "[123]::BIGINT[]"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_sem", contract, rows)

    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature(
        "mock_sem", "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0
    )

    assert verify_survival(memory_db, "out_sem", "valid"), "[REG-FLT-SEM-01] Semantic Filter Violation: Expected entity dropped."
    assert verify_elimination(memory_db, "out_sem", "bad"), "[REG-FLT-SEM-01] Semantic Filter Violation: Unauthorized entity survived."


def test_REG_FLT_GEO_01_building_area(memory_db: duckdb.DuckDBPyConnection) -> None:
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {
            "id": "'large_valid'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 5, 5 5, 5 0, 0 0))'))",
            "theme": "'buildings'",
            "type": "'building'",
            "version": "1",
            "misc": "{'class': 'residential', 'confidence': 0.9}",
            "h3_res8": "[123]::BIGINT[]"
        },
        {
            "id": "'small_dropped'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 4, 4 4, 4 0, 0 0))'))",
            "theme": "'buildings'",
            "type": "'building'",
            "version": "1",
            "misc": "{'class': 'residential', 'confidence': 0.9}",
            "h3_res8": "[123]::BIGINT[]"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract, rows)

    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature(
        "mock_bld",
        "out_bld",
        "buildings",
        "building",
        categories_filter=["residential"],
        confidence_threshold=0.0,
        building_min_area_m2=20.0
    )

    assert verify_survival(memory_db, "out_bld", "large_valid"), "[REG-FLT-GEO-01] Geometric Filter Violation."
    assert verify_elimination(memory_db, "out_bld", "small_dropped"), "[REG-FLT-GEO-01] Geometric Filter Violation."


def test_REG_GEO_04_unified_wkb_building_boundary_tracing(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-04] Validates that Alias 10 captures all boundary H3 cells on both small buildings (< 781 m^2)
    and long-walled buildings (via ring segmentize densification) directly from WGS84 WKB,
    and that Alias 15 preserves them without any ST_AsGeoJSON / ST_Transform recalculation.
    """
    contract_05 = ParquetContractValidator._get_contract(
        "exec_05_ingest_overture_transit", theme="buildings", feature_type="building"
    )
    # Long thin building (~350m long, 4 corners only) crossing multiple Res 10 hexes without intermediate vertices
    poly_wkt = "POLYGON((4.3500 50.8100, 4.3500 50.8101, 4.3550 50.8101, 4.3550 50.8100, 4.3500 50.8100))"
    rows_05 = [{
        "id": "'bld_long_wall'",
        "geometry": f"ST_GeomFromText('{poly_wkt}')",
        "theme": "'buildings'",
        "type": "'building'",
        "version": "1",
        "misc": "{'name': NULL, 'class': 'residential', 'subtype': 'residential', 'is_underground': FALSE, 'has_parts': FALSE, 'height': 10.0, 'num_floors': 2, 'confidence': 0.95}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_raw_bld", contract_05, rows_05)

    idx_proc = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [10])
    idx_proc.process_feature("mock_raw_bld", "out_idx_bld", "buildings", "building")

    res_idx = memory_db.execute("SELECT h3_res10 FROM out_idx_bld WHERE id = 'bld_long_wall'").fetchone()
    assert res_idx is not None and len(res_idx[0]) >= 3, (
        "[REG-GEO-04] Alias 10 failed to capture intermediate H3 cells along a long straight building wall."
    )

    lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
    raw_mid_cell = lat_fn(50.81005, 4.3525, 10)
    expected_mid_cell = raw_mid_cell if isinstance(raw_mid_cell, int) else int(raw_mid_cell, 16)
    assert expected_mid_cell in res_idx[0], (
        "[REG-GEO-04] Mid-wall cell (no corner vertex) missing from Alias 10 h3_res10 array."
    )

    flt_proc = SemanticFilteringProcessor(memory_db)
    flt_proc.process_feature(
        "out_idx_bld",
        "out_flt_bld",
        "buildings",
        "building",
        categories_filter=["residential"],
        confidence_threshold=0.70,
        building_min_area_m2=20.0
    )

    res_flt = memory_db.execute("SELECT h3_res10 FROM out_flt_bld WHERE id = 'bld_long_wall'").fetchone()
    assert res_flt is not None and set(res_flt[0]) == set(res_idx[0]), (
        "[REG-GEO-04] Alias 15 failed to preserve exact upstream h3_res10 cells."
    )

    # Static check: ensure ST_AsGeoJSON is completely eradicated from logic_15_filter_entity_store.py
    logic_15_src = Path("core/logic_15_filter_entity_store.py").read_text(encoding="utf-8")
    assert "ST_AsGeoJSON" not in logic_15_src, (
        "[REG-GEO-04] Forbidden ST_AsGeoJSON reprojection found in core/logic_15_filter_entity_store.py."
    )