# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_infra_profiles_preflight.py

import json
import os
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pytest

from config.settings import load_config
from core.mixins.infra_build_isochrones_res9.mixin_infra_manifest_publisher import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_country_guard import check_toi_profile_geometry_inclusion, resolve_compiled_artifact_operators, resolve_expected_gtfs_operators, verify_toi_infra_coverage
from core.utils.dag.infra_preflight_guard import verify_infra_preflight
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from executors.exec_ingest_overture_transit import IngestOvertureTransitExecutor
from tests.base_test import BaseValhallaTest


class TestGlobalArc14InfraProfilesPreflight(BaseValhallaTest):
    """[GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-52], [REG-GEN-DAT-01], [REG-GTFS-01] & [REG-VAL-11] Multi-profile infra_v3 preflight & INI purge."""

    def test_GLOBAL_ARC_14_infra_v3_profiles_preflight_and_ini_purge(self) -> None:
        # 1) Guaranteed absence of the 7 purged legacy INI keys & updated dags.infra.run_id_fields
        prod_cfg = load_config(ini_dir_name="ini", apply_override=False)
        purged_keys = (
            "global.transit_reference_date", "global.transit_reference_time", "global.gtfs_prune_polygon_wkt",
            "global.gtfs_min_stops_per_trip", "global.gtfs_calendar_patch_start_date",
            "global.gtfs_calendar_patch_end_date", "global.gtfs_base_dir", "global.gtfs_root_dir",
        )
        for k in purged_keys:
            assert k not in prod_cfg, f"Purged legacy INI key still present: {k}"
        assert prod_cfg["dags.infra.run_id_fields"] == ["global.osm_release", "global.active_gtfs_profile", "global.active_toi"]

        # 2) Build a complete infra_v3 sandbox for benelux_fr_de__gtfs_peak
        infra_root = self.tmp_path / "data" / "infra"
        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.infra_manifest_path": (infra_root / "manifests" / "infra_manifest.json").as_posix(),
            "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
            "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(),
            "global.gtfs_patched_base_dir": (infra_root / "gtfs_patched").as_posix(),
            "global.active_toi": "brussels",
            "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak",
            "ingest_overture_transit.enabled": True,
            "route_valhalla_sparse_res11.use_isochrones_prefilter": True,
            "build_wide_feature_table_res12.use_isochrones_res9_mask": True,
        })
        ci_peak = resolve_valhalla_cache_paths(cfg)
        tiles_hash, bundle_hash = str(ci_peak["tiles_hash"]), str(ci_peak["gtfs_bundle_hash"])
        tiles_dir = infra_root / "valhalla_tiles" / tiles_hash
        tiles_dir.mkdir(parents=True, exist_ok=True)
        (tiles_dir / "valhalla_tiles_manifest.json").write_text(
            json.dumps({"schema_version": "infra_v3", "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": bundle_hash}),
            encoding="utf-8",
        )
        os.symlink(tiles_hash, infra_root / "valhalla_tiles" / "active")

        tb_dir = infra_root / "transit_baseline" / bundle_hash
        tb_dir.mkdir(parents=True, exist_ok=True)
        stop_pq = self.given_parquet("mock_p3_stop", ParquetContractValidator.get_transit_stop_baseline_contract(), [{"id": "'STIB_1'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')"}], filename="p3_stop.parquet")
        route_pq = self.given_parquet("mock_p3_route", ParquetContractValidator.get_transit_route_baseline_contract(), [{"id": "'STIB_R1'", "geometry": "ST_GeomFromText('LINESTRING(4.35 50.81, 4.36 50.82)')"}], filename="p3_route.parquet")
        tb_stop, tb_route = tb_dir / "transit_stop_baseline.parquet", tb_dir / "transit_route_baseline.parquet"
        tb_stop.write_bytes(stop_pq.read_bytes())
        tb_route.write_bytes(route_pq.read_bytes())
        tb_man_p = tb_dir / "transit_baseline_manifest.json"
        tb_man_ok = json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": bundle_hash, "files": {"transit_stop_baseline.parquet": {"rows": 1, "size_bytes": tb_stop.stat().st_size}, "transit_route_baseline.parquet": {"rows": 1, "size_bytes": tb_route.stat().st_size}}})
        tb_man_p.write_text(tb_man_ok, encoding="utf-8")

        c9 = int(h3_int.latlng_to_cell(50.812, 4.355, 9))
        iso_src = self.given_parquet("mock_p3_iso", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), [{"origin_h3": f"{c9}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}], filename="p3_iso.parquet")
        ci_peak["profile_cache_dir"].mkdir(parents=True, exist_ok=True)
        ci_peak["manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": tiles_hash, "graph_fingerprint": tiles_hash, "gtfs_bundle_hash": bundle_hash, "tables": {}}), encoding="utf-8")
        pm_peak_ok = json.dumps({"schema_version": "infra_v3", "profile_id": "benelux_fr_de__gtfs_peak", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bundle_hash, "transit_reference_date": ci_peak["transit_reference_date"], "transit_reference_time": ci_peak["transit_reference_time"], "tables": {}})
        ci_peak["profile_manifest_path"].write_text(pm_peak_ok, encoding="utf-8")
        ci_peak["isochrones_res9_path"].write_bytes(iso_src.read_bytes())

        im_p = InfraManifestPublisherMixin.publish_infra_manifest_atomic(cfg, tiles_hash, "brussels", "INFRA_TEST_PEAK")
        im_doc = json.loads(im_p.read_text(encoding="utf-8"))
        assert im_doc["schema_version"] == "infra_v3" and im_doc["active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
        assert im_doc["tiles_hash"] == tiles_hash and im_doc["gtfs_bundle_hash"] == bundle_hash
        assert Path(im_doc["active_artifacts"]["valhalla_profile_cache"]).resolve() == ci_peak["profile_cache_dir"].resolve()

        active_stages = ["ingest_overture_transit", "build_wide_feature_table_res12"]
        with patch("tools.build_transit_baseline.TransitBaselineTool.check_valhalla_multimodal_health", return_value={"ok": True}):
            res_ok = verify_infra_preflight(cfg, active_stages)
            assert res_ok["active_gtfs_profile"] == "benelux_fr_de__gtfs_peak" and res_ok["gtfs_bundle_hash"] == bundle_hash

            # 3) Active GTFS profile drift (manifest=benelux_fr_de__gtfs_peak vs config=benelux_fr_de__gtfs_offpeak)
            cfg_off = dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_offpeak"})
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GEN-DAT-01\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg_off, active_stages)

            # 4) gtfs_bundle_hash drift in infra_manifest.json & transit_baseline_manifest.json
            im_p.write_text(json.dumps(dict(im_doc, gtfs_bundle_hash="0000000000000000")), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, active_stages)
            im_p.write_text(json.dumps(im_doc), encoding="utf-8")
            tb_man_p.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": "0000000000000000", "files": {}}), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\]"):
                verify_infra_preflight(cfg, active_stages)
            tb_man_p.write_text(tb_man_ok, encoding="utf-8")

            # 5) Missing / drifted profile_cache_manifest.json & desynced valhalla_profile_cache
            ci_peak["profile_manifest_path"].unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, active_stages)
            ci_peak["profile_manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "profile_id": "benelux_fr_de__gtfs_offpeak", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bundle_hash, "transit_reference_date": ci_peak["transit_reference_date"], "transit_reference_time": ci_peak["transit_reference_time"]}), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, active_stages)
            ci_peak["profile_manifest_path"].write_text(pm_peak_ok, encoding="utf-8")
            ci_off = resolve_valhalla_cache_paths(cfg_off)
            bad_arts = dict(im_doc["active_artifacts"], valhalla_profile_cache=ci_off["profile_cache_dir"].as_posix())
            im_p.write_text(json.dumps(dict(im_doc, active_artifacts=bad_arts)), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, active_stages)

            # 6) Hermetic isolation between benelux_fr_de__gtfs_peak & benelux_fr_de__gtfs_offpeak sharing the same tiles_hash
            assert ci_off["tiles_hash"] == tiles_hash and ci_off["profile_cache_dir"] != ci_peak["profile_cache_dir"]
            ci_off["profile_cache_dir"].mkdir(parents=True, exist_ok=True)
            ci_off["profile_manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "profile_id": "benelux_fr_de__gtfs_offpeak", "tiles_hash": tiles_hash, "gtfs_bundle_hash": bundle_hash, "transit_reference_date": ci_off["transit_reference_date"], "transit_reference_time": ci_off["transit_reference_time"], "tables": {}}), encoding="utf-8")
            InfraManifestPublisherMixin.publish_infra_manifest_atomic(cfg_off, tiles_hash, "uccle_churchill", "INFRA_TEST_OFFPEAK")
            im_off = json.loads(im_p.read_text(encoding="utf-8"))
            assert im_off["active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"
            assert im_off["isochrones_coverage_tois"] == ["uccle_churchill"]
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg_off, **{"global.active_toi": "uccle_churchill"}), active_stages)

        # 7) Stage 00 standalone fallback via infra_manifest.json rejects gtfs_bundle_hash drift Fail-Fast
        st_base = self.tmp_path / "stage00_drift_sb"
        st_tb_root = st_base / "data" / "infra" / "transit_baseline"
        drift_dir = st_tb_root / "0000000000000000"
        drift_dir.mkdir(parents=True, exist_ok=True)
        drift_im = st_base / "data" / "infra" / "manifests" / "infra_manifest.json"
        drift_im.parent.mkdir(parents=True, exist_ok=True)
        drift_im.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": "0000000000000000", "active_artifacts": {"transit_baseline": drift_dir.as_posix()}}), encoding="utf-8")
        st_run = st_base / "data" / "runs" / "ISO_DRIFT_TEST"
        st_run.mkdir(parents=True, exist_ok=True)
        cfg_st = dict(cfg, **{"global.transit_baseline_dir": "data/infra/transit_baseline", "global.infra_manifest_path": drift_im.as_posix()})
        with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\]"):
            IngestOvertureTransitExecutor(cfg_st, st_run, "ingest_overture_transit", {}).execute()

        # 8) Geometric TOI inclusion & 100% enabled GTFS operator exhaustiveness (country-agnostic)
        expected_13 = {"De Lijn", "Mobiliteit_LU", "SNCB", "STIB", "TEC", "SNCF_OpenData", "Grand_Est", "Ilevia", "DKBUS", "STIBUS", "Transvilles", "OVapi_NL", "DELFI_DE"}
        assert resolve_expected_gtfs_operators(prod_cfg) == expected_13
        for ok_toi in ("brussels", "luxembourg", "arlon_luxembourg", "eupen_aachen", "lille_mouscron_crossborder", "aachen_eupen_crossborder", "benelux_border_corridor"):
            assert check_toi_profile_geometry_inclusion(prod_cfg, toi_slug=ok_toi, profile_id="benelux_fr_de__gtfs_peak")["ok"] is True
        for out_toi in ("luxembourg", "arlon_luxembourg"):
            g_out = check_toi_profile_geometry_inclusion(prod_cfg, toi_slug=out_toi, profile_id="weekday_peak_0800")
            assert g_out["ok"] is False and "central_hub_outside_profile_polygon" in g_out["failures"]
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\].*geometric coverage gap"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": out_toi, "global.active_gtfs_profile": "weekday_peak_0800"}), active_stages)
        g_cor = check_toi_profile_geometry_inclusion(prod_cfg, toi_slug="benelux_border_corridor", profile_id="weekday_peak_0800")
        assert g_cor["ok"] is False and "toi_halo_exceeds_profile_polygon_bounds" in g_cor["failures"]
        g_dl = check_toi_profile_geometry_inclusion(dict(prod_cfg, **{"global.overture_datalake_bbox": [4.3, 50.8, 4.4, 50.9]}), toi_slug="brussels", profile_id="benelux_fr_de__gtfs_peak")
        assert g_dl["ok"] is False and "toi_halo_exceeds_datalake_bbox" in g_dl["failures"]
        tmp_prof_csv = self.tmp_path / "gtfs_profiles_be_only.csv"
        tmp_prof_csv.write_text(Path("config/csv/gtfs_profiles_cfg.csv").read_text(encoding="utf-8").replace(",be_national,false,", ",be_national,true,"), encoding="utf-8")
        tmp_poly_csv = self.tmp_path / "gtfs_polys_be_only.csv"
        tmp_poly_csv.write_text(Path("config/csv/gtfs_prune_polygons_cfg.csv").read_text(encoding="utf-8").replace(",false,", ",true,"), encoding="utf-8")
        cfg_dir = dict(prod_cfg, **{"global.gtfs_profiles_cfg_csv": tmp_prof_csv.as_posix(), "global.gtfs_prune_polygons_cfg_csv": tmp_poly_csv.as_posix(), "global.active_countries": ["*", "BE", "LU"], "global.active_gtfs_profile": "weekday_peak_0800"})
        assert resolve_active_gtfs_profile(cfg_dir)["profile_id"] == "weekday_peak_0800"
        tb_man_p.write_text(tb_man_ok, encoding="utf-8")
        assert resolve_compiled_artifact_operators(cfg, im_doc, cache_info=ci_peak) is None
        tb_man_p.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": bundle_hash, "operators_resolved": [], "files": {}}), encoding="utf-8")
        assert resolve_compiled_artifact_operators(cfg, im_doc, cache_info=ci_peak) == set()
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\].*compiled_artifact"):
            verify_toi_infra_coverage(cfg, manifest=im_doc, cache_info=ci_peak)
        be_ops = [{"operator_name": op} for op in ("STIB", "TEC", "De Lijn", "SNCB")]
        tb_man_p.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": bundle_hash, "operators_resolved": be_ops, "files": {}}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\].*Mobiliteit_LU"):
            verify_toi_infra_coverage(cfg, manifest=im_doc, cache_info=ci_peak)
        tb_man_p.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": bundle_hash, "operators_resolved": [{"operator_name": op} for op in sorted(expected_13)], "files": {}}), encoding="utf-8")
        for toi_ok in ("brussels", "arlon_luxembourg", "luxembourg", "eupen_aachen", "antwerp_port", "westhoek_rural"):
            res_ok_op = verify_toi_infra_coverage(dict(cfg, **{"global.active_toi": toi_ok}), manifest=im_doc, cache_info=ci_peak)
            assert res_ok_op["geometry_ok"] is True and set(res_ok_op["compiled_operators"]) == expected_13
