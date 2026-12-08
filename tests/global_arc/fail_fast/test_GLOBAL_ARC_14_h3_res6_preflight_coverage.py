# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_h3_res6_preflight_coverage.py

import json
import os
from typing import Any, Dict, List
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pytest

from core.mixins.infra_build_isochrones_res9.mixin_infra_manifest_publisher import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_preflight_guard import verify_infra_preflight
from core.utils.execution.exec_valhalla_isochrone_mask import resolve_isochrones_res9_mask_info
from core.utils.utils_execution import (
    compute_required_h3_res6, compute_toi_required_h3_res6, format_h3_res6_partition_filename,
    list_h3_res6_partitions, resolve_valhalla_cache_paths,
)
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import TransitBaselineTool


class TestGlobalArc14H3Res6PreflightCoverage(BaseValhallaTest):
    """[GLOBAL-ARC-14], [GLOBAL-ARC-43] & [REG-VAL-12] Exact H3 Res 6 set preflight, O(1) ZSTD & partitioned consumers."""

    def test_GLOBAL_ARC_14_h3_res6_preflight_and_partitioned_consumers(self) -> None:
        infra_root = self.tmp_path / "data" / "infra"
        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.infra_manifest_path": (infra_root / "manifests" / "infra_manifest.json").as_posix(),
            "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
            "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(),
            "global.gtfs_patched_base_dir": (infra_root / "gtfs_patched").as_posix(),
            "global.active_toi": "brussels",
            "route_valhalla_sparse_res11.use_isochrones_prefilter": True,
            "build_wide_feature_table_res12.use_isochrones_res9_mask": True,
        })
        ci = resolve_valhalla_cache_paths(cfg)
        tiles_hash, bundle_hash, prof_id = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"])
        ref_date, ref_time = str(ci["transit_reference_date"]), str(ci["transit_reference_time"])

        tiles_dir = infra_root / "valhalla_tiles" / tiles_hash
        tiles_dir.mkdir(parents=True, exist_ok=True)
        (tiles_dir / "valhalla_tiles_manifest.json").write_text(
            json.dumps({"schema_version": "infra_v3", "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": bundle_hash}),
            encoding="utf-8",
        )
        os.symlink(tiles_hash, infra_root / "valhalla_tiles" / "active")
        ci["profile_cache_dir"].mkdir(parents=True, exist_ok=True)
        ci["manifest_path"].write_text(
            json.dumps({"schema_version": "infra_v3", "tiles_hash": tiles_hash, "graph_fingerprint": tiles_hash, "gtfs_bundle_hash": bundle_hash, "tables": {}}),
            encoding="utf-8",
        )

        # Build valid ZSTD sample partition & SNAPPY sample partition via ContractMockBuilder [GLOBAL-ARC-28]
        c9_bxl = int(h3_int.latlng_to_cell(50.812, 4.355, 9))
        c8_bxl = int(h3_int.cell_to_parent(c9_bxl, 8))
        c6_bxl = f"{h3_int.cell_to_parent(c9_bxl, 6):x}"
        iso_contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        zstd_src = self.given_parquet(
            "mock_h3p_zstd", iso_contract,
            [{"origin_h3": f"{c9_bxl}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_bxl}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}],
            filename="h3p_zstd.parquet", compression="ZSTD",
        )
        snappy_src = self.given_parquet(
            "mock_h3p_snappy", iso_contract,
            [{"origin_h3": f"{c9_bxl}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_bxl}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}],
            filename="h3p_snappy.parquet", compression="SNAPPY",
        )
        empty_src = self.given_parquet("mock_h3p_empty", iso_contract, [], filename="h3p_empty.parquet", compression="ZSTD")
        zstd_bytes = zstd_src.read_bytes()

        # 1) Publish infra manifest with 28 complete Brussels tiles + stale 'namur' in previous manifest -> real derivation purges 'namur'
        bxl_tiles = compute_required_h3_res6(cfg["global.toi_brussels"])
        ucc_tiles = compute_required_h3_res6(cfg["global.toi_uccle_churchill"])
        assert len(bxl_tiles) == 28 and len(ucc_tiles) == 3
        iso_dir = ci["isochrones_res9_dir"]
        iso_dir.mkdir(parents=True, exist_ok=True)
        tiles_meta: Dict[str, Any] = {}
        for t_hex in bxl_tiles:
            (iso_dir / format_h3_res6_partition_filename(t_hex, "isochrones_res9", bundle_hash)).write_bytes(zstd_bytes)
            tiles_meta[t_hex] = {"status": "complete", "covered_tois": ["brussels"]}
        pm_base: Dict[str, Any] = {
            "schema_version": "infra_v3", "cache_layout": str(ci["cache_layout"]), "profile_id": prof_id,
            "tiles_hash": tiles_hash, "gtfs_bundle_hash": bundle_hash,
            "transit_reference_date": ref_date, "transit_reference_time": ref_time,
            "tables": {"valhalla_isochrones_res9": {"tiles": tiles_meta}},
        }
        ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
        im_p = InfraManifestPublisherMixin.publish_infra_manifest_atomic(cfg, tiles_hash, "namur", "INFRA_SEED")
        im_doc = json.loads(im_p.read_text(encoding="utf-8"))
        assert im_doc["cache_layout"] == str(ci["cache_layout"]) and im_doc["cache_layout"] in ("h3_res6_v1", "h3_res6_v2")
        assert im_doc["isochrones_covered_h3_res6_count"] == 28 and im_doc["isochrones_complete_h3_res6_count"] == 28
        assert "brussels" in im_doc["isochrones_coverage_tois"] and "namur" not in im_doc["isochrones_coverage_tois"]

        active_stages = ["build_wide_feature_table_res12"]
        with patch("tools.build_transit_baseline.TransitBaselineTool.check_valhalla_multimodal_health", return_value={"ok": True}):
            assert verify_infra_preflight(cfg, active_stages)["isochrones_checked"] is True
            assert verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)["isochrones_checked"] is True

            # 2) Missing tile on disk -> FileNotFoundError with remediation hint
            miss_p = list_h3_res6_partitions(iso_dir)[bxl_tiles[0]]
            miss_p.unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\].*make infra-activate stages=\"40-45\""):
                verify_infra_preflight(cfg, active_stages)
            miss_p.write_bytes(zstd_bytes)

            # 3) Partial tile covering active_toi (brussels >= uccle_churchill) -> PASS; non-covering partial -> RuntimeError
            tiles_meta[ucc_tiles[0]] = {"status": "partial", "covered_tois": ["brussels"]}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            assert verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)["isochrones_checked"] is True
            tiles_meta[ucc_tiles[0]] = {"status": "partial", "covered_tois": ["uccle_churchill"]}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(cfg, active_stages)
            tiles_meta[ucc_tiles[0]] = {"status": "complete", "covered_tois": ["brussels"]}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")

            # 4) O(1) physical partition controls: empty (0 rows), offshore tolerance, corrupted, SNAPPY (non-ZSTD)
            probe_p = list_h3_res6_partitions(iso_dir)[ucc_tiles[0]]
            probe_p.write_bytes(empty_src.read_bytes())
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)
            tiles_meta[ucc_tiles[0]] = {"status": "complete", "rows": 0}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            assert verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)["isochrones_checked"] is True
            tiles_meta[ucc_tiles[0]] = {"status": "complete", "rows": 42}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)
            disk_ucc = list_h3_res6_partitions(iso_dir)
            for t_u in ucc_tiles:
                disk_ucc[t_u].write_bytes(empty_src.read_bytes())
                tiles_meta[t_u] = {"status": "complete", "rows": 0}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)
            for t_u in ucc_tiles:
                disk_ucc[t_u].write_bytes(zstd_bytes)
                tiles_meta[t_u] = {"status": "complete", "covered_tois": ["brussels"]}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            probe_p.write_bytes(b"corrupted_parquet_payload")
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)
            probe_p.write_bytes(snappy_src.read_bytes())
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-43\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "uccle_churchill"}), active_stages)
            probe_p.write_bytes(zstd_bytes)

            # 5) Proven border edge cases: namur (21 tiles) & hainaut (448 tiles) — missing single border tile rejected Fail-Fast
            namur_tiles: List[str] = compute_required_h3_res6(cfg["global.toi_namur"])
            hainaut_tiles: List[str] = compute_required_h3_res6(cfg["global.toi_hainaut"])
            assert len(namur_tiles) == 21 and len(hainaut_tiles) == 448
            for t_hex in namur_tiles[:-1]:
                (iso_dir / format_h3_res6_partition_filename(t_hex, "isochrones_res9", bundle_hash)).write_bytes(zstd_bytes)
                tiles_meta[t_hex] = {"status": "complete", "covered_tois": ["namur"]}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "namur"}), active_stages)
            (iso_dir / format_h3_res6_partition_filename(namur_tiles[-1], "isochrones_res9", bundle_hash)).write_bytes(zstd_bytes)
            tiles_meta[namur_tiles[-1]] = {"status": "complete", "covered_tois": ["namur"]}
            ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
            assert verify_infra_preflight(dict(cfg, **{"global.active_toi": "namur"}), active_stages)["isochrones_checked"] is True
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "hainaut"}), active_stages)

        # 6) Consumer pushdown (Stage 35 / Stage 52): hive_partitioning=false, scoped to touched_h3_res6 only, no legacy fallback when partitioned
        self.given_table(
            "mock_h3p_orig", ParquetContractValidator().get_contract("ov_origins_res11"),
            [{"origin_res11": int(h3_int.cell_to_center_child(c9_bxl, 11)), "h3_res9": c9_bxl, "h3_res8": c8_bxl}],
        )
        iso_expr, mode_map = resolve_isochrones_res9_mask_info(self.db, cfg, ("pedestrian",), "mock_h3p_orig", "h3_res9", "h3_res8")
        assert iso_expr is not None and "hive_partitioning=false" in iso_expr
        expected_bxl_fn = format_h3_res6_partition_filename(c6_bxl, "isochrones_res9", bundle_hash)
        assert expected_bxl_fn in iso_expr and iso_expr.count(".parquet") == 1
        assert mode_map == {"pedestrian": 9}

        for p in list_h3_res6_partitions(iso_dir).values():
            p.unlink()
        ci["isochrones_res9_path"].write_bytes(zstd_bytes)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
            resolve_isochrones_res9_mask_info(self.db, cfg, ("pedestrian",), "mock_h3p_orig", "h3_res9", "h3_res8")
        ci["isochrones_res9_path"].unlink()

        # 7) Profile polygon clip (belgium 2237 vs 2347 raw), halo_buffer_km=15.0 (arlon_luxembourg 129 vs 36 core) & disjoint Fail-Fast
        assert len(compute_required_h3_res6(cfg["global.toi_belgium"])) == 2347
        assert len(compute_toi_required_h3_res6(cfg, toi_slug="belgium")) == 2237
        with pytest.raises(FileNotFoundError, match=r"/2237 H3 Res 6"):
            verify_infra_preflight(dict(cfg, **{"global.active_toi": "belgium"}), active_stages)
        assert TransitBaselineTool.render_infra_cache_status(cfg, toi_name="belgium")["required_tiles_count"] == 2237
        with pytest.raises(FileNotFoundError, match=r"129/129 H3 Res 6"):
            verify_infra_preflight(dict(cfg, **{"global.active_toi": "arlon_luxembourg", "global.halo_buffer_km": 0.0}), active_stages)
        assert TransitBaselineTool.render_infra_cache_status(cfg, toi_name="arlon_luxembourg")["required_tiles_count"] == 129
        arlon_core = compute_required_h3_res6(cfg["global.toi_arlon_luxembourg"])
        assert len(arlon_core) == 36
        arlon_meta: Dict[str, Any] = {}
        for t_hex in arlon_core:
            (iso_dir / format_h3_res6_partition_filename(t_hex, "isochrones_res9", bundle_hash)).write_bytes(zstd_bytes)
            arlon_meta[t_hex] = {"status": "complete", "covered_tois": ["arlon_luxembourg"]}
        pm_base["tables"]["valhalla_isochrones_res9"]["tiles"] = arlon_meta
        ci["profile_manifest_path"].write_text(json.dumps(pm_base), encoding="utf-8")
        im_arlon = InfraManifestPublisherMixin.publish_infra_manifest_atomic(cfg, tiles_hash, "arlon_luxembourg", "INFRA_ARLON")
        assert "arlon_luxembourg" not in json.loads(im_arlon.read_text(encoding="utf-8"))["isochrones_coverage_tois"]
        with pytest.raises(ValueError, match=r"\[REG-VAL-11\].*\[GLOBAL-ARC-14\].*disjoint"):
            TransitBaselineTool.render_infra_cache_status(
                dict(cfg, **{"global.toi_far_disjoint": [10.0, 45.0, 10.2, 45.2]}), toi_name="far_disjoint",
            )
