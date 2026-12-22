# tests/reg/datalake/test_REG_DL_03_overture_v3_origins_targets_nms.py

import hashlib
import json
from typing import Any, Dict, List
import h3
import pytest

from config.settings import load_config
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_run_dir
from executors.exec_overture_build_habitable_origins import run as run_ov_stage58
from executors.exec_overture_build_routing_targets import run as run_ov_stage60
from tests.base_test import BaseGeoETLTest
from tools.audit_parquet_meta import AuditParquetMetaTool

_EXPECTED_2 = ("ov_origins_res11", "ov_origin_res12_to_res11_map")
_EXPECTED_8 = (
    *_EXPECTED_2, "targets_0d_overture_res11", "ov_targets_1d_line_res11",
    "ov_targets_2d_single_street", "ov_targets_2d_multi_street",
    "ov_elected_nms_poles_res11", "overture_n3_cell_masses_res9",
)
_OPT_WKB_2 = {"ov_targets_2d_single_street", "ov_targets_2d_multi_street"}
_HABITABLE_7 = {"primary", "secondary", "tertiary", "residential", "living_street", "pedestrian", "unclassified"}
_OV_4_STRATA = {"nms_n1_retail_daily", "nms_n2_quarter_commercial", "nms_n2_health_care_local", "nms_n2_leisure_green_culture"}


class TestRegDl03OvertureV3OriginsTargetsNms(BaseGeoETLTest):
    """[REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-36] & [GLOBAL-ARC-50] OVERTURE Stages 58 & 60 habitable origins, 0D/1D/2D targets (WKB QGIS), 4 NMS strata & N3 masses."""

    def test_REG_DL_03_overture_v3_origins_targets_nms(self) -> None:
        ssot_ov_ids = [s["id"] for s in load_config(apply_override=False)["overture_dag.execution_order"]]
        assert len(ssot_ov_ids) == 9 and ssot_ov_ids.index("overture_build_road_network") < ssot_ov_ids.index("overture_build_habitable_origins") < ssot_ov_ids.index("overture_build_routing_targets")

        rel, ds = "2026-11-18.0", "brussels_routing_mock"
        ov_root = self.tmp_path / "data" / "in" / "overture"
        ds_dir = ov_root / rel / ds
        prev_run = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE50_PREV"
        div_dir, prof_dir, morph_dir = prev_run / "derived" / "divisions", prev_run / "derived" / "profiles", prev_run / "derived" / "morphology"
        div_dir.mkdir(parents=True, exist_ok=True); prof_dir.mkdir(parents=True, exist_ok=True); morph_dir.mkdir(parents=True, exist_ok=True)
        (div_dir / "divisions_manifest.json").write_text("{}", encoding="utf-8")
        (prof_dir / "profiles_manifest.json").write_text("{}", encoding="utf-8")
        run_dir = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE58_60_TEST"
        run_dir.mkdir(parents=True, exist_ok=True)
        rdir = run_dir / "derived" / "routing"

        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.overture_base_dir": ov_root.as_posix(), "global.overture_swap_lock_path": (ov_root / ".overture_swap.lock").as_posix(),
            "global.export_parquet": True, "global.metric_crs": "EPSG:3035",
            "overture_fetch_raw.candidate_release": rel, "overture_fetch_raw.candidate_dataset": ds,
            "overture_build_habitable_origins.habitable_origins_memory_limit_gb": 4,
            "overture_build_habitable_origins.export_ascii_reports": True,
            "overture_build_routing_targets.routing_targets_memory_limit_gb": 4,
            "overture_build_routing_targets.export_ascii_reports": True,
        })
        validator = ParquetContractValidator(metric_crs="EPSG:3035")

        # 1. Deterministic H3 cells for 3 habitable roads + 1 non-habitable motorway
        pts = [
            ("res_a", 50.84650, 4.35260, "residential", 4, False, "Rue Haute", "haute"),
            ("pri_b", 50.84658, 4.35285, "primary", 1, True, "Rue Royale", "royale"),
            ("liv_c", 50.84780, 4.35480, "living_street", 5, False, "Rue Calme", "calme"),
            ("mw_x", 50.84900, 4.35600, "motorway", 99, False, "R0", "r0"),
        ]
        topo_rows: List[Dict[str, Any]] = []
        mag_rows: List[Dict[str, Any]] = []
        cells: Dict[str, Dict[str, int]] = {}
        for sid, lat, lon, rcls, prio, is_int, st_fr, st_norm in pts:
            r12 = int(h3.latlng_to_cell(lat, lon, 12), 16)
            r11, r10, r9, r8 = (int(h3.cell_to_parent(h3.int_to_str(r12), res), 16) for res in (11, 10, 9, 8))
            cells[sid] = {"r12": r12, "r11": r11, "r10": r10, "r9": r9, "r8": r8}
            g_m = f"ST_Multi(ST_Transform(ST_Point({lon}, {lat}), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"
            topo_rows.append({
                "h3_res12": str(r12), "h3_res11": str(r11), "h3_res9": str(r9), "h3_res8": str(r8),
                "segment_id": f"'{sid}'", "road_class": f"'{rcls}'", "road_subclass": "NULL", "class_prio": str(prio),
                "flow_direction": "'TWOWAY'", "max_speed_kmh": "30", "is_cobblestone_seg": "FALSE",
                "is_true_intersection": str(is_int).upper(), "street_fr": f"'{st_fr}'", "street_nl": f"'{st_fr}'",
                "street_norm_fr": f"'{st_norm}'", "street_norm_nl": f"'{st_norm}'", "dist_to_cell_center_m": "1.0", "geometry": g_m,
            })
            mag_rows.append({
                "magnet_id": f"'mag_{sid}'", "h3_res12": str(r12), "h3_res11": str(r11), "h3_res10": str(r10), "h3_res9": str(r9), "h3_res8": str(r8),
                "anchor_res11_h3_res12": str(r12), "anchor_res9_h3_res12": str(r12), "div_hash_id": "1", "segment_id": f"'{sid}'",
                "crossroad_segments_cnt": "2" if is_int else "1", "is_true_intersection": str(is_int).upper(), "road_class": f"'{rcls}'",
                "road_subclass": "NULL", "flow_direction": "'TWOWAY'", "max_speed_kmh": "30", "is_cobblestone_seg": "FALSE",
                "street_fr": f"'{st_fr}'", "street_nl": f"'{st_fr}'", "street_norm_fr": f"'{st_norm}'", "street_norm_nl": f"'{st_norm}'", "geometry": g_m,
            })
        self.given_parquet("mock_s60_topo", validator.get_contract("ov_road_topology_res12"), topo_rows, filename="data/runs/overture/OVERTURE_STAGE50_PREV/derived/morphology/ov_road_topology_res12.parquet")
        self.given_parquet("mock_s60_mag", validator.get_contract("ov_road_magnets_res12"), mag_rows, filename="data/runs/overture/OVERTURE_STAGE50_PREV/derived/morphology/ov_road_magnets_res12.parquet")

        xy_res = self.db.execute("SELECT ST_X(ST_Transform(ST_Point(4.35260, 50.84650), 'OGC:CRS84', 'EPSG:3035', true)), ST_Y(ST_Transform(ST_Point(4.35260, 50.84650), 'OGC:CRS84', 'EPSG:3035', true))").fetchone()
        assert xy_res is not None
        self.given_parquet("mock_s60_hw", validator.get_contract("ov_highway_access_targets"), [
            {"target_res12": str(cells["mw_x"]["r12"]), "target_res9": str(cells["mw_x"]["r9"]), "target_res8": str(cells["mw_x"]["r8"]), "target_slug": "'highway_motorway_onramp'", "entity_id": "'hw_onr_1'", "x_3812": str(float(xy_res[0]) + 15.0), "y_3812": str(float(xy_res[1]) + 15.0), "lon": "4.3528", "lat": "50.8466"},
        ], filename="data/runs/overture/OVERTURE_STAGE50_PREV/derived/morphology/ov_highway_access_targets.parquet")

        # 2. Seed ov_super_magnet_features + 4 raw Overture Parquets for 2D polygons
        c_a = cells["res_a"]
        feat_rows: List[Dict[str, Any]] = [
            {"entity_id": "'poi_th_ok'", "entity_role": "'POI'", "theme": "'places'", "type": "'place'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "FALSE", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Maison Communale'", "name_nl": "'Gemeentehuis'", "h3_res12": str(c_a["r12"]), "h3_res11": str(c_a["r11"]), "h3_res9": str(c_a["r9"]), "dist_facade_m": "3.0"},
            {"entity_id": "'poi_th_noise'", "entity_role": "'POI'", "theme": "'places'", "type": "'place'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "FALSE", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Auto-Ecole Annexe'", "name_nl": "NULL", "h3_res12": str(c_a["r12"]), "h3_res11": str(c_a["r11"]), "h3_res9": str(c_a["r9"]), "dist_facade_m": "3.0"},
            {"entity_id": "'stop_leak'", "entity_role": "'TRANSIT_STOP'", "theme": "'transit'", "type": "'stop'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "FALSE", "primary_cat": "'STIB'", "secondary_cat": "'stop_bus'", "tuple_slug": "'stop_stib__stop_bus'", "name_fr": "'Gare Bus'", "name_nl": "NULL", "h3_res12": str(c_a["r12"]), "h3_res11": str(c_a["r11"]), "h3_res9": str(c_a["r9"]), "dist_facade_m": "1.0"},
            {"entity_id": "'lu_park_multi'", "entity_role": "'LAND_USE'", "theme": "'base'", "type": "'land_use'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "FALSE", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Parc Central'", "name_nl": "NULL", "h3_res12": str(c_a["r12"]), "h3_res11": str(c_a["r11"]), "h3_res9": str(c_a["r9"]), "dist_facade_m": "2.0"},
            {"entity_id": "'lu_park_single'", "entity_role": "'LAND_USE'", "theme": "'base'", "type": "'land_use'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "FALSE", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Square Calme'", "name_nl": "NULL", "h3_res12": str(cells["liv_c"]["r12"]), "h3_res11": str(cells["liv_c"]["r11"]), "h3_res9": str(cells["liv_c"]["r9"]), "dist_facade_m": "2.0"},
            {"entity_id": "'bld_reclass_2d'", "entity_role": "'BUILDING'", "theme": "'buildings'", "type": "'building'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "FALSE", "primary_cat": "'education'", "secondary_cat": "'school'", "tuple_slug": "'bld_education__school'", "name_fr": "'Ecole Promue'", "name_nl": "NULL", "h3_res12": str(cells["liv_c"]["r12"]), "h3_res11": str(cells["liv_c"]["r11"]), "h3_res9": str(cells["liv_c"]["r9"]), "dist_facade_m": "2.0"},
        ]
        for idx in range(12):
            feat_rows.append({"entity_id": f"'poi_cafe_{idx}'", "entity_role": "'POI'", "theme": "'places'", "type": "'place'", "has_name": "TRUE", "has_bosa_address": "FALSE", "has_explicit_brand": "TRUE", "primary_cat": "'cafe'", "secondary_cat": "'cafe'", "tuple_slug": "'poi_cafe__cafe'", "name_fr": "'Delhaize'" if idx == 0 else f"'Cafe {idx}'", "name_nl": "NULL", "h3_res12": str(c_a["r12"]), "h3_res11": str(c_a["r11"]), "h3_res9": str(c_a["r9"]), "dist_facade_m": "2.0"})
        self.given_parquet("mock_s60_feat", validator.get_contract("ov_super_magnet_features"), feat_rows, filename="data/runs/overture/OVERTURE_STAGE50_PREV/derived/morphology/ov_super_magnet_features.parquet")

        lu_c = {"id": "VARCHAR", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s60_raw_lu", lu_c, [
            {"id": "'lu_park_multi'", "names": "{'primary': 'Parc Central'}", "subtype": "'park'", "class": "'park'", "geometry": "ST_GeomFromText('POLYGON((4.35255 50.84648,4.35290 50.84648,4.35290 50.84662,4.35255 50.84662,4.35255 50.84648))')::GEOMETRY('OGC:CRS84')"},
            {"id": "'lu_park_single'", "names": "{'primary': 'Square Calme'}", "subtype": "'park'", "class": "'park'", "geometry": "ST_GeomFromText('POLYGON((4.35475 50.84776,4.35488 50.84776,4.35488 50.84785,4.35475 50.84785,4.35475 50.84776))')::GEOMETRY('OGC:CRS84')"},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_base_land_use_{ds}.parquet")
        bld_c = {"id": "VARCHAR", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        bld_poly = "ST_GeomFromText('POLYGON((4.35476 50.84777,4.35486 50.84777,4.35486 50.84784,4.35476 50.84784,4.35476 50.84777))')::GEOMETRY('OGC:CRS84')"
        self.given_parquet("mock_s60_raw_bld", bld_c, [
            {"id": "'bld_res_non2d'", "names": "{'primary': 'Maison Test'}", "subtype": "'residential'", "class": "'house'", "geometry": bld_poly},
            {"id": "'bld_reclass_2d'", "names": "{'primary': 'Ecole Promue'}", "subtype": "NULL", "class": "NULL", "geometry": bld_poly},
            {"id": "'bld_raw_2d_unsnapped'", "names": "{'primary': 'Ecole Brute'}", "subtype": "'education'", "class": "'school'", "geometry": bld_poly},
        ], filename=f"data/in/overture/{rel}/{ds}/raw_buildings_building_{ds}.parquet")
        addr_c = {"id": "VARCHAR", "street": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s60_raw_addr", addr_c, [{"id": "'addr_door_1'", "street": "'Rue Haute'", "geometry": "ST_GeomFromText('POINT(4.35260 50.84650)')::GEOMETRY('OGC:CRS84')"}], filename=f"data/in/overture/{rel}/{ds}/raw_addresses_address_{ds}.parquet")
        seg_c = {"id": "VARCHAR", "class": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')"}
        self.given_parquet("mock_s60_raw_seg", seg_c, [{"id": "'seg_foot_1'", "class": "'footway'", "geometry": "ST_GeomFromText('LINESTRING(4.35258 50.84649, 4.35288 50.84659)')::GEOMETRY('OGC:CRS84')"}], filename=f"data/in/overture/{rel}/{ds}/raw_transportation_segment_{ds}.parquet")

        # 3. Fail-Fast Stage 60 without Stage 58 Parquets, then execute Stage 58 -> validate origins_manifest.json & report
        with pytest.raises(FileNotFoundError, match=r"\[REG-DL-03\]"):
            run_ov_stage60(cfg, run_dir, "overture_build_routing_targets", {"overture_build_morphology_store": morph_dir, "overture_profile_territory_rules": prof_dir})

        run_ov_stage58(cfg, run_dir, "overture_build_habitable_origins", {"overture_build_road_network": morph_dir})
        assert not (ds_dir / "derived").exists()
        assert (run_dir / "derived" / "morphology" / "ov_road_topology_res12.parquet").stat().st_ino == (morph_dir / "ov_road_topology_res12.parquet").stat().st_ino
        assert (run_dir / "derived" / "divisions" / "divisions_manifest.json").stat().st_ino == (div_dir / "divisions_manifest.json").stat().st_ino
        assert (run_dir / "derived" / "profiles" / "profiles_manifest.json").stat().st_ino == (prof_dir / "profiles_manifest.json").stat().st_ino
        oman = json.loads((rdir / "origins_manifest.json").read_text(encoding="utf-8"))
        assert oman["manifest_schema"] == "overture_origins_v1" and set(oman["artifacts"]) == set(_EXPECTED_2) and len(oman["road_magnets_cfg_sha256"]) == 64
        for cid in _EXPECTED_2:
            with (rdir / f"{cid}.parquet").open("rb") as fh:
                assert oman["artifacts"][cid]["sha256"] == hashlib.file_digest(fh, "sha256").hexdigest()
        rep58 = (get_stage_run_dir(cfg, run_dir, "overture_build_habitable_origins") / "reports" / "01_report_overture_habitable_origins.txt").read_text(encoding="utf-8")
        assert "PROBE_HABITABLE_7_CLASS_MASK" in rep58 and "artifacts=2/2" in rep58

        # 4. Execute Stage 60 (fresh DuckDB) & validate 8 contracts + WKB double-guard + 7-class mask + 0D/1D/2D + 4 NMS + N3 + manifest + report
        run_ov_stage60(cfg, run_dir, "overture_build_routing_targets", {"overture_build_morphology_store": morph_dir, "overture_profile_territory_rules": prof_dir, "overture_build_habitable_origins": rdir})
        for cid in _EXPECTED_8:
            pq_f = rdir / f"{cid}.parquet"
            assert pq_f.is_file() and validator.validate_file(self.db, pq_f, validator.get_contract(cid), require_misc=False)

        audit_res = AuditParquetMetaTool(config=cfg).execute(target_path=rdir.as_posix(), fail_on_error=True)
        assert audit_res["exit_code"] == 0 and audit_res["total_files"] == 8 and audit_res["violations"] == []
        by_stem = {f["file"].split("/")[-1].removesuffix(".parquet"): f for f in audit_res["files"]}
        for cid in _EXPECTED_8:
            exp_cls, exp_geo = ("OPT_WKB", True) if cid in _OPT_WKB_2 else ("SCALAR_WKB_FORBIDDEN", False)
            assert by_stem[cid]["class"] == exp_cls and by_stem[cid]["has_geo_kv"] is exp_geo

        orig_rows = self.db.execute(f"SELECT road_class, h3_res10, h3_res9, h3_res8, h3_res7, h3_res6 FROM read_parquet('{(rdir / 'ov_origins_res11.parquet').as_posix()}')").fetchall()
        assert len(orig_rows) == 3 and {r[0] for r in orig_rows}.issubset(_HABITABLE_7) and "motorway" not in {r[0] for r in orig_rows} and all(all(int(v) > 0 for v in r[1:]) for r in orig_rows)
        t0d_ids = {r[0] for r in self.db.execute(f"SELECT entity_id FROM read_parquet('{(rdir / 'targets_0d_overture_res11.parquet').as_posix()}')").fetchall()}
        assert "poi_th_ok" in t0d_ids and "poi_th_noise" not in t0d_ids and "stop_leak" not in t0d_ids
        t1d_slugs = {r[0] for r in self.db.execute(f"SELECT DISTINCT tuple_slug FROM read_parquet('{(rdir / 'ov_targets_1d_line_res11.parquet').as_posix()}')").fetchall()}
        assert {"highway_motorway_onramp", "highway_primary_road"}.issubset(t1d_slugs)
        s1_map = dict(self.db.execute(f"SELECT entity_id, tuple_slug FROM read_parquet('{(rdir / 'ov_targets_2d_single_street.parquet').as_posix()}')").fetchall())
        sn_ids = {r[0] for r in self.db.execute(f"SELECT entity_id FROM read_parquet('{(rdir / 'ov_targets_2d_multi_street.parquet').as_posix()}')").fetchall()}
        sn_cnt = int((self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{(rdir / 'ov_targets_2d_multi_street.parquet').as_posix()}') WHERE entity_id = 'lu_park_multi' AND has_true_bosa_door").fetchone() or (0,))[0])
        assert s1_map.get("lu_park_single") == "lu_park__park" and sn_cnt >= 1
        assert "bld_res_non2d" not in (set(s1_map) | sn_ids) and s1_map.get("bld_reclass_2d") == "bld_education__school" and s1_map.get("bld_raw_2d_unsnapped") == "bld_education__school"

        nms_strata = {r[0] for r in self.db.execute(f"SELECT DISTINCT pole_stratum_slug FROM read_parquet('{(rdir / 'ov_elected_nms_poles_res11.parquet').as_posix()}')").fetchall()}
        assert "nms_n1_retail_daily" in nms_strata and nms_strata.issubset(_OV_4_STRATA)
        n3_r = self.db.execute(f"SELECT entity_cnt, local_raw, local_aff, local_loco FROM read_parquet('{(rdir / 'overture_n3_cell_masses_res9.parquet').as_posix()}') WHERE h3_res9 = {c_a['r9']}").fetchone()
        assert n3_r is not None and int(n3_r[0]) >= 14 and float(n3_r[3]) > float(n3_r[1]) and abs((float(n3_r[1]) + 1.0) - (int(n3_r[0]) + 1)) < 1e-6

        man = json.loads((rdir / "routing_manifest.json").read_text(encoding="utf-8"))
        assert man["manifest_schema"] == "overture_routing_v1" and set(man["artifacts"]) == set(_EXPECTED_8) and len(man["road_magnets_cfg_sha256"]) == 64 and len(man["brands_affluence_cfg_sha256"]) == 64
        for cid, meta in man["artifacts"].items():
            with (rdir / f"{cid}.parquet").open("rb") as fh:
                assert meta["sha256"] == hashlib.file_digest(fh, "sha256").hexdigest()
        rep_txt = (get_stage_run_dir(cfg, run_dir, "overture_build_routing_targets") / "reports" / "01_report_overture_routing_targets.txt").read_text(encoding="utf-8")
        for prb in ("PROBE_HABITABLE_7_CLASS_MASK", "PROBE_ZERO_GTFS_PURITY", "PROBE_QGIS_WKB_DOUBLE_GUARD", "PROBE_NMS_4_OVERTURE_STRATA_AND_N3_MASSES", "PROBE_ROUTING_MANIFEST", "artifacts=8/8"):
            assert prb in rep_txt
        assert not (ds_dir / "derived").exists()

        # 4b. Incremental Stage 60 alone: zero-copy hardlinks on Stage 58 origins + untouched subdirs, distinct inodes on 6 targets & upstream SHA-256 intact
        orig_hashes = {fn: hashlib.sha256((rdir / fn).read_bytes()).hexdigest() for fn in (*(f"{c}.parquet" for c in _EXPECTED_8), "origins_manifest.json", "routing_manifest.json")}
        inc_run = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE60_INC"
        run_ov_stage60(cfg, inc_run, "overture_build_routing_targets", {"overture_build_morphology_store": run_dir / "derived" / "morphology", "overture_profile_territory_rules": run_dir / "derived" / "profiles", "overture_build_habitable_origins": rdir})
        inc_rdir = inc_run / "derived" / "routing"
        assert not (ds_dir / "derived").exists()
        assert (inc_run / "derived" / "divisions" / "divisions_manifest.json").stat().st_ino == (div_dir / "divisions_manifest.json").stat().st_ino
        assert (inc_run / "derived" / "profiles" / "profiles_manifest.json").stat().st_ino == (prof_dir / "profiles_manifest.json").stat().st_ino
        assert (inc_run / "derived" / "morphology" / "ov_super_magnet_features.parquet").stat().st_ino == (morph_dir / "ov_super_magnet_features.parquet").stat().st_ino
        for cid in _EXPECTED_2:
            assert (inc_rdir / f"{cid}.parquet").stat().st_ino == (rdir / f"{cid}.parquet").stat().st_ino
        assert (inc_rdir / "origins_manifest.json").stat().st_ino == (rdir / "origins_manifest.json").stat().st_ino
        for cid in (set(_EXPECTED_8) - set(_EXPECTED_2)):
            assert (inc_rdir / f"{cid}.parquet").stat().st_ino != (rdir / f"{cid}.parquet").stat().st_ino
        assert (inc_rdir / "routing_manifest.json").stat().st_ino != (rdir / "routing_manifest.json").stat().st_ino
        for fn, exp_h in orig_hashes.items():
            assert hashlib.sha256((rdir / fn).read_bytes()).hexdigest() == exp_h

        # 5. Negative rejections: WKB on scalar [GLOBAL-ARC-36] & reversed Z-Order on overture_n3_cell_masses_res9 [GLOBAL-ARC-50]
        n3_c = validator.get_contract("overture_n3_cell_masses_res9")
        bad_wkb = self.given_parquet("mock_bad_n3_wkb", {**n3_c, "geometry": "GEOMETRY('EPSG:3035')"}, [{"h3_res9": "100", "h3_res8": "10", "h3_res6": "1", "entity_cnt": "1", "local_raw": "1.0", "local_aff": "1.0", "local_loco": "1.0", "geometry": "ST_Multi(ST_Point(3920000, 3090000))::GEOMETRY('EPSG:3035')"}], filename="bad_n3_wkb.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-36\]"):
            validator.validate_file(self.db, bad_wkb, n3_c, require_misc=False)
        bad_z = self.given_parquet("mock_bad_n3_z", n3_c, [{"h3_res9": "200", "h3_res8": "10", "h3_res6": "1", "entity_cnt": "1", "local_raw": "1.0", "local_aff": "1.0", "local_loco": "1.0"}, {"h3_res9": "100", "h3_res8": "10", "h3_res6": "1", "entity_cnt": "1", "local_raw": "1.0", "local_aff": "1.0", "local_loco": "1.0"}], filename="bad_n3_z.parquet")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            validator.validate_file(self.db, bad_z, n3_c, require_misc=False)

        # 6. Empty-state resilience (0-row morphology -> Stage 58 -> Stage 60 -> 8 typed 0-row Parquets in capsule derived/)
        ds_e = "empty_routing_mock"
        e_dir = ov_root / rel / ds_e
        e_run, e_cfg = self.tmp_path / "data" / "runs" / "overture" / "OVERTURE_STAGE58_60_EMPTY", dict(cfg, **{"overture_fetch_raw.candidate_dataset": ds_e})
        (e_run / "derived" / "morphology").mkdir(parents=True, exist_ok=True)
        for fn, ctr in (
            ("ov_road_topology_res12.parquet", validator.get_contract("ov_road_topology_res12")),
            ("ov_road_magnets_res12.parquet", validator.get_contract("ov_road_magnets_res12")),
            ("ov_highway_access_targets.parquet", validator.get_contract("ov_highway_access_targets")),
            ("ov_super_magnet_features.parquet", validator.get_contract("ov_super_magnet_features")),
        ):
            self.given_parquet(f"mock_e60_m_{fn.replace('.', '_')}", ctr, [], filename=f"data/runs/overture/OVERTURE_STAGE58_60_EMPTY/derived/morphology/{fn}")
        for fn, ctr in (
            (f"raw_buildings_building_{ds_e}.parquet", bld_c), (f"raw_base_land_use_{ds_e}.parquet", lu_c),
            (f"raw_addresses_address_{ds_e}.parquet", addr_c), (f"raw_transportation_segment_{ds_e}.parquet", seg_c),
        ):
            self.given_parquet(f"mock_e60_{fn.replace('.', '_')}", ctr, [], filename=f"data/in/overture/{rel}/{ds_e}/{fn}")
        run_ov_stage58(e_cfg, e_run, "overture_build_habitable_origins", {})
        run_ov_stage60(e_cfg, e_run, "overture_build_routing_targets", {})
        assert not (e_dir / "derived").exists()
        for cid in _EXPECTED_8:
            epq = e_run / "derived" / "routing" / f"{cid}.parquet"
            assert epq.is_file() and validator.validate_file(self.db, epq, validator.get_contract(cid), require_misc=False)
            assert int((self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{epq.as_posix()}')").fetchone() or (1,))[0]) == 0
