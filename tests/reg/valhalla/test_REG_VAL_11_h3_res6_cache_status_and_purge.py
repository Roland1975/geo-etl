# tests/reg/valhalla/test_REG_VAL_11_h3_res6_cache_status_and_purge.py

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
from typing import Any, Dict, Iterator, List
from unittest.mock import patch
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_infra_locks import infra_swap_lock, valhalla_cache_write_lock
from core.utils.utils_execution import (
    compute_required_h3_res6, format_h3_res6_partition_filename, list_h3_res6_partitions, prune_valhalla_cache, resolve_valhalla_cache_paths,
)
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import TransitBaselineTool


class TestRegVal11H3Res6CacheStatusAndPurge(BaseValhallaTest):
    """[REG-VAL-11] & [GLOBAL-ARC-52] Validates H3 Res 6 cache status, selective purge, artifact checks, revisions & Makefile CLI."""

    def test_REG_VAL_11_h3_res6_cache_status_and_purge(self) -> None:
        prod_cfg = load_config(apply_override=False)
        sb = self.tmp_path / "h3_cache_admin_sb"
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"MOCK_OSM_PBF_CACHE_ADMIN_" * 64)
        (sb / "in/gtfs").mkdir(parents=True, exist_ok=True)
        cfg: Dict[str, Any] = dict(prod_cfg)
        cfg.update({
            "global.valhalla_osm_pbf_path": pbf_p.as_posix(), "global.gtfs_root_dir": (sb / "in/gtfs").as_posix(),
            "global.valhalla_tiles_base_dir": (sb / "infra/valhalla_tiles").as_posix(), "global.valhalla_cache_dir": (sb / "infra/valhalla_cache").as_posix(),
            "global.infra_manifest_path": (sb / "infra/manifests/infra_manifest.json").as_posix(),
            "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak", "global.active_toi": "uccle_churchill",
        })

        e11_pq = self.given_parquet("t_e11", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": "626707369213034495::BIGINT", "target_res11": "626707369213034496::BIGINT", "mode": "'pedestrian'", "tt_sec": "120.0::DOUBLE", "dist_m": "150.0::DOUBLE"}], filename="e11.parquet")
        m9_pq = self.given_parquet("t_m9", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), [{"origin_res9": "617700169958293503::BIGINT", "target_res9": "617700169958293504::BIGINT", "mode": "'auto'", "tt_sec": "300.0::DOUBLE", "dist_m": "2500.0::DOUBLE"}], filename="m9.parquet")
        pr9_pq = self.given_parquet(
            "t_pr9", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(),
            [{"parent_res9": "617700169958293503::BIGINT", "transit_tt_sec": "420.0::DOUBLE", "auto_tt_sec": "310.0::DOUBLE", "is_reachable": "true::BOOLEAN", "probe_status": "'OK'", "transit_date": "'2026-10-13'"}],
            filename="pr9.parquet",
        )
        iso_pq = self.given_parquet(
            "t_iso", ParquetContractValidator.get_valhalla_isochrones_res9_contract(),
            [{"origin_h3": "617700169958293503::BIGINT", "origin_res": "9::SMALLINT", "target_res9": "617700169958293503::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}],
            filename="iso.parquet",
        )

        ci_peak = resolve_valhalla_cache_paths(cfg)
        ci_off = resolve_valhalla_cache_paths(dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_offpeak"}))
        th, bh, cache_dir = str(ci_peak["tiles_hash"]), str(ci_peak["gtfs_bundle_hash"]), Path(ci_peak["cache_dir"])
        req_uccle = compute_required_h3_res6(cfg["global.toi_uccle_churchill"])
        req_bxl = compute_required_h3_res6(cfg["global.toi_brussels"])
        t0, t_rest = req_uccle[0], req_uccle[1:]

        for d in (Path(ci_peak["edges_res11_dir"]), Path(ci_peak["macro_edges_res9_dir"]), Path(ci_peak["transit_probes_res9_dir"]), Path(ci_peak["isochrones_res9_dir"]), Path(ci_off["isochrones_res9_dir"])):
            d.mkdir(parents=True, exist_ok=True)
        for t in req_uccle:
            (Path(ci_peak["edges_res11_dir"]) / format_h3_res6_partition_filename(t, "edges_res11", th)).write_bytes(e11_pq.read_bytes())
            (Path(ci_peak["macro_edges_res9_dir"]) / format_h3_res6_partition_filename(t, "macro_edges_res9", th)).write_bytes(m9_pq.read_bytes())
            (Path(ci_peak["transit_probes_res9_dir"]) / format_h3_res6_partition_filename(t, "transit_probes_res9", bh)).write_bytes(pr9_pq.read_bytes())
            (Path(ci_peak["isochrones_res9_dir"]) / format_h3_res6_partition_filename(t, "isochrones_res9", bh)).write_bytes(iso_pq.read_bytes())
        (Path(ci_off["isochrones_res9_dir"]) / format_h3_res6_partition_filename(t0, "isochrones_res9", bh)).write_bytes(iso_pq.read_bytes())

        peak_tiles_meta: Dict[str, Any] = {t0: {"status": "complete", "covered_tois": ["uccle_churchill", "brussels"]}}
        for tr in t_rest:
            peak_tiles_meta[tr] = {"status": "partial", "covered_tois": ["brussels"]}
        (cache_dir / "cache_manifest.json").write_text(json.dumps({
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v2", "tiles_hash": th, "graph_fingerprint": th, "gtfs_bundle_hash": bh,
            "tables": {"edges_res11_cache": {"partitions_count": len(req_uccle), "rows": len(req_uccle)}, "macro_edges_res9_cache": {"partitions_count": len(req_uccle), "rows": len(req_uccle)}},
            "profiles": {"benelux_fr_de__gtfs_peak": {}, "benelux_fr_de__gtfs_offpeak": {}},
        }), encoding="utf-8")
        (Path(ci_peak["profile_manifest_path"])).write_text(json.dumps({
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v2", "profile_id": "benelux_fr_de__gtfs_peak", "tiles_hash": th, "gtfs_bundle_hash": bh,
            "tables": {
                "transit_probes_res9_cache": {"partitions_count": len(req_uccle), "rows": len(req_uccle)},
                "valhalla_isochrones_res9": {"partitions_count": len(req_uccle), "rows": len(req_uccle), "tiles": peak_tiles_meta},
            },
        }), encoding="utf-8")
        (Path(ci_off["profile_manifest_path"])).write_text(json.dumps({
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v2", "profile_id": "benelux_fr_de__gtfs_offpeak", "tiles_hash": th, "gtfs_bundle_hash": bh,
            "tables": {"valhalla_isochrones_res9": {"partitions_count": 1, "rows": 1, "tiles": {t0: {"status": "partial", "covered_tois": ["uccle_churchill"]}}}},
        }), encoding="utf-8")
        im_p = Path(cfg["global.infra_manifest_path"])
        im_p.parent.mkdir(parents=True, exist_ok=True)
        (im_p.parent / "profiles").mkdir(parents=True, exist_ok=True)
        im_doc = {"schema_version": "infra_v3", "active_gtfs_profile": "benelux_fr_de__gtfs_peak", "tiles_hash": th, "gtfs_bundle_hash": bh, "cache_layout": "h3_res6_v2", "isochrones_covered_h3_res6_count": len(req_uccle), "isochrones_complete_h3_res6_count": 1, "isochrones_coverage_tois": ["uccle_churchill"]}
        im_p.write_text(json.dumps(im_doc), encoding="utf-8")
        (im_p.parent / "profiles" / "benelux_fr_de__gtfs_peak.json").write_text(json.dumps(im_doc), encoding="utf-8")

        # 1) render_infra_cache_status multi-profiles & TOIs
        st_peak_u = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill")
        assert st_peak_u["cache_layout"] in ("h3_res6_v1", "h3_res6_v2") and st_peak_u["profile_id"] == "benelux_fr_de__gtfs_peak"
        assert st_peak_u["tables"]["edges_res11_cache"]["partitions"] == len(req_uccle) and st_peak_u["tables"]["edges_res11_cache"]["rows"] == len(req_uccle)
        assert st_peak_u["tables"]["valhalla_isochrones_res9"]["complete"] == 1 and st_peak_u["tables"]["valhalla_isochrones_res9"]["partial"] == len(t_rest)
        assert st_peak_u["covered_tiles_count"] == len(req_uccle) and st_peak_u["missing_tiles"] == []
        assert set(st_peak_u["profiles"]) == {"benelux_fr_de__gtfs_offpeak", "benelux_fr_de__gtfs_peak"}
        st_off_bxl = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_offpeak", toi_name="brussels")
        assert st_off_bxl["covered_tiles_count"] == 0 and len(st_off_bxl["missing_tiles"]) == len(req_bxl)
        st_ring2 = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="brussels_ring2_res6")
        assert st_ring2["toi"] == "brussels_ring2_res6" and st_ring2["required_tiles_count"] > len(req_bxl) and st_ring2["covered_tiles_count"] == 1 and len(st_ring2["missing_tiles"]) == st_ring2["required_tiles_count"] - 1
        with pytest.raises(KeyError, match=r"REG-VAL-11.*Unknown TOI"):
            TransitBaselineTool.render_infra_cache_status(cfg, toi_name="unknown_toi_xyz")

        # 2) verify_profile_cache_artifacts: partitioned ZSTD, offshore 0-row tolerance, monolithic fallback & Fail-Fast guards
        v_part = TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "benelux_fr_de__gtfs_peak", expected_tiles_hash=th, expected_bundle_hash=bh)
        assert v_part["layout"] in ("h3_res6_v1", "h3_res6_v2") and v_part["partitions_count"] == len(req_uccle) and v_part["total_rows"] == len(req_uccle)
        t0_p, pm_pk = list_h3_res6_partitions(Path(ci_peak["isochrones_res9_dir"]))[t0], Path(ci_peak["profile_manifest_path"]); pm_orig = pm_pk.read_text(encoding="utf-8")
        t0_p.write_bytes(self.given_parquet("mock_empty_offshore", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), [], filename="offshore_empty.parquet", compression="ZSTD").read_bytes()); pm_off = json.loads(pm_orig); pm_off["tables"]["valhalla_isochrones_res9"]["tiles"][t0] = {"status": "complete", "rows": 0}; pm_pk.write_text(json.dumps(pm_off), encoding="utf-8")
        assert TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "benelux_fr_de__gtfs_peak", th, bh)["total_rows"] == len(req_uccle) - 1
        pm_off["tables"]["valhalla_isochrones_res9"]["tiles"][t0] = {"status": "complete", "rows": 5}; pm_pk.write_text(json.dumps(pm_off), encoding="utf-8")
        with pytest.raises(ValueError, match=r"Empty isochrones"): TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "benelux_fr_de__gtfs_peak", th, bh)
        t0_p.write_bytes(iso_pq.read_bytes()); pm_pk.write_text(pm_orig, encoding="utf-8")
        mono_prof = Path(ci_peak["profile_cache_dir"]).parent / f"mono_tmp__{bh}"
        mono_prof.mkdir(parents=True, exist_ok=True)
        (mono_prof / "profile_cache_manifest.json").write_text(json.dumps({"profile_id": "mono_tmp", "tiles_hash": th, "gtfs_bundle_hash": bh}), encoding="utf-8")
        (mono_prof / "valhalla_isochrones_res9.parquet").write_bytes(iso_pq.read_bytes())
        assert TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "mono_tmp", th, bh)["layout"] == "monolithic"
        with pytest.raises(FileNotFoundError, match=r"Missing target artifact"): TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "absent_prof")
        with pytest.raises(ValueError, match=r"Invalid profile_cache_manifest"): TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "mono_tmp", expected_tiles_hash="badhash")
        pq.write_table(pq.read_table(iso_pq.as_posix()), (mono_prof / "valhalla_isochrones_res9.parquet").as_posix(), compression="snappy")
        with pytest.raises(ValueError, match=r"Non-ZSTD"): TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "mono_tmp", th, bh)
        pq.write_table(pq.read_table(iso_pq.as_posix()).slice(0, 0), (mono_prof / "valhalla_isochrones_res9.parquet").as_posix(), compression="zstd")
        with pytest.raises(ValueError, match=r"Empty isochrones"): TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "mono_tmp", th, bh)
        (mono_prof / "valhalla_isochrones_res9.parquet").unlink()
        with pytest.raises(FileNotFoundError, match=r"Missing target artifact"): TransitBaselineTool.verify_profile_cache_artifacts(cache_dir, "mono_tmp", th, bh)

        # 3) inspect_cache_revisions: descending sort, layout detection, CORRUPT resilience & limit
        revs_dir = im_p.parent / "revisions"
        revs_dir.mkdir(parents=True, exist_ok=True)
        (revs_dir / "REV_20261001T000001_p1_h1.json").write_text(json.dumps({"revision_id": "REV_20261001T000001_p1_h1", "active_gtfs_profile": "weekday_peak_0800", "tiles_hash": th}), encoding="utf-8")
        (revs_dir / "REV_20261002T000002_p1_h1.json").write_text("{corrupt", encoding="utf-8")
        (revs_dir / "REV_20261003T000003_p1_h1.json").write_text(json.dumps({"revision_id": "REV_20261003T000003_p1_h1", "cache_layout": "h3_res6_v2", "isochrones_covered_h3_res6_count": 5, "isochrones_complete_h3_res6_count": 4}), encoding="utf-8")
        revs = TransitBaselineTool.inspect_cache_revisions(cfg, limit=2)
        assert [r["revision_id"] for r in revs] == ["REV_20261003T000003_p1_h1", "REV_20261002T000002_p1_h1"]
        assert revs[0]["cache_layout"] in ("h3_res6_v1", "h3_res6_v2") and revs[0]["isochrones_covered_h3_res6_count"] == 5 and revs[1]["cache_layout"] == "CORRUPT"
        assert TransitBaselineTool.inspect_cache_revisions(cfg, limit=10)[2]["cache_layout"] == "monolithic"

        # 4) purge_infra_cache_selective: Fail-Fast, dry_run, lock ordering, tile/table/profile purge
        with pytest.raises(ValueError, match=r"REG-VAL-11.*at least one filter"):
            TransitBaselineTool.purge_infra_cache_selective(cfg)
        with pytest.raises(ValueError, match=r"REG-VAL-11.*Invalid H3 Res 6"):
            TransitBaselineTool.purge_infra_cache_selective(cfg, h3_res6_list=["not_a_hex"])
        with pytest.raises(ValueError, match=r"REG-VAL-11.*Unknown cache table"):
            TransitBaselineTool.purge_infra_cache_selective(cfg, table_name="bogus_table")

        dry_res = TransitBaselineTool.purge_infra_cache_selective(cfg, h3_res6_list=[t0], dry_run=True)
        assert dry_res["dry_run"] is True and dry_res["removed_count"] == 5 and dry_res["manifests_updated"] == []
        assert t0 in list_h3_res6_partitions(Path(ci_peak["isochrones_res9_dir"]))

        lock_order: List[str] = []

        @contextmanager
        def _trace_swap(lp: Path, exclusive: bool = True, timeout_sec: float = 0.0) -> Iterator[Path]:
            lock_order.append("swap")
            with infra_swap_lock(lp, exclusive=exclusive, timeout_sec=timeout_sec) as p:
                yield p

        @contextmanager
        def _trace_cache(cd: Path, timeout_sec: float = 0.0) -> Iterator[Path]:
            lock_order.append("cache")
            with valhalla_cache_write_lock(cd, timeout_sec=timeout_sec) as p:
                yield p

        with patch("tools.mixins.build_transit_baseline.mixin_infra_cache_purge.infra_swap_lock", side_effect=_trace_swap), \
             patch("tools.mixins.build_transit_baseline.mixin_infra_cache_purge.valhalla_cache_write_lock", side_effect=_trace_cache):
            p_tile = TransitBaselineTool.purge_infra_cache_selective(cfg, h3_res6_list=[t0], profile_id="benelux_fr_de__gtfs_peak")
        assert lock_order == ["swap", "cache"] and p_tile["removed_count"] == 2
        peak_iso_parts = list_h3_res6_partitions(Path(ci_peak["isochrones_res9_dir"]))
        assert t0 not in peak_iso_parts and t_rest[0] in peak_iso_parts
        assert t0 in list_h3_res6_partitions(Path(ci_off["isochrones_res9_dir"]))
        pm_after = json.loads(Path(ci_peak["profile_manifest_path"]).read_text(encoding="utf-8"))
        assert sorted(pm_after["tables"]["valhalla_isochrones_res9"]["tiles"].keys()) == sorted(t_rest)
        im_after = json.loads(im_p.read_text(encoding="utf-8"))
        assert im_after["isochrones_covered_h3_res6_count"] == len(t_rest) and im_after["isochrones_complete_h3_res6_count"] == 0 and im_after["isochrones_coverage_tois"] == []

        p_tbl = TransitBaselineTool.purge_infra_cache_selective(cfg, table_name="edges_res11_cache")
        assert p_tbl["removed_count"] == len(req_uccle) and list(Path(ci_peak["edges_res11_dir"]).glob("*.parquet")) == []
        assert len(list(Path(ci_peak["macro_edges_res9_dir"]).glob("*.parquet"))) == len(req_uccle)
        p_prof = TransitBaselineTool.purge_infra_cache_selective(cfg, profile_id="benelux_fr_de__gtfs_offpeak")
        assert p_prof["removed_count"] >= 2 and not Path(ci_off["profile_cache_dir"]).exists()
        assert Path(ci_peak["profile_cache_dir"]).is_dir()
        assert "benelux_fr_de__gtfs_offpeak" not in json.loads((cache_dir / "cache_manifest.json").read_text(encoding="utf-8"))["profiles"]

        # 5) Makefile CLI surface & safe boolean guards (make -n)
        repo_root = Path(__file__).resolve().parents[3]
        out_st = subprocess.run(["make", "-n", "infra-cache-status", "profile=benelux_fr_de__gtfs_peak", "toi=brussels"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--infra-cache-status" in out_st and "benelux_fr_de__gtfs_peak" in out_st and "brussels" in out_st
        out_pg = subprocess.run(["make", "-n", "infra-cache-purge", f"h3_res6={t0}", "table=edges_res11_cache", "dry_run=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--infra-cache-purge" in out_pg and f"--h3-res6 \\\"{t0}\\\"" in out_pg and "--dry-run" in out_pg
        out_guard = subprocess.run(["make", "-n", "infra-cache-purge", "dry_run=0", "all=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--dry-run" not in out_guard and "--all" not in out_guard

        # 6) Multi-bundle coexistence in prune_valhalla_cache (datalake + be_lu_crossborder protected, orphan purged)
        (sb / "in/osm/luxembourg.osm.pbf").write_bytes(b"MOCK_LUX_PBF_COEXIST_" * 64)
        cb_osm, cb_prof = sb / "cb_osm.csv", sb / "cb_prof.csv"
        cb_osm.write_text(Path("config/csv/osm_sources_cfg.csv").read_text(encoding="utf-8").replace(",be_lu_crossborder,BE,belgium.osm.pbf,europe/belgium,1,false,", ",be_lu_crossborder,BE,belgium.osm.pbf,europe/belgium,1,true,").replace(",be_lu_crossborder,LU,luxembourg.osm.pbf,europe/luxembourg,2,false,", ",be_lu_crossborder,LU,luxembourg.osm.pbf,europe/luxembourg,2,true,"), encoding="utf-8")
        cb_prof.write_text(Path("config/csv/gtfs_profiles_cfg.csv").read_text(encoding="utf-8").replace("be_crossborder_peak_0800,*,2026-11-24,08:00,BE_CROSSBORDER_HALO,2,20250101,20301231,ALL_DAY,be_lu_crossborder,false,", "be_crossborder_peak_0800,*,2026-11-24,08:00,BE_CROSSBORDER_HALO,2,20250101,20301231,ALL_DAY,be_lu_crossborder,true,"), encoding="utf-8")
        ci_cb = resolve_valhalla_cache_paths(dict(cfg, **{"global.osm_sources_cfg_csv": cb_osm.as_posix(), "global.gtfs_profiles_cfg_csv": cb_prof.as_posix(), "global.active_osm_bundle": "be_lu_crossborder", "global.active_gtfs_profile": "be_crossborder_peak_0800", "global.active_countries": ["*", "BE", "LU"]}))
        th_cb = str(ci_cb["tiles_hash"])
        assert th_cb != th
        Path(ci_cb["cache_dir"]).mkdir(parents=True, exist_ok=True)
        (im_p.parent / "profiles" / "be_crossborder_peak_0800.json").write_text(json.dumps({"tiles_hash": th_cb, "osm_bundle_id": "be_lu_crossborder", "active_artifacts": {"valhalla_cache": Path(ci_cb["cache_dir"]).as_posix()}}), encoding="utf-8")
        orphan_dir = Path(cfg["global.valhalla_cache_dir"]) / "deadbeefdeadbeef"
        orphan_dir.mkdir(parents=True, exist_ok=True)
        prune_res = prune_valhalla_cache(cfg, prune_all=False)
        assert {cache_dir.name, Path(ci_cb["cache_dir"]).name}.issubset(set(prune_res["kept"])) and {th, th_cb}.issubset(set(prune_res["protected_fingerprints"])) and "deadbeefdeadbeef" in prune_res["removed"] and not orphan_dir.exists()
