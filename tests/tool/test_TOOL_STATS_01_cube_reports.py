# tests/tool/test_TOOL_STATS_01_cube_reports.py
# VERSION ID: 02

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


def test_TOOL_STATS_01_dag_stages_cube_and_late_cartesian_hydration(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture
) -> None:
    """
    [TOOL-STATS-01], [GLOBAL-ARC-36] & [PRIMARY_KEY_ID_NOMENCLATURE] Validates map_res8_cube and reduce_res8_reports:
    1. Map Phase exports a contract-validated Multi-Resolution Sparse H3 Cube (h3_res, h3_cell, dim_1..dim_5)
       keyed strictly by immutable stage_id ('build_entity_store') across resolutions [8, 9, 10].
    2. Reduce Phase exports a contract-validated Reduced OLAP Data Mart Parquet (datamart_reduced_reports_*.parquet)
       with cellular distribution stats (n_cells, min_val, max_val, avg_val, std_val, med_val), top 200 h3_cells,
       Late Cartesian Hydration (is_cartesian_zero), and real-time logged ASCII reports (.txt).
    """
    config = get_mock_config()
    config["global.export_parquet"] = True

    run_dir = tmp_path / "data" / "runs" / "ISO_CUBE_TEST"
    ent_dir = get_stage_run_dir(config, run_dir, "build_entity_store")
    ent_dir.mkdir(parents=True, exist_ok=True)

    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    h3_cols = {
        "h3_res8": "[613046197090779135]::BIGINT[]",
        "h3_res9": "[617549796718149631]::BIGINT[]",
        "h3_res10": "[622053393961615359]::BIGINT[]"
    }
    rows = [
        {"id": "'p1'", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'restaurant', 'category': 'italian'}", **h3_cols},
        {"id": "'p2'", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop'}", **h3_cols},
    ]
    ContractMockBuilder.create_table(memory_db, "mock_places_cube", contract, rows)
    pq_places = ent_dir / "places_place.parquet"
    memory_db.execute(f"COPY mock_places_cube TO '{pq_places.as_posix()}' (FORMAT PARQUET)")

    run_map_res8_cube(config, run_dir, "map_res8_cube", {"build_entity_store": ent_dir})

    cube_dir = get_stage_run_dir(config, run_dir, "map_res8_cube")
    cube_path = cube_dir / "datamart_res8_cube_res9.parquet"
    assert cube_path.exists(), "[TOOL-STATS-01] map_res8_cube failed to generate the multi-resolution sparse cube Parquet."

    cube_cols = [str(r[0]) for r in memory_db.execute(f"DESCRIBE SELECT * FROM read_parquet('{cube_path.as_posix()}')").fetchall()]
    for required_col in ("macro_cell_res8", "h3_res", "h3_cell", "dim_1", "dim_2", "dim_3", "dim_4", "dim_5"):
        assert required_col in cube_cols

    res_list = [r[0] for r in memory_db.execute(f"SELECT DISTINCT h3_res FROM read_parquet('{cube_path.as_posix()}') ORDER BY h3_res").fetchall()]
    assert res_list == [8, 9, 10], f"Expected multi-resolution projections [8, 9, 10], got {res_list}."

    memory_db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_path.as_posix()}')")
    hydrated = hydrate_cartesian_cube_query(memory_db, "places_place", "build_entity_store", num_dims=2, h3_res=9)
    assert len(hydrated) == 4, "Late Cartesian Hydration across 2x2 active domains at Res 9 must yield 4 rows."

    with caplog.at_level(logging.INFO):
        run_reduce_res8_reports(config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})

    assert "Generated ASCII Report:" in caplog.text
    assert "places_place_build_entity_store.txt" in caplog.text

    reports_dir = get_stage_run_dir(config, run_dir, "reduce_res8_reports")
    reduced_pq = reports_dir / "datamart_reduced_reports_res9.parquet"
    assert reduced_pq.exists(), "[TOOL-STATS-01] reduce_res8_reports failed to export datamart_reduced_reports Parquet."

    reduced_contract = ParquetContractValidator.get_reduced_reports_contract()
    assert ParquetContractValidator.validate_file(
        memory_db, reduced_pq, reduced_contract, require_misc=False, rule_tag="[TOOL-STATS-01]"
    )

    active_row = memory_db.execute(f"""
        SELECT n_obs, n_active, n_cells, is_cartesian_zero, min_val, max_val, avg_val, std_val, med_val, h3_cells
        FROM read_parquet('{reduced_pq.as_posix()}')
        WHERE report_id = 'places_place' AND stage_id = 'build_entity_store' AND h3_res = 10 AND dim_1 = 'restaurant' AND dim_2 = 'italian'
    """).fetchone()
    assert active_row is not None and active_row[:9] == (1, 1, 1, False, 1, 1, 1.0, 0.0, 1.0)
    assert len(active_row[9]) == 1 and active_row[9][0]["h3_cell"] == 622053393961615359 and active_row[9][0]["cell_cnt"] == 1

    zero_row = memory_db.execute(f"""
        SELECT n_obs, n_cells, is_cartesian_zero, h3_cells
        FROM read_parquet('{reduced_pq.as_posix()}')
        WHERE report_id = 'places_place' AND stage_id = 'build_entity_store' AND h3_res = 10 AND dim_1 = 'restaurant' AND dim_2 = 'coffee_shop'
    """).fetchone()
    assert zero_row == (0, 0, True, [])

    assert (reports_dir / "00_datamart_res8_cube_summary_res9.txt").exists()
    assert (reports_dir / "places_place_build_entity_store.txt").exists()
    assert (reports_dir / "audit_schema_reduce_res8_reports.txt").exists()