# tests/tool/test_TOOL_AUDIT_00_continuous.py
# VERSION ID: 11

import duckdb
from pathlib import Path

from steps.utils_audit_txt import generate_txt_audit_step
from steps.utils_execution import get_stage_run_dir
from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def test_TOOL_AUDIT_00_dual_file_vertical_ascii_audit(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-00] & [GLOBAL-ARC-25] Continuous Dual-File Pure-ASCII Vertical TXT Audit.
    Validates that generate_txt_audit_step creates both audit_schema_<dag_id>.txt and
    audit_samples_<dag_id>.txt driven by global.audit_samples_limit, with framed ASCII tables (+---+),
    recursive vertical flattening of STRUCT/ARRAY columns, and '<geom>' projection for GEOMETRY/BLOB columns.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    run_name = "test_audit_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)

    pq_path = run_dir / "entity_store_mock_data.parquet"

    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {
            "id": "'uuid_1'",
            "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "h3_res8": "[123, 456, 789, 101]::BIGINT[]",
            "misc": "{'cat': 'c1', 'conf': 0.95}"
        },
        {
            "id": "'uuid_2'",
            "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "h3_res8": "[223]::BIGINT[]",
            "misc": "{'cat': 'c2', 'conf': 0.85}"
        },
        {
            "id": "'uuid_3'",
            "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "h3_res8": "[323]::BIGINT[]",
            "misc": "{'cat': 'c3', 'conf': 0.75}"
        }
    ]

    ContractMockBuilder.create_table(memory_db, "mock_table", contract, rows)
    memory_db.execute("ALTER TABLE mock_table ADD COLUMN blob_col BLOB")
    memory_db.execute("UPDATE mock_table SET blob_col = '\\xAA\\xBB\\xCC'::BLOB")
    memory_db.execute(f"COPY mock_table TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

    cfg = get_mock_config()
    cfg["global.audit_samples_limit"] = 3

    schema_path = generate_txt_audit_step(
        run_name, tmp_path, memory_db, [pq_path], dag_id="build_entity_store", config=cfg
    )
    samples_path = schema_path.parent / "audit_samples_build_entity_store.txt"

    assert schema_path.exists() and schema_path.name == "audit_schema_build_entity_store.txt"
    assert samples_path.exists() and samples_path.name == "audit_samples_build_entity_store.txt"

    schema_content = schema_path.read_text(encoding="utf-8")
    assert "=== GEO ETL AUDIT REPORT (build_entity_store) ===" in schema_content
    assert "TOTAL ROWS: 3" in schema_content
    assert "+-" in schema_content and "| Column Name" in schema_content

    samples_content = samples_path.read_text(encoding="utf-8")
    assert "=== GEO ETL SAMPLES REPORT (build_entity_store) ===" in samples_content
    assert "Up to 3 Records" in samples_content
    normalized_samples = "\n".join(
        "| " + " | ".join(c.strip() for c in ln.strip().strip("|").split("|")) + " |"
        for ln in samples_content.splitlines() if ln.strip().startswith("|")
    )
    assert "| Field Path | Record #1 | Record #2 | Record #3 |" in normalized_samples
    assert "uuid_1" in samples_content and "uuid_2" in samples_content and "uuid_3" in samples_content
    assert "misc.cat" in samples_content and "c3" in samples_content
    assert "(4 items)" in samples_content
    assert "<geom>" in samples_content
    assert "POLYGON" not in samples_content and "\\xAA" not in samples_content


def test_TOOL_AUDIT_00_struct_array_iteration_and_sparse_hydration(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [TOOL-AUDIT-00] & [GLOBAL-ARC-28] Validates that STRUCT[] columns (both root and nested inside STRUCT)
    iterate exhaustively over all array elements ([0], [1], ... [5]) and unroll their nested schema paths
    even when a STRUCT[] column is NULL/empty.
    """
    run_name = "test_struct_array_audit"
    run_dir = tmp_path / "data" / "runs" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)

    topo_contract = ParquetContractValidator._get_contract(
        "exec_topology_face_to_face", theme="topology", feature_type="store"
    )
    six_segments = ", ".join(
        f"{{'segment_id': 'seg_{i}', 'class': 'primary', 'distance_pass': {i}, 'anchor_h3_res14': {100 + i}::BIGINT}}"
        for i in range(1, 7)
    )
    topo_rows = [
        {"building_id": "'bld_empty'", "facing_segments": "NULL"},
        {"building_id": "'bld_corner_6'", "facing_segments": f"[{six_segments}]"},
    ]
    ContractMockBuilder.create_table(memory_db, "mock_topo_store", topo_contract, topo_rows)
    pq_topo = run_dir / "face_to_face_store_test.parquet"
    memory_db.execute(f"COPY mock_topo_store TO '{pq_topo.as_posix()}' (FORMAT PARQUET)")

    cfg = get_mock_config()
    cfg["global.audit_samples_limit"] = 2

    schema_path = generate_txt_audit_step(
        run_name, tmp_path, memory_db, [pq_topo], dag_id="topology_face_to_face", config=cfg
    )
    samples_txt = (schema_path.parent / "audit_samples_topology_face_to_face.txt").read_text(encoding="utf-8")

    for idx in range(6):
        assert f"facing_segments[{idx}].segment_id" in samples_txt
        assert f"seg_{idx + 1}" in samples_txt


def test_TOOL_STATS_01_dag_stages_cube_and_late_cartesian_hydration(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [TOOL-STATS-01], [GLOBAL-ARC-36] & [PRIMARY_KEY_ID_NOMENCLATURE] Validates map_res8_cube and reduce_res8_reports:
    1. Map Phase exports a contract-validated Multi-Resolution Sparse H3 Cube (h3_res, h3_cell, dim_1..dim_5)
       keyed strictly by immutable stage_id ('build_entity_store') across resolutions [8, 9, 10].
    2. Reduce Phase exports a contract-validated Reduced OLAP Data Mart Parquet (datamart_reduced_reports_*.parquet)
       with cellular distribution stats (n_cells, min_val, max_val, avg_val, std_val, med_val), top 200 h3_cells,
       Late Cartesian Hydration (is_cartesian_zero), and ASCII reports (.txt).
    """
    config = get_mock_config()
    config["global.export_parquet"] = True

    run_dir = tmp_path / "data" / "runs" / "ISO_CUBE_TEST"
    ent_dir = get_stage_run_dir(config, run_dir, "build_entity_store")
    ent_dir.mkdir(parents=True, exist_ok=True)

    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    rows = [
        {
            "id": "'p1'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'restaurant', 'category': 'italian'}",
            "h3_res8": "[613046197090779135]::BIGINT[]",
            "h3_res9": "[617549796718149631]::BIGINT[]",
            "h3_res10": "[622053393961615359]::BIGINT[]"
        },
        {
            "id": "'p2'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop'}",
            "h3_res8": "[613046197090779135]::BIGINT[]",
            "h3_res9": "[617549796718149631]::BIGINT[]",
            "h3_res10": "[622053393961615359]::BIGINT[]"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_places_cube", contract, rows)
    pq_places = ent_dir / "places_place_test_toi.parquet"
    memory_db.execute(f"COPY mock_places_cube TO '{pq_places.as_posix()}' (FORMAT PARQUET)")

    run_map_res8_cube(config, run_dir, "map_res8_cube", {"build_entity_store": ent_dir})

    cube_dir = get_stage_run_dir(config, run_dir, "map_res8_cube")
    cube_path = cube_dir / "datamart_res8_cube_res9_test_toi.parquet"
    assert cube_path.exists(), "[TOOL-STATS-01] map_res8_cube failed to generate the multi-resolution sparse cube Parquet."

    cube_cols = [str(r[0]) for r in memory_db.execute(f"DESCRIBE SELECT * FROM read_parquet('{cube_path.as_posix()}')").fetchall()]
    for required_col in ("macro_cell_res8", "h3_res", "h3_cell", "dim_1", "dim_2", "dim_3", "dim_4", "dim_5"):
        assert required_col in cube_cols

    res_list = [r[0] for r in memory_db.execute(f"SELECT DISTINCT h3_res FROM read_parquet('{cube_path.as_posix()}') ORDER BY h3_res").fetchall()]
    assert res_list == [8, 9, 10], f"Expected multi-resolution projections [8, 9, 10], got {res_list}."

    memory_db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_path.as_posix()}')")
    hydrated = hydrate_cartesian_cube_query(memory_db, "places_place", "build_entity_store", num_dims=2, h3_res=9)
    assert len(hydrated) == 4, "Late Cartesian Hydration across 2x2 active domains at Res 9 must yield 4 rows."

    run_reduce_res8_reports(config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
    reports_dir = get_stage_run_dir(config, run_dir, "reduce_res8_reports")
    reduced_pq = reports_dir / "datamart_reduced_reports_res9_test_toi.parquet"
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
    assert active_row is not None
    assert active_row[:9] == (1, 1, 1, False, 1, 1, 1.0, 0.0, 1.0)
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