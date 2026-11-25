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
        pbf_a = self.tmp_path / "dir_a" / "belgium.osm.pbf"
        pbf_b = self.tmp_path / "dir_b" / "belgium.osm.pbf"
        pbf_a.parent.mkdir(parents=True, exist_ok=True)
        pbf_b.parent.mkdir(parents=True, exist_ok=True)
        payload = b"OSM_PBF_PAYLOAD_V1_" * 4000
        pbf_a.write_bytes(payload)
        pbf_b.write_bytes(payload)

        csv_dir = self.tmp_path / "cfg_csv"
        csv_dir.mkdir(parents=True, exist_ok=True)
        csv_src = csv_dir / "gtfs_sources_cfg.csv"
        csv_rt = csv_dir / "gtfs_route_types_cfg.csv"
        csv_prof = csv_dir / "valhalla_routing_profiles_cfg.csv"
        csv_src.write_text("operator_name,folder_name\nSTIB,stib\n", encoding="utf-8")
        csv_rt.write_text("gtfs_route_type_code,mode\n3,bus\n", encoding="utf-8")
        csv_prof.write_text("mode,valhalla_costing\npedestrian,pedestrian\n", encoding="utf-8")

        base_cfg: Dict[str, Any] = dict(self.config)
        base_cfg["global.valhalla_osm_pbf_path"] = pbf_a.as_posix()
        base_cfg["global.gtfs_sources_cfg_csv"] = csv_src.as_posix()
        base_cfg["global.gtfs_route_types_cfg_csv"] = csv_rt.as_posix()
        base_cfg["global.valhalla_routing_profiles_cfg_csv"] = csv_prof.as_posix()
        base_cfg["global.valhalla_cache_dir"] = (self.tmp_path / "vc_iso").as_posix()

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

        assert compute_valhalla_graph_fingerprint(dict(clean_cfg, **{"global.active_gtfs_profile": "weekend_sat_1100"}))[0] != fp_a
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

        for csv_path in (csv_src, csv_rt, csv_prof):
            orig_txt = csv_path.read_text(encoding="utf-8")
            csv_path.write_text(orig_txt + "#changed\n", encoding="utf-8")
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

        sb_cfg: Dict[str, Any] = dict(base_cfg)
        sb_cfg["global.valhalla_osm_pbf_path"] = "data/in/osm/2026-09-09/belgium.osm.pbf"
        sb_cfg["global.gtfs_base_dir"] = "data/in/gtfs/20261002"
        sb_cfg["global.gtfs_patched_base_dir"] = "data/infra/gtfs_patched"
        sb_cfg["global.transit_baseline_dir"] = "data/infra/transit_baseline"
        sb_cfg["global.valhalla_tiles_base_dir"] = "data/infra/valhalla_tiles"
        sb_cfg["global.valhalla_cache_dir"] = "data/infra/valhalla_cache"
        sb_cfg["global.infra_manifest_path"] = "data/infra/manifests/infra_manifest.json"
        sb_cfg["global.osm_release"] = "2026-09-09"
        sb_cfg["global.gtfs_release"] = "20261002"
        sb_cfg["global.transit_reference_date"] = "2026-10-13"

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
        assert "valhalla_service /custom_files/valhalla.json" in dc_txt
