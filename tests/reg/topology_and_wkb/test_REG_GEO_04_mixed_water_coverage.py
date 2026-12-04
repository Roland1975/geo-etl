# tests/reg/topology_and_wkb/test_REG_GEO_04_mixed_water_coverage.py

import h3

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo04MixedWaterCoverage(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-04] Validates that mixed topology schemas (base_water) index both linear canals and polygonal ponds."""

    def test_REG_GEO_04_mixed_geometry_water_line_and_polygon_h3_coverage(self) -> None:
        contract_water = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="base", feature_type="water"
        )
        canal_wkt = "LINESTRING(4.3450 50.8100, 4.3650 50.8100)"
        pond_wkt = "POLYGON((4.3500 50.8120, 4.3500 50.8130, 4.3520 50.8130, 4.3520 50.8120, 4.3500 50.8120))"

        rows_water = [
            {
                "id": "'water_canal_line'",
                "geometry": f"ST_GeomFromText('{canal_wkt}')",
                "theme": "'base'", "type": "'water'", "version": "1",
                "misc": "{'name': 'Kanaal Charleroi-Brussel', 'class': 'canal', 'subtype': 'canal', 'is_intermittent': FALSE, 'is_salt': FALSE, 'confidence': 0.95}",
            },
            {
                "id": "'water_pond_poly'",
                "geometry": f"ST_GeomFromText('{pond_wkt}')",
                "theme": "'base'", "type": "'water'", "version": "1",
                "misc": "{'name': 'Etang', 'class': 'pond', 'subtype': 'pond', 'is_intermittent': FALSE, 'is_salt': FALSE, 'confidence': 0.95}",
            },
        ]
        self.given_table("mock_raw_water", contract_water, rows_water)

        SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.82], [10], config=self.config
        ).process_feature(
            "mock_raw_water", "out_idx_water", "base", "water"
        )

        res_canal = self.db.execute("SELECT h3_res10 FROM out_idx_water WHERE id = 'water_canal_line'").fetchone()
        assert res_canal is not None and len(res_canal[0]) >= 8

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_mid_canal = lat_fn(50.8100, 4.3550, 10)
        expected_mid_canal = raw_mid_canal if isinstance(raw_mid_canal, int) else int(raw_mid_canal, 16)
        assert expected_mid_canal in res_canal[0]

        res_pond = self.db.execute("SELECT h3_res10 FROM out_idx_water WHERE id = 'water_pond_poly'").fetchone()
        assert res_pond is not None and len(res_pond[0]) >= 2