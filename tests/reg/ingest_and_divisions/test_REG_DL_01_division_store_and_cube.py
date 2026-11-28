# tests/reg/ingest_and_divisions/test_REG_DL_01_division_store_and_cube.py

import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_geometry import (
    build_effective_toi_polygon_wkt,
    detect_bbox_intersecting_countries,
)
from executors.exec_build_road_magnets_res12 import (
    run as run_build_road_magnets_res12,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.ingest_and_divisions.mixin_divisions import DivisionStoreSuiteMixin


class TestRegDl01DivisionStoreAndCube(DivisionStoreSuiteMixin, BaseGeoETLTest):
    """
    [REG-DL-01], [GLOBAL-ARC-33] & [GLOBAL-ARC-45] End-to-end validation of the Stage 15-free chain:
    OVERTURE Stage 30 (derived/divisions/{L1..L5, bridge_res9, country_envelopes}) ->
    ISO Stage 10 O(1) country_envelopes clip -> ISO Stage 18 direct TOI-clipped read & 38-col division_lookup.
    """

    def test_REG_DL_01_bilingual_divisions_and_build_division_store(self) -> None:
        ov_root = self.tmp_path / "data" / "in" / "overture"
        rel, ds = "2026-10-21.0", "brussels"
        derived_dir, cfg = self.build_stage30_derived_divisions(ov_root, rel, ds)

        for fname in (
            "division_L1_country.parquet",
            "division_L2_region.parquet",
            "division_L3_admin.parquet",
            "division_L4_locality.parquet",
            "division_L5_neighborhood.parquet",
            "division_h3_res9_bridge.parquet",
            "country_envelopes.parquet",
            "divisions_manifest.json",
        ):
            assert (derived_dir / fname).is_file(), f"Missing Stage 30 artifact {fname}"

        # 1. Stage 10 O(1) country_envelopes.parquet fast-path (EPSG:3035)
        env_expr = f"read_parquet('{(derived_dir / 'country_envelopes.parquet').as_posix()}')"
        hits = detect_bbox_intersecting_countries(self.db, env_expr, [4.345, 50.809, 4.365, 50.816])
        assert len(hits) == 1 and hits[0]["country_iso2"] == "BE" and hits[0]["area_km2"] > 0.5
        toi_wkt, halo_wkt, halo_bbox, is_exact = build_effective_toi_polygon_wkt(
            self.db, env_expr, [4.345, 50.809, 4.365, 50.816], ["BE"], halo_buffer_km=0.0, metric_crs="EPSG:3035"
        )
        assert is_exact is True and halo_bbox == [4.345, 50.809, 4.365, 50.816] and toi_wkt == halo_wkt

        # 2. Stage 18 direct consumption of derived/divisions/ clipped to TOI -> 38-col division_lookup
        run_dir = self.tmp_path / "data" / "runs" / "ISO_DIV_STAGE18_TEST"
        flt_dir = get_stage_run_dir(cfg, run_dir, "filter_entity_store")
        clip_dir = get_stage_run_dir(cfg, run_dir, "build_entity_clipped_store")
        flt_dir.mkdir(parents=True, exist_ok=True)
        clip_dir.mkdir(parents=True, exist_ok=True)

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        c9_raw = lat_fn(50.8125, 4.3550, 9)
        c9 = c9_raw if isinstance(c9_raw, int) else int(c9_raw, 16)
        c8_raw = parent_fn(hex(c9)[2:], 8)
        c8 = c8_raw if isinstance(c8_raw, int) else int(c8_raw, 16)
        road_geom = "ST_Multi(ST_Transform(ST_GeomFromText('LINESTRING(4.353 50.812, 4.357 50.812)'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"
        self.given_master_table(
            "flt_road_dl01",
            rows=[{
                "id": "'seg_ch_1'", "entity_id": "'seg_ch'", "has_name": "TRUE",
                "h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]",
                "geometry": road_geom, "theme": "'transportation'", "type": "'segment'",
                "misc": "{'name': 'Avenue Churchill', 'name_fr': 'Avenue Churchill', 'name_nl': 'Churchilllaan', 'class': 'secondary', 'subclass': 'street'}",
            }],
            resolutions=[8, 9], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.db.execute(f"COPY flt_road_dl01 TO '{(flt_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_road_dl01 TO '{(clip_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_road_magnets_res12(
            cfg, run_dir, "build_road_magnets_res12",
            {"filter_entity_store": flt_dir, "build_entity_clipped_store": clip_dir},
        )
        rm_dir = get_stage_run_dir(cfg, run_dir, "build_road_magnets_res12")
        div_lkp_pq = rm_dir / "division_lookup.parquet"
        assert div_lkp_pq.is_file()
        lkp_contract = ParquetContractValidator.get_division_lookup_contract()
        assert len(lkp_contract) == 38
        assert ParquetContractValidator.validate_file(self.db, div_lkp_pq, lkp_contract, require_misc=False)

        rows = self.db.execute(
            f"SELECT l1_id, l2_id, l4_id, l5_id, country_iso2, region_scope, language_zone, "
            f"country_de, country_lb, locality_fr, locality_nl, neighborhood_de, name_de, name_lb, name_local "
            f"FROM read_parquet('{div_lkp_pq.as_posix()}')"
        ).fetchall()
        assert len(rows) == 1
        assert rows[0] == (
            "div_be", "div_bru", "div_uccle", "div_churchill",
            "BE", "BE-BRU", "FR_NL",
            "Belgien", "Belsch", "Uccle", "Ukkel", "Churchillviertel",
            "Churchillviertel", "Churchill", "Churchill",
        )
        # Ensure far out-of-TOI division (Eupen) was clipped out and never entered division_lookup
        l4_ids = {r[0] for r in self.db.execute(f"SELECT DISTINCT l4_id FROM read_parquet('{div_lkp_pq.as_posix()}')").fetchall()}
        assert "div_eupen" not in l4_ids
