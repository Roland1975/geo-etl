# tests/reg/valhalla/test_REG_VAL_12_h3_res6_incremental_isochrones.py

import json, threading, time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple
from unittest.mock import MagicMock, patch
import pytest, shapely.geometry

from config.settings import load_config
from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.execution import exec_batch_runner
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths, write_valhalla_cache_manifest
from core.utils.execution.exec_valhalla_h3_partitions import build_h3_res6_tile_origins, compute_required_h3_res6, list_h3_res6_partitions
from core.utils.execution.exec_valhalla_manifest_refs import format_h3_res6_partition_filename
from executors.exec_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Executor
from executors.exec_infra_build_transit_isochrones import InfraBuildTransitIsochronesExecutor
from tests.base_test import BaseValhallaTest
from tools.build_valhalla_isochrones import ValhallaIsochronesTool
from tools.mixins.build_valhalla_isochrones.mixin_iso_origins import IsoOriginsMixin


class TestRegVal12H3Res6IncrementalIsochrones(BaseValhallaTest):
    """[REG-VAL-12] & [REG-VAL-11] Incremental H3 Res 6 isochrones, TOI-lock removal & lossless partial->complete promotion."""

    def test_REG_VAL_12_h3_res6_incremental_isochrones(self) -> None:
        prod_cfg = load_config(apply_override=False)
        sb = self.tmp_path / "iso_inc_sb"
        cfg: Dict[str, Any] = dict(prod_cfg)
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True); pbf_p.write_bytes(b"MOCK_OSM_PBF_ISO_INC_" * 64)
        cfg.update({
            "global.output_base_dir": (sb / "data/runs").as_posix(), "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "in/gtfs").as_posix(), "global.gtfs_patched_base_dir": (sb / "infra/gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (sb / "infra/transit_baseline").as_posix(), "global.valhalla_tiles_base_dir": (sb / "infra/valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (sb / "infra/valhalla_cache").as_posix(), "global.infra_manifest_path": (sb / "infra/manifests/infra_manifest.json").as_posix(),
            "global.overture_base_dir": (sb / "overture").as_posix(), "infra_build_routing_pillars.enabled": False, "infra_build_transit_isochrones.enabled": False, "infra_build_transit_probes.enabled": False,
            "global.valhalla_isochrone_http_workers": 2, "global.valhalla_isochrone_polyfill_workers": 1, "global.valhalla_isochrone_chunk_size": 8,
            "infra_build_isochrones_res9.force_rebuild_isochrones": False, "infra_build_isochrones_res9.prune_obsolete_cache": False,
            "infra_build_isochrones_res9.export_ascii_reports": True, "infra_build_isochrones_res9.load_infra_swap_and_healthcheck_current_run": True,
            "infra_build_transit_isochrones.force_rebuild_transit_isochrones": False, "infra_build_transit_isochrones.prune_obsolete_cache": False, "infra_build_transit_isochrones.export_ascii_reports": True,
        })
        (sb / "in/gtfs").mkdir(parents=True, exist_ok=True)

        # (a) Canonical 49 Res 8 + 343 Res 9 origins & filtering of existing (mode, origin_h3) pairs
        uccle_tiles, uccle_commune_tiles, brussels_tiles = compute_required_h3_res6(cfg["global.toi_uccle_churchill"]), compute_required_h3_res6(cfg["global.toi_uccle_commune"]), compute_required_h3_res6(cfg["global.toi_brussels"])
        assert len(uccle_tiles) == 3 and len(uccle_commune_tiles) == 6 and len(brussels_tiles) == 28 and set(uccle_tiles).issubset(set(uccle_commune_tiles)) and set(uccle_commune_tiles).issubset(set(brussels_tiles))
        profs = IsoOriginsMixin.resolve_active_isochrone_profiles(cfg)
        full_missing = IsoOriginsMixin.build_tile_missing_origins(uccle_tiles[0], profs)
        assert len(full_missing["auto"]) == 49 and all(len(full_missing[m]) == 343 for m in ("pedestrian", "bicycle", "transit"))
        contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        seed_auto, seed_ped = full_missing["auto"][0][0], full_missing["pedestrian"][0][0]
        seed_tile_p = self.given_parquet(
            "mock_seed_partial", contract,
            [{"origin_h3": seed_auto, "origin_res": 8, "target_res9": seed_ped, "mode": "'auto'", "min_contour_min": 5}, {"origin_h3": seed_ped, "origin_res": 9, "target_res9": seed_ped, "mode": "'pedestrian'", "min_contour_min": 5}],
            filename="seed_partial.parquet",
        )
        filtered = IsoOriginsMixin.build_tile_missing_origins(uccle_tiles[0], profs, tile_path=seed_tile_p)
        assert len(filtered["auto"]) == 48 and all(x[0] != seed_auto for x in filtered["auto"]) and len(filtered["pedestrian"]) == 342 and all(x[0] != seed_ped for x in filtered["pedestrian"]) and len(filtered["bicycle"]) == 343 and len(filtered["transit"]) == 343

        http_calls: List[Tuple[str, float, float]] = []

        def _fake_iso_post(url: str, json: Dict[str, Any], timeout: int = 30) -> MagicMock:  # noqa: A002
            loc = json["locations"][0]; lon, lat, costing = float(loc["lon"]), float(loc["lat"]), str(json["costing"])
            http_calls.append((costing, lat, lon))
            scale = {"pedestrian": 0.0008, "bicycle": 0.0018, "multimodal": 0.0035, "auto": 0.0040}[costing]
            feats = [{"type": "Feature", "properties": {"contour": int(c_obj["time"])}, "geometry": shapely.geometry.mapping(shapely.geometry.box(lon - scale * (i + 1), lat - scale * (i + 1), lon + scale * (i + 1), lat + scale * (i + 1)))} for i, c_obj in enumerate(json["contours"])]
            return MagicMock(status_code=200, json=lambda f=feats: {"type": "FeatureCollection", "features": f})

        def _mini_tile_origins(tile_hex: str, resolutions: Sequence[int] = (8, 9), habitable_origins_parquet: Any = None) -> Dict[int, List[Tuple[int, float, float]]]:
            full = build_h3_res6_tile_origins(tile_hex, resolutions=resolutions)
            return {r: full[r][: (1 if r != 9 else 2)] for r in resolutions}

        run_dir = sb / "data/runs/INFRA_20261125T150000_2026-10-21.0_uccle_commune"
        out_stage = run_dir / get_stage_dir_name(cfg, "infra_build_isochrones_res9", dag_name="infra")

        # (b) Fail-Fast legacy_v2 + h3_res6_v3 incremental: uccle_churchill (3) -> skipped -> uccle_commune (3 new) -> uccle_churchill (0 HTTP)
        with patch("tools.mixins.build_valhalla_isochrones.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post):
            cfg["global.active_toi"] = "uccle_churchill"
            proc = InfraBuildIsochronesRes9Processor(self.db, config=cfg)
            with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
                proc.process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True, cache_layout="legacy_v2")
            res_u1 = proc.process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True)
            assert res_u1["cache_layout"] == "h3_res6_v3" and res_u1["scope_filter"] == "shared" and res_u1["status"] == "rebuilt" and len(res_u1["computed_tiles"]) == 3 and len(res_u1["computed_partitions"]) == 3 and len(http_calls) > 0 and "multimodal" not in {c[0] for c in http_calls}
            sh_dir: Path = res_u1["shared_isochrones_dir"]
            uccle_mtimes = {t: list_h3_res6_partitions(sh_dir)[t].stat().st_mtime_ns for t in uccle_tiles}

            http_calls.clear()
            res_u2 = proc.process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True)
            assert res_u2["status"] == "skipped_idempotent" and res_u2["computed_partitions"] == [] and len(http_calls) == 0

            cfg["global.active_toi"] = "uccle_commune"
            res_b1 = InfraBuildIsochronesRes9Processor(self.db, config=cfg).process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True)
            assert res_b1["status"] == "rebuilt_incremental" and len(res_b1["computed_tiles"]) == 3 and len(res_b1["skipped_tiles"]) == 3 and len(res_b1["computed_partitions"]) == 3
            parts_after_b1 = list_h3_res6_partitions(sh_dir)
            assert len(parts_after_b1) == 6 and all(parts_after_b1[t].stat().st_mtime_ns == uccle_mtimes[t] for t in uccle_tiles)

            http_calls.clear()
            cfg["global.active_toi"] = "uccle_churchill"
            res_u3 = InfraBuildIsochronesRes9Processor(self.db, config=cfg).process_build_isochrones_res9(run_dir, out_stage, skip_health_check=True)
            assert res_u3["status"] == "skipped_idempotent" and len(http_calls) == 0

        # (c) Lossless promotion partial -> complete in ValhallaIsochronesTool (legacy_v2 CLI) with UNION ALL + MIN(contour_min)
        cache_info = resolve_valhalla_cache_paths(cfg)
        iso_dir = cache_info["isochrones_res9_dir"]; iso_dir.mkdir(parents=True, exist_ok=True)
        p_tile = uccle_tiles[0]
        p_path = iso_dir / format_h3_res6_partition_filename(p_tile, "isochrones_res9", str(cache_info["gtfs_bundle_hash"]))
        seeded_r9 = _mini_tile_origins(p_tile)[9][0][0]
        p_src = self.given_parquet(
            "mock_partial_tile", contract,
            [{"origin_h3": seeded_r9, "origin_res": 9, "target_res9": seeded_r9, "mode": "'pedestrian'", "min_contour_min": 3}],
            filename="partial_tile.parquet",
        )
        p_path.write_bytes(p_src.read_bytes())
        write_valhalla_cache_manifest(cache_info, {"valhalla_isochrones_res9": {"dir": iso_dir.name, "tiles": {p_tile: {
            "status": "partial", "rows": 1, "size_bytes": p_path.stat().st_size, "origins_r8": 0, "origins_r9": 1, "covered_tois": ["uccle_churchill"],
        }}}})

        with patch("tools.mixins.build_valhalla_isochrones.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post):
            http_calls.clear()
            res_promote = ValhallaIsochronesTool(config=cfg).execute(toi_override="uccle_churchill", h3_res6_override=[p_tile], skip_health_check=True, config_override=cfg)
            assert res_promote["computed_tiles"] == [p_tile] and len(http_calls) == 6
            p_path = list_h3_res6_partitions(iso_dir)[p_tile]
            assert ParquetContractValidator.validate_file(self.db, p_path, contract, require_misc=False, rule_tag="[REG-VAL-12]")
            preserved = self.db.execute(
                f"SELECT min_contour_min FROM read_parquet('{p_path.as_posix()}', hive_partitioning=false) "
                f"WHERE mode = 'pedestrian' AND origin_h3 = {seeded_r9} AND target_res9 = {seeded_r9}"
            ).fetchone()
            assert preserved is not None and preserved[0] == 3
            t_entry = json.loads(cache_info["profile_manifest_path"].read_text(encoding="utf-8"))["tables"]["valhalla_isochrones_res9"]["tiles"][p_tile]
            assert t_entry["status"] == "complete" and "covered_tois" not in t_entry

            # (d) Stage 40 OSM-only & Stage 45 GTFS executors + manifest defer (45/50/55)
            http_calls.clear(); cfg["infra_build_isochrones_res9.force_rebuild_isochrones"] = True
            swap_dir = run_dir / get_stage_dir_name(cfg, "infra_swap_and_healthcheck", dag_name="infra")
            InfraBuildIsochronesRes9Executor(cfg, run_dir, "infra_build_isochrones_res9", {"infra_swap_and_healthcheck": swap_dir}).execute()
            assert len(http_calls) == 3 * 12 and {c[0] for c in http_calls} == {"auto", "bicycle", "pedestrian"}
            assert (out_stage / "reports" / "01_report_infra_build_isochrones_res9.txt").is_file()
            http_calls.clear(); cfg["infra_build_transit_isochrones.force_rebuild_transit_isochrones"] = True
            tr_in = {"infra_swap_and_healthcheck": swap_dir, "infra_build_transit_baseline": run_dir / get_stage_dir_name(cfg, "infra_build_transit_baseline", dag_name="infra"), "infra_build_isochrones_res9": out_stage}
            out_tr = run_dir / get_stage_dir_name(cfg, "infra_build_transit_isochrones", dag_name="infra")
            InfraBuildTransitIsochronesExecutor(cfg, run_dir, "infra_build_transit_isochrones", tr_in).execute()
            assert len(http_calls) == 3 * 4 and {c[0] for c in http_calls} == {"multimodal"} and (out_tr / "reports" / "01_report_infra_build_transit_isochrones.txt").is_file()
            assert json.loads(Path(cfg["global.infra_manifest_path"]).read_text(encoding="utf-8"))["cache_layout"] == "h3_res6_v3"
            c_def40 = dict(cfg, **{"infra_build_transit_isochrones.enabled": True, "infra_build_isochrones_res9.force_rebuild_isochrones": False, "global.infra_manifest_path": (sb / "infra/manifests/def40.json").as_posix()})
            InfraBuildIsochronesRes9Executor(c_def40, run_dir, "infra_build_isochrones_res9", {"infra_swap_and_healthcheck": swap_dir}).execute()
            assert not Path(c_def40["global.infra_manifest_path"]).exists()
            for dk in ("infra_build_routing_pillars.enabled", "infra_build_transit_probes.enabled"):
                c_def = dict(cfg, **{dk: True, "infra_build_transit_isochrones.force_rebuild_transit_isochrones": False, "global.infra_manifest_path": (sb / f"infra/manifests/def_{dk}.json").as_posix()})
                InfraBuildTransitIsochronesExecutor(c_def, run_dir, "infra_build_transit_isochrones", tr_in).execute()
                assert not Path(c_def["global.infra_manifest_path"]).exists()
            assert not list(Path("data/runs").glob("INFRA_20261125T150000_*")), "[REG-VAL-12] Leaked INFRA_20261125T150000_* into data/runs!"

        # (e) 3-stage inter-tile pipeline: DuckDB reducer serialization (max_workers=1), parity vs tile_pipeline=1 & Fail-Fast
        red_lock, act_red, max_red, orig_red = threading.Lock(), [0], [0], ValhallaIsochronesTool.reduce_and_export_isochrones_atomic
        def _spy_red(*args: Any, **kwargs: Any) -> Any:
            with red_lock:
                act_red[0] += 1; max_red[0] = max(max_red[0], act_red[0])
            time.sleep(0.02)
            try: return orig_red(*args, **kwargs)
            finally:
                with red_lock: act_red[0] -= 1
        snap_rows: Dict[int, Dict[str, List[Any]]] = {}
        with patch("tools.mixins.build_valhalla_isochrones.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post), \
                patch.object(ValhallaIsochronesTool, "reduce_and_export_isochrones_atomic", side_effect=_spy_red):
            for pipe_w in (1, 3):
                c_p = dict(cfg); c_p["global.valhalla_isochrone_tile_pipeline"] = pipe_w
                r_p = ValhallaIsochronesTool(config=c_p).execute(toi_override="uccle_churchill", skip_health_check=True, config_override=c_p, force_rebuild=True)
                p_map = list_h3_res6_partitions(r_p["output_dir"])
                snap_rows[pipe_w] = {t: self.db.execute(f"SELECT mode, origin_h3, target_res9, min_contour_min FROM read_parquet('{p_map[t].as_posix()}', hive_partitioning=false)").fetchall() for t in uccle_tiles}
                for t in uccle_tiles:
                    assert ParquetContractValidator.validate_file(self.db, p_map[t], contract, require_misc=False, rule_tag="[REG-VAL-12]")
        assert max_red[0] == 1 and snap_rows[1] == snap_rows[3]
        seen_t, orig_miss = [0], ValhallaIsochronesTool.build_tile_missing_origins
        def _boom_t2(*args: Any, **kwargs: Any) -> Any:
            seen_t[0] += 1
            if seen_t[0] == 2: raise RuntimeError("simulated tile2 boom")
            return orig_miss(*args, **kwargs)
        c_ff = dict(cfg); c_ff["global.valhalla_isochrone_tile_pipeline"] = 3
        with patch("tools.mixins.build_valhalla_isochrones.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post), \
                patch.object(ValhallaIsochronesTool, "build_tile_missing_origins", side_effect=_boom_t2):
            with pytest.raises(RuntimeError, match=r"REG-VAL-12.*GLOBAL-ARC-27"):
                ValhallaIsochronesTool(config=c_ff).execute(toi_override="uccle_churchill", skip_health_check=True, config_override=c_ff, force_rebuild=True)
        assert len(exec_batch_runner._ACTIVE_SESSIONS) == 0 and not list(cache_info["cache_dir"].glob(".iso_chunks_*"))

        # (f) scope_filter ('shared' vs 'profile') isolation, GTFS guard decoupling & Fail-Fast
        c_sf = dict(cfg, **{"global.valhalla_cache_dir": (sb / "infra/valhalla_cache_sf").as_posix()})
        t_sf = ValhallaIsochronesTool(config=c_sf)
        bad_sf_cases: List[Dict[str, Any]] = [{"cache_layout": "h3_res6_v3", "scope_filter": "invalid"}, {"cache_layout": "legacy_v2", "scope_filter": "shared"}, {"cache_layout": "h3_res6_v3", "scope_filter": "shared", "modes_override": "transit"}]
        for kw in bad_sf_cases:
            with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
                t_sf.execute(toi_override="uccle_churchill", h3_res6_override=[uccle_tiles[0]], skip_health_check=True, config_override=c_sf, **kw)
        with patch("tools.mixins.build_valhalla_isochrones.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post), \
                patch.object(ValhallaIsochronesTool, "verify_multimodal_gtfs_coverage", wraps=ValhallaIsochronesTool.verify_multimodal_gtfs_coverage) as spy_gtfs:
            http_calls.clear()
            r_sh = t_sf.execute(toi_override="uccle_churchill", h3_res6_override=[uccle_tiles[0]], skip_health_check=True, config_override=c_sf, cache_layout="h3_res6_v3", scope_filter="shared", force_rebuild=True)
            assert {c[0] for c in http_calls} == {"auto", "bicycle", "pedestrian"} and spy_gtfs.call_count == 0 and r_sh["transit_vs_pedestrian_ratio"] is None and r_sh["scope_filter"] == "shared"
            assert list(r_sh["computed_tiles_by_scope"].keys()) == ["shared"] and set(r_sh["mode_stats"].keys()) == {"auto", "bicycle", "pedestrian"}
            assert not list_h3_res6_partitions(r_sh["transit_isochrones_dir"]) and not Path(r_sh["v3_paths"]["profile_manifest_path"]).exists()
            sh_mtime = list_h3_res6_partitions(r_sh["shared_isochrones_dir"])[uccle_tiles[0]].stat().st_mtime_ns
            http_calls.clear(); spy_gtfs.reset_mock()
            r_pr = t_sf.execute(toi_override="uccle_churchill", h3_res6_override=[uccle_tiles[0]], skip_health_check=True, config_override=c_sf, cache_layout="h3_res6_v3", scope_filter="profile", force_rebuild=True)
            assert {c[0] for c in http_calls} == {"multimodal"} and spy_gtfs.call_count == 1 and r_pr["transit_vs_pedestrian_ratio"] is not None and r_pr["scope_filter"] == "profile"
            assert list(r_pr["computed_tiles_by_scope"].keys()) == ["profile"] and set(r_pr["mode_stats"].keys()) == {"transit"}
            assert list_h3_res6_partitions(r_pr["shared_isochrones_dir"])[uccle_tiles[0]].stat().st_mtime_ns == sh_mtime
            assert ParquetContractValidator.validate_file(self.db, list_h3_res6_partitions(r_pr["transit_isochrones_dir"])[uccle_tiles[0]], ParquetContractValidator().get_contract("valhalla_isochrones_pyramid"), require_misc=False, rule_tag="[REG-VAL-12]")
