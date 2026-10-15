# tests/reg/test_REG_VAL_04_adaptative.py
# VERSION ID: 11

from unittest.mock import patch, MagicMock
import h3

from core.logic_22_build_isochrone_origins import (
    IsochroneOriginsProcessor,
    resolve_anchor_cell,
    _get_h3_ring
)
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.logic_26_polyfill_isochrones import IsochronePolyfillProcessor
from core.logic_27_smooth_isochrones import IsochroneSmoothingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseValhallaTest


class TestRegVal04Adaptative(BaseValhallaTest):
    """
    [REG-VAL-04], [REG-VAL-08] & [GLOBAL-ARC-47] Network-Anchored Origins (Ring Search H3 Res 12)
    & 3-Way Isochrone Scission Schemas.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_04_strict_res10_scission_schemas(self, mock_post: MagicMock) -> None:
        """
        [REG-VAL-04] & [GLOBAL-ARC-47] Validates that:
        - Alias 25 outputs strictly (origin_h3_res10, costing, contour, geom_valhalla, is_island).
        - Alias 26 outputs strictly (origin_h3_res10, costing, contour, isochrone_h3_cell, parent_h3_res9).
        - Alias 27 outputs strictly (origin_h3_res10, costing, contour, geom_h3_hull).
        """
        table_name = self.given_origins_and_mock_api(mock_post)
        profile = {"mode": "pedestrian", "contour": 5, "origin_res": 10, "target_res": 10}

        # 1. Alias 25: Raw WKB Extraction
        proc_25 = ValhallaRoutingProcessor(self.db, config=self.config)
        proc_25.process_isochrones(
            source_expression=table_name,
            output_table_name="out_iso_25",
            profile=profile
        )
        cols_25 = [r[0] for r in self.db.execute("DESCRIBE out_iso_25").fetchall()]
        assert cols_25 == ["origin_h3_res10", "costing", "contour", "geom_valhalla", "is_island"]

        raw_pq = self.tmp_path / "raw_25.parquet"
        self.db.sql("FROM out_iso_25").write_parquet(raw_pq.as_posix())

        # 2. Alias 26: Flat H3 Polyfill
        proc_26 = IsochronePolyfillProcessor(self.db, config=self.config)
        proc_26.process_polyfill(
            raw_iso_expr=f"read_parquet('{raw_pq.as_posix()}')",
            output_table_name="out_iso_26",
            target_res=10
        )
        cols_26 = [r[0] for r in self.db.execute("DESCRIBE out_iso_26").fetchall()]
        assert cols_26 == ["origin_h3_res10", "costing", "contour", "isochrone_h3_cell", "parent_h3_res9"]

        flat_pq = self.tmp_path / "flat_26.parquet"
        self.db.sql("FROM out_iso_26").write_parquet(flat_pq.as_posix())

        # 3. Alias 27: Adaptive Hull Smoothing
        proc_27 = IsochroneSmoothingProcessor(self.db, config=self.config)
        proc_27.process_smoothing(
            flat_h3_expr=f"read_parquet('{flat_pq.as_posix()}')",
            output_table_name="out_iso_27",
            profile=profile
        )
        cols_27 = [r[0] for r in self.db.execute("DESCRIBE out_iso_27").fetchall()]
        assert cols_27 == ["origin_h3_res10", "costing", "contour", "geom_h3_hull"]

        proc_25.cleanup()
        proc_26.cleanup()
        proc_27.cleanup()

    def test_REG_VAL_04_ring_0_and_ring_k_anchoring(self) -> None:
        """
        [REG-VAL-04] & [REG-VAL-08] Validates H3 Res 12 Concentric Ring Search:
        1. Ring 0: When the mathematical centroid at Res 12 is directly traversed by an eligible network,
           it is retained immediately as `origin_anchor_h3_cell`.
        2. Ring +1 / +2: When the mathematical centroid at Res 12 falls off-network (e.g., park or water),
           the ring search expands concentrically and deterministically selects the closest active Res 12 cell.
        3. End-to-End Multi-Resolution [8, 9, 10] execution via IsochroneOriginsProcessor.
        """
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        center_fn = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")

        raw_macro_9 = lat_fn(50.812, 4.355, 9)
        macro_cell_9 = raw_macro_9 if isinstance(raw_macro_9, int) else int(raw_macro_9, 16)

        c_lat, c_lng = center_fn(hex(macro_cell_9)[2:])
        raw_c12 = lat_fn(c_lat, c_lng, 12)
        center_res12 = raw_c12 if isinstance(raw_c12, int) else int(raw_c12, 16)

        # Case A: Ring 0 hit (center_res12 is in active set)
        anchor_ring0 = resolve_anchor_cell(macro_cell_9, 12, {center_res12})
        assert anchor_ring0 == center_res12, (
            "[REG-VAL-04] Ring 0 Violation: Expected mathematical center Res 12 cell when traversed by network."
        )

        # Case B: Ring +2 hit (center_res12 is off-network, two cells on Ring 2 are active)
        ring2_raw = list(_get_h3_ring(hex(center_res12)[2:], 2))
        ring2_ints = sorted(r if isinstance(r, int) else int(r, 16) for r in ring2_raw)
        active_ring2_set = {ring2_ints[0], ring2_ints[-1]}

        anchor_ring2_first = resolve_anchor_cell(macro_cell_9, 12, active_ring2_set)
        anchor_ring2_repeat = resolve_anchor_cell(macro_cell_9, 12, active_ring2_set)
        assert anchor_ring2_first in active_ring2_set, (
            "[REG-VAL-04] Ring +2 Violation: Failed to snap onto active Ring 2 cell."
        )
        assert anchor_ring2_first != center_res12
        assert anchor_ring2_first == anchor_ring2_repeat, (
            "[REG-VAL-08] Determinism Violation: Ring search must return identical anchor across runs."
        )

        # Case C: End-to-End processor test with off-center road segment across resolutions [8, 9, 10]
        ring1_raw = list(_get_h3_ring(hex(center_res12)[2:], 1))
        ring1_target = ring1_raw[0] if isinstance(ring1_raw[0], int) else int(ring1_raw[0], 16)
        r1_lat, r1_lng = center_fn(hex(ring1_target)[2:])

        raw_m8 = lat_fn(r1_lat, r1_lng, 8)
        m8_int = raw_m8 if isinstance(raw_m8, int) else int(raw_m8, 16)
        raw_m10 = lat_fn(r1_lat, r1_lng, 10)
        m10_int = raw_m10 if isinstance(raw_m10, int) else int(raw_m10, 16)

        road_wkt = f"MULTILINESTRING(({r1_lng - 0.0001} {r1_lat - 0.0001}, {r1_lng + 0.0001} {r1_lat + 0.0001}))"
        rows_road = [{
            "id": "'road_ring1'",
            "geometry": f"ST_Transform(ST_GeomFromText('{road_wkt}'), 'OGC:CRS84', 'EPSG:3812')",
            "theme": "'transportation'",
            "type": "'segment'",
            "version": "1",
            "misc": "{'class': 'residential'}",
            "h3_res8": f"[{m8_int}]::BIGINT[]",
            "h3_res9": f"[{macro_cell_9}]::BIGINT[]",
            "h3_res10": f"[{m10_int}]::BIGINT[]"
        }]
        self.given_master_table(
            "mock_roads_ring", rows=rows_road, resolutions=[8, 9, 10], include_siblings=True
        )

        proc_22 = IsochroneOriginsProcessor(self.db, config=self.config)
        active_12 = proc_22.extract_active_anchor_cells({"transportation_segment": "mock_roads_ring"}, anchor_res=12)
        assert ring1_target in active_12
        assert center_res12 not in active_12

        contract_22 = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
        for res in [8, 9, 10]:
            out_tbl = f"out_origins_res{res}"
            proc_22.process_origins(
                source_tables={"transportation_segment": "mock_roads_ring"},
                output_table_name=out_tbl,
                resolution=res,
                active_res12_cells=active_12
            )
            pq_out = self.tmp_path / f"routing_origins_res{res}_test.parquet"
            self.db.execute(f"COPY {out_tbl} TO '{pq_out.as_posix()}' (FORMAT PARQUET)")
            assert ParquetContractValidator.validate_file(self.db, pq_out, contract_22, require_misc=False)

        row_res9 = self.db.execute(
            "SELECT origin_h3_cell, origin_anchor_h3_cell, infra_types FROM out_origins_res9"
        ).fetchone()
        assert row_res9 is not None
        assert int(row_res9[0]) == macro_cell_9
        assert int(row_res9[1]) in active_12
        assert int(row_res9[1]) != center_res12
        assert row_res9[2] == ["residential"]