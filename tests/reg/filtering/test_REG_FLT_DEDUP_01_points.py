# tests/reg/filtering/test_REG_FLT_DEDUP_01_points.py

from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegFltDedup01Points(BaseGeoETLTest):
    """[REG-FLT-DEDUP-01] Validates deterministic H3 Res 15 point cell clustering & siblings_ids semantics."""

    def test_REG_FLT_DEDUP_01_hybrid_anti_stacking_points(self) -> None:
        register_core_spatial_udfs(self.db)
        rows = self.db.execute(
            "WITH pts AS ("
            "  SELECT 'uuid-alpha' AS id, ST_GeomFromText('POINT(4.355000 50.812000)') AS g "
            "  UNION ALL SELECT 'uuid-beta', ST_GeomFromText('POINT(4.355000 50.812000)') "
            "  UNION ALL SELECT 'uuid-gamma', ST_GeomFromText('POINT(4.356000 50.812000)')"
            "), keyed AS ("
            "  SELECT id, g, h3_latlng_to_cell_udf(ST_Y(g), ST_X(g), 15)::BIGINT AS c15 FROM pts"
            ") SELECT MIN(id) AS master_id, list_filter(list_sort(list(id)), x -> x != MIN(id)) AS siblings_ids, "
            "ROUND(ST_X(FIRST(g)), 6) AS lon, ROUND(ST_Y(FIRST(g)), 6) AS lat "
            "FROM keyed GROUP BY c15 ORDER BY 1"
        ).fetchall()
        assert rows == [
            ("uuid-alpha", ["uuid-beta"], 4.355, 50.812),
            ("uuid-gamma", [], 4.356, 50.812),
        ]
