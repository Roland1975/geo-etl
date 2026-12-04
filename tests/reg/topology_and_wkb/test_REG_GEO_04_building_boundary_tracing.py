# tests/reg/topology_and_wkb/test_REG_GEO_04_building_boundary_tracing.py

from pathlib import Path
import h3

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo04BuildingBoundaryTracing(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-04] Validates WKB ring densification on long-walled buildings and H3 array preservation."""

    def test_REG_GEO_04_unified_wkb_building_boundary_tracing(self) -> None:
        contract_ingest = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="buildings", feature_type="building"
        )
        poly_wkt = "POLYGON((4.3500 50.8100, 4.3500 50.8101, 4.3550 50.8101, 4.3550 50.8100, 4.3500 50.8100))"
        rows_ingest = [{
            "id": "'bld_long_wall'",
            "geometry": f"ST_GeomFromText('{poly_wkt}')",
            "theme": "'buildings'", "type": "'building'", "version": "1",
            "misc": "{'name': NULL, 'class': 'apartments', 'subtype': 'residential', 'is_underground': FALSE, 'has_parts': FALSE, 'height': 10.0, 'num_floors': 2, 'confidence': 0.95}",
        }]
        self.given_table("mock_raw_bld", contract_ingest, rows_ingest)

        SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.82], [10], config=self.config
        ).process_feature(
            "mock_raw_bld", "out_idx_bld", "buildings", "building"
        )

        res_idx = self.db.execute("SELECT h3_res10 FROM out_idx_bld WHERE id = 'bld_long_wall'").fetchone()
        assert res_idx is not None and len(res_idx[0]) >= 3
        assert res_idx[0] == sorted(res_idx[0])

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_mid_cell = lat_fn(50.81005, 4.3525, 10)
        expected_mid_cell = raw_mid_cell if isinstance(raw_mid_cell, int) else int(raw_mid_cell, 16)
        assert expected_mid_cell in res_idx[0]

        SemanticFilteringProcessor(self.db, config=self.config).process_feature(
            "out_idx_bld", "out_flt_bld", "buildings", "building",
            categories_filter=["residential"], confidence_threshold=0.70, building_min_area_m2=20.0,
        )

        res_flt = self.db.execute("SELECT h3_res10, misc.class FROM out_flt_bld WHERE id = 'bld_long_wall'").fetchone()
        assert res_flt is not None and res_flt[0] == res_idx[0]
        assert res_flt[1] == "apartments"
        assert "ST_AsGeoJSON" not in Path("core/logic_filter_entity_store.py").read_text(encoding="utf-8")

        # 2. Deterministic sorted BIGINT[] H3 arrays on line strategy (transportation_segment)
        contract_seg = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="transportation", feature_type="segment"
        )
        line_wkt = "LINESTRING(4.3450 50.8100, 4.3650 50.8100)"
        self.given_table(
            "mock_raw_seg",
            contract_seg,
            [{
                "id": "'seg_long_line'",
                "geometry": f"ST_GeomFromText('{line_wkt}')",
                "theme": "'transportation'",
                "type": "'segment'",
                "version": "1",
            }],
        )
        SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.82], [9, 10], config=self.config
        ).process_feature(
            "mock_raw_seg", "out_idx_seg", "transportation", "segment"
        )
        res_seg = self.db.execute(
            "SELECT h3_res9, h3_res10 FROM out_idx_seg WHERE id = 'seg_long_line'"
        ).fetchone()
        assert res_seg is not None
        h3_r9, h3_r10 = res_seg[0], res_seg[1]
        assert len(h3_r10) >= 5
        assert h3_r10 == sorted(h3_r10)
        assert h3_r9 == sorted(h3_r9)

        # 3. [REG-DL-02] Exact 0D border point inclusion: ST_Covers vs ST_Contains
        border_cmp = self.db.execute(
            "SELECT ST_Contains(ST_GeomFromText('POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))'), ST_GeomFromText('POINT(0 5)')), "
            "ST_Covers(ST_GeomFromText('POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))'), ST_GeomFromText('POINT(0 5)'))"
        ).fetchone()
        assert border_cmp == (False, True)
        div_sql = Path("core/sql/build_road_magnets_res12/02_divisions_and_hw_targets.sql").read_text(encoding="utf-8")
        assert "ST_Covers(ct.tile_geom, bp.pt_0d_3812)" in div_sql
        assert "ST_Covers(c.geometry, p.pt_0d_3812)" in div_sql