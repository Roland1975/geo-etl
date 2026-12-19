# tests/reg/valhalla/test_REG_VAL_09_modal_bounds_and_coalescing.py

from concurrent.futures import ThreadPoolExecutor
import threading
from unittest.mock import MagicMock, patch
import h3
import h3.api.basic_int as h3_int
import pytest
import requests

from config.settings import load_config
from core.mixins.infra_build_routing_pillars.mixin_infra_probes_and_manifest import InfraProbesAndManifestMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.udfs.udfs_spatial import register_core_spatial_udfs
import core.utils.execution.exec_batch_runner as exec_batch_runner
from core.utils.utils_execution import (
    call_valhalla_matrix_batch,
    coalesce_valhalla_r7_tasks,
    resolve_valhalla_cache_paths,
    split_edge_cache_delta,
)
from tests.base_test import BaseValhallaTest


class TestRegVal09ModalBoundsAndCoalescing(BaseValhallaTest):
    """
    [REG-VAL-09] Validates modal Euclidean reachability bounds (INFRA Stage 50), H3 Res 7 matrix coalescing,
    post-matrix allowed_tgts filtering, eff_src_step cap, and sparse isochrone prefilter.
    """

    def test_REG_VAL_09_modal_euclid_bounds_and_matrix_coalescing(self) -> None:
        prod_cfg = load_config(apply_override=False)
        assert float(prod_cfg["infra_build_routing_pillars.max_walk_euclid_m"]) == 4500.0
        assert float(prod_cfg["infra_build_routing_pillars.max_bike_euclid_m"]) == 5500.0
        assert float(prod_cfg["infra_build_routing_pillars.max_auto_euclid_m"]) == 12000.0
        assert int(prod_cfg["infra_build_routing_pillars.valhalla_timeout_sec"]) == 45
        assert int(prod_cfg["infra_build_routing_pillars.valhalla_max_eff_src_step"]) == 80

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_cells = [lat_fn(la, lo, 11) for la, lo in ((50.8120, 4.3550), (50.8150, 4.3600), (50.8500, 4.4100))]
        c11_orig, c11_near, c11_mid = [c if isinstance(c, int) else int(c, 16) for c in raw_cells]
        c8_blk, c9_par = _h3_int_to_parent(c11_orig, 8), _h3_int_to_parent(c11_orig, 9)

        fake_resp = MagicMock(status_code=200)
        fake_resp.json.return_value = {
            "sources_to_targets": [
                [{"to_index": 0, "time": 120, "distance": 1.2}, {"to_index": 1, "time": 240, "distance": 2.4}],
                [{"to_index": 0, "time": 180, "distance": 1.8}, {"to_index": 1, "time": 300, "distance": 3.0}],
            ]
        }
        sources_tagged: list = [
            (c11_orig, 4.35, 50.80, frozenset({c11_near})),
            (c11_near, 4.36, 50.80, frozenset({c11_mid})),
        ]
        targets_union = [(c11_near, 4.36, 50.80), (c11_mid, 4.41, 50.80)]
        urls = ["http://valhalla1:8002", "http://valhalla2:8002"]

        with patch("requests.Session.post", return_value=fake_resp) as mock_post:
            edges_m = call_valhalla_matrix_batch(
                urls, "auto", sources_tagged, targets_union, timeout_sec=5, src_step=20, tgt_step=100, batch_idx=1, max_eff_src_step=80,
            )
            assert mock_post.call_count == 1
            assert edges_m == [(c11_orig, c11_near, "auto", 120, 1200), (c11_near, c11_mid, "auto", 300, 3000)]

        # eff_src_step cap (250 sources x 8 targets) + default None + floor >= src_step + Fail-Fast < 1
        srcs_250 = [(1000 + i, 4.35, 50.80) for i in range(250)]
        tgts_8 = [(2000 + j, 4.36, 50.81) for j in range(8)]
        empty_resp = MagicMock(status_code=200)
        empty_resp.json.return_value = {"sources_to_targets": []}
        with patch("requests.Session.post", return_value=empty_resp) as mock_cap:
            call_valhalla_matrix_batch(urls, "bicycle", srcs_250, tgts_8, timeout_sec=45, src_step=40, tgt_step=60, max_eff_src_step=80)
            assert [len(c.kwargs["json"]["sources"]) for c in mock_cap.call_args_list] == [80, 80, 80, 10]
            assert all(c.kwargs["timeout"] == (5, 45) for c in mock_cap.call_args_list)
            mock_cap.reset_mock()
            call_valhalla_matrix_batch(urls, "bicycle", srcs_250, tgts_8, timeout_sec=45, src_step=40, tgt_step=60, max_eff_src_step=None)
            assert [len(c.kwargs["json"]["sources"]) for c in mock_cap.call_args_list] == [80, 80, 80, 10]
            mock_cap.reset_mock()
            call_valhalla_matrix_batch(urls, "bicycle", srcs_250, tgts_8, timeout_sec=45, src_step=40, tgt_step=60, max_eff_src_step=20)
            assert [len(c.kwargs["json"]["sources"]) for c in mock_cap.call_args_list] == [40, 40, 40, 40, 40, 40, 10]

        with pytest.raises(ValueError, match=r"\[REG-VAL-09\].*\[GLOBAL-ARC-25\]"):
            call_valhalla_matrix_batch(urls, "bicycle", srcs_250[:1], tgts_8[:1], timeout_sec=45, src_step=40, tgt_step=60, max_eff_src_step=0)
        with pytest.raises(ValueError, match=r"\[REG-VAL-09\].*\[GLOBAL-ARC-25\]"):
            coalesce_valhalla_r7_tasks([], src_step=40, tgt_step=60, parent_res=7, max_eff_src_step=0)

        # coalesce_valhalla_r7_tasks cap across 3 sibling block_res8 under same h3_res7 (35 srcs x 4 tgts each)
        r7_par = _h3_int_to_parent(c8_blk, 7)
        sib_r8 = sorted(int(c) for c in h3_int.cell_to_children(r7_par, 8))[:3]
        coal_items = [
            (sib_r8[k], "bicycle", [(k * 100 + i, 4.35, 50.80) for i in range(35)], [(9000 + k * 10 + j, 4.36, 50.81) for j in range(4)])
            for k in range(3)
        ]
        coal_tasks = coalesce_valhalla_r7_tasks(coal_items, src_step=40, tgt_step=60, parent_res=7, max_eff_src_step=80)
        assert sorted((len(t[1]) for t in coal_tasks), reverse=True) == [70, 35]
        assert all(len(t[1]) <= 80 for t in coal_tasks)

        # split_edge_cache_delta + apply_sparse_isochrone_prefilter (direct temp tables via given_table)
        register_core_spatial_udfs(self.db)
        cfg = dict(self.config)
        cfg["global.valhalla_cache_dir"] = (self.tmp_path / "val_iso_cache").as_posix()
        cfg["route_valhalla_sparse_res11.use_isochrones_prefilter"] = True
        cfg["route_valhalla_sparse_res11.isochrone_prefilter_ring_k"] = 1
        cfg["route_valhalla_sparse_res11.isochrone_prefilter_tc_trigger_sec"] = 900
        cfg["route_valhalla_sparse_res11.isochrone_prefilter_tc_max_contour_min"] = 30
        iso_path = resolve_valhalla_cache_paths(cfg)["isochrones_res9_path"]
        iso_path.parent.mkdir(parents=True, exist_ok=True)
        c11_mid_margin = int(h3_int.latlng_to_cell(50.8520, 4.4120, 11))
        c9_mid_margin_ring1 = int(next(iter(h3_int.grid_ring(_h3_int_to_parent(c11_mid_margin, 9), 1))))
        c11_orig_uncov = int(h3_int.latlng_to_cell(50.8250, 4.3750, 11))
        c9_uncov, c8_uncov = _h3_int_to_parent(c11_orig_uncov, 9), _h3_int_to_parent(c11_orig_uncov, 8)
        self.given_table(
            "mock_val09_iso",
            ParquetContractValidator.get_valhalla_isochrones_res9_contract(),
            [
                {"origin_h3": f"{c9_par}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_par}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c9_par}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_mid_margin_ring1}::BIGINT", "mode": "'bicycle'", "min_contour_min": "10::SMALLINT"},
                {"origin_h3": f"{c8_blk}::BIGINT", "origin_res": "8::SMALLINT", "target_res9": f"{c9_par}::BIGINT", "mode": "'auto'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c9_par}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_par}::BIGINT", "mode": "'transit'", "min_contour_min": "15::SMALLINT"},
            ],
        )
        self.db.execute(f"COPY mock_val09_iso TO '{iso_path.as_posix()}' (FORMAT PARQUET)")
        self.given_table("tmp_sparse_origins", {"origin_res11": "BIGINT", "h3_res9": "BIGINT", "block_res8": "BIGINT"}, [
            {"origin_res11": c11_orig, "h3_res9": c9_par, "block_res8": c8_blk},
            {"origin_res11": c11_orig_uncov, "h3_res9": c9_uncov, "block_res8": c8_uncov},
        ])
        self.given_table("tmp_unique_target_anchors_res11", {"target_res11": "BIGINT", "tc_max_s": "INTEGER"}, [
            {"target_res11": c11_mid, "tc_max_s": 0},
            {"target_res11": c11_mid_margin, "tc_max_s": 0},
        ])
        self.given_table("tmp_sparse_block_srcs_flat", {"block_res8": "BIGINT", "origin_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE"}, [
            {"block_res8": c8_blk, "origin_res11": c11_orig, "lon": 4.3550, "lat": 50.8120},
            {"block_res8": c8_uncov, "origin_res11": c11_orig_uncov, "lon": 4.3750, "lat": 50.8250},
        ])
        tgts_schema = {"block_res8": "BIGINT", "target_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE", "elig_walk": "BOOLEAN", "elig_bike": "BOOLEAN", "elig_auto": "BOOLEAN", "is_knn_core_walk": "BOOLEAN", "is_knn_core_bike": "BOOLEAN", "is_knn_core_auto": "BOOLEAN"}
        self.given_table("tmp_sparse_block_tgts_flat", tgts_schema, [
            {"block_res8": c8_blk, "target_res11": c11_mid, "lon": 4.4100, "lat": 50.8500, "elig_walk": False, "elig_bike": True, "elig_auto": True, "is_knn_core_walk": False, "is_knn_core_bike": True, "is_knn_core_auto": True},
            {"block_res8": c8_blk, "target_res11": c11_mid_margin, "lon": 4.4120, "lat": 50.8520, "elig_walk": False, "elig_bike": True, "elig_auto": True, "is_knn_core_walk": False, "is_knn_core_bike": False, "is_knn_core_auto": False},
            {"block_res8": c8_uncov, "target_res11": c11_mid_margin, "lon": 4.4120, "lat": 50.8520, "elig_walk": False, "elig_bike": True, "elig_auto": True, "is_knn_core_walk": False, "is_knn_core_bike": False, "is_knn_core_auto": False},
        ])
        _, _, pf_items = split_edge_cache_delta(self.db, None, "origin_res11", "tmp_sparse_block_srcs_flat", "tmp_sparse_block_tgts_flat", True, iso_prefilter_cfg=cfg)
        kept_pairs = {(s[0], t_id, m) for _, m, s_list, _ in pf_items for s in s_list for t_id in s[3]}
        assert (c11_orig, c11_mid, "auto") in kept_pairs
        assert (c11_orig, c11_mid_margin, "auto") not in kept_pairs
        assert (c11_orig, c11_mid, "bicycle") in kept_pairs and (c11_orig, c11_mid_margin, "bicycle") in kept_pairs
        assert c8_uncov != c8_blk and (c11_orig_uncov, c11_mid_margin, "auto") in kept_pairs

        # Dynamic Dual-Valhalla least-in-flight LB: (a) sequential Round-Robin parity, (b) concurrent routing, (c) failover
        exec_batch_runner._URL_IN_FLIGHT.clear()
        seq_urls: list = []

        def _seq_post(u: str, **kw: object) -> MagicMock:
            seq_urls.append(u)
            return empty_resp

        with patch("requests.Session.post", side_effect=_seq_post):
            call_valhalla_matrix_batch(urls, "auto", srcs_250[:2], tgts_8[:1], timeout_sec=5, src_step=1, tgt_step=1, batch_idx=0, max_eff_src_step=1)
        assert seq_urls == [f"{urls[0]}/sources_to_targets", f"{urls[1]}/sources_to_targets"]
        assert exec_batch_runner._URL_IN_FLIGHT == {}

        u0_entered, u0_release = threading.Event(), threading.Event()
        conc_urls: list = []

        def _conc_post(url: str, **kw: object) -> MagicMock:
            conc_urls.append(url)
            if url.startswith(urls[0]):
                u0_entered.set()
                assert u0_release.wait(timeout=5.0)
            return empty_resp

        with patch("requests.Session.post", side_effect=_conc_post):
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(call_valhalla_matrix_batch, urls, "auto", srcs_250[:1], tgts_8[:1], 5, 1, 1, 0, True, False, None, 1)
                assert u0_entered.wait(timeout=5.0)
                f2 = pool.submit(call_valhalla_matrix_batch, urls, "auto", srcs_250[1:2], tgts_8[:1], 5, 1, 1, 0, True, False, None, 1)
                assert f2.result(timeout=5.0) == []
                u0_release.set()
                assert f1.result(timeout=5.0) == []
        assert conc_urls == [f"{urls[0]}/sources_to_targets", f"{urls[1]}/sources_to_targets"]
        assert exec_batch_runner._URL_IN_FLIGHT == {}

        fail_urls: list = []

        def _fail_first(url: str, **kw: object) -> MagicMock:
            fail_urls.append(url)
            if url.startswith(urls[0]):
                raise requests.ConnectionError("simulated V1 drop")
            return fake_resp

        with patch("requests.Session.post", side_effect=_fail_first):
            res_fo = call_valhalla_matrix_batch(urls, "auto", sources_tagged, targets_union, timeout_sec=5, src_step=20, tgt_step=100, batch_idx=0, max_eff_src_step=80)
        assert fail_urls == [f"{urls[0]}/sources_to_targets", f"{urls[1]}/sources_to_targets"]
        assert res_fo == [(c11_orig, c11_near, "auto", 120, 1200), (c11_near, c11_mid, "auto", 300, 3000)]
        assert exec_batch_runner._URL_IN_FLIGHT == {}

        # fail_on_exhausted=True (5xx+ConnectionError -> raise; HTTP 400 -> terminal no-raise; False -> []) & _probe_single_route_http auto-200 preservation
        with patch("requests.Session.post", side_effect=[MagicMock(status_code=500), requests.ConnectionError("V2 down")]), pytest.raises(RuntimeError, match=r"\[REG-VAL-05\].*\[GLOBAL-ARC-27\]"):
            call_valhalla_matrix_batch(urls, "auto", sources_tagged[:1], targets_union[:1], 5, 20, 100, 0, True, True, [442], 80, fail_on_exhausted=True)
        assert exec_batch_runner._URL_IN_FLIGHT == {}
        with patch("requests.Session.post", side_effect=[MagicMock(status_code=500), requests.ConnectionError("V2 down")]):
            assert call_valhalla_matrix_batch(urls, "auto", sources_tagged[:1], targets_union[:1], 5, 20, 100, 0, True, True, [442], 80) == []
        with patch("requests.Session.post", return_value=MagicMock(status_code=400, json=lambda: {"error_code": 442})):
            assert call_valhalla_matrix_batch(urls, "auto", sources_tagged[:1], targets_union[:1], 5, 20, 100, 0, True, True, [442], 80, fail_on_exhausted=True) == [(c11_orig, c11_near, "auto", -1, -1)]
        with patch("requests.Session.post", return_value=MagicMock(status_code=400, json=lambda: {"error_code": 171})):
            assert call_valhalla_matrix_batch(urls, "auto", sources_tagged[:1], targets_union[:1], 5, 20, 100, 0, True, True, [442], 80, fail_on_exhausted=True) == []
        r_a200, r_t200 = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 420, "length": 3.5}}}), MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 780, "length": 3.1}}})
        with patch("requests.Session.post", side_effect=[r_a200, MagicMock(status_code=500), r_t200]) as mock_pr:
            res_pr = InfraProbesAndManifestMixin._probe_single_route_http(urls, "2026-05-12T08:00", (c9_par, 4.35, 50.80), (c11_mid, 4.41, 50.85), True, True, 15, 9.7, 1000, 0)
        assert [(c.args[0], c.kwargs["json"]["costing"]) for c in mock_pr.call_args_list] == [(f"{urls[0]}/route", "auto"), (f"{urls[0]}/route", "multimodal"), (f"{urls[1]}/route", "multimodal")] and res_pr == (c9_par, c11_mid, 780, 420, 3500)
