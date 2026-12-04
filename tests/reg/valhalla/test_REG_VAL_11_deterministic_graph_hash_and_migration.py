# tests/reg/valhalla/test_REG_VAL_11_deterministic_graph_hash_and_migration.py

import json
import os
from pathlib import Path
from typing import Any, Dict

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import compute_valhalla_graph_fingerprint, resolve_valhalla_cache_paths
from tests.base_test import BaseValhallaTest
from tools.migrate_infra_layout import MigrateInfraLayoutTool


class TestRegVal11DeterministicGraphHashAndMigration(BaseValhallaTest):
    """[REG-VAL-11] Validates infra_v3 deterministic tiles_hash (decoupled from time, path/mtime-free), profile isolation, migration & :ro mount."""

    def test_REG_VAL_11_deterministic_graph_hash_and_migration(self) -> None:
        pbf_a, pbf_b = self.tmp_path / "dir_a" / "belgium.osm.pbf", self.tmp_path / "dir_b" / "belgium.osm.pbf"
        pbf_a.parent.mkdir(parents=True, exist_ok=True)
        pbf_b.parent.mkdir(parents=True, exist_ok=True)
        payload = b"OSM_PBF_PAYLOAD_V1_" * 4000
        pbf_a.write_bytes(payload)
        pbf_b.write_bytes(payload)

        csv_dir = self.tmp_path / "cfg_csv"
        csv_dir.mkdir(parents=True, exist_ok=True)
        csv_src, csv_rt, csv_prof = csv_dir / "gtfs_sources_cfg.csv", csv_dir / "gtfs_route_types_cfg.csv", csv_dir / "valhalla_routing_profiles_cfg.csv"
        csv_osm, csv_gprof = csv_dir / "osm_sources_cfg.csv", csv_dir / "gtfs_profiles_cfg.csv"
        csv_src.write_text("operator_name,folder_name\nSTIB,stib\n", encoding="utf-8")
        csv_rt.write_text("gtfs_route_type_code,mode\n3,bus\n", encoding="utf-8")
        csv_prof.write_text("mode,valhalla_costing\npedestrian,pedestrian\n", encoding="utf-8")
        csv_osm.write_text("osm_source_id,osm_bundle_id,country_iso2,pbf_filename,geofabrik_region,merge_order,enabled,contract_ref,code_entrypoint\nOSM_BE_NATIONAL_BE,be_national,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,NONE\n", encoding="utf-8")
        csv_gprof.write_text("profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,osm_bundle_id,enabled,contract_ref,code_entrypoint\nweekday_peak_0800,BE,2026-10-13,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\nweekday_offpeak_1400,BE,2026-10-13,14:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n", encoding="utf-8")

        base_cfg: Dict[str, Any] = dict(self.config)
        base_cfg.update({
            "global.valhalla_osm_pbf_path": pbf_a.as_posix(), "global.gtfs_sources_cfg_csv": csv_src.as_posix(),
            "global.gtfs_route_types_cfg_csv": csv_rt.as_posix(), "global.valhalla_routing_profiles_cfg_csv": csv_prof.as_posix(),
            "global.osm_sources_cfg_csv": csv_osm.as_posix(), "global.gtfs_profiles_cfg_csv": csv_gprof.as_posix(),
            "global.active_osm_bundle": "be_national", "global.active_gtfs_profile": "weekday_peak_0800",
            "global.osm_release": "2026-09-09", "global.gtfs_release": "20261002",
            "global.valhalla_cache_dir": (self.tmp_path / "vc_iso").as_posix(),
        })

        fp_a, man_a = compute_valhalla_graph_fingerprint(base_cfg)
        assert man_a["hash_algorithm_version"] == "infra_v3"
        man_json = json.dumps(man_a, sort_keys=True)
        assert '"path"' not in man_json and '"mtime"' not in man_json and '"transit_reference_time"' not in man_json

        cfg_b = dict(base_cfg, **{"global.valhalla_osm_pbf_path": pbf_b.as_posix()})
        fp_b, _ = compute_valhalla_graph_fingerprint(cfg_b)
        assert fp_b == fp_a

        os.utime(pbf_a, (1700000000, 1700000000))
        fp_mtime, _ = compute_valhalla_graph_fingerprint(base_cfg)
        assert fp_mtime == fp_a

        legacy_keys = {
            "global.transit_reference_date", "global.transit_reference_time", "global.gtfs_prune_polygon_wkt",
            "global.gtfs_min_stops_per_trip", "global.gtfs_calendar_patch_start_date", "global.gtfs_calendar_patch_end_date",
        }
        clean_cfg = {k: v for k, v in base_cfg.items() if k not in legacy_keys}
        ci_peak = resolve_valhalla_cache_paths(dict(clean_cfg, **{"global.active_gtfs_profile": "weekday_peak_0800"}))
        ci_off = resolve_valhalla_cache_paths(dict(clean_cfg, **{"global.active_gtfs_profile": "weekday_offpeak_1400"}))
        assert ci_peak["tiles_hash"] == ci_off["tiles_hash"] == fp_a
        assert ci_peak["gtfs_bundle_hash"] == ci_off["gtfs_bundle_hash"]
        assert ci_peak["edges_res11_cache_path"] == ci_off["edges_res11_cache_path"]
        assert ci_peak["macro_edges_res9_cache_path"] == ci_off["macro_edges_res9_cache_path"]
        assert ci_peak["profile_id"] == "weekday_peak_0800" and ci_off["profile_id"] == "weekday_offpeak_1400"
        assert ci_peak["profile_cache_dir"] != ci_off["profile_cache_dir"]
        assert ci_peak["transit_probes_res9_path"] != ci_off["transit_probes_res9_path"]
        assert ci_peak["isochrones_res9_path"] != ci_off["isochrones_res9_path"]
        assert ci_peak["profile_manifest_path"] != ci_off["profile_manifest_path"]

        prof_dt = csv_dir / "gtfs_profiles_cfg_dt.csv"
        prof_dt.write_text(Path(str(base_cfg["global.gtfs_profiles_cfg_csv"]).strip().strip('"')).read_text(encoding="utf-8").replace(",2026-10-13,", ",2026-10-17,"), encoding="utf-8")
        assert compute_valhalla_graph_fingerprint(dict(clean_cfg, **{"global.gtfs_profiles_cfg_csv": prof_dt.as_posix()}))[0] != fp_a
        prof_win = csv_dir / "gtfs_profiles_cfg_win.csv"
        prof_win.write_text(
            Path(str(base_cfg["global.gtfs_profiles_cfg_csv"]).strip().strip('"')).read_text(encoding="utf-8").replace(",ALL_DAY,", ",07:00-09:00,"),
            encoding="utf-8",
        )
        assert compute_valhalla_graph_fingerprint(dict(clean_cfg, **{"global.gtfs_profiles_cfg_csv": prof_win.as_posix()}))[0] != fp_a

        for key, new_val in (("global.osm_release", "2026-10-01"), ("global.gtfs_release", "20261101")):
            fp_mut, _ = compute_valhalla_graph_fingerprint(dict(base_cfg, **{key: new_val}))
            assert fp_mut != fp_a, f"Hash must invalidate when {key} changes"

        pbf_b.write_bytes(b"OSM_PBF_PAYLOAD_V2_DIFF_" * 4000)
        assert compute_valhalla_graph_fingerprint(cfg_b)[0] != fp_a

        for csv_path, mut in ((csv_src, "M,BE,m,M,true,s,r,N,N,1,N,2026-01-01,2026-12-31,INHERIT,N,x\n"), (csv_rt, "99,auto,c,s,r,true,N,x\n"), (csv_prof, "m,auto,true,true,11,11,5,1,1,1,1,1,1,N,x\n")):
            orig_txt = csv_path.read_text(encoding="utf-8")
            csv_path.write_text(orig_txt + "#changed\n\n", encoding="utf-8")
            assert compute_valhalla_graph_fingerprint(base_cfg)[0] == fp_a
            csv_path.write_text(orig_txt + mut, encoding="utf-8")
            assert compute_valhalla_graph_fingerprint(base_cfg)[0] != fp_a
            csv_path.write_text(orig_txt, encoding="utf-8")

        sb = self.tmp_path / "sandbox"
        (sb / "data/in/osm/2026-09-09").mkdir(parents=True, exist_ok=True)
        (sb / "data/in/osm/2026-09-09/belgium.osm.pbf").write_bytes(payload)
        (sb / "data/in/gtfs/20261002/stib").mkdir(parents=True, exist_ok=True)
        (sb / "data/in/gtfs/20261002/stib/stops.txt").write_text("stop_id\ns1\n", encoding="utf-8")
        (sb / "data/in/transit_baseline").mkdir(parents=True, exist_ok=True)
        mock_tb = self.given_parquet(
            "mock_tb_mig",
            ParquetContractValidator.get_valhalla_edges_res11_cache_contract(),
            [{"origin_res11": "1::BIGINT", "target_res11": "2::BIGINT", "mode": "'auto'", "travel_time_sec": "60::SMALLINT", "network_dist_m": "500::INTEGER"}],
            filename="transit_stop_baseline.parquet",
        )
        (sb / "data/in/transit_baseline/transit_stop_baseline.parquet").write_bytes(mock_tb.read_bytes())

        (sb / "data/valhalla_tiles").mkdir(parents=True, exist_ok=True)
        (sb / "data/valhalla_tiles/valhalla_tiles.tar").write_bytes(b"TAR_BYTES_V1")
        (sb / "data/valhalla_tiles/valhalla.json").write_text('{"mjolnir":{}}\n', encoding="utf-8")

        legacy_fp = "90bd965b5ab4a51a"
        leg_cache = sb / "data/in/valhalla_cache" / legacy_fp
        leg_cache.mkdir(parents=True, exist_ok=True)
        (leg_cache / "edges_res11_cache.parquet").write_bytes(mock_tb.read_bytes())
        (leg_cache / "cache_manifest.json").write_text(
            json.dumps({"graph_fingerprint": legacy_fp, "tables": {"edges_res11_cache": {"rows": 1}}}),
            encoding="utf-8",
        )
        (sb / "data/tmp").mkdir(parents=True, exist_ok=True)
        (sb / "data/tmp/old.txt").write_text("stale", encoding="utf-8")
        (sb / "data/prep_transit.log").write_text("log", encoding="utf-8")

        sb_cfg: Dict[str, Any] = dict(base_cfg, **{
            "global.valhalla_osm_pbf_path": "data/in/osm/2026-09-09/belgium.osm.pbf", "global.gtfs_root_dir": "data/in/gtfs",
            "global.gtfs_patched_base_dir": "data/infra/gtfs_patched", "global.transit_baseline_dir": "data/infra/transit_baseline",
            "global.valhalla_tiles_base_dir": "data/infra/valhalla_tiles", "global.valhalla_cache_dir": "data/infra/valhalla_cache",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.osm_release": "2026-09-09", "global.gtfs_release": "20261002",
        })

        tool = MigrateInfraLayoutTool(root_dir=sb, config=sb_cfg)
        dry = tool.execute(dry_run=True)
        new_hash = dry["graph_hash"]
        assert dry["mode"] == "dry_run" and new_hash == fp_a and len(dry["operations"]) >= 5
        assert not (sb / "data/infra").exists() and (sb / "data/tmp/old.txt").is_file()

        res = tool.execute(dry_run=False)
        assert res["mode"] == "migrate" and res["graph_hash"] == new_hash
        assert (sb / "data/infra/transit_baseline/20261002/transit_stop_baseline.parquet").is_file()
        assert (sb / "data/infra/transit_baseline/20261002/transit_baseline_manifest.json").is_file()
        assert (sb / "data/infra/valhalla_tiles" / new_hash / "valhalla_tiles.tar").is_file()
        assert os.readlink(sb / "data/infra/valhalla_tiles/active") == new_hash
        assert (sb / "data/infra/valhalla_cache" / new_hash / "edges_res11_cache.parquet").is_file()
        cm = json.loads((sb / "data/infra/valhalla_cache" / new_hash / "cache_manifest.json").read_text(encoding="utf-8"))
        assert cm["schema_version"] == "infra_v2" and cm["legacy_fingerprint"] == legacy_fp and cm["graph_fingerprint"] == new_hash
        assert cm["tables"]["edges_res11_cache"]["rows"] == 1
        assert (sb / "data/infra/gtfs_patched/20261002_2026-10-13/stib/stops.txt").is_file()
        assert (sb / "data/in/gtfs/20261002/stib/stops.txt").is_file()
        assert (sb / "data/infra/manifests/infra_manifest.json").is_file()
        assert not (sb / "data/tmp").exists() and not list((sb / "data").glob("*.log"))

        res_idem = tool.execute(dry_run=False)
        assert res_idem["graph_hash"] == new_hash

        rb = tool.execute(rollback=True)
        assert rb["mode"] == "rollback"
        assert (sb / "data/in/transit_baseline/transit_stop_baseline.parquet").is_file()
        assert (sb / "data/valhalla_tiles/valhalla_tiles.tar").is_file()
        assert (sb / "data/in/valhalla_cache" / legacy_fp / "edges_res11_cache.parquet").is_file()
        cm_rb = json.loads((sb / "data/in/valhalla_cache" / legacy_fp / "cache_manifest.json").read_text(encoding="utf-8"))
        assert cm_rb["graph_fingerprint"] == legacy_fp and "legacy_fingerprint" not in cm_rb
        assert not (sb / "data/infra/valhalla_tiles/active").exists()
        assert not (sb / "data/infra/manifests/infra_manifest.json").exists()

        dc_txt = Path("docker-compose.yml").read_text(encoding="utf-8")
        assert "./data/infra/valhalla_tiles/active:/custom_files:ro" in dc_txt
        assert "/custom_files/valhalla.json" in dc_txt and "valhalla_service /tmp/valhalla_runtime.json" in dc_txt

        sb3 = self.tmp_path / "sandbox_v3"
        v2_h = "f07f6211c6d2702e"
        (sb3 / "data/in/osm/2026-09-09").mkdir(parents=True, exist_ok=True)
        (sb3 / "data/in/osm/2026-09-09/belgium.osm.pbf").write_bytes(payload)
        (sb3 / "data/infra/gtfs_patched/20261002_2026-10-13/stib").mkdir(parents=True, exist_ok=True)
        (sb3 / "data/infra/gtfs_patched/20261002_2026-10-13/stib/stops.txt").write_text("stop_id\ns1\n", encoding="utf-8")
        (sb3 / "data/infra/transit_baseline/20261002").mkdir(parents=True, exist_ok=True)
        (sb3 / "data/infra/transit_baseline/20261002/transit_stop_baseline.parquet").write_bytes(mock_tb.read_bytes())
        (sb3 / f"data/infra/valhalla_tiles/{v2_h}").mkdir(parents=True, exist_ok=True)
        (sb3 / f"data/infra/valhalla_tiles/{v2_h}/valhalla_tiles.tar").write_bytes(b"TAR_V2")
        (sb3 / f"data/infra/valhalla_tiles/{v2_h}/valhalla.json").write_text('{"mjolnir":{}}\n', encoding="utf-8")
        os.symlink(v2_h, sb3 / "data/infra/valhalla_tiles/active")
        v2_vc = sb3 / f"data/infra/valhalla_cache/{v2_h}"
        v2_vc.mkdir(parents=True, exist_ok=True)
        for pq_n in ("edges_res11_cache.parquet", "macro_edges_res9_cache.parquet", "transit_probes_res9_cache.parquet", "valhalla_isochrones_res9.parquet"):
            (v2_vc / pq_n).write_bytes(mock_tb.read_bytes())
        (v2_vc / "cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v2", "graph_fingerprint": v2_h, "tables": {"edges_res11_cache": {"rows": 1}, "valhalla_isochrones_res9": {"rows": 1, "toi": "brussels"}}}), encoding="utf-8")
        (sb3 / "data/infra/manifests").mkdir(parents=True, exist_ok=True)
        (sb3 / "data/infra/manifests/infra_manifest.json").write_text(json.dumps({"schema_version": "infra_v2", "graph_hash": v2_h, "isochrones_coverage_tois": ["brussels"]}), encoding="utf-8")

        t3 = MigrateInfraLayoutTool(root_dir=sb3, config=dict(sb_cfg))
        dry3 = t3.execute(to_v3=True, dry_run=True)
        assert dry3["mode"] == "dry_run_v3" and dry3["legacy_fingerprint"] == v2_h and os.readlink(sb3 / "data/infra/valhalla_tiles/active") == v2_h
        assert not (sb3 / "data/infra/manifests/revisions").exists()
        r3 = t3.execute(to_v3=True, dry_run=False)
        th3, bh3 = r3["tiles_hash"], r3["gtfs_bundle_hash"]
        assert r3["mode"] == "migrate_v3" and th3 == fp_a and r3["legacy_fingerprint"] == v2_h and os.readlink(sb3 / "data/infra/valhalla_tiles/active") == th3
        assert (sb3 / f"data/infra/valhalla_cache/{th3}/edges_res11_cache.parquet").is_file() and (sb3 / f"data/infra/valhalla_cache/{th3}/profiles/weekday_peak_0800/valhalla_isochrones_res9.parquet").is_file()
        assert all((sb3 / p).is_file() for p in (f"data/infra/gtfs_patched/{bh3}/gtfs_patched_manifest.json", f"data/infra/transit_baseline/{bh3}/transit_baseline_manifest.json", f"data/infra/valhalla_tiles/{th3}/valhalla_tiles_manifest.json", f"data/infra/valhalla_cache/{th3}/cache_manifest.json", f"data/infra/valhalla_cache/{th3}/profiles/weekday_peak_0800/profile_cache_manifest.json", f"data/infra/manifests/revisions/{r3['revision_id']}.json", "data/infra/manifests/profiles/weekday_peak_0800.json", "data/infra/manifests/infra_manifest.json"))
        im3 = json.loads((sb3 / "data/infra/manifests/infra_manifest.json").read_text(encoding="utf-8"))
        assert im3["schema_version"] == "infra_v3" and im3["legacy_fingerprint"] == v2_h and im3["isochrones_coverage_tois"] == ["brussels"] and len(im3["active_artifacts"]) == 7
        assert t3.execute(to_v3=True, dry_run=False)["tiles_hash"] == th3
        assert MigrateInfraLayoutTool(root_dir=sb3, config=dict(sb_cfg, **{"global.active_gtfs_profile": "weekday_offpeak_1400"})).execute(to_v3=True, dry_run=True)["tiles_hash"] == th3
        rb3 = t3.execute(to_v3=True, rollback=True)
        assert rb3["mode"] == "rollback_v3" and os.readlink(sb3 / "data/infra/valhalla_tiles/active") == v2_h and (v2_vc / "valhalla_isochrones_res9.parquet").is_file()
        assert json.loads((sb3 / "data/infra/manifests/infra_manifest.json").read_text(encoding="utf-8"))["schema_version"] == "infra_v2"
        assert not (sb3 / "data/infra/manifests/profiles/weekday_peak_0800.json").exists() and not list((sb3 / "data/infra/manifests/revisions").glob("REV_MIGRATION_V3_*.json"))
