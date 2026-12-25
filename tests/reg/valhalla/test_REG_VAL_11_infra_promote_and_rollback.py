# tests/reg/valhalla/test_REG_VAL_11_infra_promote_and_rollback.py

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict
from unittest.mock import patch
import pyarrow.parquet as pq
import pytest

from core.mixins.infra_build_isochrones_res9.mixin_infra_manifest_publisher import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_dag_spec
from core.utils.utils_execution import (
    compute_required_h3_res6, format_h3_res6_partition_filename, format_h3_res6_v3_partition_filename,
    resolve_valhalla_cache_paths, resolve_valhalla_v3_cache_paths, write_valhalla_v3_manifests_atomic,
)
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import TransitBaselineTool
from tools.toggle_aliases import generate_override_file, parse_aliases


class TestRegVal11InfraPromoteAndRollback(BaseValhallaTest):
    """[REG-VAL-11] & [GLOBAL-ARC-52] Validates append-only revisions, zero-downtime promote, O(1) rollback & CLI profile override."""

    def test_REG_VAL_11_infra_promote_rollback_revisions_and_cli_profile(self) -> None:
        prod_cfg = self.get_prod_config()
        sb = self.tmp_path / "infra_rev_sb"
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"MOCK_OSM_PBF_PROMOTE_TEST_" * 64)
        (sb / "in/gtfs").mkdir(parents=True, exist_ok=True)
        cfg: Dict[str, Any] = dict(prod_cfg)
        sb_prof = sb / "gtfs_profiles_cfg.csv"
        sb_prof.write_text(Path(str(prod_cfg["global.gtfs_profiles_cfg_csv"]).strip('"')).read_text(encoding="utf-8").replace("weekend_sat_1100,BE,2026-10-17,11:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,false", "weekend_sat_1100,BE,2026-10-17,11:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,benelux_fr_de__osm,true"), encoding="utf-8")
        cfg.update({
            "global.gtfs_profiles_cfg_csv": sb_prof.as_posix(), "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "in/gtfs").as_posix(), "global.gtfs_patched_base_dir": (sb / "infra/gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (sb / "infra/transit_baseline").as_posix(), "global.valhalla_tiles_base_dir": (sb / "infra/valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (sb / "infra/valhalla_cache").as_posix(), "global.infra_manifest_path": (sb / "infra/manifests/infra_manifest.json").as_posix(),
            "global.active_toi": "brussels", "infra_swap_and_healthcheck.skip_docker_recreate": False,
            "infra_swap_and_healthcheck.health_wait_max_sec": 0, "infra_swap_and_healthcheck.health_retry_interval_sec": 1,
        })

        stop_pq = self.given_parquet("t_stop_p", ParquetContractValidator.get_transit_stop_baseline_contract(), [{"id": "'stib_1'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.84)'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER", "bbox": "{'xmin': 4.35, 'ymin': 50.84, 'xmax': 4.35, 'ymax': 50.84}", "update_time": "'2026-10-13T08:00:00'", "misc": "{'operator': 'STIB', 'name': 'Gare', 'stop_code': '101', 'route_type': 'stop_metro', 'route_types': ['stop_metro']::VARCHAR[]}"}], filename="stop_base.parquet")
        route_pq = self.given_parquet("t_route_p", ParquetContractValidator.get_transit_route_baseline_contract(), [{"id": "'stib_r1'", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(4.35 50.84, 4.36 50.85)'))", "theme": "'transit'", "type": "'route'", "version": "1::INTEGER", "bbox": "{'xmin': 4.35, 'ymin': 50.84, 'xmax': 4.36, 'ymax': 50.85}", "update_time": "'2026-10-13T08:00:00'", "misc": "{'operator': 'STIB', 'route_short_name': '1', 'route_long_name': 'L1', 'route_type': 'route_metro'}"}], filename="route_base.parquet")
        iso_pq = self.given_parquet("t_iso_p", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), [{"origin_h3": "617700169958293503::BIGINT", "origin_res": "9::SMALLINT", "target_res9": "617700169958293503::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}], filename="iso_base.parquet")
        pyr_pq = self.given_parquet("t_pyr_p", ParquetContractValidator().get_contract("valhalla_isochrones_pyramid"), [{"origin_h3": "617700169958293503::BIGINT", "origin_res": "9::SMALLINT", "target_h3": "617700169958293503::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": "5::SMALLINT"}], filename="pyr_base.parquet")

        # 1) Append-only revisions & profile snapshots for peak, offpeak (same tiles_hash) and weekend (distinct tiles_hash)
        tiles_base, tb_base, im_path = Path(cfg["global.valhalla_tiles_base_dir"]), Path(cfg["global.transit_baseline_dir"]), Path(cfg["global.infra_manifest_path"])
        ci_by_prof: Dict[str, Dict[str, Any]] = {}
        hashes_by_prof: Dict[str, Dict[str, str]] = {}
        revs_by_prof: Dict[str, str] = {}
        for prof_id in ("benelux_fr_de__gtfs_peak", "benelux_fr_de__gtfs_offpeak", "weekend_sat_1100"):
            pcfg = dict(cfg, **{"global.active_gtfs_profile": prof_id})
            ci = resolve_valhalla_cache_paths(pcfg)
            th, bh = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"])
            ci_by_prof[prof_id], hashes_by_prof[prof_id] = ci, {"tiles": th, "bundle": bh}
            for d in (tiles_base / th, tb_base / bh, ci["profile_cache_dir"]): d.mkdir(parents=True, exist_ok=True)
            (tiles_base / th / "valhalla_tiles.tar").write_bytes(b"TAR_" + th.encode("ascii")); (tiles_base / th / "valhalla.json").write_text('{"mjolnir":{}}\n', encoding="utf-8")
            (tiles_base / th / "valhalla_tiles_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": th, "graph_hash": th}), encoding="utf-8")
            (tb_base / bh / "transit_baseline_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": bh}), encoding="utf-8")
            (tb_base / bh / "transit_stop_baseline.parquet").write_bytes(stop_pq.read_bytes()); (tb_base / bh / "transit_route_baseline.parquet").write_bytes(route_pq.read_bytes())
            ci["manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": th, "graph_fingerprint": th, "gtfs_bundle_hash": bh}), encoding="utf-8")
            ci["isochrones_res9_path"].write_bytes(iso_pq.read_bytes()); ci["profile_manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "profile_id": prof_id, "tiles_hash": th, "gtfs_bundle_hash": bh}), encoding="utf-8")
            InfraManifestPublisherMixin.publish_infra_manifest_atomic(pcfg, th, "brussels", f"INFRA_TEST_{prof_id}")
            revs_by_prof[prof_id] = json.loads(im_path.read_text(encoding="utf-8"))["revision_id"]

        assert hashes_by_prof["benelux_fr_de__gtfs_peak"]["tiles"] == hashes_by_prof["benelux_fr_de__gtfs_offpeak"]["tiles"]
        assert hashes_by_prof["benelux_fr_de__gtfs_peak"]["tiles"] != hashes_by_prof["weekend_sat_1100"]["tiles"]
        rev_peak, rev_off, rev_wknd = revs_by_prof["benelux_fr_de__gtfs_peak"], revs_by_prof["benelux_fr_de__gtfs_offpeak"], revs_by_prof["weekend_sat_1100"]
        assert len({rev_peak, rev_off, rev_wknd}) == 3
        revs_dir, profs_dir = im_path.parent / "revisions", im_path.parent / "profiles"
        assert json.loads((revs_dir / f"{rev_peak}.json").read_text(encoding="utf-8"))["previous_revision_id"] is None
        assert json.loads((revs_dir / f"{rev_off}.json").read_text(encoding="utf-8"))["previous_revision_id"] == rev_peak
        assert json.loads((revs_dir / f"{rev_wknd}.json").read_text(encoding="utf-8"))["previous_revision_id"] == rev_off
        for pid in ("benelux_fr_de__gtfs_peak", "benelux_fr_de__gtfs_offpeak", "weekend_sat_1100"):
            assert (profs_dir / f"{pid}.json").is_file()

        # Re-anchor active pointer & symlink to benelux_fr_de__gtfs_peak before promote/rollback scenarios
        active_link = tiles_base / "active"
        os.symlink(hashes_by_prof["benelux_fr_de__gtfs_peak"]["tiles"], active_link)
        im_path.write_text((revs_dir / f"{rev_peak}.json").read_text(encoding="utf-8"), encoding="utf-8")

        # 2) Intra-day promote (same tiles_hash): 0 Docker recreate, healthcheck polled with target profile
        hc_ok = {"prereqs_ok": True, "endpoints": {"http://valhalla:8002": {"istransit": True, "multimodal_time_s": 310.0}}}
        with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.run_docker_compose_recreate") as m_recreate, \
             patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", return_value=hc_ok) as m_hc:
            res_intra = TransitBaselineTool.promote_infra_profile(cfg, "benelux_fr_de__gtfs_offpeak", skip_docker_recreate=False)
            assert m_recreate.call_count == 0 and res_intra["docker_recreated"] is False
            assert m_hc.call_args.args[0]["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"
            assert res_intra["previous_revision_id"] == rev_peak and (revs_dir / f"{res_intra['revision_id']}.json").is_file()
            assert json.loads(im_path.read_text(encoding="utf-8"))["active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"

            # 3) Inter-day promote (different tiles_hash): atomic swap + 1 Docker recreate
            res_inter = TransitBaselineTool.promote_infra_profile(cfg, "weekend_sat_1100", skip_docker_recreate=False)
            assert m_recreate.call_count == 1 and res_inter["docker_recreated"] is True
            assert os.readlink(active_link) == hashes_by_prof["weekend_sat_1100"]["tiles"]
            assert res_inter["previous_revision_id"] == res_intra["revision_id"]

            # 4) O(1) rollback without arg (back to offpeak -> different tiles_hash -> recreate), then explicit rollback to rev_peak (same tiles_hash -> 0 recreate)
            rb_auto = TransitBaselineTool.rollback_infra_revision(cfg, skip_docker_recreate=False)
            assert rb_auto["action"] == "rollback" and rb_auto["rolled_back_to_revision"] == res_intra["revision_id"]
            assert rb_auto["profile_id"] == "benelux_fr_de__gtfs_offpeak" and m_recreate.call_count == 2
            assert os.readlink(active_link) == hashes_by_prof["benelux_fr_de__gtfs_offpeak"]["tiles"]

            rb_exp = TransitBaselineTool.rollback_infra_revision(cfg, revision_id=rev_peak, skip_docker_recreate=False)
            assert rb_exp["action"] == "rollback" and rb_exp["rolled_back_to_revision"] == rev_peak
            assert rb_exp["profile_id"] == "benelux_fr_de__gtfs_peak" and rb_exp["docker_recreated"] is False and m_recreate.call_count == 2

        # 4b) Auto-rollback on healthcheck failure (docker_recreated=True) & run_infra_check transit_baseline_manifest guards
        before_rb_manifest, before_rb_link = im_path.read_text(encoding="utf-8"), os.readlink(active_link)
        with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.run_docker_compose_recreate") as m_rb_recreate, \
             patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", side_effect=RuntimeError("[REG-VAL-06] unhealthy")):
            with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\].*Promote failed"):
                TransitBaselineTool.promote_infra_profile(cfg, "weekend_sat_1100", skip_docker_recreate=False)
            assert m_rb_recreate.call_count == 2 and os.readlink(active_link) == before_rb_link and im_path.read_text(encoding="utf-8") == before_rb_manifest

        peak_bh = hashes_by_prof["benelux_fr_de__gtfs_peak"]["bundle"]
        pcfg_peak = dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_peak"})
        tb_man_peak = tb_base / peak_bh / "transit_baseline_manifest.json"
        tb_man_valid = tb_man_peak.read_text(encoding="utf-8")
        tb_man_peak.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": "deadbeef00000000"}), encoding="utf-8")
        with pytest.raises(RuntimeError, match=r"transit_baseline_manifest gtfs_bundle_hash"):
            TransitBaselineTool.run_infra_check(pcfg_peak)
        tb_man_peak.write_text("{bad json", encoding="utf-8")
        with pytest.raises(RuntimeError, match=r"Invalid transit_baseline_manifest\.json"):
            TransitBaselineTool.run_infra_check(pcfg_peak)
        tb_man_peak.write_text(tb_man_valid, encoding="utf-8")

        # 5) Fail-Fast guards: missing physical artifact, disabled profile, rollback without previous_revision_id
        wknd_iso = ci_by_prof["weekend_sat_1100"]["isochrones_res9_path"]
        wknd_iso.unlink()
        before_manifest = im_path.read_text(encoding="utf-8")
        before_link = os.readlink(active_link)
        with pytest.raises(FileNotFoundError, match=r"Missing target artifact"):
            TransitBaselineTool.promote_infra_profile(cfg, "weekend_sat_1100", skip_docker_recreate=True)
        assert im_path.read_text(encoding="utf-8") == before_manifest and os.readlink(active_link) == before_link
        with pytest.raises(ValueError, match=r"REG-GEN-DAT-01"):
            TransitBaselineTool.promote_infra_profile(cfg, "weekday_peak_0800", skip_docker_recreate=True)
        im_path.write_text((revs_dir / f"{rev_peak}.json").read_text(encoding="utf-8"), encoding="utf-8")
        with pytest.raises(ValueError, match=r"no previous_revision_id"):
            TransitBaselineTool.rollback_infra_revision(cfg, skip_docker_recreate=True)

        # 5b) H3 Res 6 partitioned profile verification in run_infra_check & promote_infra_profile (+ empty / non-ZSTD Fail-Fast)
        off_ci = ci_by_prof["benelux_fr_de__gtfs_offpeak"]
        off_ci["isochrones_res9_path"].unlink()
        off_ci["isochrones_res9_dir"].mkdir(parents=True, exist_ok=True)
        part_p = off_ci["isochrones_res9_dir"] / format_h3_res6_partition_filename(compute_required_h3_res6(cfg["global.toi_uccle_churchill"])[0], "isochrones_res9", str(off_ci["gtfs_bundle_hash"]))
        part_p.write_bytes(iso_pq.read_bytes())
        with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", return_value=hc_ok), patch.object(TransitBaselineTool, "check_valhalla_multimodal_health", return_value=hc_ok):
            assert TransitBaselineTool.promote_infra_profile(cfg, "benelux_fr_de__gtfs_offpeak", skip_docker_recreate=True)["profile_id"] == "benelux_fr_de__gtfs_offpeak"
            assert TransitBaselineTool.run_infra_check(dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_offpeak"}))["profile_id"] == "benelux_fr_de__gtfs_offpeak"
        for bad_tbl, comp, err_re in ((pq.read_table(iso_pq.as_posix()), "snappy", r"Non-ZSTD"), (pq.read_table(iso_pq.as_posix()).slice(0, 0), "zstd", r"Empty isochrones")):
            pq.write_table(bad_tbl, part_p.as_posix(), compression=comp)
            with pytest.raises(ValueError, match=err_re):
                TransitBaselineTool.promote_infra_profile(cfg, "benelux_fr_de__gtfs_offpeak", skip_docker_recreate=True)

        # 5c) v3-only (0 legacy v2 dir on disk) run_infra_check() & promote_infra_profile() preserving valhalla_v3_*
        v3p = resolve_valhalla_v3_cache_paths(pcfg_peak)
        t_hex0 = compute_required_h3_res6(cfg["global.toi_uccle_churchill"])[0]
        Path(v3p["shared_isochrones_dir"]).mkdir(parents=True, exist_ok=True); Path(v3p["transit_isochrones_dir"]).mkdir(parents=True, exist_ok=True)
        sh_f = Path(v3p["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t_hex0, "isochrones_shared", str(v3p["osm_graph_hash"]))
        tr_f = Path(v3p["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t_hex0, "isochrones_transit", str(v3p["gtfs_bundle_hash"]))
        sh_f.write_bytes(pyr_pq.read_bytes()); tr_f.write_bytes(pyr_pq.read_bytes())
        write_valhalla_v3_manifests_atomic(v3p, {"shared_isochrones": {"tiles": {t_hex0: {"status": "complete", "rows": 1, "size_bytes": sh_f.stat().st_size}}}, "transit_isochrones": {"tiles": {t_hex0: {"status": "complete", "rows": 1, "size_bytes": tr_f.stat().st_size}}}})
        v3_base_doc = dict(json.loads((profs_dir / "benelux_fr_de__gtfs_peak.json").read_text(encoding="utf-8")), cache_layout="h3_res6_v3", v3_cache_layout="h3_res6_v3", osm_graph_hash=str(v3p["osm_graph_hash"]))
        v3_base_doc["active_artifacts"] = dict(v3_base_doc["active_artifacts"], valhalla_v3_cache=Path(v3p["cache_dir"]).as_posix(), valhalla_v3_profile_cache=Path(v3p["profile_cache_dir"]).as_posix())
        (profs_dir / "benelux_fr_de__gtfs_peak.json").write_text(json.dumps(v3_base_doc), encoding="utf-8"); im_path.write_text(json.dumps(v3_base_doc), encoding="utf-8")
        shutil.rmtree(ci_by_prof["benelux_fr_de__gtfs_peak"]["cache_dir"])
        with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", return_value=hc_ok), patch.object(TransitBaselineTool, "check_valhalla_multimodal_health", return_value=hc_ok) as m_chk:
            chk_on = TransitBaselineTool.run_infra_check(pcfg_peak)
            assert chk_on["profile_id"] == "benelux_fr_de__gtfs_peak" and chk_on["offline"] is False and m_chk.call_args.kwargs.get("check_http") is True
            res_v3 = TransitBaselineTool.promote_infra_profile(pcfg_peak, "benelux_fr_de__gtfs_peak", skip_docker_recreate=True)
        with patch("requests.Session.post", side_effect=AssertionError("HTTP forbidden")):
            chk_off = TransitBaselineTool.run_infra_check(pcfg_peak, offline=True)
            assert chk_off["offline"] is True and chk_off["osm_graph_hash"] == str(v3p["osm_graph_hash"]) and chk_off["health"] == {"prereqs_ok": True, "endpoints": {}}
            TransitBaselineTool(config=pcfg_peak).execute(infra_check=True, offline=True)
        for out_p in (im_path, profs_dir / "benelux_fr_de__gtfs_peak.json", revs_dir / f"{res_v3['revision_id']}.json"):
            arts = json.loads(out_p.read_text(encoding="utf-8"))["active_artifacts"]
            assert arts["valhalla_v3_cache"] == Path(v3p["cache_dir"]).as_posix() and arts["valhalla_v3_profile_cache"] == Path(v3p["profile_cache_dir"]).as_posix()

        # 5d) infra_0_30_run_id pinning: legacy omission, 3-manifest cascade fallback, explicit preservation & rollback
        prof_p = profs_dir / "benelux_fr_de__gtfs_peak.json"
        for out_p in (im_path, prof_p, revs_dir / f"{res_v3['revision_id']}.json", revs_dir / f"{rb_exp['revision_id']}.json"):
            assert "infra_0_30_run_id" not in json.loads(out_p.read_text(encoding="utf-8"))
        peak_th, gp_base = hashes_by_prof["benelux_fr_de__gtfs_peak"]["tiles"], Path(cfg["global.gtfs_patched_base_dir"])
        vt_m, tb_m, gp_m = tiles_base / peak_th / "valhalla_tiles_manifest.json", tb_base / peak_bh / "transit_baseline_manifest.json", gp_base / peak_bh / "gtfs_patched_manifest.json"
        gp_m.parent.mkdir(parents=True, exist_ok=True)
        with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", return_value=hc_ok):
            for vt_rid, tb_rid, gp_rid, exp_rid in (
                ("", "", "", None),
                ("", "", "INFRA_030_GP", "INFRA_030_GP"),
                ("", "INFRA_030_TB", "INFRA_030_GP", "INFRA_030_TB"),
                ("INFRA_030_VT", "INFRA_030_TB", "INFRA_030_GP", "INFRA_030_VT"),
            ):
                prof_p.write_text(json.dumps(dict(json.loads(prof_p.read_text(encoding="utf-8")), infra_0_30_run_id="")), encoding="utf-8")
                vt_m.write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": peak_th, "graph_hash": peak_th, **({"producer_run_id": vt_rid} if vt_rid else {})}), encoding="utf-8")
                tb_m.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": peak_bh, **({"producer_run_id": tb_rid} if tb_rid else {})}), encoding="utf-8")
                gp_m.write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": peak_bh, **({"producer_run_id": gp_rid} if gp_rid else {})}), encoding="utf-8")
                r_p = TransitBaselineTool.promote_infra_profile(pcfg_peak, "benelux_fr_de__gtfs_peak", skip_docker_recreate=True)
                for out_p in (im_path, prof_p, revs_dir / f"{r_p['revision_id']}.json"):
                    doc_out = json.loads(out_p.read_text(encoding="utf-8"))
                    if exp_rid is None: assert "infra_0_30_run_id" not in doc_out
                    else: assert doc_out["infra_0_30_run_id"] == exp_rid
            prof_p.write_text(json.dumps(dict(json.loads(prof_p.read_text(encoding="utf-8")), infra_0_30_run_id="INFRA_030_EXPLICIT")), encoding="utf-8")
            r_keep = TransitBaselineTool.promote_infra_profile(pcfg_peak, "benelux_fr_de__gtfs_peak", skip_docker_recreate=True)
            r_rb = TransitBaselineTool.rollback_infra_revision(pcfg_peak, revision_id=r_keep["revision_id"], skip_docker_recreate=True)
            for out_p in (im_path, prof_p, revs_dir / f"{r_keep['revision_id']}.json", revs_dir / f"{r_rb['revision_id']}.json"):
                assert json.loads(out_p.read_text(encoding="utf-8"))["infra_0_30_run_id"] == "INFRA_030_EXPLICIT"

        # 6) CLI gtfs_profile_override (ISO + INFRA + Fail-Fast) & Makefile dry-run surface
        iso_spec, infra_spec, ov_dir = get_dag_spec(prod_cfg, "iso"), get_dag_spec(prod_cfg, "infra"), sb / "override"
        with patch("tools.mixins.toggle_aliases.mixin_cli_actions.load_config", return_value=dict(cfg)):
            ov_iso = generate_override_file(parse_aliases("0", iso_spec["execution_order"]), iso_spec["execution_order"], override_dir=ov_dir, toi_override="brussels", dataset_override="brussels", gtfs_profile_override="benelux_fr_de__gtfs_offpeak", dag_name="iso")
            assert 'active_gtfs_profile = "benelux_fr_de__gtfs_offpeak"' in ov_iso.read_text(encoding="utf-8")
            ov_inf = generate_override_file(parse_aliases("0", infra_spec["execution_order"]), infra_spec["execution_order"], override_dir=ov_dir, toi_override="brussels", gtfs_profile_override="weekend_sat_1100", dag_name="infra")
            assert 'active_gtfs_profile = "weekend_sat_1100"' in ov_inf.read_text(encoding="utf-8")
            ov_cb = generate_override_file(parse_aliases("0", infra_spec["execution_order"]), infra_spec["execution_order"], override_dir=ov_dir, toi_override="arlon_luxembourg", gtfs_profile_override="benelux_fr_de__gtfs_offpeak", dag_name="infra")
            assert 'active_gtfs_profile = "benelux_fr_de__gtfs_offpeak"' in ov_cb.read_text(encoding="utf-8")
            with pytest.raises(KeyError, match=r"REG-GEN-DAT-01"):
                generate_override_file(parse_aliases("0", infra_spec["execution_order"]), infra_spec["execution_order"], override_dir=ov_dir, toi_override="brussels", gtfs_profile_override="nonexistent_prof", dag_name="infra")

        repo_root = Path(__file__).resolve().parents[3]
        for mk_cmd, needle in (
            (["make", "-n", "activate", "aliases=0", "toi=brussels", "profile=benelux_fr_de__gtfs_offpeak"], '--gtfs-profile \\"benelux_fr_de__gtfs_offpeak\\"'),
            (["make", "-n", "infra-activate", "aliases=0", "toi=brussels", "profile=benelux_fr_de__gtfs_offpeak"], '--gtfs-profile \\"benelux_fr_de__gtfs_offpeak\\"'),
            (["make", "-n", "infra-check", "offline=1"], "--infra-check --offline"),
            (["make", "-n", "infra-promote", "profile=benelux_fr_de__gtfs_offpeak"], "--infra-promote"),
            (["make", "-n", "infra-rollback"], "--infra-rollback"),
            (["make", "-n", "infra-rollback", f"rev={rev_peak}"], f'--infra-rollback "{rev_peak}"'),
        ):
            out = subprocess.run(mk_cmd, cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            assert needle in out, f"Expected '{needle}' in {mk_cmd} output: {out}"
        assert "--offline" not in subprocess.run(["make", "-n", "infra-check", "offline=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
