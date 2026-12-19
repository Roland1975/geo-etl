# tests/reg/valhalla/test_REG_VAL_12_habitable_index_and_spawn_threads.py

from concurrent.futures import ProcessPoolExecutor as RealProcessPoolExecutor
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely.geometry

from config.settings import load_config
from core.mixins.infra_build_isochrones_res9.mixin_iso_origins import IsoOriginsMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_h3_partitions import build_h3_res6_tile_origins
from core.utils.execution.exec_valhalla_habitable_index import (
    _SPAWN_THREAD_CAP_ENV_VARS,
    init_polyfill_worker_threads,
    preload_habitable_origins_by_res6,
    spawn_thread_cap_env,
)
from tests.base_test import BaseValhallaTest
from tools.build_valhalla_isochrones import ValhallaIsochronesTool


class TestRegVal12HabitableIndexAndSpawnThreads(BaseValhallaTest):
    """[REG-VAL-12] & [GLOBAL-ARC-48] Validates O(1) habitable origins pre-indexation & pre-spawn thread capping."""

    def test_REG_VAL_12_habitable_index_and_spawn_threads(self) -> None:
        # 1. 1:1 parity preload_habitable_origins_by_res6 vs build_h3_res6_tile_origins (direct & fallback) + Fail-Fast
        pts = ((50.812, 4.355), (50.815, 4.360), (50.870, 4.440))
        rows: List[Dict[str, Any]] = []
        r11_list: List[int] = []
        tiles_set: set[str] = set()
        for lat, lon in pts:
            c11 = int(h3_int.latlng_to_cell(lat, lon, 11))
            c12 = int(h3_int.latlng_to_cell(lat, lon, 12))
            c10, c9, c8, c7, c6 = (int(h3_int.cell_to_parent(c11, r)) for r in (10, 9, 8, 7, 6))
            r11_list.append(c11)
            tiles_set.add(f"{c6:x}")
            rows.append({"origin_res11": c11, "anchor_res12": c12, "h3_res10": c10, "h3_res9": c9, "h3_res8": c8, "h3_res7": c7, "h3_res6": c6, "road_class": "'residential'"})
        t1, t2 = sorted(tiles_set)
        sea_tile = f"{int(h3_int.latlng_to_cell(51.5, 2.5, 6)):x}"
        hab_pq = self.given_parquet(
            "ov_hab_idx_v3", ParquetContractValidator().get_contract("ov_origins_res11"),
            rows, filename="ov_origins_res11.parquet",
        )
        all_res = (7, 8, 9, 10)
        idx_req = preload_habitable_origins_by_res6(hab_pq, resolutions=all_res, required_tiles=[t1, t2, sea_tile])
        assert sorted(idx_req.keys()) == sorted([t1, t2, sea_tile])
        for t_hex in (t1, t2, sea_tile):
            assert idx_req[t_hex] == build_h3_res6_tile_origins(t_hex, resolutions=all_res, habitable_origins_parquet=hab_pq)
        assert all(idx_req[sea_tile][r] == [] for r in all_res)

        idx_all = preload_habitable_origins_by_res6(hab_pq, resolutions=all_res, required_tiles=None)
        assert sorted(idx_all.keys()) == [t1, t2]
        for t_hex in (t1, t2):
            assert idx_all[t_hex] == idx_req[t_hex]

        fb_pq = self.tmp_path / "ov_origins_fallback.parquet"
        pq.write_table(pa.Table.from_pydict({"origin_res11": pa.array(r11_list, type=pa.int64())}), fb_pq.as_posix())
        idx_fb_req = preload_habitable_origins_by_res6(fb_pq, resolutions=all_res, required_tiles=[t1, t2, sea_tile])
        idx_fb_all = preload_habitable_origins_by_res6(fb_pq, resolutions=all_res, required_tiles=None)
        assert idx_fb_req == idx_req and idx_fb_all == idx_all

        with patch("core.utils.execution.exec_valhalla_habitable_index.pq.read_table") as m_rt, \
                patch("core.utils.execution.exec_valhalla_habitable_index.pq.read_schema") as m_rs:
            assert preload_habitable_origins_by_res6(hab_pq, resolutions=all_res, required_tiles=[]) == {}
            assert m_rt.call_count == 0 and m_rs.call_count == 0
        with pytest.raises(FileNotFoundError, match=r"\[REG-VAL-12\]"):
            preload_habitable_origins_by_res6(self.tmp_path / "missing_hab.parquet")
        for bad_res in ((6,), (True,), ()):
            with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
                preload_habitable_origins_by_res6(hab_pq, resolutions=bad_res)
        for bad_tile in ("not_a_hex", f"{int(h3_int.cell_to_parent(r11_list[0], 9)):x}", 123):
            with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
                preload_habitable_origins_by_res6(hab_pq, required_tiles=[bad_tile])  # type: ignore[list-item]
        bad_schema_pq = self.tmp_path / "no_h3_cols.parquet"
        pq.write_table(pa.Table.from_pydict({"foo": pa.array([1], type=pa.int64())}), bad_schema_pq.as_posix())
        with pytest.raises(ValueError, match=r"\[REG-VAL-12\]"):
            preload_habitable_origins_by_res6(bad_schema_pq)

        # 2. IsoOriginsMixin backward compatibility: O(1) index (0 Parquet reads) & legacy_v2 1-arg call
        prod_cfg = load_config(apply_override=False)
        v3_profs = IsoOriginsMixin.resolve_active_isochrone_profiles(prod_cfg, scope="v3")
        leg_profs = IsoOriginsMixin.resolve_active_isochrone_profiles(prod_cfg, scope="legacy_v2")
        ref_t1 = IsoOriginsMixin.build_tile_missing_origins(t1, v3_profs, habitable_origins_parquet=hab_pq, key_by_tier=True)
        ref_sea = IsoOriginsMixin.build_tile_missing_origins(sea_tile, v3_profs, habitable_origins_parquet=hab_pq, key_by_tier=True)
        with patch("pyarrow.parquet.read_table") as m_pq_read:
            got_t1 = IsoOriginsMixin.build_tile_missing_origins(t1, v3_profs, habitable_origins_parquet=hab_pq, key_by_tier=True, habitable_origins_index=idx_req)
            got_sea = IsoOriginsMixin.build_tile_missing_origins(sea_tile, v3_profs, habitable_origins_parquet=hab_pq, key_by_tier=True, habitable_origins_index=idx_req)
            assert got_t1 == ref_t1 and got_sea == ref_sea and m_pq_read.call_count == 0
        legacy_calls: List[Tuple[Tuple[Any, ...], Dict[str, Any]]] = []
        def _spy_1arg(*args: Any, **kwargs: Any) -> Dict[int, List[Tuple[int, float, float]]]:
            legacy_calls.append((args, kwargs))
            return build_h3_res6_tile_origins(*args, **kwargs)
        with patch("core.mixins.infra_build_isochrones_res9.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_spy_1arg):
            IsoOriginsMixin.build_tile_missing_origins(t1, leg_profs)
        assert legacy_calls == [((t1,), {})]

        # 3. spawn_thread_cap_env() os.environ restoration (nominal & exception) + init_polyfill_worker_threads()
        outer_snap: Dict[str, Optional[str]] = {k: os.environ.get(k) for k in _SPAWN_THREAD_CAP_ENV_VARS}
        try:
            os.environ["OPENBLAS_NUM_THREADS"] = "8"
            os.environ.pop("OMP_NUM_THREADS", None)
            with spawn_thread_cap_env():
                assert all(os.environ.get(k) == "1" for k in _SPAWN_THREAD_CAP_ENV_VARS)
            assert os.environ.get("OPENBLAS_NUM_THREADS") == "8" and "OMP_NUM_THREADS" not in os.environ
            with pytest.raises(RuntimeError, match="env_restore_boom"):
                with spawn_thread_cap_env():
                    assert all(os.environ.get(k) == "1" for k in _SPAWN_THREAD_CAP_ENV_VARS)
                    raise RuntimeError("env_restore_boom")
            assert os.environ.get("OPENBLAS_NUM_THREADS") == "8" and "OMP_NUM_THREADS" not in os.environ
        finally:
            for k, old in outer_snap.items():
                if old is None: os.environ.pop(k, None)
                else: os.environ[k] = old

        orig_cpu, orig_io = pa.cpu_count(), pa.io_thread_count()
        try:
            with patch.object(pa, "set_cpu_count", wraps=pa.set_cpu_count) as m_cpu, \
                    patch.object(pa, "set_io_thread_count", wraps=pa.set_io_thread_count) as m_io:
                init_polyfill_worker_threads()
                m_cpu.assert_called_once_with(1)
                m_io.assert_called_once_with(1)
        finally:
            pa.set_cpu_count(orig_cpu); pa.set_io_thread_count(orig_io)

        # 4. E2E h3_res6_v3: single Parquet read (hab_read_count == 1) + ProcessPoolExecutor spawn/initializer/env wiring
        sb = self.tmp_path / "s40_pre_sb"
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True); pbf_p.write_bytes(b"PRELOAD_V3_PBF_" * 64)
        (sb / "cfg").mkdir(parents=True, exist_ok=True); (sb / "in/gtfs").mkdir(parents=True, exist_ok=True)
        csv_osm = sb / "cfg/osm_sources_cfg.csv"
        csv_osm.write_text("osm_source_id,osm_bundle_id,country_iso2,pbf_filename,geofabrik_region,merge_order,enabled,contract_ref,code_entrypoint\nOSM_BE,be_national,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,NONE\n", encoding="utf-8")
        csv_gprof = sb / "cfg/gtfs_profiles_cfg.csv"
        csv_gprof.write_text("profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,osm_bundle_id,enabled,contract_ref,code_entrypoint\nbe_peak,BE,2026-12-10,08:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n", encoding="utf-8")
        cfg: Dict[str, Any] = dict(prod_cfg)
        cfg.update({
            "global.output_base_dir": (sb / "runs").as_posix(), "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "in/gtfs").as_posix(), "global.gtfs_patched_base_dir": (sb / "infra/gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (sb / "infra/transit_baseline").as_posix(), "global.valhalla_tiles_base_dir": (sb / "infra/valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (sb / "infra/valhalla_cache").as_posix(), "global.infra_manifest_path": (sb / "infra/manifests/infra_manifest.json").as_posix(),
            "global.infra_maps_dir": "", "global.osm_sources_cfg_csv": csv_osm.as_posix(), "global.gtfs_profiles_cfg_csv": csv_gprof.as_posix(),
            "global.active_gtfs_profile": "be_peak", "global.active_osm_bundle": "be_national", "global.active_toi": "uccle_churchill",
            "global.valhalla_isochrone_http_workers": 2, "global.valhalla_isochrone_polyfill_workers": 1, "global.valhalla_isochrone_chunk_size": 4,
        })
        http_calls: List[Tuple[str, float, float]] = []
        def _fake_post(url: str, json: Dict[str, Any], timeout: int = 30) -> MagicMock:  # noqa: A002
            loc = json["locations"][0]
            lon, lat, costing = float(loc["lon"]), float(loc["lat"]), str(json["costing"])
            http_calls.append((costing, lat, lon))
            scale = {"pedestrian": 0.0008, "bicycle": 0.0018, "multimodal": 0.0040, "auto": 0.0045}[costing]
            feats = [{"type": "Feature", "properties": {"contour": int(co["time"])}, "geometry": shapely.geometry.mapping(shapely.geometry.box(lon - scale * (i + 1), lat - scale * (i + 1), lon + scale * (i + 1), lat + scale * (i + 1)))} for i, co in enumerate(json["contours"])]
            return MagicMock(status_code=200, json=lambda f=feats: {"type": "FeatureCollection", "features": f})

        orig_read_table = pq.read_table
        hab_resolved, hab_reads = hab_pq.resolve(), [0]
        def _spy_read_table(source: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(source, (str, Path)) and Path(source).resolve() == hab_resolved:
                hab_reads[0] += 1
            return orig_read_table(source, *args, **kwargs)

        pool_events: List[Dict[str, Any]] = []
        submit_envs: List[Dict[str, Optional[str]]] = []
        def _spy_pool(*args: Any, **kwargs: Any) -> RealProcessPoolExecutor:
            pool_events.append({
                "initializer": kwargs.get("initializer"),
                "start_method": kwargs["mp_context"].get_start_method() if "mp_context" in kwargs else None,
                "env": {k: os.environ.get(k) for k in _SPAWN_THREAD_CAP_ENV_VARS},
            })
            pool = RealProcessPoolExecutor(*args, **kwargs)
            orig_submit = pool.submit
            def _wrapped_submit(*s_args: Any, **s_kwargs: Any) -> Any:
                submit_envs.append({k: os.environ.get(k) for k in _SPAWN_THREAD_CAP_ENV_VARS})
                return orig_submit(*s_args, **s_kwargs)
            setattr(pool, "submit", _wrapped_submit)
            return pool

        outer_snap2: Dict[str, Optional[str]] = {k: os.environ.get(k) for k in _SPAWN_THREAD_CAP_ENV_VARS}
        try:
            os.environ["OPENBLAS_NUM_THREADS"] = "12"
            os.environ.pop("OMP_NUM_THREADS", None)
            with patch("requests.Session.post", side_effect=_fake_post), \
                    patch("pyarrow.parquet.read_table", side_effect=_spy_read_table), \
                    patch("core.mixins.infra_build_isochrones_res9.mixin_iso_fetcher.ProcessPoolExecutor", side_effect=_spy_pool):
                res = ValhallaIsochronesTool(config=cfg).execute(
                    toi_override="uccle_churchill", h3_res6_override=[t1, t2, sea_tile], skip_health_check=True,
                    config_override=cfg, cache_layout="h3_res6_v3", habitable_origins_parquet=hab_pq,
                )
            assert os.environ.get("OPENBLAS_NUM_THREADS") == "12" and "OMP_NUM_THREADS" not in os.environ
        finally:
            for k, old in outer_snap2.items():
                if old is None: os.environ.pop(k, None)
                else: os.environ[k] = old

        assert hab_reads[0] == 1, f"[REG-VAL-12] Expected 1 Parquet read of ov_origins_res11, got {hab_reads[0]}"
        assert res["complete_n_of_n"] is True and res["sentinel_tiles"] == [sea_tile]
        assert len(http_calls) > 0 and all(f"{int(h3_int.latlng_to_cell(lat, lon, 6)):x}" != sea_tile for _, lat, lon in http_calls)
        assert len(pool_events) == 2  # 1 for shared scope + 1 for profile scope
        assert all(ev["initializer"] is init_polyfill_worker_threads and ev["start_method"] == "spawn" for ev in pool_events)
        assert all(all(v == "1" for v in ev["env"].values()) for ev in pool_events)
        assert len(submit_envs) > 0 and all(all(v == "1" for v in env.values()) for env in submit_envs)
