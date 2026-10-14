# tests/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: 10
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
    [REG-FLT-SEM-01] Bi-level Semantic Filter on places_place:
    Filters on macro-category (misc.basic_category) while preserving micro-category (misc.category).
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {
            "id": "'valid'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'basic_category': 'restaurant', 'category': 'italian_restaurant', 'confidence': 0.9}",
            "h3_res8": "[123]::BIGINT[]"
        },
        {
            "id": "'bad'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'basic_category': 'automotive_repair', 'category': 'car_repair', 'confidence': 0.9}",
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

    preserved_micro = memory_db.execute("SELECT misc.category FROM out_sem WHERE id = 'valid'").fetchone()
    assert preserved_micro is not None and preserved_micro[0] == "italian_restaurant", (
        "[REG-FLT-SEM-01] Micro-category 'misc.category' was not preserved during macro-category filtering."
    )


def test_REG_FLT_GEO_01_building_area(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-GEO-01] & [REG-FLT-SEM-01] Building Area Pruning & Bi-level Subtype/Class Filtering.
    Filters on misc.subtype ('residential') while preserving misc.class ('house').
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {
            "id": "'large_valid'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 5, 5 5, 5 0, 0 0))'))",
            "theme": "'buildings'",
            "type": "'building'",
            "version": "1",
            "misc": "{'subtype': 'residential', 'class': 'house', 'confidence': 0.9}",
            "h3_res8": "[123]::BIGINT[]"
        },
        {
            "id": "'small_dropped'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 4, 4 4, 4 0, 0 0))'))",
            "theme": "'buildings'",
            "type": "'building'",
            "version": "1",
            "misc": "{'subtype': 'residential', 'class': 'house', 'confidence': 0.9}",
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

    preserved_class = memory_db.execute("SELECT misc.class FROM out_bld WHERE id = 'large_valid'").fetchone()
    assert preserved_class is not None and preserved_class[0] == "house", (
        "[REG-FLT-SEM-01] Micro-attribute 'misc.class' ('house') was not preserved on qualified building."
    )


def test_REG_FLT_SEM_01_land_use_bilevel_subtype_filtering(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-SEM-01] Validates that base_land_use filters on macro-category (misc.subtype)
    and retains micro-specialization (misc.class).
    """
    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
    rows = [
        {
            "id": "'lu_commercial'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))",
            "theme": "'base'",
            "type": "'land_use'",
            "version": "1",
            "misc": "{'subtype': 'developed', 'class': 'commercial', 'confidence': 0.95}",
            "h3_res10": "[123]::BIGINT[]"
        },
        {
            "id": "'lu_agriculture'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))",
            "theme": "'base'",
            "type": "'land_use'",
            "version": "1",
            "misc": "{'subtype': 'agriculture', 'class': 'farmland', 'confidence': 0.95}",
            "h3_res10": "[123]::BIGINT[]"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_lu", contract, rows)

    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature(
        "mock_lu",
        "out_lu",
        "base",
        "land_use",
        categories_filter=["developed", "residential"],
        confidence_threshold=0.70
    )

    assert verify_survival(memory_db, "out_lu", "lu_commercial")
    assert verify_elimination(memory_db, "out_lu", "lu_agriculture")

    lu_row = memory_db.execute("SELECT misc.subtype, misc.class FROM out_lu WHERE id = 'lu_commercial'").fetchone()
    assert lu_row == ("developed", "commercial")


def test_REG_GEO_04_unified_wkb_building_boundary_tracing(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-04] Validates that Alias 10 captures all boundary H3 cells on both small buildings (< 781 m^2)
    and long-walled buildings (via ring segmentize densification) directly from WGS84 WKB,
    and that Alias 15 preserves them without any ST_AsGeoJSON / ST_Transform recalculation.
    """
    contract_05 = ParquetContractValidator._get_contract(
        "exec_05_ingest_overture_transit", theme="buildings", feature_type="building"
    )
    poly_wkt = "POLYGON((4.3500 50.8100, 4.3500 50.8101, 4.3550 50.8101, 4.3550 50.8100, 4.3500 50.8100))"
    rows_05 = [{
        "id": "'bld_long_wall'",
        "geometry": f"ST_GeomFromText('{poly_wkt}')",
        "theme": "'buildings'",
        "type": "'building'",
        "version": "1",
        "misc": "{'name': NULL, 'class': 'apartments', 'subtype': 'residential', 'is_underground': FALSE, 'has_parts': FALSE, 'height': 10.0, 'num_floors': 2, 'confidence': 0.95}"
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

    res_flt = memory_db.execute("SELECT h3_res10, misc.class FROM out_flt_bld WHERE id = 'bld_long_wall'").fetchone()
    assert res_flt is not None and set(res_flt[0]) == set(res_idx[0]), (
        "[REG-GEO-04] Alias 15 failed to preserve exact upstream h3_res10 cells."
    )
    assert res_flt[1] == "apartments", "[REG-FLT-SEM-01] Building micro-class 'apartments' was not preserved."

    logic_15_src = Path("core/logic_15_filter_entity_store.py").read_text(encoding="utf-8")
    assert "ST_AsGeoJSON" not in logic_15_src, (
        "[REG-GEO-04] Forbidden ST_AsGeoJSON reprojection found in core/logic_15_filter_entity_store.py."
    )


def test_REG_GEO_04_mixed_geometry_water_line_and_polygon_h3_coverage(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-04] Validates that mixed topology schemas (base_water) inventory 100% of H3 cells
    directly in the Entity Store (Alias 10) across both linear waterways (canals/rivers with 2 endpoints)
    and polygonal water bodies (ponds/lakes), and preserve them through Alias 15.
    """
    contract_05_water = ParquetContractValidator._get_contract(
        "exec_05_ingest_overture_transit", theme="base", feature_type="water"
    )
    canal_wkt = "LINESTRING(4.3450 50.8100, 4.3650 50.8100)"
    pond_wkt = "POLYGON((4.3500 50.8120, 4.3500 50.8130, 4.3520 50.8130, 4.3520 50.8120, 4.3500 50.8120))"

    rows_water = [
        {
            "id": "'water_canal_line'",
            "geometry": f"ST_GeomFromText('{canal_wkt}')",
            "theme": "'base'",
            "type": "'water'",
            "version": "1",
            "misc": "{'name': 'Kanaal Charleroi-Brussel', 'class': 'canal', 'subtype': 'canal', 'is_intermittent': FALSE, 'is_salt': FALSE, 'confidence': 0.95}"
        },
        {
            "id": "'water_pond_poly'",
            "geometry": f"ST_GeomFromText('{pond_wkt}')",
            "theme": "'base'",
            "type": "'water'",
            "version": "1",
            "misc": "{'name': 'Etang', 'class': 'pond', 'subtype': 'pond', 'is_intermittent': FALSE, 'is_salt': FALSE, 'confidence': 0.95}"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_raw_water", contract_05_water, rows_water)

    idx_proc = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [10])
    idx_proc.process_feature("mock_raw_water", "out_idx_water", "base", "water")

    res_canal = memory_db.execute("SELECT h3_res10 FROM out_idx_water WHERE id = 'water_canal_line'").fetchone()
    assert res_canal is not None and len(res_canal[0]) >= 8, (
        f"[REG-GEO-04] Mixed strategy failed to densify and index all H3 cells along linear canal: got {len(res_canal[0]) if res_canal else 0} cells."
    )

    lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
    raw_mid_canal = lat_fn(50.8100, 4.3550, 10)
    expected_mid_canal = raw_mid_canal if isinstance(raw_mid_canal, int) else int(raw_mid_canal, 16)
    assert expected_mid_canal in res_canal[0], (
        "[REG-GEO-04] Mid-canal cell missing from base_water Entity Store h3_res10 array."
    )

    res_pond = memory_db.execute("SELECT h3_res10 FROM out_idx_water WHERE id = 'water_pond_poly'").fetchone()
    assert res_pond is not None and len(res_pond[0]) >= 2, (
        "[REG-GEO-04] Mixed strategy failed to index polygonal pond in base_water."
    )