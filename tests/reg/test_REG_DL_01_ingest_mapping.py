# tests/reg/test_REG_DL_01_ingest_mapping.py
# VERSION ID: 15

from pathlib import Path
from typing import Dict, Any
import duckdb

from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.exec_build_division_store import run as run_build_division_store
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from steps.utils_execution import get_stage_run_dir
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def test_REG_DL_01_data_driven_semantic_mapping(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-DL-01] Validates Overture 2026-10-21.0 taxonomy.primary, operating_status,
    and structured address extraction via SemanticMappingProcessor.
    """
    raw_file = tmp_path / "raw_test.parquet"
    out_file = tmp_path / "mapped_test.parquet"

    contract_raw = {
        "id": "VARCHAR",
        "geometry": "GEOMETRY",
        "version": "INTEGER",
        "names": "STRUCT(primary VARCHAR)",
        "taxonomy": "STRUCT(primary VARCHAR, hierarchy VARCHAR[], alternates VARCHAR[])",
        "basic_category": "VARCHAR",
        "operating_status": "VARCHAR",
        "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR)[]",
        "websites": "VARCHAR[]",
        "emails": "VARCHAR[]",
        "socials": "VARCHAR[]",
        "phones": "VARCHAR[]",
        "confidence": "DOUBLE"
    }
    rows = [{
        "id": "'uuid-1'",
        "geometry": "ST_GeomFromText('POINT(4.35 50.81)')",
        "version": "1",
        "names": "{'primary': 'Test Cafe'}",
        "taxonomy": "{'primary': 'cafe', 'hierarchy': ['food_and_drink', 'cafe'], 'alternates': ['coffee_shop']}",
        "basic_category": "'cafe'",
        "operating_status": "'open'",
        "addresses": "[{'freeform': 'Chaussée de Waterloo 10', 'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU'}]",
        "websites": "['https://cafe.be']::VARCHAR[]",
        "emails": "[]::VARCHAR[]",
        "socials": "[]::VARCHAR[]",
        "phones": "[]::VARCHAR[]",
        "confidence": "0.95"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_raw", contract_raw, rows)
    memory_db.execute(f"COPY mock_raw TO '{raw_file.as_posix()}' (FORMAT PARQUET)")

    ssot = ParquetContractValidator._load_yaml()
    places_contract: Dict[str, Any] = next(
        c for c in ssot["contracts"]
        if c.get("theme") == "places" and c.get("type") == "place"
    )

    processor = SemanticMappingProcessor(memory_db)
    processor.process_raw_download(raw_file, out_file, places_contract)

    res = memory_db.execute(
        f"SELECT theme, type, misc.name, misc.category, misc.basic_category, "
        f"misc.operating_status, misc.locality, misc.postcode, misc.region "
        f"FROM read_parquet('{out_file.as_posix()}')"
    ).fetchone()

    assert res == ("places", "place", "Test Cafe", "cafe", "cafe", "open", "Uccle", "1180", "BRU")

    expected_schema = ParquetContractValidator._get_contract(
        "exec_ingest_overture_transit", theme="places", feature_type="place"
    )
    assert ParquetContractValidator.validate_file(memory_db, out_file, expected_schema, require_misc=True)

def test_REG_DL_01_bilingual_divisions_and_build_division_store(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [REG-DL-01], [GLOBAL-ARC-10], [GLOBAL-ARC-25], [GLOBAL-ARC-33], [GLOBAL-ARC-45], [GLOBAL-ARC-50] & [TOOL-STATS-01]
    End-to-end validation of `build_division_store` (5 hierarchical contour tables L1..L5 in EPSG:3812
    with spatial ST_Intersects parent-child fallback when multiple upper-level divisions coexist,
    + 1 flat H3 Res 9 bridge table without SQL UNNEST) and OLAP cube integration.
    """
    cfg = get_mock_config()
    cfg["global.export_parquet"] = True
    run_dir = tmp_path / "data" / "runs" / "ISO_DIV_TEST"
    ingest_dir = get_stage_run_dir(cfg, run_dir, "ingest_overture_transit")
    ingest_dir.mkdir(parents=True, exist_ok=True)

    div_contract = ParquetContractValidator._get_contract(
        "exec_ingest_overture_transit", theme="divisions", feature_type="division"
    )
    area_contract = ParquetContractValidator._get_contract(
        "exec_ingest_overture_transit", theme="divisions", feature_type="division_area"
    )

    poly_be = "POLYGON((4.340 50.805, 4.340 50.820, 4.370 50.820, 4.370 50.805, 4.340 50.805))"
    poly_ixelles = "POLYGON((4.362 50.816, 4.362 50.819, 4.368 50.819, 4.368 50.816, 4.362 50.816))"
    poly_uccle = "POLYGON((4.345 50.809, 4.345 50.815, 4.360 50.815, 4.360 50.809, 4.345 50.809))"

    div_rows = [
        {
            "id": "'div_be'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division'",
            "version": "1",
            "misc": "{'name': 'België / Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': NULL, 'country': 'BE', 'region': NULL, 'parent_division_id': NULL, 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}]}"
        },
        {
            "id": "'div_ixelles'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4.365 50.817)'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division'",
            "version": "1",
            "misc": "{'name': 'Ixelles - Elsene', 'name_fr': 'Ixelles', 'name_nl': 'Elsene', 'subtype': 'localadmin', 'admin_level': 4, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be', 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_ixelles', 'subtype': 'localadmin', 'name': 'Ixelles'}]}"
        },
        {
            "id": "'div_uccle'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division'",
            "version": "1",
            "misc": "{'name': 'Uccle - Ukkel', 'name_fr': 'Uccle', 'name_nl': 'Ukkel', 'subtype': 'localadmin', 'admin_level': 4, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be', 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_uccle', 'subtype': 'localadmin', 'name': 'Uccle'}]}"
        },
        {
            "id": "'div_churchill'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4.352 50.812)'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division'",
            "version": "1",
            "misc": "{'name': 'Churchill', 'name_fr': 'Quartier Churchill', 'name_nl': 'Churchillwijk', 'subtype': 'neighborhood', 'admin_level': 10, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': NULL, 'hierarchy': NULL}"
        }
    ]
    area_rows = [
        {
            "id": "'area_be'",
            "geometry": f"ST_Multi(ST_GeomFromText('{poly_be}'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division_area'",
            "version": "1",
            "misc": "{'division_id': 'div_be', 'name': 'België / Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': 'land', 'country': 'BE', 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}"
        },
        {
            "id": "'area_ixelles'",
            "geometry": f"ST_Multi(ST_GeomFromText('{poly_ixelles}'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division_area'",
            "version": "1",
            "misc": "{'division_id': 'div_ixelles', 'name': 'Ixelles - Elsene', 'name_fr': 'Ixelles', 'name_nl': 'Elsene', 'subtype': 'localadmin', 'admin_level': 4, 'class': 'land', 'country': 'BE', 'region': 'BE-BRU', 'is_land': TRUE, 'is_territorial': TRUE}"
        },
        {
            "id": "'area_uccle'",
            "geometry": f"ST_Multi(ST_GeomFromText('{poly_uccle}'))::GEOMETRY('OGC:CRS84')",
            "theme": "'divisions'",
            "type": "'division_area'",
            "version": "1",
            "misc": "{'division_id': 'div_uccle', 'name': 'Uccle - Ukkel', 'name_fr': 'Uccle', 'name_nl': 'Ukkel', 'subtype': 'localadmin', 'admin_level': 4, 'class': 'land', 'country': 'BE', 'region': 'BE-BRU', 'is_land': TRUE, 'is_territorial': TRUE}"
        }
    ]

    ContractMockBuilder.create_table(memory_db, "mock_divs", div_contract, div_rows)
    ContractMockBuilder.create_table(memory_db, "mock_areas", area_contract, area_rows)
    memory_db.execute(f"COPY mock_divs TO '{(ingest_dir / 'divisions_division_test_toi.parquet').as_posix()}' (FORMAT PARQUET)")
    memory_db.execute(f"COPY mock_areas TO '{(ingest_dir / 'divisions_division_area_test_toi.parquet').as_posix()}' (FORMAT PARQUET)")

    run_build_division_store(cfg, run_dir, "build_division_store", {"ingest_overture_transit": ingest_dir})

    div_out_dir = get_stage_run_dir(cfg, run_dir, "build_division_store")
    l1_pq = div_out_dir / "division_L1_country_test_toi.parquet"
    l3_pq = div_out_dir / "division_L3_admin_test_toi.parquet"
    l5_pq = div_out_dir / "division_L5_neighborhood_test_toi.parquet"
    bridge_pq = div_out_dir / "division_h3_res9_bridge_test_toi.parquet"

    assert l1_pq.exists() and l3_pq.exists() and l5_pq.exists() and bridge_pq.exists()

    l3_row = memory_db.execute(
        f"SELECT division_id, parent_division_id, name_fr, name_nl "
        f"FROM read_parquet('{l3_pq.as_posix()}') WHERE division_id = 'div_uccle'"
    ).fetchone()
    assert l3_row == ("div_uccle", "div_be", "Uccle", "Ukkel")

    l5_row = memory_db.execute(
        f"SELECT division_id, parent_division_id FROM read_parquet('{l5_pq.as_posix()}') WHERE division_id = 'div_churchill'"
    ).fetchone()
    assert l5_row == ("div_churchill", "div_uccle"), (
        "Spatial ST_Intersects parent fallback must attach div_churchill to div_uccle (not alphabetically to div_ixelles)."
    )

    bridge_levels = [
        r[0] for r in memory_db.execute(
            f"SELECT DISTINCT hierarchy_level FROM read_parquet('{bridge_pq.as_posix()}') ORDER BY hierarchy_level"
        ).fetchall()
    ]
    assert bridge_levels == [1, 3, 5]

    run_map_res8_cube(cfg, run_dir, "map_res8_cube", {"build_division_store": div_out_dir})
    cube_dir = get_stage_run_dir(cfg, run_dir, "map_res8_cube")
    run_reduce_res8_reports(cfg, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
    reports_dir = get_stage_run_dir(cfg, run_dir, "reduce_res8_reports")
    assert (reports_dir / "report_build_division_store.txt").exists()
    summary_txt = (reports_dir / "00_datamart_res8_cube_summary_res9.txt").read_text(encoding="utf-8")
    assert "Division Store" in summary_txt