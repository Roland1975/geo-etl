# tests/tool/test_TOOL_AUDIT_00_continuous.py
# VERSION ID: 07

import duckdb
from pathlib import Path

from steps.utils_audit_txt import generate_txt_audit_step
from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def test_TOOL_AUDIT_00_txt_dynamic_geometry_exclusion(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-00] Continuous TXT Audit.
    Validates that the TXT generation successfully excludes GEOMETRY columns
    dynamically, preventing terminal IO saturation.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    run_name = "test_audit_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)

    pq_path = run_dir / "entity_store_mock_data.parquet"

    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [{
        "id": "'uuid_val_123'",
        "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "theme": "'places'",
        "type": "'place'",
        "version": "1",
        "h3_res8": "[123456789]::BIGINT[]",
        "misc": "{'category': 'test'}"
    }]

    ContractMockBuilder.create_table(memory_db, "mock_table", contract, rows)

    memory_db.execute("ALTER TABLE mock_table ADD COLUMN blob_col BLOB")
    memory_db.execute("UPDATE mock_table SET blob_col = '\\xAA\\xBB\\xCC'::BLOB")

    memory_db.execute(f"COPY mock_table TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

    txt_path = generate_txt_audit_step(run_name, tmp_path, memory_db, [pq_path], dag_id="build_entity_store")

    assert txt_path.exists(), "[TOOL-AUDIT-00] TXT Audit file was not created."

    content = txt_path.read_text(encoding="utf-8")

    assert "=== GEO ETL AUDIT REPORT (build_entity_store) ===" in content, "Missing Audit Header."
    assert "uuid_val_123" in content, "Standard textual data was not printed in the sample preview."

    preview_section = content.split("--- 🎲 DATA PREVIEW (2 Random Rows) ---")[1]

    assert "geometry" not in preview_section.split("\n")[1], (
        "[TOOL-AUDIT-00] Dynamic Exclusion Failed: 'geometry' column header is present in the data preview."
    )
    assert "blob_col" not in preview_section.split("\n")[1], (
        "[TOOL-AUDIT-00] Dynamic Exclusion Failed: 'blob_col' column header is present in the data preview."
    )


def test_TOOL_STATS_01_dag_stages_60_and_61_cube_and_late_cartesian_hydration(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [TOOL-STATS-01] Validates DAG Stage 60 (map_res8_cube) and Stage 61 (reduce_res8_reports):
    1. Map Phase exports a contract-validated Sparse Multi-Factor H3 Res 8 Cube (dim_1..dim_5).
    2. Reduce Phase executes Late Cartesian Hydration (CROSS JOIN on active domains) and writes ASCII reports.
    """
    config = get_mock_config()
    config["global.export_parquet"] = True

    run_dir = tmp_path / "data" / "runs" / "ISO_CUBE_TEST"
    s10_dir = run_dir / "10_build_entity_store"
    s10_dir.mkdir(parents=True, exist_ok=True)

    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    rows = [
        {
            "id": "'p1'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'restaurant', 'category': 'italian'}",
            "h3_res8": "[613046197090779135]::BIGINT[]"
        },
        {
            "id": "'p2'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop'}",
            "h3_res8": "[613046197090779135]::BIGINT[]"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_places_cube", contract, rows)
    pq_places = s10_dir / "places_place_test_toi.parquet"
    memory_db.execute(f"COPY mock_places_cube TO '{pq_places.as_posix()}' (FORMAT PARQUET)")

    run_map_res8_cube(config, run_dir, "map_res8_cube", {"build_entity_store": s10_dir})

    s60_dir = run_dir / "60_map_res8_cube"
    cube_path = s60_dir / "datamart_res8_cube_res9_test_toi.parquet"
    assert cube_path.exists(), "[TOOL-STATS-01] Stage 60 failed to generate the Res 8 sparse cube Parquet."

    cube_cols = [str(r[0]) for r in memory_db.execute(f"DESCRIBE SELECT * FROM read_parquet('{cube_path.as_posix()}')").fetchall()]
    for dim_col in ("dim_1", "dim_2", "dim_3", "dim_4", "dim_5"):
        assert dim_col in cube_cols

    sparse_cnt = memory_db.execute(f"SELECT COUNT(*) FROM read_parquet('{cube_path.as_posix()}')").fetchone()
    assert sparse_cnt is not None and int(sparse_cnt[0]) == 2, "Map Phase must store only non-zero sparse combinations."

    memory_db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_path.as_posix()}')")
    hydrated = hydrate_cartesian_cube_query(memory_db, "places_place", "10_build_entity_store", num_dims=2)
    assert len(hydrated) == 4, "Late Cartesian Hydration across 2x2 active domains must yield 4 rows (including 2 zero-padded rows)."

    run_reduce_res8_reports(config, run_dir, "reduce_res8_reports", {"map_res8_cube": s60_dir})
    s61_dir = run_dir / "61_reduce_res8_reports"
    assert (s61_dir / "00_datamart_res8_cube_summary_res9.txt").exists()
    assert (s61_dir / "places_place_10_build_entity_store.txt").exists()