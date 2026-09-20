# tests/test_GLOBAL_ARC_23_anti_oom.py
# VERSION ID: TGA23
import duckdb
import pytest
from core.logic_step_1 import Step1Processor

def test_GLOBAL_ARC_23_anti_oom_massive_polygon(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-23] Anti-OOM Resource Confinement (Massive polygon clipping).
    Ensures that processing an entire ocean does not blow up memory and correctly clips to TOI.
    """
    memory_db.execute("CREATE TEMP TABLE mock_ocean AS SELECT '1' AS id, ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))')) AS geometry, {'xmin': -70, 'ymin': -70, 'xmax': 70, 'ymax': 70} AS bbox, 'bld' AS theme, 'bld' AS type, 1 AS version, {'__empty': true} AS misc")
    
    processor = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.81], [8])
    processor.process_feature("mock_ocean", "out_ocean", "bld", "bld")
    
    res = memory_db.execute("SELECT ST_Area(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')) FROM out_ocean").fetchone()
    area = float(res[0]) if res and res[0] is not None else 0.0
    assert area < 0.001, f"[GLOBAL-ARC-23] Anti-OOM Clipping Violation: Massive geometry bypassed clipping."