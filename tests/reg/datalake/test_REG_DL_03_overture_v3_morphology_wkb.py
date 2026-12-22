# tests/reg/datalake/test_REG_DL_03_overture_v3_morphology_wkb.py

import hashlib
import json
from typing import Any, Dict, List
from unittest.mock import patch
import h3
import pytest

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_dag_spec, get_stage_run_dir
from executors.exec_overture_build_morphology_store import run as run_ov_stage50
from executors.exec_overture_build_road_network import run as run_ov_stage48
from executors.mixins.base_executor.mixin_upstream_files import UpstreamFilesMixin
from tests.base_test import BaseGeoETLTest
from tools.audit_parquet_meta import AuditParquetMetaTool

_PHASE1_4 = ("ov_road_topology_res12", "ov_road_magnets_res12", "ov_division_lookup", "ov_highway_access_targets")
_EXPECTED_9 = (
    "ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12",
    "ov_division_lookup", "ov_highway_access_targets", "ov_super_magnet_features",
    "ov_magnet_bosa_stats_res12", "ov_magnet_nuisances_res12", "ov_road_canopy_res9",
)
_QGIS_3 = {"ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12"}


class TestRegDl03OvertureV3MorphologyWkb(BaseGeoETLTest):
    """[REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] OVERTURE Stages 48 -> 50 road network + fresh-DuckDB morphology (0 GTFS, QGIS WKB double-guard)."""

    def test_REG_DL_03_overture_v3_morphology_wkb(self) -> None:
        ov_spec = get_dag_spec(self.config, "overture")
        ov_ids = [str(s["id"]) for s in self.config[ov_spec["order_key"]]]
        assert len(ov_ids) >= 9 and ov_ids.index("overture_build_road_network") < ov_ids.index("overture_build_morphology_store")

        rel, ds = "2026-11-18.0", "brussels_morph_mock"
        ov_root = self.tmp_path / "data" / "in" / "overture"
        ds_dir = ov_root / rel / ds
        prev_run = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE40_PREV"
        div_dir, prof_dir = prev_run / "derived" / "divisions", prev_run / "derived" / "profiles"
        div_dir.mkdir(parents=True, exist_ok=True); prof_dir.mkdir(parents=True, exist_ok=True)
        run_dir = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE50_TEST"
        run_dir.mkdir(parents=True, exist_ok=True)

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.overture_base_dir": ov_root.as_posix(),
            "global.overture_swap_lock_path": (ov_root / ".overture_swap.lock").as_posix(),
            "global.export_parquet": True, "global.metric_crs": "EPSG:3035",
            "overture_fetch_raw.candidate_release": rel, "overture_fetch_raw.candidate_dataset": ds,
            "overture_build_road_network.road_network_memory_limit_gb": 4,
            "overture_build_road_network.export_ascii_reports": True,
            "overture_build_morphology_store.morphology_memory_limit_gb": 4,
            "overture_build_morphology_store.export_ascii_reports": True,
        })

        # 1. Seed derived/divisions (bridge + L1..L5) & derived/profiles/address_profile_by_cell in upstream capsule
        h9 = int(h3.latlng_to_cell(50.8466, 4.3528, 9), 16)
        h8 = int(h3.cell_to_parent(h3.int_to_str(h9), 8), 16)
        bridge_rows: List[Dict[str, Any]] = []
        for lvl, sub, did, nm in ((1, "country", "div_l1_be", "Belgique"), (2, "region", "div_l2_bru", "Bruxelles"), (3, "county", "div_l3_bru", "Bruxelles-Capitale"), (4, "locality", "div_l4_bru", "Bruxelles")):
            bridge_rows.append({
                "h3_cell": str(h9), "parent_h3_cell": str(h8), "hierarchy_level": str(lvl), "division_id": f"'{did}'",
                "parent_division_id": "'div_l1_be'", "subtype": f"'{sub}'", "country_iso2": "'BE'", "region_scope": "'BE-BRU'",
                "language_zone": "'FR_NL'", "name": f"'{nm}'", "name_fr": f"'{nm}'", "name_nl": f"'{nm}'",
                "name_de": "NULL", "name_lb": "NULL", "name_local": f"'{nm}'",
            })
        self.given_parquet(
            "mock_s50_bridge", ParquetContractValidator.get_overture_division_bridge_contract(), bridge_rows,
            filename="data/runs/overture/OVERTURE_STAGE40_PREV/derived/divisions/division_h3_res9_bridge.parquet",
        )
        poly_l5 = "ST_Multi(ST_Transform(ST_GeomFromText('POLYGON((4.350 50.844,4.356 50.844,4.356 50.849,4.350 50.849,4.350 50.844))'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"
        self.given_parquet(
            "mock_s50_l5", ParquetContractValidator.get_overture_division_contour_contract(metric_crs="EPSG:3035"),
            [{"division_id": "'div_l5_pent'", "parent_division_id": "'div_l4_bru'", "hierarchy_level": "5", "subtype": "'neighborhood'", "country": "'BE'", "region": "'BE-BRU'", "language_zone": "'FR_NL'", "name": "'Pentagone'", "name_fr": "'Pentagone'", "name_nl": "'Vijfhoek'", "name_de": "NULL", "name_lb": "NULL", "name_local": "'Pentagone'", "is_point_fallback": "FALSE", "area_km2": "1.2", "geometry": poly_l5}],
            filename="data/runs/overture/OVERTURE_STAGE40_PREV/derived/divisions/division_L5_neighborhood.parquet",
        )
        self.given_parquet(
            "mock_s50_addr_prof", ParquetContractValidator.get_address_profile_by_cell_contract(),
            [{"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "source_dataset": "'BOSA'", "n_addresses": "10", "pct_unit": "80.0", "pct_unit_floor_decoded": "80.0", "pct_unit_excluded": "0.0", "pct_unit_unmatched": "0.0", "pct_street_eszett": "0.0", "pct_street_bilingual_dash": "100.0", "has_unit_3d_signal": "TRUE", "postcode_regex_dominant": "'DDDD'", "n_distinct_postcodes": "1", "sample_streets": "'Rue Haute'", "sample_units": "'0101'"}],
            filename="data/runs/overture/OVERTURE_STAGE40_PREV/derived/profiles/address_profile_by_cell.parquet",
        )

        # 2. Seed 5 raw Overture Parquets (roads, addresses, buildings, land_use, places)
        road_c = {"id": "VARCHAR", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s50_roads", road_c, [
            {"id": "'seg_res_1'", "names": "{'primary': 'Rue Haute - Hoogstraat'}", "class": "'residential'", "subclass": "NULL", "geometry": "ST_GeomFromText('LINESTRING(4.3526 50.8465, 4.3530 50.8465)')::GEOMETRY('OGC:CRS84')"},
            {"id": "'seg_mw_link'", "names": "{'primary': 'R0 Ramp'}", "class": "'motorway'", "subclass": "'link'", "geometry": "ST_GeomFromText('LINESTRING(4.3532 50.8468, 4.3536 50.8468)')::GEOMETRY('OGC:CRS84')"},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_transportation_segment_{ds}.parquet")

        addr_c = {"id": "VARCHAR", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR", "address_levels": "STRUCT(value VARCHAR)[]", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s50_addrs", addr_c, [
            {"id": "'addr_1'", "street": "'Rue Haute - Hoogstraat'", "number": "'10'", "unit": "'0101'", "postcode": "'1000'", "country": "'BE'", "address_levels": "[{'value': 'BE-BRU'}]", "geometry": "ST_GeomFromText('POINT(4.3528 50.84655)')::GEOMETRY('OGC:CRS84')"},
            {"id": "'addr_2'", "street": "'Rue Haute - Hoogstraat'", "number": "'10'", "unit": "'0201'", "postcode": "'1000'", "country": "'BE'", "address_levels": "[{'value': 'BE-BRU'}]", "geometry": "ST_GeomFromText('POINT(4.3528 50.84655)')::GEOMETRY('OGC:CRS84')"},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_addresses_address_{ds}.parquet")

        bld_c = {"id": "VARCHAR", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "height": "DOUBLE", "num_floors": "INTEGER", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s50_blds", bld_c, [
            {"id": "'bld_lock'", "names": "{'primary': NULL}", "subtype": "NULL", "class": "NULL", "height": "NULL", "num_floors": "NULL", "geometry": "ST_GeomFromText('POLYGON((4.35275 50.84652,4.35285 50.84652,4.35285 50.84660,4.35275 50.84660,4.35275 50.84652))')::GEOMETRY('OGC:CRS84')"},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_buildings_building_{ds}.parquet")

        lu_c = {"id": "VARCHAR", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s50_lu", lu_c, [
            {"id": "'lu_park_1'", "names": "{'primary': 'Parc Royal'}", "subtype": "'park'", "class": "'park'", "geometry": "ST_GeomFromText('POLYGON((4.3524 50.8462,4.3526 50.8462,4.3526 50.84645,4.3524 50.84645,4.3524 50.8462))')::GEOMETRY('OGC:CRS84')"},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_base_land_use_{ds}.parquet")

        poi_c = {"id": "VARCHAR", "names": "STRUCT(primary VARCHAR)", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "addresses": "STRUCT(freeform VARCHAR, postcode VARCHAR)[]", "confidence": "DOUBLE", "operating_status": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s50_pois", poi_c, [
            {"id": "'poi_bar_1'", "names": "{'primary': 'Le Bar'}", "basic_category": "'bar'", "taxonomy": "{'primary': 'bar'}", "brand": "{'wikidata': 'Q1184173', 'names': {'primary': 'Delhaize'}}", "addresses": "[{'freeform': 'Rue Haute 10', 'postcode': '1000'}]", "confidence": "0.95", "operating_status": "'open'", "geometry": "ST_GeomFromText('POINT(4.3528 50.84656)')::GEOMETRY('OGC:CRS84')"},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_places_place_{ds}.parquet")

        # 3. Fail-Fast Stage 50 without Stage 48 Phase-1 Parquets, then Stage 48 -> Stage 50 on fresh DuckDB
        with pytest.raises(FileNotFoundError, match=r"\[REG-DL-03\]"):
            run_ov_stage50(cfg, run_dir, "overture_build_morphology_store", {"overture_profile_territory_rules": prof_dir})

        run_ov_stage48(cfg, run_dir, "overture_build_road_network", {"overture_build_division_store": div_dir})
        morph_dir = run_dir / "derived" / "morphology"
        assert not (ds_dir / "derived").exists()
        assert (run_dir / "derived" / "divisions" / "division_h3_res9_bridge.parquet").stat().st_ino == (div_dir / "division_h3_res9_bridge.parquet").stat().st_ino
        assert (run_dir / "derived" / "profiles" / "address_profile_by_cell.parquet").stat().st_ino == (prof_dir / "address_profile_by_cell.parquet").stat().st_ino
        rn_man = json.loads((morph_dir / "road_network_manifest.json").read_text(encoding="utf-8"))
        assert rn_man["manifest_schema"] == "overture_road_network_v1" and set(rn_man["artifacts"]) == set(_PHASE1_4)
        for cid, meta in rn_man["artifacts"].items():
            with (morph_dir / f"{cid}.parquet").open("rb") as fh:
                assert meta["sha256"] == hashlib.file_digest(fh, "sha256").hexdigest()
        rn_rep = (get_stage_run_dir(cfg, run_dir, "overture_build_road_network") / "reports" / "01_report_overture_road_network.txt").read_text(encoding="utf-8")
        assert "PROBE_QGIS_WKB_DOUBLE_GUARD" in rn_rep and "artifacts=4/4" in rn_rep

        run_ov_stage50(cfg, run_dir, "overture_build_morphology_store", {"overture_profile_territory_rules": prof_dir, "overture_build_road_network": morph_dir})
        assert not (ds_dir / "derived").exists()
        validator = ParquetContractValidator(metric_crs="EPSG:3035")
        for cid in _EXPECTED_9:
            pq_f = morph_dir / f"{cid}.parquet"
            assert pq_f.is_file() and validator.validate_file(self.db, pq_f, validator.get_contract(cid), require_misc=False)

        audit_res = AuditParquetMetaTool(config=cfg).execute(target_path=morph_dir.as_posix(), fail_on_error=True)
        assert audit_res["exit_code"] == 0 and audit_res["total_files"] == 9 and audit_res["violations"] == []
        by_stem = {f["file"].split("/")[-1].removesuffix(".parquet"): f for f in audit_res["files"]}
        for cid in _EXPECTED_9:
            if cid in _QGIS_3:
                assert by_stem[cid]["class"] == "QGIS_WKB_REQUIRED" and by_stem[cid]["has_geo_kv"] is True
            else:
                assert by_stem[cid]["class"] == "SCALAR_WKB_FORBIDDEN" and by_stem[cid]["has_geo_kv"] is False
        assert by_stem["ov_road_canopy_res9"]["z_key"] == "h3_res9"

        feat_pq, rcan_pq = (morph_dir / "ov_super_magnet_features.parquet").as_posix(), (morph_dir / "ov_road_canopy_res9.parquet").as_posix()
        feat_cols = [r[0] for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{feat_pq}')").fetchall()]
        assert len(feat_cols) == 28 and {"brand_name", "brand_wikidata"}.issubset(set(feat_cols))
        poi_br = self.db.execute(f"SELECT brand_name, brand_wikidata FROM read_parquet('{feat_pq}') WHERE entity_role = 'POI'").fetchone()
        non_poi_br = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{feat_pq}') WHERE entity_role != 'POI' AND (brand_name IS NOT NULL OR brand_wikidata IS NOT NULL)").fetchone()
        assert poi_br == ("Delhaize", "Q1184173") and non_poi_br == (0,)
        rcan_rows = self.db.execute(f"SELECT h3_res9, calm_street_ratio, traffic_stress_index, dead_end_node_ratio, cobblestone_ratio, true_canopy_ratio, conf_road_attrs FROM read_parquet('{rcan_pq}')").fetchall()
        assert len(rcan_rows) >= 1 and all(0.0 <= r[1] <= 1.0 and r[2] >= 0.0 and 0.0 <= r[3] <= 1.0 and 0.0 <= r[4] <= 1.0 and 0.0 <= r[5] <= 1.0 and 0.0 <= r[6] <= 1.0 for r in rcan_rows)
        assert any(r[5] > 0.0 for r in rcan_rows)
        gtfs_pq = self.given_parquet("mock_gtfs_26c", validator.get_contract("gtfs_magnet_features"), [{"entity_id": "'stop_1'", "entity_role": "'TRANSIT_STOP'", "h3_res12": "100", "h3_res9": str(h9)}], filename="gtfs_magnet_features.parquet")
        mx = UpstreamFilesMixin()
        mx.config = dict(cfg, **{"global.overture_release": rel, "global.overture_source_dataset": ds, "global.active_toi": "brussels"})
        with patch("executors.mixins.base_executor.mixin_upstream_files.resolve_overture_v3_routing_path", return_value=morph_dir / "ov_super_magnet_features.parquet"):
            u_expr = mx.resolve_overture_v3_expr("ov_super_magnet_features.parquet", subdir="morphology", scope="none", extra_expr=f"read_parquet('{gtfs_pq.as_posix()}')")
        assert u_expr is not None and "union_by_name=true" in u_expr
        u_chk = self.db.execute(f"SELECT COUNT(*) FILTER (WHERE entity_role = 'TRANSIT_STOP'), COUNT(*) FILTER (WHERE brand_wikidata = 'Q1184173') FROM {u_expr}").fetchone()
        assert u_chk == (1, 1)

        roles = {r[0] for r in self.db.execute(f"SELECT DISTINCT entity_role FROM read_parquet('{feat_pq}')").fetchall()}
        assert "TRANSIT_STOP" not in roles and {"BUILDING", "LAND_USE", "ADDRESS", "POI"}.issubset(roles)
        bosa_cols = [r[0] for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{(morph_dir / 'ov_magnet_bosa_stats_res12.parquet').as_posix()}')").fetchall()]
        nuis_cols = [r[0] for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{(morph_dir / 'ov_magnet_nuisances_res12.parquet').as_posix()}')").fetchall()]
        assert len(bosa_cols) == 22 and not ({"n_stops", "n_routes", "has_tram", "has_bus"} & set(bosa_cols)) and len(nuis_cols) == 11 and not ({"dist_rail_track_m", "dist_tram_track_m", "dist_bus_route_m"} & set(nuis_cols))
        lock_row = self.db.execute(f"SELECT primary_cat, secondary_cat, is_residential_locked, est_floors FROM read_parquet('{(morph_dir / 'ov_building_3d_bosa_res12.parquet').as_posix()}') WHERE entity_id = 'bld_lock'").fetchone()
        assert lock_row is not None and lock_row[0] == "residential" and lock_row[1] == "apartments" and lock_row[2] is True and float(lock_row[3]) >= 3.0

        man = json.loads((morph_dir / "morphology_manifest.json").read_text(encoding="utf-8"))
        assert man["manifest_schema"] == "overture_morphology_v1" and set(man["artifacts"]) == set(_EXPECTED_9)
        for cid, meta in man["artifacts"].items():
            with (morph_dir / f"{cid}.parquet").open("rb") as fh:
                assert meta["sha256"] == hashlib.file_digest(fh, "sha256").hexdigest()
        nuis_vals = self.db.execute(f"SELECT MIN(dist_motorway_track_m), MIN(dist_park_perim_m), MIN(dist_nightlife_m) FROM read_parquet('{(morph_dir / 'ov_magnet_nuisances_res12.parquet').as_posix()}')").fetchone()
        assert nuis_vals is not None and all(float(v) < 5000.0 for v in nuis_vals)
        rep_txt = (get_stage_run_dir(cfg, run_dir, "overture_build_morphology_store") / "reports" / "01_report_overture_morphology_store.txt").read_text(encoding="utf-8")
        assert "PROBE_ZERO_GTFS_PURITY" in rep_txt and "PROBE_QGIS_WKB_DOUBLE_GUARD" in rep_txt and "PROBE_RESIDENTIAL_LOCK_SAVED" in rep_txt and "artifacts=9/9" in rep_txt
        hook_seq: List[str] = []
        raw_e = {sk: f"read_parquet('{(ds_dir / f'raw_{sk}_{ds}.parquet').as_posix()}')" for sk in ("transportation_segment", "addresses_address", "buildings_building", "base_land_use", "places_place")}
        rn_e = {k: f"read_parquet('{(morph_dir / f'{k}.parquet').as_posix()}')" for k in ("ov_road_topology_res12", "ov_road_magnets_res12")}
        hook_cnts = OvertureMorphologyStoreProcessor(self.db, morphology_memory_limit_gb=4, config=cfg).process_overture_morphology(
            raw_exprs=raw_e, div_bridge_expr=f"read_parquet('{(div_dir / 'division_h3_res9_bridge.parquet').as_posix()}')", addr_profile_expr=f"read_parquet('{(prof_dir / 'address_profile_by_cell.parquet').as_posix()}')", road_network_exprs=rn_e,
            on_phase2a_ready=lambda: None if (self.db.execute("DROP TABLE ov_b3d; DROP TABLE ov_feat; DROP TABLE ov_stats;"), hook_seq.__iadd__(["2a"])) else None,
            on_phase2b_ready=lambda: None if (self.db.execute("DROP TABLE ov_nuis;"), hook_seq.__iadd__(["2b"])) else None,
        )
        assert hook_seq == ["2a", "2b"] and hook_cnts["ov_building_3d_bosa_res12"] >= 1 and hook_cnts["ov_magnet_nuisances_res12"] >= 1 and hook_cnts["ov_road_canopy_res9"] >= 1

        # 3b. Incremental Stage 50 alone: zero-copy hardlinks on Phase 1 + untouched subdirs, distinct inodes on Phase 2 & upstream SHA-256 intact
        orig_hashes = {fn: hashlib.sha256((morph_dir / fn).read_bytes()).hexdigest() for fn in (*(f"{c}.parquet" for c in _EXPECTED_9), "morphology_manifest.json")}
        inc_run = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE50_INC"
        run_ov_stage50(cfg, inc_run, "overture_build_morphology_store", {"overture_profile_territory_rules": run_dir / "derived" / "profiles", "overture_build_road_network": morph_dir})
        inc_morph = inc_run / "derived" / "morphology"
        assert not (ds_dir / "derived").exists() and (inc_run / "derived" / "divisions" / "division_h3_res9_bridge.parquet").stat().st_ino == (div_dir / "division_h3_res9_bridge.parquet").stat().st_ino
        assert (inc_run / "derived" / "profiles" / "address_profile_by_cell.parquet").stat().st_ino == (prof_dir / "address_profile_by_cell.parquet").stat().st_ino
        for cid in _PHASE1_4:
            assert (inc_morph / f"{cid}.parquet").stat().st_ino == (morph_dir / f"{cid}.parquet").stat().st_ino
        for cid in (set(_EXPECTED_9) - set(_PHASE1_4)):
            assert (inc_morph / f"{cid}.parquet").stat().st_ino != (morph_dir / f"{cid}.parquet").stat().st_ino
        assert (inc_morph / "morphology_manifest.json").stat().st_ino != (morph_dir / "morphology_manifest.json").stat().st_ino
        for fn, exp_h in orig_hashes.items():
            assert hashlib.sha256((morph_dir / fn).read_bytes()).hexdigest() == exp_h

        # 4. Negative rejections: WKB on scalar [GLOBAL-ARC-36], nested 1NF [GLOBAL-ARC-45] & reversed Z-Order [GLOBAL-ARC-50]
        nuis_c, rcan_c = validator.get_contract("ov_magnet_nuisances_res12"), validator.get_contract("ov_road_canopy_res9")
        bad_wkb = self.given_parquet("mock_bad_scalar_wkb", {**nuis_c, "geometry": "GEOMETRY('EPSG:3035')"}, [{"magnet_id": "'m1'", "h3_res12": "100", "h3_res9": "10", "h3_res8": "1", "dist_motorway_track_m": "100.0", "dist_primary_track_m": "100.0", "dist_industrial_m": "100.0", "dist_nightlife_m": "100.0", "dist_park_perim_m": "100.0", "dist_campus_perim_m": "100.0", "dist_aerodrome_perim_m": "100.0", "geometry": "ST_Multi(ST_Point(3920000, 3090000))::GEOMETRY('EPSG:3035')"}], filename="bad_scalar_wkb.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-36\]"):
            validator.validate_file(self.db, bad_wkb, nuis_c, require_misc=False)
        bad_1nf = self.given_parquet("mock_bad_rcan_1nf", {**rcan_c, "bad_arr": "VARCHAR[]"}, [{"h3_res9": "100", "bad_arr": "['x']"}], filename="bad_rcan_1nf.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-45\]"):
            validator.validate_file(self.db, bad_1nf, rcan_c, require_misc=False)
        bad_z = self.given_parquet("mock_bad_z_rcan", rcan_c, [{"h3_res9": "200"}, {"h3_res9": "100"}], filename="bad_z_rcan.parquet")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            validator.validate_file(self.db, bad_z, rcan_c, require_misc=False)

        # 5. Empty-state resilience (0-row roads Stage 48 -> Stage 50 -> 9 typed 0-row Parquets in capsule derived/)
        ds_empty = "empty_morph_mock"
        e_dir = ov_root / rel / ds_empty
        e_run = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE50_EMPTY"
        (e_run / "derived" / "divisions").mkdir(parents=True, exist_ok=True)
        for fn, ctr in ((f"raw_transportation_segment_{ds_empty}.parquet", road_c), (f"raw_addresses_address_{ds_empty}.parquet", addr_c), (f"raw_buildings_building_{ds_empty}.parquet", bld_c), (f"raw_base_land_use_{ds_empty}.parquet", lu_c), (f"raw_places_place_{ds_empty}.parquet", poi_c)):
            self.given_parquet(f"mock_e_{fn.replace('/', '_').replace('.', '_')}", ctr, [], filename=f"data/in/overture/{rel}/{ds_empty}/{fn}")
        self.given_parquet("mock_e_div_bridge", ParquetContractValidator.get_overture_division_bridge_contract(), [], filename="data/runs/overture/OVERTURE_STAGE50_EMPTY/derived/divisions/division_h3_res9_bridge.parquet")
        cfg_e = dict(cfg, **{"overture_fetch_raw.candidate_dataset": ds_empty})
        run_ov_stage48(cfg_e, e_run, "overture_build_road_network", {})
        run_ov_stage50(cfg_e, e_run, "overture_build_morphology_store", {})
        assert not (e_dir / "derived").exists()
        for cid in _EXPECTED_9:
            epq = e_run / "derived" / "morphology" / f"{cid}.parquet"
            assert epq.is_file() and validator.validate_file(self.db, epq, validator.get_contract(cid), require_misc=False)
            assert int((self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{epq.as_posix()}')").fetchone() or (1,))[0]) == 0
