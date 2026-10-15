# tests/reg/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: 11

import duckdb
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