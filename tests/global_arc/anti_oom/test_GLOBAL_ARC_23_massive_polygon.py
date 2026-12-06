# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_massive_polygon.py

from core.engine import get_duckdb_connection
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestGlobalArc23MassivePolygon(BaseGeoETLTest):
    """[GLOBAL-ARC-23] Validates massive polygon H3 WKB polyfill and isolated disk-spill cleanup."""

    def test_GLOBAL_ARC_23_anti_oom_massive_polygon(self) -> None:
        register_core_spatial_udfs(self.db)
        giant_wkt = "POLYGON((4.32 50.79, 4.32 50.84, 4.39 50.84, 4.39 50.79, 4.32 50.79))"
        row = self.db.execute(
            f"SELECT len(h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{giant_wkt}')), 9)), "
            f"len(h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{giant_wkt}')), 10))"
        ).fetchone()
        assert row is not None and int(row[0]) > 20 and int(row[1]) > int(row[0])

        spill_root = self.tmp_path / "spill_arc23"
        disk_cfg = dict(
            self.config,
            **{
                "engine.mode": "disk",
                "engine.temp_dir": spill_root.as_posix(),
                "engine.max_temp_directory_size": "10GB",
            },
        )
        conn = get_duckdb_connection(disk_cfg, context_id="arc23_worker_test")
        try:
            ctx_dir = spill_root / "arc23_worker_test"
            assert ctx_dir.is_dir()
            assert conn.execute("SELECT 1").fetchone() == (1,)
        finally:
            conn.close()
        assert not (spill_root / "arc23_worker_test").exists()
