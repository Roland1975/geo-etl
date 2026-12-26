# tests/tool/devex_cli/test_TOOL_DEVEX_03_infra_override_resolution.py

import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from unittest.mock import patch
import pytest

from config.settings import CONFIG, load_config
from core.utils.execution.exec_gtfs_catalog import _FEED_SHA256_CACHE, compute_feed_sha256
from core.utils.utils_execution import resolve_valhalla_cache_paths
from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import TransitBaselineTool
from tools.mixins.build_transit_baseline.mixin_gtfs_pruner import GtfsPrunerMixin


class TestToolDevex03InfraOverrideResolution(BaseGeoETLTest):
    """[TOOL-DEVEX-03], [GLOBAL-ARC-52], [REG-VAL-06] & [GLOBAL-ARC-32] INFRA override parity, clean-overrides & Silver GTFS case fallback."""

    def test_TOOL_DEVEX_03_infra_override_resolution_and_silver_case_fallback(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        sb = self.tmp_path / "infra_ov_sb"
        shutil.copytree(Path("config/ini"), sb / "config/ini")
        ov_dir = sb / "override"
        ov_dir.mkdir(parents=True, exist_ok=True)
        (ov_dir / ".gitkeep").write_text("", encoding="utf-8")

        # 1) Without INFRA_* override (even with an ISO_* override present): BASE_INI_ONLY
        (ov_dir / "ISO_20261126235959_override.ini").write_text(
            '[global]\nactive_toi = brussels\nactive_gtfs_profile = "weekday_peak_0800"\nactive_osm_bundle = "be_national"\n',
            encoding="utf-8",
        )
        caplog.set_level(logging.INFO)
        caplog.clear()
        tool_base = TransitBaselineTool(root_dir=sb)
        assert tool_base.config["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
        assert tool_base.config["global.active_osm_bundle"] == "benelux_fr_de__osm"
        expected_osm_release = str(self.get_prod_config()["global.osm_release"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", expected_osm_release)
        assert tool_base.config["global.osm_release"] == expected_osm_release
        assert any(
            "[GLOBAL-ARC-52]" in r.message and "[REG-VAL-06]" in r.message and "override=BASE_INI_ONLY" in r.message
            for r in caplog.records
        )

        # 2) Two INFRA_* overrides + newer ISO_* override -> strictly resolves latest INFRA_*
        ov_old = ov_dir / "INFRA_20261125000000_override.ini"
        ov_new = ov_dir / "INFRA_20261126120000_override.ini"
        ov_old.write_text(
            '[global]\nactive_toi = arlon\nactive_gtfs_profile = "benelux_fr_de__gtfs_peak"\n',
            encoding="utf-8",
        )
        ov_new.write_text(
            '[global]\nactive_toi = arlon_luxembourg\nactive_gtfs_profile = "benelux_fr_de__gtfs_offpeak"\n',
            encoding="utf-8",
        )
        caplog.clear()
        tool_ov = TransitBaselineTool(root_dir=sb)
        assert tool_ov.config["global.active_toi"] == "arlon_luxembourg"
        assert tool_ov.config["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"
        assert any(
            "[GLOBAL-ARC-52]" in r.message
            and "[REG-VAL-06]" in r.message
            and f"override={ov_new.resolve().as_posix()}" in r.message
            for r in caplog.records
        )

        # Verify execute(infra_check=True) forwards the INFRA-merged config to run_infra_check
        with patch.object(TransitBaselineTool, "run_infra_check", return_value={"ok": True}) as mock_check:
            tool_ov.execute(infra_check=True)
            assert mock_check.call_count == 1
            passed_cfg = mock_check.call_args.args[0]
            assert passed_cfg["global.active_toi"] == "arlon_luxembourg"
            assert passed_cfg["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"

        # 3) Verify make -n clean-overrides command and preservation of override/.gitkeep
        proc = subprocess.run(
            ["make", "-n", "clean-overrides"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "rm -f override/*_override.ini" in proc.stdout
        assert Path("override/.gitkeep").is_file()

        # 4) Verify Silver lowercase GTFS folder fallback (Mobiliteit_LU -> mobiliteit_lu)
        gtfs_src = sb / "gtfs_normalized"
        lu_lower = gtfs_src / "mobiliteit_lu"
        lu_lower.mkdir(parents=True, exist_ok=True)
        (lu_lower / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\nL1,Lux,49.61,6.13\n", encoding="utf-8")
        staging_dir = sb / "gtfs_staging"
        GtfsPrunerMixin._unzip_and_set_permissions(gtfs_src, {"Mobiliteit_LU": "Mobiliteit_LU"}, target_dir=staging_dir)
        assert (staging_dir / "Mobiliteit_LU" / "stops.txt").is_file()

        # 5) Fast-path load_infra_config() at iso-profile + nominal fallback on profile/engine override
        fp_ov = self.tmp_path / "fp_ov"
        fp_ov.mkdir(parents=True, exist_ok=True)
        (fp_ov / "INFRA_20261224000000_override.ini").write_text(
            '[global]\nactive_toi = westhoek_rural_ring1_res6\nactive_gtfs_profile = "benelux_fr_de__gtfs_peak"\n',
            encoding="utf-8",
        )
        full_cfg = load_config(ini_dir_name="ini", override_dir_name=fp_ov.as_posix(), apply_override=True, dag_name="infra")
        seeded_cfg = dict(CONFIG, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_peak", "global.toi_westhoek_rural_ring1_res6": list(full_cfg["global.toi_westhoek_rural_ring1_res6"])})
        with patch("tools.build_transit_baseline.CONFIG", seeded_cfg), patch("config.settings._resolve_ring_toi_bbox", side_effect=AssertionError("must not recompute")):
            fast_cfg = TransitBaselineTool.load_infra_config(ini_dir_name="ini", override_dir_name=fp_ov.as_posix())
        assert fast_cfg["global.toi"] == full_cfg["global.toi"] and dict(fast_cfg) == dict(full_cfg)

        fp_diff = self.tmp_path / "fp_diff"
        fp_diff.mkdir(parents=True, exist_ok=True)
        (fp_diff / "INFRA_20261224010000_override.ini").write_text(
            '[global]\nactive_toi = westhoek_rural_ring1_res6\nactive_gtfs_profile = "benelux_fr_de__gtfs_offpeak"\n',
            encoding="utf-8",
        )
        with patch("tools.build_transit_baseline.CONFIG", seeded_cfg), patch("config.settings._resolve_ring_toi_bbox", return_value=[2.5, 50.7, 3.1, 51.1]) as mock_ring:
            fb_prof_cfg = TransitBaselineTool.load_infra_config(ini_dir_name="ini", override_dir_name=fp_diff.as_posix())
        assert mock_ring.call_count == 1 and fb_prof_cfg["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"

        fp_eng = self.tmp_path / "fp_eng"
        fp_eng.mkdir(parents=True, exist_ok=True)
        (fp_eng / "INFRA_20261224020000_override.ini").write_text(
            '[engine]\nactive_profile = fair\n[global]\nactive_toi = westhoek_rural_ring1_res6\nactive_gtfs_profile = "benelux_fr_de__gtfs_peak"\n',
            encoding="utf-8",
        )
        with patch("tools.build_transit_baseline.CONFIG", seeded_cfg), patch("config.settings._resolve_ring_toi_bbox", return_value=[2.5, 50.7, 3.1, 51.1]) as mock_ring_eng:
            fb_eng_cfg = TransitBaselineTool.load_infra_config(ini_dir_name="ini", override_dir_name=fp_eng.as_posix())
        assert mock_ring_eng.call_count == 1 and fb_eng_cfg["engine.active_profile"] == "fair"

        # 6-8) Read-only _prewarm_gtfs_feed_sha256_cache: warm seed, mtime invalidation -> HASH_MISMATCH, cold parallel fallback
        pw_root = self.tmp_path / "gtfs_prewarm_sb"
        prep_dir, tb_base, tiles_base = pw_root / "prepared", pw_root / "transit_baseline", pw_root / "valhalla_tiles"
        drop_dir = prep_dir / "2026-12-09"
        (drop_dir / "gtfs_normalized").mkdir(parents=True, exist_ok=True)
        (drop_dir / "benelux_fr_de__osm.osm.pbf").write_bytes(b"PBF_MOCK_BYTES")
        op_dirs = [drop_dir / "gtfs_normalized" / "op_alpha", drop_dir / "gtfs_normalized" / "op_beta"]
        for idx, od in enumerate(op_dirs, start=1):
            od.mkdir(parents=True, exist_ok=True)
            (od / "stops.txt").write_text(f"stop_id,stop_name,stop_lat,stop_lon\nS{idx},Stop{idx},50.84,4.35\n", encoding="utf-8")
            (od / "routes.txt").write_text(f"route_id,route_type\nR{idx},3\n", encoding="utf-8")
            (od / "trips.txt").write_text(f"route_id,service_id,trip_id\nR{idx},SVC1,T{idx}\n", encoding="utf-8")
            (od / "stop_times.txt").write_text(f"trip_id,stop_id,stop_sequence\nT{idx},S{idx},1\n", encoding="utf-8")
            (od / "calendar.txt").write_text("service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nSVC1,1,1,1,1,1,1,1,20250101,20301231\n", encoding="utf-8")
        csv_p = pw_root / "gtfs_sources_cfg.csv"
        csv_p.write_text(
            "operator_name,country_iso2,folder_name,id_prefix,enabled,default_stop_label,default_route_label,rail_fallback_mode,rail_fallback_exclude_subclasses_pipe,operator_release_tag,fallback_release_tag,valid_from,valid_to,prune_polygon_scope,raw_source_key,source_agency_id_filter,exclude_agency_ids_pipe,contract_ref,code_entrypoint\n"
            "OP_ALPHA,BE,op_alpha,OPA_,true,stop_bus,route_bus,NONE,NONE,2026-12-09,NONE,2026-01-01,2028-12-31,INHERIT,be_gtfs,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py\n"
            "OP_BETA,BE,op_beta,OPB_,true,stop_bus,route_bus,NONE,NONE,2026-12-09,NONE,2026-01-01,2028-12-31,INHERIT,be_gtfs,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py\n",
            encoding="utf-8",
        )
        man_p = pw_root / "infra_manifest.json"
        pre_cfg = dict(
            self.config,
            **{
                "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak",
                "global.active_infra_drop": "2026-12-09",
                "global.infra_prepared_dir": prep_dir.as_posix(),
                "global.gtfs_root_dir": (pw_root / "no_raw_gtfs").as_posix(),
                "global.gtfs_sources_cfg_csv": csv_p.as_posix(),
                "global.transit_baseline_dir": tb_base.as_posix(),
                "global.valhalla_tiles_base_dir": tiles_base.as_posix(),
                "global.valhalla_cache_dir": (pw_root / "valhalla_cache").as_posix(),
                "global.infra_manifest_path": man_p.as_posix(),
            },
        )
        saved_cache = dict(_FEED_SHA256_CACHE)
        try:
            _FEED_SHA256_CACHE.clear()
            old_ts = time.time() - 60.0
            for od in op_dirs:
                for tf in od.rglob("*.txt"):
                    os.utime(tf, (old_ts, old_ts))
                os.utime(od, (old_ts, old_ts))
            sha_a, sha_b = compute_feed_sha256(op_dirs[0]), compute_feed_sha256(op_dirs[1])
            ci_init = resolve_valhalla_cache_paths(pre_cfg)
            bh_init, th_init = str(ci_init["gtfs_bundle_hash"]), str(ci_init["tiles_hash"])
            tbm_p = tb_base / bh_init / "transit_baseline_manifest.json"
            tbm_p.parent.mkdir(parents=True, exist_ok=True)
            tbm_p.write_text(
                json.dumps({
                    "gtfs_bundle_hash": bh_init,
                    "operators_resolved": [
                        {"operator_name": "OP_ALPHA", "resolved_release_tag": "2026-12-09", "feed_sha256": sha_a},
                        {"operator_name": "OP_BETA", "resolved_release_tag": "2026-12-09", "feed_sha256": sha_b},
                    ],
                }),
                encoding="utf-8",
            )
            man_p.write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": th_init, "gtfs_bundle_hash": bh_init, "active_gtfs_profile": "benelux_fr_de__gtfs_peak"}), encoding="utf-8")

            # 6) Warm seed via manifest (0 calls to compute_feed_sha256)
            _FEED_SHA256_CACHE.clear()
            with patch("tools.mixins.build_transit_baseline.mixin_gtfs_exporter.compute_feed_sha256", side_effect=AssertionError("should be warm")):
                res_warm = TransitBaselineTool._prewarm_gtfs_feed_sha256_cache(pre_cfg)
            assert res_warm == {"warm": 2, "hashed": 0}
            key_a = (op_dirs[0].resolve().as_posix(), tuple((tf.relative_to(op_dirs[0]).as_posix(), tf.stat().st_size, tf.stat().st_mtime_ns) for tf in sorted(op_dirs[0].rglob("*.txt"), key=lambda p: p.relative_to(op_dirs[0]).as_posix())))
            key_b = (op_dirs[1].resolve().as_posix(), tuple((tf.relative_to(op_dirs[1]).as_posix(), tf.stat().st_size, tf.stat().st_mtime_ns) for tf in sorted(op_dirs[1].rglob("*.txt"), key=lambda p: p.relative_to(op_dirs[1]).as_posix())))
            assert _FEED_SHA256_CACHE[key_a] == sha_a and _FEED_SHA256_CACHE[key_b] == sha_b

            # 7) Recent mtime + content edit invalidates OP_ALPHA -> recomputed hash & HASH_MISMATCH in render_infra_status
            (op_dirs[0] / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\nS1,Stop1_MOD,50.84,4.35\n", encoding="utf-8")
            _FEED_SHA256_CACHE.clear()
            res_inv = TransitBaselineTool._prewarm_gtfs_feed_sha256_cache(pre_cfg)
            assert res_inv == {"warm": 1, "hashed": 1}
            key_a_mod = (op_dirs[0].resolve().as_posix(), tuple((tf.relative_to(op_dirs[0]).as_posix(), tf.stat().st_size, tf.stat().st_mtime_ns) for tf in sorted(op_dirs[0].rglob("*.txt"), key=lambda p: p.relative_to(op_dirs[0]).as_posix())))
            assert _FEED_SHA256_CACHE[key_a_mod] != sha_a and _FEED_SHA256_CACHE[key_b] == sha_b
            with patch.object(TransitBaselineTool, "check_valhalla_multimodal_health", return_value={"endpoints": {"http://v1": {"multimodal_time_s": 1.0}}}):
                st_mismatch = TransitBaselineTool.render_infra_status(pre_cfg)
            assert st_mismatch["manifest_status"] == "HASH_MISMATCH" and st_mismatch["live_gtfs_bundle_hash"] != bh_init

            # 8) Cold parallel fallback (no transit_baseline_manifest.json)
            tbm_p.unlink()
            _FEED_SHA256_CACHE.clear()
            res_cold = TransitBaselineTool._prewarm_gtfs_feed_sha256_cache(pre_cfg)
            assert res_cold == {"warm": 0, "hashed": 2}
            assert _FEED_SHA256_CACHE[key_a_mod] == compute_feed_sha256(op_dirs[0]) and _FEED_SHA256_CACHE[key_b] == sha_b
        finally:
            _FEED_SHA256_CACHE.clear()
            _FEED_SHA256_CACHE.update(saved_cache)
