# tests/tool/test_TOOL_AUDIT_00_continuous.py
# VERSION ID: 13

from pathlib import Path
import duckdb

from core.parquet_contracts import ParquetContractValidator
from steps.utils_audit_txt import generate_txt_audit_step
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def test_TOOL_AUDIT_00_dual_file_vertical_ascii_audit(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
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
    poly_expr = "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
    rows = [
        {"id": "'uuid_1'", "geometry": poly_expr, "theme": "'places'", "type": "'place'", "version": "1", "h3_res8": "[123, 456, 789, 101]::BIGINT[]", "misc": "{'cat': 'c1', 'conf': 0.95}"},
        {"id": "'uuid_2'", "geometry": poly_expr, "theme": "'places'", "type": "'place'", "version": "1", "h3_res8": "[223]::BIGINT[]", "misc": "{'cat': 'c2', 'conf': 0.85}"},
        {"id": "'uuid_3'", "geometry": poly_expr, "theme": "'places'", "type": "'place'", "version": "1", "h3_res8": "[323]::BIGINT[]", "misc": "{'cat': 'c3', 'conf': 0.75}"},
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
    assert "(4 items)" in samples_content and "<geom>" in samples_content
    assert "POLYGON" not in samples_content and "\\xAA" not in samples_content


def test_TOOL_AUDIT_00_struct_array_iteration_and_sparse_hydration(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [TOOL-AUDIT-00] & [GLOBAL-ARC-28] Validates that STRUCT[] columns iterate exhaustively
    over all array elements ([0]..[5]) and unroll their nested schema paths even when NULL/empty.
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