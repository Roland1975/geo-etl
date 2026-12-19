# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_pool_and_batch_fail_fast.py

import concurrent.futures
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Tuple
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pytest
import requests

from config.settings import load_config
from core.base_processor import BaseMapReduceProcessor
from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.mixins.infra_build_routing_pillars.mixin_infra_probes_and_manifest import InfraProbesAndManifestMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution import exec_batch_runner
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from core.utils.utils_execution import execute_concurrent_batch
from tests.base_test import BaseGeoETLTest
from core.mixins.infra_build_isochrones_res9.mixin_iso_fetcher import IsoFetcherMixin


class TestGlobalArc27PoolAndBatchFailFast(BaseGeoETLTest):
    """[GLOBAL-ARC-27] Validates Fail-Fast cancellation and exception bubbling in thread pools and batch executors."""

    def test_GLOBAL_ARC_27_pool_and_batch_fail_fast(self) -> None:
        processor = BaseMapReduceProcessor(self.db, config=self.config, load_spatial=False)

        def _failing_worker(batch: List[int], chunk_id: int) -> None:
            if chunk_id == 0:
                raise RuntimeError("[GLOBAL-ARC-27] Simulated thread worker crash")
            time.sleep(0.05)

        with pytest.raises(RuntimeError, match="Simulated thread worker crash"):
            processor.run_thread_pool(_failing_worker, [[1], [2], [3], [4]], max_workers=2)

        def _ok_task(val: int) -> int:
            time.sleep(0.05)
            return val

        def _bad_task() -> int:
            raise ValueError("[GLOBAL-ARC-27] Simulated concurrent batch failure")

        tasks: List[Tuple[Callable[..., Any], Tuple[Any, ...], str]] = [
            (_bad_task, (), "task_fail"),
            (_ok_task, (1,), "task_1"),
            (_ok_task, (2,), "task_2"),
        ]
        with pytest.raises(ValueError, match="Simulated concurrent batch failure"):
            execute_concurrent_batch(tasks, max_workers=2)

        shutdown_calls: List[Tuple[bool, bool]] = []
        orig_tpe_shutdown = concurrent.futures.ThreadPoolExecutor.shutdown
        orig_ppe_shutdown = concurrent.futures.ProcessPoolExecutor.shutdown

        def _spy_tpe_shutdown(self_pool: Any, wait: bool = True, *, cancel_futures: bool = False) -> None:
            shutdown_calls.append((wait, cancel_futures))
            orig_tpe_shutdown(self_pool, wait=wait, cancel_futures=cancel_futures)

        with patch.object(concurrent.futures.ThreadPoolExecutor, "shutdown", _spy_tpe_shutdown):
            with pytest.raises(RuntimeError, match="Simulated thread worker crash"):
                processor.run_thread_pool(_failing_worker, [[1], [2]], max_workers=2)
        assert shutdown_calls == [(False, True)]

        ppe_shutdown_calls: List[Tuple[bool, bool]] = []

        class _FakeProcPool:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def submit(self, fn: Any, *args: Any, **kwargs: Any) -> concurrent.futures.Future[Any]:
                fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
                fut.set_exception(RuntimeError("boom_proc"))
                return fut

            def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
                ppe_shutdown_calls.append((wait, cancel_futures))

        assert callable(orig_ppe_shutdown)
        with patch("concurrent.futures.ProcessPoolExecutor", _FakeProcPool):
            with pytest.raises(RuntimeError, match="boom_proc"):
                processor.run_spawn_process_pool(_failing_worker, [[1], [2]], max_workers=2)
        assert ppe_shutdown_calls == [(False, True)]

        r_400 = MagicMock(status_code=400, text="unreachable")
        prof = {
            "mode": "pedestrian", "costing": "pedestrian", "contours": [5],
            "denoise": 0.5, "generalize": 20.0, "costing_options": {}, "date_time_type": 0,
        }
        with patch("requests.Session.post", return_value=r_400):
            rows_iso, ok_iso, sk_iso = IsoFetcherMixin.fetch_isochrone_wkb_chunk(
                ["http://v1:8002"], [(1001, 50.81, 4.35), (1002, 50.82, 4.36)],
                prof, "2026-05-12T08:00", 10, 2, 0,
            )
        assert rows_iso == [] and ok_iso == [] and sk_iso == 2
        assert len(exec_batch_runner._ACTIVE_SESSIONS) == 0

        # Defensive get_thread_valhalla_session(close_all=True): survives RuntimeError/OSError on active sessions
        s1, s2, s3 = MagicMock(_closed=False), MagicMock(_closed=False), MagicMock(_closed=False)
        s1.close.side_effect = RuntimeError("OrderedDict mutated during iteration")
        s2.close.side_effect = OSError("bad fd")
        exec_batch_runner._ACTIVE_SESSIONS.extend([s1, s2, s3])
        exec_batch_runner._THREAD_LOCAL.valhalla_session = s3
        with patch.object(exec_batch_runner.logger, "warning") as mock_warn:
            exec_batch_runner.get_thread_valhalla_session(close_all=True)
        assert s1._closed is True and s2._closed is True and s3._closed is True
        assert s3.close.call_count == 1 and len(exec_batch_runner._ACTIVE_SESSIONS) == 0
        assert not hasattr(exec_batch_runner._THREAD_LOCAL, "valhalla_session")
        assert mock_warn.call_count == 2 and all("[GLOBAL-ARC-23] [REG-VAL-05]" in str(c.args[0]) for c in mock_warn.call_args_list)

        # Stage 50 anti-poisoning on Dual-Valhalla 503 outage + try/finally cleanup of tmp_infra_*
        V = ParquetContractValidator()
        sb = self.tmp_path / "s50_outage_sb"
        pbf_p = sb / "osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True); pbf_p.write_bytes(b"STAGE50_OUTAGE_PBF_" * 64)
        (sb / "gtfs").mkdir(parents=True, exist_ok=True)
        cfg: Dict[str, Any] = dict(load_config(apply_override=False))
        cfg.update({
            "engine.temp_dir": (sb / "temp_spill").as_posix(), "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "gtfs").as_posix(), "global.valhalla_cache_dir": (sb / "valhalla_cache").as_posix(),
            "global.active_toi": "brussels", "infra_build_routing_pillars.h3_res6_wave_size": 1,
            "infra_build_routing_pillars.valhalla_io_workers": 2, "infra_build_routing_pillars.isochrone_prefilter_ring_k": 0,
            "infra_build_routing_pillars.valhalla_api_urls": ["http://v1:8002", "http://v2:8002"],
        })
        v3_paths = resolve_valhalla_v3_cache_paths(cfg)
        proc50 = InfraBuildRoutingPillarsProcessor(self.db, config=cfg)
        o1_r11 = h3_int.latlng_to_cell(50.8466, 4.3528, 11)
        t1_r6, o1_r9, o1_r8 = h3_int.cell_to_parent(o1_r11, 6), h3_int.cell_to_parent(o1_r11, 9), h3_int.cell_to_parent(o1_r11, 8)
        t1_hex = f"{t1_r6:x}"
        hub_r9 = next(c for c in sorted(h3_int.grid_disk(o1_r9, 2)) if c not in set(h3_int.grid_disk(o1_r9, 1)))
        hub_r11 = sorted(h3_int.cell_to_children(hub_r9, 11))[0]
        o1_lat, o1_lon = h3_int.cell_to_latlng(o1_r11)
        h_lat, h_lon = h3_int.cell_to_latlng(hub_r11)
        ox, oy = 3920000.0, 3090000.0
        p_orig = self.given_parquet("out_orig", V.get_contract("ov_origins_res11"), [{"origin_res11": o1_r11, "anchor_res12": sorted(h3_int.cell_to_children(o1_r11, 12))[0], "h3_res10": h3_int.cell_to_parent(o1_r11, 10), "h3_res9": o1_r9, "h3_res8": o1_r8, "h3_res7": h3_int.cell_to_parent(o1_r11, 7), "h3_res6": t1_r6, "segment_id": "'seg'", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": True, "n_child_res12": 2, "x_3812": ox, "y_3812": oy, "lon": o1_lon, "lat": o1_lat}], filename="ov_origins_res11.parquet")
        p_t0d = self.given_parquet("out_t0d", V.get_contract("targets_0d_overture_res11"), [{"entity_id": "'ph_1'", "entity_role": "'POI'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "label": "'Ph'", "target_res11": hub_r11, "target_res9": hub_r9, "target_res8": h3_int.cell_to_parent(hub_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 5.0, "x_3812": ox + 1200.0, "y_3812": oy, "lon": h_lon, "lat": h_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'1200:4500'", "auto_s_m": "'600:4500'"}], filename="targets_0d_overture_res11.parquet")
        p_t1d = self.given_parquet("out_t1d", V.get_contract("ov_targets_1d_line_res11"), [], filename="ov_targets_1d_line_res11.parquet")
        p_t2s1 = self.given_parquet("out_t2s1", V.get_contract("ov_targets_2d_single_street"), [], filename="ov_targets_2d_single_street.parquet")
        p_t2sn = self.given_parquet("out_t2sn", V.get_contract("ov_targets_2d_multi_street"), [], filename="ov_targets_2d_multi_street.parquet")
        p_ovnms = self.given_parquet("out_ovnms", V.get_contract("ov_elected_nms_poles_res11"), [], filename="ov_elected_nms_poles_res11.parquet")
        p_n3 = self.given_parquet("out_n3", V.get_contract("overture_n3_cell_masses_res9"), [{"h3_res9": o1_r9, "h3_res8": o1_r8, "h3_res6": t1_r6, "entity_cnt": 10, "local_raw": 10.0, "local_aff": 10.0, "local_loco": 10.0}], filename="overture_n3_cell_masses_res9.parquet")
        p_stops = self.given_parquet("out_stops", ParquetContractValidator.get_transit_stop_baseline_contract(), [{"id": "'stib_0'", "geometry": f"ST_Multi(ST_GeomFromText('POINT({o1_lon:.6f} {o1_lat:.6f})'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER", "bbox": f"{{'xmin': {o1_lon}, 'ymin': {o1_lat}, 'xmax': {o1_lon}, 'ymax': {o1_lat}}}", "update_time": "'2026-12-04T08:00:00'", "misc": "{'operator': 'STIB', 'name': 'S0', 'stop_code': '0', 'route_type': 'stop_bus', 'route_types': ['stop_bus']::VARCHAR[]}"}], filename="transit_stop_baseline.parquet")
        p_sh1 = self.given_parquet("out_sh1", V.get_contract("valhalla_isochrones_pyramid"), [{"origin_h3": o1_r8, "origin_res": 8, "target_h3": hub_r9, "target_res": 9, "mode": "'auto'", "min_contour_min": 10}], filename="sh1.parquet")
        Path(v3_paths["shared_isochrones_dir"]).mkdir(parents=True, exist_ok=True)
        (Path(v3_paths["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t1_hex, "isochrones_shared", str(v3_paths["osm_graph_hash"]))).write_bytes(p_sh1.read_bytes())
        ov_exprs = {"ov_origins_res11": f"read_parquet('{p_orig.as_posix()}')", "targets_0d_overture_res11": f"read_parquet('{p_t0d.as_posix()}')", "ov_targets_1d_line_res11": f"read_parquet('{p_t1d.as_posix()}')", "ov_targets_2d_single_street": f"read_parquet('{p_t2s1.as_posix()}')", "ov_targets_2d_multi_street": f"read_parquet('{p_t2sn.as_posix()}')", "ov_elected_nms_poles_res11": f"read_parquet('{p_ovnms.as_posix()}')", "overture_n3_cell_masses_res9": f"read_parquet('{p_n3.as_posix()}')"}
        with patch("requests.Session.post", return_value=MagicMock(status_code=503)), patch.object(exec_batch_runner.time, "sleep") as mock_s50_sleep, pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-27\].*\[REG-VAL-09\]"):
            proc50.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", {"targets_0d_transit_res11": "t_out_0d", "elected_nms_poles_infra_res11": "t_out_nms"}, {"overture_origins_hash": "aaaa1111bbbb2222", "overture_targets_hash": "cccc3333dddd4444"}, required_tiles=[t1_hex])
        assert mock_s50_sleep.call_count >= 2 and {c.args[0] for c in mock_s50_sleep.call_args_list} == {1.0, 2.0}
        assert not any(Path(v3_paths["edges_res11_dir"]).glob("*.parquet"))
        assert not Path(v3_paths["manifest_path"]).exists()
        assert len(exec_batch_runner._ACTIVE_SESSIONS) == 0
        live_objs = {str(r[0]) for r in self.db.execute("SELECT table_name FROM duckdb_tables()").fetchall()} | {str(r[0]) for r in self.db.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()}
        assert not [n for n in live_objs if n.startswith(("tmp_infra_", "tmp_ring3_")) or n == "tmp_nms_k3_pairs"]

        # _probe_single_route_http failover on r_tc Timeout: preserves V1 auto 200 without re-POSTing auto on V2
        r_a_ok = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 360, "length": 2.4}}})
        r_tc_ok = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 690, "length": 2.1}}})
        tc_calls: List[Tuple[str, str]] = []

        def _post_timeout(url: str, **kw: Any) -> MagicMock:
            costing = str(kw["json"]["costing"])
            tc_calls.append((url, costing))
            if costing == "auto":
                return r_a_ok
            if url.startswith("http://v1:8002"):
                raise requests.Timeout("simulated multimodal timeout")
            return r_tc_ok

        with patch("requests.Session.post", side_effect=_post_timeout):
            res_to = InfraProbesAndManifestMixin._probe_single_route_http(
                ["http://v1:8002", "http://v2:8002"], "2026-05-12T08:00", (o1_r9, o1_lon, o1_lat), (hub_r11, h_lon, h_lat), True, True, 15, 9.7, 1000, 0
            )
        assert tc_calls == [("http://v1:8002/route", "auto"), ("http://v1:8002/route", "multimodal"), ("http://v2:8002/route", "multimodal")]
        assert r_a_ok.close.call_count == 1 and res_to == (o1_r9, hub_r11, 690, 360, 2400)

        # Bounded linear retry rounds on call_valhalla_matrix_batch: Fail-Fast params, recovery, 0 retry on 400, exhaustion
        u_pair, s_one, t_one = ["http://v1:8002", "http://v2:8002"], [(o1_r11, o1_lon, o1_lat)], [(hub_r11, h_lon, h_lat)]
        bad_kws: Tuple[Dict[str, Any], ...] = ({"max_retry_rounds": -1}, {"max_retry_rounds": True}, {"retry_backoff_sec": -0.5}, {"retry_backoff_sec": True})
        for bad_kw in bad_kws:
            with pytest.raises(ValueError, match=r"\[REG-VAL-09\] \[GLOBAL-ARC-25\]"):
                exec_batch_runner.call_valhalla_matrix_batch(u_pair, "auto", s_one, t_one, 10, 10, 10, **bad_kw)
        r_200 = MagicMock(status_code=200, json=lambda: {"sources_to_targets": [[{"to_index": 0, "time": 120, "distance": 0.9}]]})
        seq_rec: List[Any] = [MagicMock(status_code=503), requests.ConnectionError("v2 down"), requests.Timeout("v1 to"), MagicMock(status_code=502), r_200]
        with patch("requests.Session.post", side_effect=seq_rec) as m_post, patch.object(exec_batch_runner.time, "sleep") as m_slp:
            rows_rec = exec_batch_runner.call_valhalla_matrix_batch(u_pair, "auto", s_one, t_one, 10, 10, 10, fail_on_exhausted=True, max_retry_rounds=2, retry_backoff_sec=1.0)
        assert rows_rec == [(o1_r11, hub_r11, "auto", 120, 900)] and m_post.call_count == 5 and [c.args[0] for c in m_slp.call_args_list] == [1.0, 2.0] and exec_batch_runner._URL_IN_FLIGHT == {}
        r_400_m = MagicMock(status_code=400, json=lambda: {"error_code": 171})
        with patch("requests.Session.post", return_value=r_400_m) as m_post4, patch.object(exec_batch_runner.time, "sleep") as m_slp4:
            rows_400 = exec_batch_runner.call_valhalla_matrix_batch(u_pair, "auto", s_one, t_one, 10, 10, 10, include_unreachable=True, negative_cache_error_codes=[171], fail_on_exhausted=True, max_retry_rounds=2, retry_backoff_sec=1.0)
        assert rows_400 == [(o1_r11, hub_r11, "auto", -1, -1)] and m_post4.call_count == 1 and m_slp4.call_count == 0
        with patch("requests.Session.post", side_effect=[MagicMock(status_code=503)] * 6) as m_post6, patch.object(exec_batch_runner.time, "sleep") as m_slp6:
            with pytest.raises(RuntimeError, match=r"\[REG-VAL-05\] \[GLOBAL-ARC-27\].*after 3 round\(s\)"):
                exec_batch_runner.call_valhalla_matrix_batch(u_pair, "auto", s_one, t_one, 10, 10, 10, fail_on_exhausted=True, max_retry_rounds=2, retry_backoff_sec=1.0)
        assert m_post6.call_count == 6 and [c.args[0] for c in m_slp6.call_args_list] == [1.0, 2.0] and exec_batch_runner._URL_IN_FLIGHT == {}
        exec_batch_runner.get_thread_valhalla_session(close_all=True)