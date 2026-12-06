# tests/reg/filtering/test_REG_GEN_GEO_01_bbox.py

from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.geometry.halo_envelope import compute_halo_bbox
from core.utils.utils_geometry import build_effective_toi_polygon_wkt
from tests.base_test import BaseGeoETLTest


class TestRegGenGeo01Bbox(BaseGeoETLTest):
    """[REG-GEN-GEO-01] Strict BBOX & Halo Envelope Pre-Filtering with EPSG:3035 projection."""

    def test_REG_GEN_GEO_01_bbox_filter(self) -> None:
        register_core_spatial_udfs(self.db)
        bbox = [4.34, 50.80, 4.37, 50.82]
        halo = compute_halo_bbox(bbox, halo_buffer_km=0.0)
        assert halo == bbox
        self.given_table(
            "mock_env", {"country": "VARCHAR", "subtype": "VARCHAR", "geometry": "GEOMETRY"},
            [{"country": "'BE'", "subtype": "'country'", "geometry": "ST_GeomFromText('POLYGON((4.0 50.5, 4.8 50.5, 4.8 51.1, 4.0 51.1, 4.0 50.5))')"}],
        )
        toi_wkt, _, eff_bbox, is_exact = build_effective_toi_polygon_wkt(self.db, "mock_env", bbox, ["BE"], halo_buffer_km=0.0, metric_crs="EPSG:3035")
        assert is_exact is True and eff_bbox == bbox
        self.given_table(
            "mock_plc", {"id": "VARCHAR", "geometry": "GEOMETRY"},
            [
                {"id": "'in'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')"},
                {"id": "'out'", "geometry": "ST_GeomFromText('POINT(2.35 48.85)')"},
            ],
        )
        kept = self.db.execute(
            f"SELECT id, ST_X(ST_Transform(geometry, 'OGC:CRS84', 'EPSG:3035', true)), "
            f"ST_Y(ST_Transform(geometry, 'OGC:CRS84', 'EPSG:3035', true)), "
            f"h3_latlng_to_cell_udf(ST_Y(geometry), ST_X(geometry), 8)::BIGINT "
            f"FROM mock_plc WHERE ST_Intersects(geometry, ST_GeomFromText('{toi_wkt}'))"
        ).fetchall()
        assert len(kept) == 1 and kept[0][0] == "in"
        assert float(kept[0][1]) > 100000.0 and float(kept[0][2]) > 100000.0 and int(kept[0][3]) > 0
