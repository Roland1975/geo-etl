# tests/test_TOOL_AUDIT_05_spatial.py
# VERSION ID: TTA36
import duckdb
import pytest
from pathlib import Path
from steps.step_99_spatial import audit_step_3

def test_TOOL_AUDIT_05_sql_resilience(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] SQL Audit resilience.
    Uses dummy Parquet files mapped precisely to REG-H3-SCH-02 to prevent BinderExceptions.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    step3_dir = tmp_path / "data" / "runs" / "ISO_test" / "step_3"
    step3_dir.mkdir(parents=True, exist_ok=True)
    parquet_file = step3_dir / "test_clipped.parquet"
    
    # [GLOBAL-ARC-28] Ensure mock data complies strictly with REG-H3-SCH-02 (Clipped Schema)
    conn.execute(f"""
        COPY (
            SELECT 
                888::BIGINT AS h3_index,
                '888'::VARCHAR AS h3_index_str,
                '1' AS id, 
                ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')) AS clipped_geom
        ) TO '{parquet_file.as_posix()}' (FORMAT PARQUET)
    """)
    
    try:
        res = audit_step_3("ISO_test", tmp_path, conn)
        assert res[parquet_file.name]["explosion_factor"] == 1.0, "[TOOL-AUDIT-05] Fragmentation explosion factor miscalculated."
    except Exception as e:
        pytest.fail(f"[TOOL-AUDIT-05] Audit failed SQL evaluation against valid schema: {e}")
    finally:
        conn.close()