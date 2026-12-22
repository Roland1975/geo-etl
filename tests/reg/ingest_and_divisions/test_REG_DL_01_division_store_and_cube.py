# tests/reg/ingest_and_divisions/test_REG_DL_01_division_store_and_cube.py

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_geometry import (
    build_effective_toi_polygon_wkt,
    detect_bbox_intersecting_countries,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.ingest_and_divisions.mixin_divisions import DivisionStoreSuiteMixin


class TestRegDl01DivisionStoreAndCube(DivisionStoreSuiteMixin, BaseGeoETLTest):
    """[REG-DL-01], [GLOBAL-ARC-33] & [GLOBAL-ARC-45] Validates OVERTURE Stage 30 derived/divisions/ & O(1) country_envelopes clip."""

    def test_REG_DL_01_bilingual_divisions_and_build_division_store(self) -> None:
        ov_root = self.tmp_path / "data" / "in" / "overture"
        rel, ds = "2026-10-21.0", "brussels"
        derived_dir, _cfg = self.build_stage30_derived_divisions(ov_root, rel, ds)
        assert not (ov_root / rel / ds / "derived").exists()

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

        env_expr = f"read_parquet('{(derived_dir / 'country_envelopes.parquet').as_posix()}')"
        hits = detect_bbox_intersecting_countries(self.db, env_expr, [4.345, 50.809, 4.365, 50.816])
        assert len(hits) == 1 and hits[0]["country_iso2"] == "BE" and hits[0]["area_km2"] > 0.5
        toi_wkt, halo_wkt, halo_bbox, is_exact = build_effective_toi_polygon_wkt(
            self.db, env_expr, [4.345, 50.809, 4.365, 50.816], ["BE"], halo_buffer_km=0.0, metric_crs="EPSG:3035"
        )
        assert is_exact is True and halo_bbox == [4.345, 50.809, 4.365, 50.816] and toi_wkt == halo_wkt

        l4_pq = derived_dir / "division_L4_locality.parquet"
        l5_pq = derived_dir / "division_L5_neighborhood.parquet"
        assert ParquetContractValidator.validate_file(
            self.db, l4_pq, ParquetContractValidator.get_overture_division_contour_contract(), require_misc=False
        )
        l4_rows = self.db.execute(
            f"SELECT division_id, name_fr, name_nl, country, region, language_zone FROM read_parquet('{l4_pq.as_posix()}') WHERE division_id = 'div_uccle'"
        ).fetchall()
        assert l4_rows == [("div_uccle", "Uccle", "Ukkel", "BE", "BE-BRU", "FR_NL")]
        l5_rows = self.db.execute(
            f"SELECT division_id, name_de, name_lb, name_local FROM read_parquet('{l5_pq.as_posix()}') WHERE division_id = 'div_churchill'"
        ).fetchall()
        assert l5_rows == [("div_churchill", "Churchillviertel", "Churchill", "Churchill")]
        assert len(ParquetContractValidator().get_contract("ov_division_lookup")) == 38
