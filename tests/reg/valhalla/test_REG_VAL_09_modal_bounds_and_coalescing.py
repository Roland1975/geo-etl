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
from core.udfs.udfs_matrix import _h3_int_to_parent
import core.utils.execution.exec_batch_runner as exec_batch_runner
from core.utils.utils_execution import (
    call_valhalla_matrix_batch,
    coalesce_valhalla_r7_tasks,
)
from tests.base_test import BaseValhallaTest


class TestRegVal09ModalBoundsAndCoalescing(BaseValhallaTest):
    """
    [REG-VAL-09] Validates modal Euclidean reachability bounds (INFRA Stage 50), H3 Res 7 matrix coalescing,
    post-matrix allowed_tgts filtering, eff_src_step cap, Dual-Valhalla least-in-flight LB, and fail_on_exhausted.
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
