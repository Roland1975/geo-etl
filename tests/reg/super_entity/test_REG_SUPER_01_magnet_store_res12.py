# tests/reg/super_entity/test_REG_SUPER_01_magnet_store_res12.py
# VERSION ID: 02

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_super_magnet_store import (
    run as run_build_super_magnet_store,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01MagnetStoreRes12(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-01], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] End-to-end validation of Stage 18
    (build_super_magnet_store: 4 GeoParquet tables + 4 direct ASCII reports).
    """

    def test_REG_SUPER_01_super_magnet_store_4_tables_and_4_ascii_reports(self) -> None:
        from core.udfs.udfs_spatial import register_core_spatial_udfs
        register_core_spatial_udfs(self.db)
        run_dir, stage_dirs = self.setup_super_entity_run_inputs()
        ent_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store")
        clip_dir = get_stage_run_dir(self.config, run_dir, "build_entity_clipped_store")
        orig_dir = get_stage_run_dir(self.config, run_dir, "build_isochrone_origins")
        for d in (ent_dir, clip_dir, orig_dir):
            d.mkdir(parents=True, exist_ok=True)

        true_c9_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT "
            "FROM (SELECT ST_Transform(ST_Point(649030, 665010), 'EPSG:3812', 'OGC:CRS84', true) AS w)"
        ).fetchone()
        assert true_c9_row is not None
        true_c9 = int(true_c9_row[0])

        for tbl, fname in (
            ("flt_bld", "buildings_building.parquet"),
            ("flt_lu", "base_land_use.parquet"),
            ("flt_addr", "addresses_address.parquet"),
            ("flt_poi", "places_place.parquet"),
            ("flt_road", "transportation_segment.parquet"),
            ("flt_route", "transit_route.parquet"),
        ):
            self.db.execute(f"UPDATE {tbl} SET h3_cell = {true_c9}::BIGINT, h3_res9 = [{true_c9}]::BIGINT[]")
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")

        self.db.execute(f"UPDATE div_bridge SET h3_cell = {true_c9}::BIGINT")
        self.db.execute(
            f"COPY div_bridge TO '{(stage_dirs['build_division_store'] / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)"
        )
        self.db.execute(
            f"COPY flt_bld TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)"
        )
        self.db.execute(
            f"COPY flt_road TO '{(clip_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)"
        )
        stage_dirs["build_entity_store"] = ent_dir
        stage_dirs["build_entity_clipped_store"] = clip_dir
        stage_dirs["build_isochrone_origins"] = orig_dir

        run_build_super_magnet_store(self.config, run_dir, "build_super_magnet_store", stage_dirs)
        mag_dir = get_stage_run_dir(self.config, run_dir, "build_super_magnet_store")

        pq_div = mag_dir / "division_lookup.parquet"
        pq_idx = mag_dir / "super_magnet_index.parquet"
        pq_feat = mag_dir / "super_magnet_features.parquet"
        pq_hw = mag_dir / "highway_access_targets.parquet"
        assert pq_div.exists() and pq_idx.exists() and pq_feat.exists() and pq_hw.exists()

        assert ParquetContractValidator.validate_file(
            self.db, pq_div, ParquetContractValidator.get_division_lookup_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_idx, ParquetContractValidator.get_super_magnet_index_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_feat, ParquetContractValidator.get_super_magnet_features_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_hw, ParquetContractValidator.get_highway_access_targets_contract(), require_misc=False
        )

        idx_row = self.db.execute(
            f"SELECT COUNT(*), BOOL_OR(has_tram), BOOL_OR(has_bosa_address), MIN(daas_confidence_score) > 0 "
            f"FROM read_parquet('{pq_idx.as_posix()}')"
        ).fetchone()
        assert idx_row is not None and int(idx_row[0]) >= 1 and idx_row[1] is True and idx_row[2] is True and idx_row[3] is True

        roles = {
            str(r[0])
            for r in self.db.execute(
                f"SELECT DISTINCT entity_role FROM read_parquet('{pq_feat.as_posix()}')"
            ).fetchall()
        }
        assert {"BUILDING", "LAND_USE", "ADDRESS", "POI"}.issubset(roles)

        reports_dir = mag_dir / "reports"
        for rep_name in (
            "01_report_tuples_subtype_class.txt",
            "02_report_magnet_distributions_and_empty_shells.txt",
            "03_inventory_poi_brands_and_chains.txt",
            "04_audit_bosa_unit_patterns.txt",
        ):
            assert (reports_dir / rep_name).exists(), f"Missing ASCII report {rep_name}"
