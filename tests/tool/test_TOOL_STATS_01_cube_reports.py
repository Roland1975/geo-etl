# tests/tool/test_TOOL_STATS_01_cube_reports.py
# VERSION ID: 04

import logging
from pathlib import Path
import duckdb
import pytest

from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from core.parquet_contracts import ParquetContractValidator
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from steps.utils_execution import get_stage_run_dir
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def test_TOOL_STATS_01_dag_stages_cube_and_4d_late_cartesian_hydration(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture
) -> None:
    """
    [TOOL-STATS-01], [GLOBAL-ARC-15], [GLOBAL-ARC-25], [GLOBAL-ARC-36] & [PRIMARY_KEY_ID_NOMENCLATURE]
    Validates 4D thematic enrichment (dim_1 * dim_2 * has_name * division) in map_res8_cube and reduce_res8_reports:
    1. Map Phase resolves 'has_name' ('true'/'false' without BinderException even when misc.name is absent)
       and joins H3 Res 9 cells against division_h3_res9_bridge.parquet filtered on global.cube_division_level (4).
    2. Reduce Phase locks observed (dim_1, dim_2) taxonomic pairs when num_dims >= 3 before CROSS JOINing
       against dom_3 (has_name) and dom_4 (division), exports datamart_reduced_reports_res9.parquet,
       and emits progressive 2d/, 3d/, 4d/ ASCII reports in dedicated subdirectories.
    """
    config = get_mock_config()
    config["global.export_parquet"] = True
    assert config["global.cube_division_level"] == 4

    run_dir = tmp_path / "data" / "runs" / "ISO_CUBE_TEST"
    ent_dir = get_stage_run_dir(config, run_dir, "build_entity_store")
    div_dir = get_stage_run_dir(config, run_dir, "build_division_store")
    ent_dir.mkdir(parents=True, exist_ok=True)
    div_dir.mkdir(parents=True, exist_ok=True)

    c8_a, c9_uccle, c10_a = 613046197090779135, 617549796718149631, 622053393961615359
    c8_b, c9_ixelles, c10_b = 613046197090779135, 617549796718411775, 622053393961877503

    bridge_contract = ParquetContractValidator.get_division_bridge_contract()
    bridge_rows = [
        {
            "h3_cell": f"{c9_uccle}::BIGINT",
            "parent_h3_cell": f"{c8_a}::BIGINT",
            "hierarchy_level": "3",
            "division_id": "'div_bxl_arr'",
            "parent_division_id": "'div_be'",
            "subtype": "'localadmin'",
            "name": "'Bruxelles-Capitale'",
            "name_fr": "'Bruxelles-Capitale'",
            "name_nl": "'Brussel-Hoofdstad'"
        },
        {
            "h3_cell": f"{c9_uccle}::BIGINT",
            "parent_h3_cell": f"{c8_a}::BIGINT",
            "hierarchy_level": "4",
            "division_id": "'div_uccle'",
            "parent_division_id": "'div_bxl_arr'",
            "subtype": "'locality'",
            "name": "'Uccle - Ukkel'",
            "name_fr": "'Uccle'",
            "name_nl": "'Ukkel'"
        },
        {
            "h3_cell": f"{c9_ixelles}::BIGINT",
            "parent_h3_cell": f"{c8_b}::BIGINT",
            "hierarchy_level": "4",
            "division_id": "'div_ixelles'",
            "parent_division_id": "'div_bxl_arr'",
            "subtype": "'locality'",
            "name": "'Ixelles - Elsene'",
            "name_fr": "'Ixelles'",
            "name_nl": "'Elsene'"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_div_bridge", bridge_contract, bridge_rows)
    pq_bridge = div_dir / "division_h3_res9_bridge.parquet"
    memory_db.execute(f"COPY mock_div_bridge TO '{pq_bridge.as_posix()}' (FORMAT PARQUET)")

    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    places_rows = [
        {
            "id": "'p1'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'restaurant', 'category': 'italian', 'name': 'Chez Mario'}",
            "h3_res8": f"[{c8_a}]::BIGINT[]",
            "h3_res9": f"[{c9_uccle}]::BIGINT[]",
            "h3_res10": f"[{c10_a}]::BIGINT[]"
        },
        {
            "id": "'p2'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'name': ''}",
            "h3_res8": f"[{c8_b}]::BIGINT[]",
            "h3_res9": f"[{c9_ixelles}]::BIGINT[]",
            "h3_res10": f"[{c10_b}]::BIGINT[]"
        },
    ]
    ContractMockBuilder.create_table(memory_db, "mock_places_cube", contract, places_rows)
    memory_db.execute(f"COPY mock_places_cube TO '{(ent_dir / 'places_place.parquet').as_posix()}' (FORMAT PARQUET)")

    addr_rows = [
        {
            "id": "'a1'",
            "theme": "'addresses'",
            "type": "'address'",
            "misc": "{'postcode': '1180', 'street': 'Avenue Winston Churchill'}",
            "h3_res8": f"[{c8_a}]::BIGINT[]",
            "h3_res9": f"[{c9_uccle}]::BIGINT[]",
            "h3_res10": f"[{c10_a}]::BIGINT[]"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_addr_cube", contract, addr_rows)
    memory_db.execute(f"COPY mock_addr_cube TO '{(ent_dir / 'addresses_address.parquet').as_posix()}' (FORMAT PARQUET)")

    run_map_res8_cube(
        config,
        run_dir,
        "map_res8_cube",
        {"build_entity_store": ent_dir, "build_division_store": div_dir}
    )

    cube_dir = get_stage_run_dir(config, run_dir, "map_res8_cube")
    cube_path = cube_dir / "datamart_res8_cube_res9.parquet"
    assert cube_path.exists(), "[TOOL-STATS-01] map_res8_cube failed to generate the multi-resolution sparse cube Parquet."

    memory_db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_path.as_posix()}')")

    addr_cube_row = memory_db.execute(
        "SELECT dim_1, dim_2, dim_3, dim_4 FROM v_cube WHERE report_id = 'addresses_address' AND h3_res = 10"
    ).fetchone()
    assert addr_cube_row == ("1180", "Avenue Winston Churchill", "false", "Uccle")

    hydrated_2d = hydrate_cartesian_cube_query(memory_db, "places_place", "build_entity_store", num_dims=2, h3_res=10)
    hydrated_3d = hydrate_cartesian_cube_query(memory_db, "places_place", "build_entity_store", num_dims=3, h3_res=10)
    hydrated_4d = hydrate_cartesian_cube_query(memory_db, "places_place", "build_entity_store", num_dims=4, h3_res=10)

    assert len(hydrated_2d) == 4
    assert len(hydrated_3d) == 4
    assert len(hydrated_4d) == 8
    assert all((r[0], r[1]) in {("restaurant", "italian"), ("cafe", "coffee_shop")} for r in hydrated_4d)

    with caplog.at_level(logging.INFO):
        run_reduce_res8_reports(config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})

    reports_dir = get_stage_run_dir(config, run_dir, "reduce_res8_reports")
    for sub in ("2d", "3d", "4d"):
        assert (reports_dir / sub / "places_place_build_entity_store.txt").exists()

    reduced_pq = reports_dir / "datamart_reduced_reports_res9.parquet"
    reduced_contract = ParquetContractValidator.get_reduced_reports_contract()
    assert ParquetContractValidator.validate_file(
        memory_db, reduced_pq, reduced_contract, require_misc=False, rule_tag="[TOOL-STATS-01]"
    )

    active_row = memory_db.execute(f"""
        SELECT n_obs, n_active, n_cells, is_cartesian_zero, dim_3, dim_4
        FROM read_parquet('{reduced_pq.as_posix()}')
        WHERE report_id = 'places_place' AND stage_id = 'build_entity_store'
          AND h3_res = 10 AND dim_1 = 'restaurant' AND dim_2 = 'italian' AND dim_3 = 'true' AND dim_4 = 'Uccle'
    """).fetchone()
    assert active_row == (1, 1, 1, False, "true", "Uccle")