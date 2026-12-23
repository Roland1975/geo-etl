# tests/reg/valhalla/test_REG_VAL_12_pyramid_cell_children_and_sentinels.py

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import pytest
import shapely.geometry

from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.logic_infra_build_transit_isochrones import InfraBuildTransitIsochronesProcessor
from core.mixins.infra_build_isochrones_res9.mixin_iso_origins import IsoOriginsMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_isochrone_mask import resolve_isochrones_res9_mask_info
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from tests.base_test import BaseValhallaTest
from tools.build_valhalla_isochrones import ValhallaIsochronesTool, _polyfill_isochrone_chunk_worker


class TestRegVal12PyramidCellChildrenAndSentinels(BaseValhallaTest):
    """[REG-VAL-12], [REG-VAL-11], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validates 3-way polyfill fix, pyramid v3 engine, sentinel Complete=N/N & tier_map."""

    def test_REG_VAL_12_pyramid_cell_children_and_sentinels(self) -> None:
        # 1. 3-way polyfill worker fix (==, <, > without H3ResDomainError) in 5c & 6c pyramid schemas
        c11 = int(h3_int.latlng_to_cell(50.812, 4.355, 11))
        c10, c9, c8, c7 = (int(h3_int.cell_to_parent(c11, r)) for r in (10, 9, 8, 7))
        cases = ((10, 10, c10, {c10}, True), (9, 9, c9, {c9}, False), (8, 9, c8, {int(x) for x in h3_int.cell_to_children(c8, 9)}, True), (7, 8, c7, {int(x) for x in h3_int.cell_to_children(c7, 8)}, True), (10, 9, c10, {c9}, True), (10, 9, c10, {c9}, False))
        for idx, (o_r, t_r, o_cell, exp_tgts, is_pyr) in enumerate(cases):
            cp = self.tmp_path / f"w_{idx}_{o_r}_{t_r}_{int(is_pyr)}.parquet"
            n = _polyfill_isochrone_chunk_worker([], [o_cell], "pedestrian", o_r, t_r, 2, cp.as_posix(), 1000, pyramid_schema=is_pyr)
            assert n == len(exp_tgts)
            tbl = pq.read_table(cp.as_posix())
            if is_pyr:
                assert tbl.column_names == ["origin_h3", "origin_res", "target_h3", "target_res", "mode", "contour_min"]
                assert set(tbl.column("target_h3").to_pylist()) == exp_tgts and set(tbl.column("target_res").to_pylist()) == {t_r}
            else:
                assert tbl.column_names == ["origin_h3", "origin_res", "target_res9", "mode", "contour_min"]
                assert set(tbl.column("target_res9").to_pylist()) == exp_tgts

        # 2. IsoOriginsMixin: 11 v3 tiers without silent overwrite, mode & tier_id filtering, habitable vs maritime tile
        prod_cfg = self.get_prod_config()
        v3_profs = IsoOriginsMixin.resolve_active_isochrone_profiles(prod_cfg, scope="v3")
        assert len(v3_profs) == 11 and len({p["tier_id"] for p in v3_profs}) == 11
        assert [p["tier_id"] for p in IsoOriginsMixin.resolve_active_isochrone_profiles(prod_cfg, modes_override="pedestrian", scope="v3")] == ["pedestrian_r10", "pedestrian_r9"]
        assert [p["tier_id"] for p in IsoOriginsMixin.resolve_active_isochrone_profiles(prod_cfg, modes_override="pedestrian_r10,auto_r7", scope="v3")] == ["pedestrian_r10", "auto_r7"]
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            IsoOriginsMixin.resolve_active_isochrone_profiles(prod_cfg, modes_override="unknown_tier", scope="v3")

        hab_tile = f"{int(h3_int.cell_to_parent(c11, 6)):x}"
        sea_tile = f"{int(h3_int.latlng_to_cell(51.5, 2.5, 6)):x}"
        c12 = int(h3_int.latlng_to_cell(50.812, 4.355, 12))
        hab_pq = self.given_parquet(
            "ov_hab_v3", ParquetContractValidator().get_contract("ov_origins_res11"),
            [{"origin_res11": c11, "anchor_res12": c12, "h3_res10": c10, "h3_res9": c9, "h3_res8": c8, "h3_res7": c7, "h3_res6": int(h3_int.str_to_int(hab_tile)), "road_class": "'residential'"}],
            filename="ov_origins_res11.parquet",
        )
        miss_hab = IsoOriginsMixin.build_tile_missing_origins(hab_tile, v3_profs, habitable_origins_parquet=hab_pq, key_by_tier=True)
        miss_sea = IsoOriginsMixin.build_tile_missing_origins(sea_tile, v3_profs, habitable_origins_parquet=hab_pq, key_by_tier=True)
        assert len(miss_hab) == 11 and all(len(v) == 1 for v in miss_hab.values())
        assert len(miss_sea) == 11 and all(len(v) == 0 for v in miss_sea.values())

        # 3. E2E ValhallaIsochronesTool & Stage 40 pyramid v3: shared vs transit split, 0 HTTP sentinel, Complete=2/2, peak->offpeak 0 HTTP on shared, idempotent
        sb = self.tmp_path / "pyr_sb"
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True); pbf_p.write_bytes(b"PYR_V3_PBF_" * 64)
        csv_gprof = sb / "cfg/gtfs_profiles_cfg.csv"
        csv_gprof.parent.mkdir(parents=True, exist_ok=True)
        csv_osm = sb / "cfg/osm_sources_cfg.csv"
        csv_osm.write_text("osm_source_id,osm_bundle_id,country_iso2,pbf_filename,geofabrik_region,merge_order,enabled,contract_ref,code_entrypoint\nOSM_BE,be_national,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,NONE\n", encoding="utf-8")
        csv_gprof.write_text(
            "profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,osm_bundle_id,enabled,contract_ref,code_entrypoint\n"
            "be_peak,BE,2026-12-10,08:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n"
            "be_offpeak,BE,2026-12-10,14:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n",
            encoding="utf-8",
        )
        cfg: Dict[str, Any] = dict(prod_cfg)
        cfg.update({
            "global.output_base_dir": (sb / "runs").as_posix(), "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "in/gtfs").as_posix(), "global.gtfs_patched_base_dir": (sb / "infra/gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (sb / "infra/transit_baseline").as_posix(), "global.valhalla_tiles_base_dir": (sb / "infra/valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (sb / "infra/valhalla_cache").as_posix(), "global.infra_manifest_path": (sb / "infra/manifests/infra_manifest.json").as_posix(),
            "global.infra_maps_dir": "", "global.osm_sources_cfg_csv": csv_osm.as_posix(), "global.gtfs_profiles_cfg_csv": csv_gprof.as_posix(),
            "global.active_gtfs_profile": "be_peak", "global.active_osm_bundle": "be_national", "global.active_toi": "uccle_churchill",
            "global.valhalla_isochrone_http_workers": 2, "global.valhalla_isochrone_polyfill_workers": 1, "global.valhalla_isochrone_chunk_size": 4,
            "infra_build_isochrones_res9.force_rebuild_isochrones": False, "infra_build_isochrones_res9.prune_obsolete_cache": False, "infra_build_isochrones_res9.export_ascii_reports": True,
            "infra_build_transit_isochrones.force_rebuild_transit_isochrones": False, "infra_build_transit_isochrones.prune_obsolete_cache": False, "infra_build_transit_isochrones.export_ascii_reports": True,
        })
        (sb / "in/gtfs").mkdir(parents=True, exist_ok=True)
        http_calls: List[Tuple[str, float, float]] = []

        def _fake_post(url: str, json: Dict[str, Any], timeout: int = 30) -> MagicMock:  # noqa: A002
            loc = json["locations"][0]
            lon, lat, costing = float(loc["lon"]), float(loc["lat"]), str(json["costing"])
            http_calls.append((costing, lat, lon))
            scale = {"pedestrian": 0.0008, "bicycle": 0.0018, "multimodal": 0.0040, "auto": 0.0045}[costing]
            feats = [{"type": "Feature", "properties": {"contour": int(co["time"])}, "geometry": shapely.geometry.mapping(shapely.geometry.box(lon - scale * (i + 1), lat - scale * (i + 1), lon + scale * (i + 1), lat + scale * (i + 1)))} for i, co in enumerate(json["contours"])]
            return MagicMock(status_code=200, json=lambda f=feats: {"type": "FeatureCollection", "features": f})

        pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        lin_h = {"overture_origins_hash": "1111222233334444", "overture_targets_hash": "5555666677778888", "routing_cfg_hash": "9999aaaabbbbcccc"}
        pool_patch = "core.mixins.infra_build_isochrones_res9.mixin_iso_fetcher.ProcessPoolExecutor"
        _inproc_pool = lambda max_workers=1, **_kw: ThreadPoolExecutor(max_workers=max_workers)
        with patch("requests.Session.post", side_effect=_fake_post), patch(pool_patch, side_effect=_inproc_pool):
            res_pk = ValhallaIsochronesTool(config=cfg).execute(
                toi_override="uccle_churchill", h3_res6_override=[hab_tile, sea_tile], skip_health_check=True,
                config_override=cfg, cache_layout="h3_res6_v3", habitable_origins_parquet=hab_pq, lineage_hashes=lin_h,
            )
        assert res_pk["cache_layout"] == "h3_res6_v3" and res_pk["complete_n_of_n"] is True and res_pk["sentinel_tiles"] == [sea_tile]
        assert len(http_calls) == 11  # 9 shared + 2 profile on hab_tile ONLY; 0 HTTP on sea_tile!
        sh_parts, tr_parts = list_h3_res6_partitions(res_pk["shared_isochrones_dir"]), list_h3_res6_partitions(res_pk["transit_isochrones_dir"])
        assert set(sh_parts) == {hab_tile, sea_tile} and set(tr_parts) == {hab_tile, sea_tile}
        for p_f in list(sh_parts.values()) + list(tr_parts.values()):
            assert ParquetContractValidator.validate_file(self.db, p_f, pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]")
        assert pq.read_metadata(sh_parts[sea_tile].as_posix()).num_rows == 0 and pq.read_metadata(tr_parts[sea_tile].as_posix()).num_rows == 0
        sh_modes = {str(r[0]) for r in self.db.execute(f"SELECT DISTINCT mode FROM read_parquet('{sh_parts[hab_tile].as_posix()}')").fetchall()}
        tr_modes = {str(r[0]) for r in self.db.execute(f"SELECT DISTINCT mode FROM read_parquet('{tr_parts[hab_tile].as_posix()}')").fetchall()}
        assert sh_modes == {"auto", "bicycle", "pedestrian"} and tr_modes == {"transit"}

        vp_pk = resolve_valhalla_v3_cache_paths(cfg)
        m_doc = json.loads(Path(vp_pk["manifest_path"]).read_text(encoding="utf-8"))
        p_doc = json.loads(Path(vp_pk["profile_manifest_path"]).read_text(encoding="utf-8"))
        for tbl_doc in (m_doc["tables"]["shared_isochrones"], p_doc["tables"]["transit_isochrones"]):
            assert tbl_doc["complete_tiles_count"] == 2 and tbl_doc["total_tiles_count"] == 2 and tbl_doc["is_complete_n_of_n"] is True
            assert tbl_doc["tiles"][sea_tile]["status"] == "complete" and tbl_doc["tiles"][sea_tile]["rows"] == 0 and tbl_doc["tiles"][sea_tile]["sentinel"] is True

        # Partial tier override preserves sibling tiers of the same mode (pedestrian_r9 kept when rebuilding pedestrian_r10)
        http_calls.clear()
        with patch("requests.Session.post", side_effect=_fake_post), patch(pool_patch, side_effect=_inproc_pool):
            ValhallaIsochronesTool(config=cfg).execute(
                toi_override="uccle_churchill", modes_override="pedestrian_r10", h3_res6_override=[hab_tile],
                skip_health_check=True, config_override=cfg, cache_layout="h3_res6_v3", habitable_origins_parquet=hab_pq,
            )
        assert [c[0] for c in http_calls] == ["pedestrian"]
        ped_res_set = {int(r[0]) for r in self.db.execute(f"SELECT DISTINCT origin_res FROM read_parquet('{sh_parts[hab_tile].as_posix()}') WHERE mode = 'pedestrian'").fetchall()}
        assert ped_res_set == {9, 10}

        # Stage 40 (OSM-only 0 HTTP) -> Stage 45 (GTFS multimodal only) on peak -> offpeak, Fail-Fast legacy_v2 & lineage preserved
        cfg_off = dict(cfg, **{"global.active_gtfs_profile": "be_offpeak"})
        run_dir = sb / "runs/INFRA_20261205T200000_2026-11-18.0_uccle_churchill"
        out_stage = run_dir / get_stage_dir_name(cfg_off, "infra_build_isochrones_res9", dag_name="infra")
        out_tr = run_dir / get_stage_dir_name(cfg_off, "infra_build_transit_isochrones", dag_name="infra")
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            InfraBuildIsochronesRes9Processor(self.db, config=cfg_off).process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True, cache_layout="legacy_v2", habitable_origins_parquet=hab_pq)
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            InfraBuildTransitIsochronesProcessor(self.db, config=cfg_off).process_build_transit_isochrones(run_dir, out_tr, skip_health_check=True, cache_layout="legacy_v2", habitable_origins_parquet=hab_pq)
        with patch("core.logic_infra_build_isochrones_res9.compute_toi_required_h3_res6", return_value=[hab_tile, sea_tile]), \
                patch("core.logic_infra_build_transit_isochrones.compute_toi_required_h3_res6", return_value=[hab_tile, sea_tile]), \
                patch("requests.Session.post", side_effect=_fake_post), patch(pool_patch, side_effect=_inproc_pool):
            http_calls.clear()
            s40_off = InfraBuildIsochronesRes9Processor(self.db, config=cfg_off).process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True, habitable_origins_parquet=hab_pq, publish_manifest=False)
            assert s40_off["status"] == "skipped_idempotent" and s40_off["scope_filter"] == "shared" and len(s40_off["validated_partitions"]) == 2 and s40_off["computed_partitions"] == [] and len(http_calls) == 0
            s45_off = InfraBuildTransitIsochronesProcessor(self.db, config=cfg_off).process_build_transit_isochrones(run_dir, out_tr, skip_health_check=True, habitable_origins_parquet=hab_pq)
            assert s45_off["status"] == "rebuilt" and s45_off["scope_filter"] == "profile" and s45_off["cache_layout"] == "h3_res6_v3" and s45_off["complete_n_of_n"] is True
            assert s45_off["sentinel_tiles"] == [sea_tile] and len(s45_off["validated_partitions"]) == 2 and len(s45_off["computed_partitions"]) == 2 and [c[0] for c in http_calls] == ["multimodal", "multimodal"]
            im_p = Path(cfg_off["global.infra_manifest_path"])
            im_off = json.loads(im_p.read_text(encoding="utf-8"))
            assert im_off["cache_layout"] == "h3_res6_v3" and im_off["osm_graph_hash"] == vp_pk["osm_graph_hash"]
            assert im_off["v3_tables_complete"]["shared_isochrones"]["complete"] == 2 and im_off["v3_tables_complete"]["transit_isochrones"]["is_complete_n_of_n"] is True

            # Stage 50 lineage keys must survive standalone Stage 45 republish at constant tiles_hash+profile_id+osm_graph_hash
            ov_lin = {"overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", **lin_h}
            InfraBuildTransitIsochronesProcessor.publish_infra_manifest_atomic(
                config=cfg_off, graph_hash=str(vp_pk["tiles_hash"]), toi_name="uccle_churchill",
                run_id=run_dir.name, overture_lineage=ov_lin, v3_paths=resolve_valhalla_v3_cache_paths(cfg_off),
            )
            http_calls.clear()
            s45_skip = InfraBuildTransitIsochronesProcessor(self.db, config=cfg_off).process_build_transit_isochrones(run_dir, out_tr, skip_health_check=True, habitable_origins_parquet=hab_pq)
            assert s45_skip["status"] == "skipped_idempotent" and s45_skip["computed_partitions"] == [] and s45_skip["complete_n_of_n"] is True and len(http_calls) == 0
            im_after = json.loads(im_p.read_text(encoding="utf-8"))
            assert all(im_after[k] == v for k, v in ov_lin.items())

        # 4. resolve_isochrones_res9_mask_info(scope="v3", return_tier_map=True) & Fail-Fast under-coverage
        self.given_table(
            "orig_v3_ok", ParquetContractValidator().get_contract("ov_origins_res11"),
            [{"origin_res11": c11, "anchor_res12": c12, "h3_res10": c10, "h3_res9": c9, "h3_res8": c8, "h3_res7": c7, "h3_res6": int(h3_int.str_to_int(hab_tile))}],
        )
        iso_expr, tier_map = resolve_isochrones_res9_mask_info(
            self.db, cfg, ("pedestrian", "bicycle", "transit", "auto"), "orig_v3_ok", "h3_res9", "h3_res8", scope="v3", return_tier_map=True,
        )
        assert iso_expr is not None and "UNION ALL" in iso_expr
        assert tier_map[("pedestrian", 2)] == (10, 10) and tier_map[("pedestrian", 15)] == (9, 9)
        assert tier_map[("bicycle", 25)] == (8, 9) and tier_map[("transit", 30)] == (9, 9) and tier_map[("auto", 60)] == (7, 8)
        iso_expr2, finest_map = resolve_isochrones_res9_mask_info(
            self.db, cfg, ("pedestrian", "auto"), "orig_v3_ok", "h3_res9", "h3_res8", scope="v3", return_tier_map=False,
        )
        assert iso_expr2 is not None and finest_map == {"auto": 9, "pedestrian": 10}

        other_r9 = [int(x) for x in sorted(h3_int.cell_to_children(c8, 9)) if int(x) != c9][:2]
        self.given_table(
            "orig_v3_low", ParquetContractValidator().get_contract("ov_origins_res11"),
            [
                {"origin_res11": c11, "anchor_res12": c12, "h3_res10": c10, "h3_res9": c9, "h3_res8": c8, "h3_res7": c7, "h3_res6": int(h3_int.str_to_int(hab_tile))},
                {"origin_res11": int(h3_int.cell_to_children(other_r9[0], 11)[0]), "anchor_res12": c12, "h3_res10": int(h3_int.cell_to_children(other_r9[0], 10)[0]), "h3_res9": other_r9[0], "h3_res8": c8, "h3_res7": c7, "h3_res6": int(h3_int.str_to_int(hab_tile))},
                {"origin_res11": int(h3_int.cell_to_children(other_r9[1], 11)[0]), "anchor_res12": c12, "h3_res10": int(h3_int.cell_to_children(other_r9[1], 10)[0]), "h3_res9": other_r9[1], "h3_res8": c8, "h3_res7": c7, "h3_res6": int(h3_int.str_to_int(hab_tile))},
            ],
        )
        cfg_strict = dict(cfg, **{"global.valhalla_isochrone_min_coverage_ratio": 0.5})
        with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\].*1/3"):
            resolve_isochrones_res9_mask_info(self.db, cfg_strict, ("pedestrian",), "orig_v3_low", "h3_res9", "h3_res8", scope="v3", return_tier_map=True)
