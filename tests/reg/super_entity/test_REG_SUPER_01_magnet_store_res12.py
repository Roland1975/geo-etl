# tests/reg/super_entity/test_REG_SUPER_01_magnet_store_res12.py

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_daas_index_res12 import (
    run as run_build_daas_index_res12,
)
from executors.exec_build_road_magnets_res12 import (
    run as run_build_road_magnets_res12,
)
from executors.exec_compute_local_nuisances_res12 import (
    run as run_compute_local_nuisances_res12,
)
from executors.exec_snap_facade_entities_res12 import (
    run as run_snap_facade_entities_res12,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01MagnetStoreRes12(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-01], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] End-to-end validation of Stage 18
    (build_road_magnets_res12), Stage 19 (snap_facade_entities_res12), Stage 20
    (compute_local_nuisances_res12), and Stage 21 (build_daas_index_res12).
    """

    def test_REG_SUPER_01_super_magnet_store_4_stages_and_audit_reports(self) -> None:
        from core.udfs.udfs_spatial import register_core_spatial_udfs
        register_core_spatial_udfs(self.db)
        run_dir, stage_dirs = self.setup_super_entity_run_inputs()
        ent_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store")
        clip_dir = get_stage_run_dir(self.config, run_dir, "build_entity_clipped_store")
        for d in (ent_dir, clip_dir):
            d.mkdir(parents=True, exist_ok=True)

        true_c9_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT "
            "FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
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

        run_build_road_magnets_res12(self.config, run_dir, "build_road_magnets_res12", stage_dirs)
        rm_dir = get_stage_run_dir(self.config, run_dir, "build_road_magnets_res12")
        stage_dirs["build_road_magnets_res12"] = rm_dir
        pq_rm_topo = rm_dir / "road_topology_res12.parquet"
        pq_rm_mag = rm_dir / "road_magnets_res12.parquet"
        pq_rm_div = rm_dir / "division_lookup.parquet"
        pq_rm_hw = rm_dir / "highway_access_targets.parquet"
        assert pq_rm_topo.exists() and pq_rm_mag.exists() and pq_rm_div.exists() and pq_rm_hw.exists()
        assert ParquetContractValidator.validate_file(
            self.db, pq_rm_topo, ParquetContractValidator.get_road_topology_res12_contract(metric_crs="EPSG:3035"), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_rm_mag, ParquetContractValidator.get_road_magnets_res12_contract(metric_crs="EPSG:3035"), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_rm_div, ParquetContractValidator.get_division_lookup_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_rm_hw, ParquetContractValidator.get_highway_access_targets_contract(), require_misc=False
        )
        topo_chk = self.db.execute(
            f"SELECT COUNT(*), BOOL_OR(is_true_intersection), BOOL_OR(flow_direction = 'TWOWAY'), "
            f"BOOL_OR(street_norm_fr = 'stalle' AND street_norm_nl = 'stalle') "
            f"FROM read_parquet('{pq_rm_topo.as_posix()}')"
        ).fetchone()
        assert topo_chk is not None and int(topo_chk[0]) >= 2 and all(topo_chk[1:])
        assert (rm_dir / "reports" / "audit_road_magnets_topo.parquet").exists()
        assert (rm_dir / "reports" / "01_report_road_topology_and_divisions.txt").exists()
        sql_18 = open("core/sql/build_road_magnets_res12/02_divisions_and_hw_targets.sql", encoding="utf-8").read()
        assert "clipped_tiles AS MATERIALIZED" in sql_18 and "touched_tiles" in sql_18

        run_snap_facade_entities_res12(self.config, run_dir, "snap_facade_entities_res12", stage_dirs)
        snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        pq_s_feat = snap_dir / "super_magnet_features.parquet"
        pq_s_stats = snap_dir / "magnet_bosa_stats_res12.parquet"
        pq_s_bld3d = snap_dir / "building_3d_bosa_res12.parquet"
        assert pq_s_feat.exists() and pq_s_stats.exists() and pq_s_bld3d.exists()
        assert ParquetContractValidator.validate_file(
            self.db, pq_s_feat, ParquetContractValidator.get_super_magnet_features_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_s_stats, ParquetContractValidator.get_magnet_bosa_stats_res12_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_s_bld3d, ParquetContractValidator.get_building_3d_bosa_res12_contract(metric_crs="EPSG:3035"), require_misc=False
        )
        lock_row = self.db.execute(
            f"SELECT primary_cat, secondary_cat, is_residential_locked, n_units "
            f"FROM read_parquet('{pq_s_bld3d.as_posix()}') WHERE entity_id = 'bld_comm'"
        ).fetchone()
        assert lock_row == ("residential", "apartments", True, 2)
        edu_row = self.db.execute(
            f"SELECT primary_cat, secondary_cat FROM read_parquet('{pq_s_bld3d.as_posix()}') WHERE entity_id = 'bld_edu'"
        ).fetchone()
        assert edu_row == ("education", "school")
        chimeric_cnt = self.db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{pq_s_bld3d.as_posix()}') "
            f"WHERE raw_subtype IS NOT NULL AND raw_subtype NOT IN ('residential', 'unclassified', '<NULL>', '') "
            f"AND secondary_cat IN ('house', 'apartments')"
        ).fetchone()
        assert chimeric_cnt == (0,)
        dup_lu_cnt = self.db.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT entity_id) FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_role = 'LAND_USE'"
        ).fetchone()
        assert dup_lu_cnt == (0,)
        addr_defl_cnt = self.db.execute(
            f"SELECT COUNT(*), BOOL_AND(tuple_slug = 'addr_bosa') FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_role = 'ADDRESS' AND house_number = '40'"
        ).fetchone()
        assert addr_defl_cnt == (1, True)
        snap_hdr = [ln for ln in open("config/csv/facade_snapping_cfg.csv", encoding="utf-8") if ln.strip() and not ln.lstrip().startswith("#")][0]
        assert all(c in snap_hdr for c in ("country_iso2", "exclude_subtypes_pipe", "unnamed_green_subtypes_pipe", "default_operator_fallback", "address_tuple_slug"))
        nuis_hdr = [ln for ln in open("config/csv/local_nuisances_cfg.csv", encoding="utf-8") if ln.strip() and not ln.lstrip().startswith("#")][0]
        assert "extra_poly_classes_pipe" in nuis_hdr
        nl_streets = [
            str(r[0]) for r in self.db.execute(
                f"SELECT street_nl FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_role = 'ADDRESS' AND house_number = '10' ORDER BY street_nl ASC"
            ).fetchall()
        ]
        assert nl_streets == ["Kerkstraat", "Molenstraat"]
        poi_row = self.db.execute(
            f"SELECT postcode, house_number FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_id = 'poi_pharma'"
        ).fetchone()
        assert poi_row == ("1180", "40")
        assert (snap_dir / "reports" / "audit_facade_top_magnets.parquet").exists()
        assert (snap_dir / "reports" / "audit_tuples_inventory_stage19.parquet").exists()
        rep19_txt = (snap_dir / "reports" / "01_report_top5_magnets_and_bosa_blindspots.txt").read_text(encoding="utf-8")
        assert "PROBE_ENTITY_ID_UNIQUENESS_AND_BOSA_PURITY" in rep19_txt
        stage_dirs["snap_facade_entities_res12"] = snap_dir

        run_compute_local_nuisances_res12(self.config, run_dir, "compute_local_nuisances_res12", stage_dirs)
        nuis_dir = get_stage_run_dir(self.config, run_dir, "compute_local_nuisances_res12")
        stage_dirs["compute_local_nuisances_res12"] = nuis_dir
        pq_nuis = nuis_dir / "magnet_nuisances_res12.parquet"
        assert pq_nuis.exists()
        assert ParquetContractValidator.validate_file(
            self.db, pq_nuis, ParquetContractValidator.get_magnet_nuisances_res12_contract(), require_misc=False
        )
        nuis_row = self.db.execute(
            f"SELECT COUNT(*), MIN(dist_tram_track_m) >= 0.0, MIN(dist_park_perim_m) < 1500.0, "
            f"MIN(dist_aerodrome_perim_m) == 5000.0 FROM read_parquet('{pq_nuis.as_posix()}')"
        ).fetchone()
        assert nuis_row is not None and int(nuis_row[0]) >= 1 and all(nuis_row[1:])
        assert (nuis_dir / "reports" / "audit_nuisances_perim.parquet").exists()
        assert (nuis_dir / "reports" / "01_report_nuisance_and_perimeter_distances.txt").exists()

        run_build_daas_index_res12(self.config, run_dir, "build_daas_index_res12", stage_dirs)
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        pq_idx = daas_dir / "super_magnet_index.parquet"
        assert pq_idx.exists()
        assert ParquetContractValidator.validate_file(
            self.db, pq_idx, ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), require_misc=False
        )

        idx_row = self.db.execute(
            f"SELECT COUNT(*), BOOL_OR(has_tram), BOOL_OR(has_bosa_address), MIN(daas_confidence_score) > 0, "
            f"MIN(dist_tram_track_m) >= 0.0, MIN(dist_bus_route_m) == 1000.0, "
            f"MIN(dist_rail_track_m) == 2000.0, MIN(dist_industrial_m) == 2000.0, "
            f"MIN(dist_park_perim_m) < 1500.0, MIN(dist_campus_perim_m) == 2500.0, "
            f"MIN(dist_aerodrome_perim_m) == 5000.0, "
            f"COUNT(*) FILTER (WHERE n_bosa_units > 0 AND residential_purity_3d == 0.0) == 0 "
            f"FROM read_parquet('{pq_idx.as_posix()}')"
        ).fetchone()
        assert idx_row is not None and int(idx_row[0]) >= 1 and all(idx_row[1:])

        roles = {
            str(r[0])
            for r in self.db.execute(
                f"SELECT DISTINCT entity_role FROM read_parquet('{pq_s_feat.as_posix()}')"
            ).fetchall()
        }
        assert {"BUILDING", "LAND_USE", "ADDRESS", "POI"}.issubset(roles)

        reports_dir = daas_dir / "reports"
        for rep_name in (
            "audit_bosa_3d_cascade.parquet",
            "01_audit_bosa_3d_floor_cascade.txt",
            "audit_poi_brands_inventory.parquet",
            "02_inventory_poi_brands_and_chains.txt",
            "audit_daas_variables_health.parquet",
            "03_report_daas_24_variables_and_blindspots.txt",
        ):
            assert (reports_dir / rep_name).exists(), f"Missing report artifact {rep_name}"
