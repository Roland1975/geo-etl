# tests/reg/valhalla/test_REG_VAL_11_h3_res6_v3_layout_and_profiles.py

import json
from pathlib import Path
from typing import Any, Dict
import h3.api.basic_int as h3_int
import pytest

from config.settings import load_config
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution import (
    build_h3_res6_tile_origins,
    compute_osm_graph_fingerprint,
    compute_valhalla_graph_fingerprint,
    format_h3_res6_v3_partition_filename,
    list_h3_res6_partitions,
    load_valhalla_routing_profiles_csv,
    resolve_valhalla_v3_cache_paths,
    write_valhalla_v3_manifests_atomic,
)
from core.utils.utils_execution import (
    compute_osm_graph_fingerprint as facade_compute_osm_fp,
    format_h3_res6_v3_partition_filename as facade_format_v3_fn,
    resolve_valhalla_v3_cache_paths as facade_resolve_v3_paths,
    write_valhalla_v3_manifests_atomic as facade_write_v3_manifests,
)
from tests.base_test import BaseValhallaTest


class TestRegVal11H3Res6V3LayoutAndProfiles(BaseValhallaTest):
    """[REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-50] Validates h3_res6_v3 decoupled layout, Opt. 2 pyramid profiles, habitable tile origins and pyramid contract."""

    def test_REG_VAL_11_h3_res6_v3_layout_and_profiles(self) -> None:
        # 1. Facade identity across core.utils.execution and core.utils.utils_execution
        assert facade_compute_osm_fp is compute_osm_graph_fingerprint
        assert facade_resolve_v3_paths is resolve_valhalla_v3_cache_paths
        assert facade_format_v3_fn is format_h3_res6_v3_partition_filename
        assert facade_write_v3_manifests is write_valhalla_v3_manifests_atomic

        # 2. osm_graph_hash determinism, GTFS-independence & legacy_v2 tiles_hash invariance
        prod_cfg = load_config(apply_override=False)
        prod_tiles_h, prod_man = compute_valhalla_graph_fingerprint(prod_cfg)
        assert prod_man["valhalla_build_contract"]["valhalla_routing_profiles_cfg_sha256"] == (
            "872b4063b80c5740ca5bb78dca32a9937b546667bd8da91329f23b04747991e5"
        )
        assert len(prod_tiles_h) == 16

        pbf_p = self.tmp_path / "osm" / "belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"OSM_V3_PBF_PAYLOAD_" * 4000)
        csv_dir = self.tmp_path / "cfg_csv"
        csv_dir.mkdir(parents=True, exist_ok=True)
        csv_prof = csv_dir / "valhalla_routing_profiles_cfg.csv"
        csv_prof.write_text(Path("config/csv/valhalla_routing_profiles_cfg.csv").read_text(encoding="utf-8"), encoding="utf-8")
        csv_osm = csv_dir / "osm_sources_cfg.csv"
        csv_osm.write_text("osm_source_id,osm_bundle_id,country_iso2,pbf_filename,geofabrik_region,merge_order,enabled,contract_ref,code_entrypoint\nOSM_BE,be_national,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,NONE\n", encoding="utf-8")
        csv_gprof = csv_dir / "gtfs_profiles_cfg.csv"
        csv_gprof.write_text(
            "profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,osm_bundle_id,enabled,contract_ref,code_entrypoint\n"
            "be_peak,BE,2026-12-10,08:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n"
            "be_offpeak,BE,2026-12-10,14:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n",
            encoding="utf-8",
        )
        cfg_peak: Dict[str, Any] = dict(self.config)
        cfg_peak.update({
            "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.valhalla_routing_profiles_cfg_csv": csv_prof.as_posix(),
            "global.osm_sources_cfg_csv": csv_osm.as_posix(),
            "global.gtfs_profiles_cfg_csv": csv_gprof.as_posix(),
            "global.active_osm_bundle": "be_national",
            "global.active_gtfs_profile": "be_peak",
            "global.valhalla_cache_dir": (self.tmp_path / "vc_v3").as_posix(),
        })
        cfg_off = dict(cfg_peak, **{"global.active_gtfs_profile": "be_offpeak"})

        osm_h1, osm_m1 = compute_osm_graph_fingerprint(cfg_peak)
        tiles_h1, _ = compute_valhalla_graph_fingerprint(cfg_peak)
        assert len(osm_h1) == 16 and osm_m1["hash_algorithm_version"] == "h3_res6_v3"
        osm_json = json.dumps(osm_m1, sort_keys=True)
        for forbidden in ('"path"', '"mtime"', '"gtfs_bundle_hash"', '"transit_reference_date"', '"transit_reference_time"'):
            assert forbidden not in osm_json
        assert compute_osm_graph_fingerprint(cfg_off)[0] == osm_h1
        assert compute_osm_graph_fingerprint(dict(cfg_peak, **{"global.gtfs_release": "2099-01-01"}))[0] == osm_h1

        orig_prof_txt = csv_prof.read_text(encoding="utf-8")
        csv_prof.write_text(orig_prof_txt.replace("transit_r9_long,transit,multimodal,true,false,true,9,9,30|40|50|60", "transit_r9_long,transit,multimodal,true,false,true,9,9,30|45|60"), encoding="utf-8")
        assert compute_osm_graph_fingerprint(cfg_peak)[0] == osm_h1
        assert compute_valhalla_graph_fingerprint(cfg_peak)[0] == tiles_h1

        csv_prof.write_text(orig_prof_txt.replace("legacy_v2_auto_r8,auto,auto,true,true,true,8,9,5|10|15", "legacy_v2_auto_r8,auto,auto,true,true,true,8,9,5|10|20"), encoding="utf-8")
        assert compute_osm_graph_fingerprint(cfg_peak)[0] == osm_h1
        assert compute_valhalla_graph_fingerprint(cfg_peak)[0] != tiles_h1

        csv_prof.write_text(orig_prof_txt.replace("pedestrian_r10,pedestrian,pedestrian,true,true,true,10,10,2|4|6|8", "pedestrian_r10,pedestrian,pedestrian,true,true,true,10,10,2|5|8"), encoding="utf-8")
        assert compute_osm_graph_fingerprint(cfg_peak)[0] != osm_h1
        assert compute_valhalla_graph_fingerprint(cfg_peak)[0] == tiles_h1
        csv_prof.write_text(orig_prof_txt, encoding="utf-8")

        pbf_p.write_bytes(b"OSM_V3_PBF_MUTATED_" * 4000)
        assert compute_osm_graph_fingerprint(cfg_peak)[0] != osm_h1
        pbf_p.write_bytes(b"OSM_V3_PBF_PAYLOAD_" * 4000)

        # 3. resolve_valhalla_v3_cache_paths, v3 partition filenames & list_h3_res6_partitions
        vp_peak = resolve_valhalla_v3_cache_paths(cfg_peak)
        vp_off = resolve_valhalla_v3_cache_paths(cfg_off)
        assert vp_peak["cache_layout"] == "h3_res6_v3" and vp_peak["schema_version"] == "infra_v3"
        assert vp_peak["cache_dir"] == vp_off["cache_dir"]
        assert vp_peak["cache_dir"].name == f"be_national__{osm_h1}"
        assert vp_peak["shared_isochrones_dir"] == vp_off["shared_isochrones_dir"] == vp_peak["cache_dir"] / "shared_isochrones"
        assert vp_peak["edges_res11_dir"] == vp_off["edges_res11_dir"] == vp_peak["cache_dir"] / "shared_routing" / "edges_res11_cache"
        assert vp_peak["macro_edges_res9_dir"] == vp_off["macro_edges_res9_dir"] == vp_peak["cache_dir"] / "shared_routing" / "macro_edges_res9_cache"
        assert vp_peak["profile_cache_dir"] != vp_off["profile_cache_dir"]
        assert vp_peak["transit_isochrones_dir"] == vp_peak["profile_cache_dir"] / "transit_isochrones"
        assert vp_peak["transit_probes_res9_dir"] == vp_peak["profile_cache_dir"] / "transit_probes_res9_cache"
        assert vp_peak["targets_0d_transit_path"] == vp_peak["profile_cache_dir"] / "infra_targets" / "targets_0d_transit_res11.parquet"
        assert vp_peak["elected_nms_poles_infra_path"] == vp_peak["profile_cache_dir"] / "infra_targets" / "elected_nms_poles_infra_res11.parquet"

        tile_a = f"{int(h3_int.latlng_to_cell(50.812, 4.355, 6)):x}"
        tile_b = f"{int(h3_int.latlng_to_cell(50.860, 4.355, 6)):x}"
        for kind in ("isochrones_shared", "isochrones_transit", "edges_res11", "macro_edges_res9", "transit_probes_res9"):
            assert format_h3_res6_v3_partition_filename(tile_a, kind, osm_h1) == f"{tile_a}__{kind}__{osm_h1[:8]}.parquet"
        for bad_v3 in (("bad_tile", "isochrones_shared", osm_h1), (tile_a, "isochrones_res9", osm_h1), (tile_a, "isochrones_shared", "zzz")):
            with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
                format_h3_res6_v3_partition_filename(*bad_v3)
        vp_peak["shared_isochrones_dir"].mkdir(parents=True, exist_ok=True)
        vp_peak["transit_isochrones_dir"].mkdir(parents=True, exist_ok=True)
        p_sh = vp_peak["shared_isochrones_dir"] / format_h3_res6_v3_partition_filename(tile_a, "isochrones_shared", osm_h1)
        p_tr = vp_peak["transit_isochrones_dir"] / format_h3_res6_v3_partition_filename(tile_a, "isochrones_transit", vp_peak["gtfs_bundle_hash"])
        p_sh.write_bytes(b"PAR1")
        p_tr.write_bytes(b"PAR1")
        assert list_h3_res6_partitions(vp_peak["shared_isochrones_dir"]) == {tile_a: p_sh}
        assert list_h3_res6_partitions(vp_peak["transit_isochrones_dir"]) == {tile_a: p_tr}

        # 4. write_valhalla_v3_manifests_atomic: Complete = N/N including sentinel rows=0, lineage hashes & unknown rejection
        lin = {"overture_origins_hash": "a1b2c3d4e5f60708", "overture_targets_hash": "1122334455667788", "routing_cfg_hash": "99aabbccddeeff00"}
        mp1, pp1 = write_valhalla_v3_manifests_atomic(vp_peak, {"shared_isochrones": {"tiles": {tile_a: {"status": "complete", "rows": 500, "size_bytes": 1048576}}}}, lineage_hashes=lin)
        assert mp1 == vp_peak["manifest_path"] and pp1 is None
        mp2, pp2 = write_valhalla_v3_manifests_atomic(
            vp_peak,
            {
                "shared_isochrones": {"tiles": {tile_b: {"status": "complete", "rows": 0, "size_bytes": 4096}}},
                "transit_isochrones": {"tiles": {tile_a: {"status": "complete", "rows": 120, "size_bytes": 65536}, tile_b: {"status": "partial", "rows": 0, "size_bytes": 0}}},
            },
            lineage_hashes=lin,
        )
        assert mp2 == vp_peak["manifest_path"] and pp2 is not None and pp2 == vp_peak["profile_manifest_path"]
        m_doc = json.loads(mp2.read_text(encoding="utf-8"))
        p_doc = json.loads(pp2.read_text(encoding="utf-8"))
        sh_tbl = m_doc["tables"]["shared_isochrones"]
        tr_tbl = p_doc["tables"]["transit_isochrones"]
        assert m_doc["cache_layout"] == "h3_res6_v3" and m_doc["osm_graph_hash"] == osm_h1 and m_doc["overture_origins_hash"] == lin["overture_origins_hash"]
        assert sh_tbl["complete_tiles_count"] == 2 and sh_tbl["total_tiles_count"] == 2 and sh_tbl["is_complete_n_of_n"] is True and sh_tbl["total_rows"] == 500
        assert tr_tbl["complete_tiles_count"] == 1 and tr_tbl["total_tiles_count"] == 2 and tr_tbl["is_complete_n_of_n"] is False
        assert vp_peak["profile_id"] in m_doc["profiles"] and p_doc["routing_cfg_hash"] == lin["routing_cfg_hash"]
        with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
            write_valhalla_v3_manifests_atomic(vp_peak, {"unknown_table": {}})

        # 5. load_valhalla_routing_profiles_csv: legacy_v2 (4), v3 Opt. 2 (11 = 9 shared + 2 profile), Fail-Fast guards
        p_v2 = load_valhalla_routing_profiles_csv(prod_cfg)
        p_v3 = load_valhalla_routing_profiles_csv(prod_cfg, scope="v3")
        p_sh_l = load_valhalla_routing_profiles_csv(prod_cfg, scope="shared")
        p_pr_l = load_valhalla_routing_profiles_csv(prod_cfg, scope="profile")
        assert len(p_v2) == 4 and len(p_v3) == 11 and len(p_sh_l) == 9 and len(p_pr_l) == 2 and len(load_valhalla_routing_profiles_csv(prod_cfg, scope="all")) == 15
        by_tid = {p["tier_id"]: p for p in p_v3}
        assert (by_tid["pedestrian_r10"]["origin_res"], by_tid["pedestrian_r10"]["target_res"], by_tid["pedestrian_r10"]["contours"]) == (10, 10, [2, 4, 6, 8])
        assert (by_tid["auto_r7"]["origin_res"], by_tid["auto_r7"]["target_res"], by_tid["auto_r7"]["contours"]) == (7, 8, [30, 40, 50, 60])
        assert all(1 <= len(p["contours"]) <= 4 for p in p_v3)
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            load_valhalla_routing_profiles_csv(prod_cfg, scope="invalid_scope")
        bad_csv = csv_dir / "bad_profiles.csv"
        bad_csv.write_text(orig_prof_txt.replace("pedestrian_r10,pedestrian,pedestrian,true,true,true,10,10,", "pedestrian_r10,pedestrian,pedestrian,true,true,true,10,11,"), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            load_valhalla_routing_profiles_csv(dict(cfg_peak, **{"global.valhalla_routing_profiles_cfg_csv": bad_csv.as_posix()}), scope="v3")
        bad_csv.write_text(orig_prof_txt.replace("transit_r9_short,transit,multimodal,true,false,true,9,9,10|15|20|25,0.25,20.0,pedestrian.walking_speed,4.8,1,profile", "transit_r9_short,transit,multimodal,true,false,true,9,9,10|15|20|25,0.25,20.0,pedestrian.walking_speed,4.8,0,profile"), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            load_valhalla_routing_profiles_csv(dict(cfg_peak, **{"global.valhalla_routing_profiles_cfg_csv": bad_csv.as_posix()}), scope="v3")

        # 6. build_h3_res6_tile_origins: Res 7/8/9/10 raw counts + OVERTURE v3 habitable mask + empty maritime tile + Fail-Fast
        raw_o = build_h3_res6_tile_origins(tile_a, resolutions=(7, 8, 9, 10))
        assert {r: len(v) for r, v in raw_o.items()} == {7: 7, 8: 49, 9: 343, 10: 2401}
        o11_a = int(h3_int.latlng_to_cell(50.812, 4.355, 11))
        o12_a = int(h3_int.latlng_to_cell(50.812, 4.355, 12))
        ov_orig_pq = self.given_parquet(
            "ov_orig_v3_mask",
            ParquetContractValidator().get_contract("ov_origins_res11"),
            [{"origin_res11": o11_a, "anchor_res12": o12_a, "h3_res10": int(h3_int.cell_to_parent(o11_a, 10)), "h3_res9": int(h3_int.cell_to_parent(o11_a, 9)), "h3_res8": int(h3_int.cell_to_parent(o11_a, 8)), "h3_res7": int(h3_int.cell_to_parent(o11_a, 7)), "h3_res6": int(h3_int.str_to_int(tile_a)), "road_class": "'residential'"}],
            filename="ov_origins_res11.parquet",
        )
        hab_o = build_h3_res6_tile_origins(tile_a, resolutions=(7, 8, 9, 10), habitable_origins_parquet=ov_orig_pq)
        assert {r: len(v) for r, v in hab_o.items()} == {7: 1, 8: 1, 9: 1, 10: 1}
        sea_tile = f"{int(h3_int.latlng_to_cell(51.5, 2.5, 6)):x}"
        assert build_h3_res6_tile_origins(sea_tile, resolutions=(7, 8, 9, 10), habitable_origins_parquet=ov_orig_pq) == {7: [], 8: [], 9: [], 10: []}
        with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
            build_h3_res6_tile_origins(tile_a, resolutions=(6,))
        with pytest.raises(FileNotFoundError, match=r"\[REG-VAL-11\]"):
            build_h3_res6_tile_origins(tile_a, resolutions=(8, 9), habitable_origins_parquet=self.tmp_path / "missing.parquet")

        # 7. Contract valhalla_isochrones_pyramid: 6 scalar cols, 0 WKB, Z-Order (mode, origin_res, origin_h3, target_h3)
        pyr_c = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        assert list(pyr_c.keys()) == ["origin_h3", "origin_res", "target_h3", "target_res", "mode", "min_contour_min"]
        p_pyr_ok = self.given_parquet(
            "pyr_ok", pyr_c,
            [
                {"origin_h3": int(h3_int.cell_to_parent(o11_a, 8)), "origin_res": 8, "target_h3": int(h3_int.cell_to_parent(o11_a, 9)), "target_res": 9, "mode": "'auto'", "min_contour_min": 10},
                {"origin_h3": int(h3_int.cell_to_parent(o11_a, 10)), "origin_res": 10, "target_h3": int(h3_int.cell_to_parent(o11_a, 10)), "target_res": 10, "mode": "'pedestrian'", "min_contour_min": 2},
            ],
            filename="pyr_ok.parquet",
        )
        assert ParquetContractValidator.validate_file(self.db, p_pyr_ok, pyr_c, require_misc=False)
        p_pyr_wkb = self.given_parquet("pyr_wkb", {**pyr_c, "geometry": "VARCHAR"}, [{"origin_h3": 1, "origin_res": 8, "target_h3": 2, "target_res": 9, "mode": "'auto'", "min_contour_min": 10, "geometry": "'x'"}], filename="pyr_wkb.parquet")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-36\]"):
            ParquetContractValidator.validate_file(self.db, p_pyr_wkb, pyr_c, require_misc=False)
