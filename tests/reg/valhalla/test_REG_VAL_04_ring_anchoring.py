# tests/reg/valhalla/test_REG_VAL_04_ring_anchoring.py
# VERSION ID: 01

import h3

from core.logic_build_isochrone_origins import (
    IsochroneOriginsProcessor,
    _get_h3_ring,
    resolve_anchor_cell,
)
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal04RingAnchoring(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-04] & [REG-VAL-08] Validates H3 Res 12 Concentric Ring Search and multi-res origins[cite: 1]."""

    def test_REG_VAL_04_ring_0_and_ring_k_anchoring(self) -> None:
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        center_fn = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")

        raw_macro_9 = lat_fn(50.812, 4.355, 9)
        macro_cell_9 = raw_macro_9 if isinstance(raw_macro_9, int) else int(raw_macro_9, 16)

        c_lat, c_lng = center_fn(hex(macro_cell_9)[2:])
        raw_c12 = lat_fn(c_lat, c_lng, 12)
        center_res12 = raw_c12 if isinstance(raw_c12, int) else int(raw_c12, 16)

        assert resolve_anchor_cell(macro_cell_9, 12, {center_res12}) == center_res12

        ring2_raw = list(_get_h3_ring(hex(center_res12)[2:], 2))
        ring2_ints = sorted(r if isinstance(r, int) else int(r, 16) for r in ring2_raw)
        active_ring2_set = {ring2_ints[0], ring2_ints[-1]}

        anchor_ring2 = resolve_anchor_cell(macro_cell_9, 12, active_ring2_set)
        assert anchor_ring2 in active_ring2_set and anchor_ring2 != center_res12
        assert anchor_ring2 == resolve_anchor_cell(macro_cell_9, 12, active_ring2_set)

        ring1_raw = list(_get_h3_ring(hex(center_res12)[2:], 1))
        ring1_target = ring1_raw[0] if isinstance(ring1_raw[0], int) else int(ring1_raw[0], 16)
        r1_lat, r1_lng = center_fn(hex(ring1_target)[2:])

        raw_m8, raw_m10 = lat_fn(r1_lat, r1_lng, 8), lat_fn(r1_lat, r1_lng, 10)
        m8_int = raw_m8 if isinstance(raw_m8, int) else int(raw_m8, 16)
        m10_int = raw_m10 if isinstance(raw_m10, int) else int(raw_m10, 16)

        road_wkt = f"MULTILINESTRING(({r1_lng - 0.0001} {r1_lat - 0.0001}, {r1_lng + 0.0001} {r1_lat + 0.0001}))"
        rows_road = [{
            "id": "'road_ring1'",
            "geometry": f"ST_Transform(ST_GeomFromText('{road_wkt}'), 'OGC:CRS84', 'EPSG:3812', true)",
            "theme": "'transportation'", "type": "'segment'", "version": "1",
            "misc": "{'class': 'residential'}",
            "h3_res8": f"[{m8_int}]::BIGINT[]",
            "h3_res9": f"[{macro_cell_9}]::BIGINT[]",
            "h3_res10": f"[{m10_int}]::BIGINT[]",
        }]
        self.given_master_table("mock_roads_ring", rows=rows_road, resolutions=[8, 9, 10], include_siblings=True)

        proc_origins = IsochroneOriginsProcessor(self.db, config=self.config)
        active_12 = proc_origins.extract_active_anchor_cells({"transportation_segment": "mock_roads_ring"}, anchor_res=12)
        assert ring1_target in active_12 and center_res12 not in active_12

        contract_origins = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        for res in [8, 9, 10]:
            out_tbl = f"out_origins_res{res}"
            proc_origins.process_origins({"transportation_segment": "mock_roads_ring"}, out_tbl, res, active_12)
            pq_out = self.tmp_path / f"routing_origins_res{res}_test.parquet"
            self.db.execute(f"COPY {out_tbl} TO '{pq_out.as_posix()}' (FORMAT PARQUET)")
            assert ParquetContractValidator.validate_file(self.db, pq_out, contract_origins, require_misc=False)