# tests/reg/super_entity/test_REG_SUPER_01_magnet_store_res12.py

import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint
from core.utils.utils_dag_routing import materialize_derived_hardlinks
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_daas_index_res12 import run as run_build_daas_index_res12
from executors.exec_enrich_gtfs_layer_res12 import run as run_enrich_gtfs_layer_res12
from executors.exec_overture_build_morphology_store import run as run_overture_build_morphology_store
from executors.exec_overture_build_road_network import run as run_overture_build_road_network
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01MagnetStoreRes12(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-01], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] End-to-end validation of the lean V3 chain:
    OVERTURE Stage 50 (overture_build_morphology_store) -> ISO Stage 15 (enrich_gtfs_layer_res12)
    -> ISO Stage 21 (build_daas_index_res12) with 63-col super_magnet_index QGIS WKB & audit reports.
    """

    def test_REG_SUPER_01_super_magnet_store_4_stages_and_audit_reports(self) -> None:
        run_dir, ctx = self.setup_super_entity_run_inputs()
        ds_dir = ctx["dataset_dir"]

        # 1) OVERTURE Stages 48 -> 50: 8 Overture-only morphology GeoParquets (0 GTFS) in capsule derived/
        ov_run = self.tmp_path / "data" / "runs" / "OVERTURE_SUPER_TEST"
        morph_dir = ov_run / "derived" / "morphology"
        run_overture_build_road_network(self.config, ov_run, "overture_build_road_network", {"overture_build_division_store": ctx["derived_divisions"]})
        run_overture_build_morphology_store(self.config, ov_run, "overture_build_morphology_store", {})
        assert not (ds_dir / "derived" / "morphology").exists()
        v3 = ParquetContractValidator(metric_crs="EPSG:3035")
        for cid in (
            "ov_road_topology_res12", "ov_road_magnets_res12", "ov_division_lookup",
            "ov_highway_access_targets", "ov_super_magnet_features", "ov_magnet_bosa_stats_res12",
            "ov_building_3d_bosa_res12", "ov_magnet_nuisances_res12",
        ):
            p = morph_dir / f"{cid}.parquet"
            assert p.is_file(), f"Missing Stage 50 artifact {cid}.parquet"
            assert ParquetContractValidator.validate_file(self.db, p, v3.get_contract(cid), require_misc=False, metric_crs="EPSG:3035")

        pq_s_feat = morph_dir / "ov_super_magnet_features.parquet"
        pq_s_bld3d = morph_dir / "ov_building_3d_bosa_res12.parquet"
        topo_row = self.db.execute(
            f"SELECT COUNT(*), BOOL_OR(is_true_intersection), BOOL_OR(flow_direction = 'TWOWAY'), "
            f"BOOL_OR(street_norm_fr = 'stalle' AND street_norm_nl = 'stalle') "
            f"FROM read_parquet('{(morph_dir / 'ov_road_topology_res12.parquet').as_posix()}')"
        ).fetchone()
        assert topo_row is not None and topo_row[1:] == (True, True, True)
        assert self.db.execute(
            f"SELECT primary_cat, secondary_cat, is_residential_locked, n_units "
            f"FROM read_parquet('{pq_s_bld3d.as_posix()}') WHERE entity_id = 'bld_comm'"
        ).fetchone() == ("residential", "apartments", True, 2)
        assert self.db.execute(
            f"SELECT primary_cat, secondary_cat FROM read_parquet('{pq_s_bld3d.as_posix()}') WHERE entity_id = 'bld_edu'"
        ).fetchone() == ("education", "school")
        assert self.db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{pq_s_bld3d.as_posix()}') "
            f"WHERE raw_subtype IS NOT NULL AND raw_subtype NOT IN ('residential', 'unclassified', '<NULL>', '') "
            f"AND secondary_cat IN ('house', 'apartments')"
        ).fetchone() == (0,)
        assert self.db.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT entity_id) FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_role = 'LAND_USE'"
        ).fetchone() == (0,)
        assert self.db.execute(
            f"SELECT COUNT(*), BOOL_AND(tuple_slug = 'addr_bosa') FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_role = 'ADDRESS' AND house_number = '40'"
        ).fetchone() == (1, True)
        assert self.db.execute(
            f"SELECT postcode, house_number FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_id = 'poi_pharma'"
        ).fetchone() == ("1180", "40")
        assert [
            str(r[0]) for r in self.db.execute(
                f"SELECT street_nl FROM read_parquet('{pq_s_feat.as_posix()}') WHERE entity_role = 'ADDRESS' AND house_number = '10' ORDER BY street_nl ASC"
            ).fetchall()
        ] == ["Kerkstraat", "Molenstraat"]

        snap_hdr = [ln for ln in open("config/csv/facade_snapping_cfg.csv", encoding="utf-8") if ln.strip() and not ln.lstrip().startswith("#")][0]
        assert all(c in snap_hdr for c in ("country_iso2", "exclude_subtypes_pipe", "unnamed_green_subtypes_pipe", "address_tuple_slug"))
        nuis_hdr = [ln for ln in open("config/csv/local_nuisances_cfg.csv", encoding="utf-8") if ln.strip() and not ln.lstrip().startswith("#")][0]
        assert "fallback_max_dist_m" in nuis_hdr

        # 2) Transitional test bridge for legacy ISO consumers (until Lot 5 switches dag_stage_paths) & ISO Stage 15
        materialize_derived_hardlinks(ov_run / "derived", ds_dir / "derived", subdirs=("morphology",))
        tb_dir = ctx["transit_baseline"]
        gtfs_hash, _ = compute_gtfs_bundle_fingerprint(self.config)
        self.config["global.transit_baseline_dir"] = tb_dir.parent.as_posix()
        self.config["global.infra_manifest_path"] = (self.tmp_path / "infra_man_s15.json").as_posix()
        (self.tmp_path / "infra_man_s15.json").write_text(
            f'{{"schema_version": "infra_v3", "gtfs_bundle_hash": "{gtfs_hash}", "active_artifacts": {{"transit_baseline": "{tb_dir.as_posix()}"}}}}',
            encoding="utf-8",
        )
        run_enrich_gtfs_layer_res12(self.config, run_dir, "enrich_gtfs_layer_res12", {})
        gtfs_dir = get_stage_run_dir(self.config, run_dir, "enrich_gtfs_layer_res12")
        assert (gtfs_dir / "gtfs_magnet_features.parquet").is_file()
        assert (gtfs_dir / "gtfs_magnet_nuisances_res12.parquet").is_file()

        # 3) ISO Stage 21: Direct OVERTURE v3 + Stage 15 GTFS -> 63-col super_magnet_index.parquet (QGIS WKB + 'geo')
        run_build_daas_index_res12(self.config, run_dir, "build_daas_index_res12", {"enrich_gtfs_layer_res12": gtfs_dir})
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        pq_idx = daas_dir / "super_magnet_index.parquet"
        assert pq_idx.is_file()
        assert ParquetContractValidator.validate_file(
            self.db, pq_idx, ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), require_misc=False
        )
        idx_meta = pq.read_schema(pq_idx.as_posix()).metadata or {}
        assert b"geo" in idx_meta

        idx_row = self.db.execute(
            f"SELECT COUNT(*), BOOL_OR(has_tram), BOOL_OR(has_bosa_address), MIN(daas_confidence_score) > 0, "
            f"MIN(dist_tram_track_m) < 50.0, MIN(dist_bus_route_m) == 1000.0, "
            f"MIN(dist_rail_track_m) == 2000.0, MIN(dist_industrial_m) == 2000.0, "
            f"MIN(dist_park_perim_m) < 1500.0, MIN(dist_campus_perim_m) == 2500.0, "
            f"MIN(dist_aerodrome_perim_m) == 5000.0, "
            f"COUNT(*) FILTER (WHERE n_bosa_units > 0 AND residential_purity_3d == 0.0) == 0 "
            f"FROM read_parquet('{pq_idx.as_posix()}')"
        ).fetchone()
        assert idx_row is not None and int(idx_row[0]) >= 1 and all(idx_row[1:])

        roles = {str(r[0]) for r in self.db.execute(f"SELECT DISTINCT entity_role FROM read_parquet('{pq_s_feat.as_posix()}')").fetchall()}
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
            assert (reports_dir / rep_name).is_file(), f"Missing report artifact {rep_name}"
