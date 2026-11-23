# tests/reg/valhalla/test_REG_VAL_09_modal_bounds_and_coalescing.py

from unittest.mock import MagicMock, patch
import h3
import h3.api.basic_int as h3_int

from config.settings import load_config
from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.logic_route_valhalla_sparse_res11 import RouteValhallaSparseRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.utils_execution import (
    resolve_valhalla_cache_paths,
    split_edge_cache_delta,
)
from tests.base_test import BaseValhallaTest


class TestRegVal09ModalBoundsAndCoalescing(BaseValhallaTest):
    """
    [REG-VAL-09] Validates modal Euclidean reachability bounds (max_walk_euclid_m, max_bike_euclid_m,
    max_auto_euclid_m), H3 Res 7 matrix coalescing, post-matrix allowed_tgts filtering, and eff_src_step.
    """

    def test_REG_VAL_09_modal_euclid_bounds_and_matrix_coalescing(self) -> None:
        prod_cfg = load_config(apply_override=False)
        assert float(prod_cfg["route_valhalla_sparse_res11.max_walk_euclid_m"]) == 4500.0
        assert float(prod_cfg["route_valhalla_sparse_res11.max_bike_euclid_m"]) == 5500.0
        assert float(prod_cfg["route_valhalla_sparse_res11.max_auto_euclid_m"]) == 12000.0
        assert float(prod_cfg["probe_regional_macro_routes.max_walk_euclid_m"]) == 5000.0
        assert float(prod_cfg["probe_regional_macro_routes.max_bike_euclid_m"]) == 6000.0

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_orig = lat_fn(50.8120, 4.3550, 11)
        raw_near = lat_fn(50.8150, 4.3600, 11)
        raw_mid = lat_fn(50.8500, 4.4100, 11)
        raw_border = lat_fn(50.8120, 4.5180, 11)
        raw_far = lat_fn(50.9400, 4.5500, 11)
        c11_orig = raw_orig if isinstance(raw_orig, int) else int(raw_orig, 16)
        c11_near = raw_near if isinstance(raw_near, int) else int(raw_near, 16)
        c11_mid = raw_mid if isinstance(raw_mid, int) else int(raw_mid, 16)
        c11_border = raw_border if isinstance(raw_border, int) else int(raw_border, 16)
        c11_far = raw_far if isinstance(raw_far, int) else int(raw_far, 16)
        c8_blk = _h3_int_to_parent(c11_orig, 8)
        c9_par = _h3_int_to_parent(c11_orig, 9)

        orig_tbl = self.given_table(
            "mock_val09_origins",
            ParquetContractValidator.get_origins_res11_contract(),
            [
                {
                    "origin_res11": f"{c11_orig}::BIGINT",
                    "h3_res9": f"{c9_par}::BIGINT",
                    "h3_res8": f"{c8_blk}::BIGINT",
                    "x_3812": "650000.0",
                    "y_3812": "665000.0",
                    "lon": "4.3550",
                    "lat": "50.8120",
                    "is_true_intersection": "TRUE",
                    "flow_direction": "'TWOWAY'",
                    "n_child_res12": "3",
                }
            ],
        )
        t0d_tbl = self.given_table(
            "mock_val09_t0d",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [
                {
                    "entity_id": "'poi_mid_5km'",
                    "tuple_slug": "'poi_government_office__town_hall'",
                    "target_res11": f"{c11_mid}::BIGINT",
                    "x_3812": "655000.0",
                    "y_3812": "665000.0",
                    "lon": "4.4100",
                    "lat": "50.8500",
                },
                {
                    "entity_id": "'poi_border_11_5km'",
                    "tuple_slug": "'poi_government_office__town_hall'",
                    "target_res11": f"{c11_border}::BIGINT",
                    "x_3812": "661500.0",
                    "y_3812": "665000.0",
                    "lon": "4.5180",
                    "lat": "50.8120",
                },
                {
                    "entity_id": "'poi_far_15km'",
                    "tuple_slug": "'poi_government_office__town_hall'",
                    "target_res11": f"{c11_far}::BIGINT",
                    "x_3812": "665000.0",
                    "y_3812": "665000.0",
                    "lon": "4.5500",
                    "lat": "50.9400",
                },
            ],
        )

        cfg = dict(self.config)
        cfg["route_valhalla_sparse_res11.max_walk_euclid_m"] = 4500.0
        cfg["route_valhalla_sparse_res11.max_bike_euclid_m"] = 5500.0
        cfg["route_valhalla_sparse_res11.max_auto_euclid_m"] = 12000.0

        proc35 = RouteValhallaSparseRes11Processor(self.db, config=cfg)
        batches35 = proc35._prepare_sparse_blocks(orig_tbl, t0d_tbl, None, None, None)
        assert len(batches35) == 1
        _, _, t_map35 = batches35[0]
        assert [t[0] for t in t_map35["pedestrian"]] == []
        assert [t[0] for t in t_map35["bicycle"]] == [c11_mid]
        assert [t[0] for t in t_map35["auto"]] == [c11_mid, c11_border] and c11_far not in [t[0] for t in t_map35["auto"]]

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "sources_to_targets": [
                [
                    {"to_index": 0, "time": 120, "distance": 1.2},
                    {"to_index": 1, "time": 240, "distance": 2.4},
                ],
                [
                    {"to_index": 0, "time": 180, "distance": 1.8},
                    {"to_index": 1, "time": 300, "distance": 3.0},
                ],
            ]
        }
        sources_tagged: list = [
            (c11_orig, 4.35, 50.80, frozenset({c11_near})),
            (c11_near, 4.36, 50.80, frozenset({c11_Near_or_Mid := c11_mid})),
        ]
        targets_union = [(c11_near, 4.36, 50.80), (c11_Near_or_Mid, 4.41, 50.80)]

        with patch("requests.Session.post", return_value=fake_resp) as mock_post:
            edges_35 = RouteValhallaSparseRes11Processor._call_valhalla_sparse_batch(
                ["http://valhalla1:8002", "http://valhalla2:8002"],
                "auto",
                sources_tagged,
                targets_union,
                timeout_sec=5,
                src_step=20,
                tgt_step=100,
                batch_idx=1,
            )
            assert mock_post.call_count == 1
            assert edges_35 == [
                (c11_orig, c11_near, "auto", 120, 1200),
                (c11_near, c11_mid, "auto", 300, 3000),
            ]

            edges_36 = ProbeRegionalMacroRoutesProcessor._call_valhalla_macro_batch(
                ["http://valhalla1:8002", "http://valhalla2:8002"],
                "auto",
                sources_tagged,
                targets_union,
                timeout_sec=5,
                src_step=25,
                tgt_step=80,
                batch_idx=0,
            )
            assert edges_36 == [
                (c11_orig, c11_near, "auto", 120, 1200),
                (c11_near, c11_mid, "auto", 300, 3000),
            ]

        cfg["global.valhalla_cache_dir"] = (self.tmp_path / "val_iso_cache").as_posix()
        cfg["route_valhalla_sparse_res11.use_isochrones_prefilter"] = True
        cfg["route_valhalla_sparse_res11.isochrone_prefilter_ring_k"] = 1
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
        orig_tbl2 = self.given_table(
            "mock_val09_origins_2",
            ParquetContractValidator.get_origins_res11_contract(),
            [
                {"origin_res11": f"{c11_orig}::BIGINT", "h3_res9": f"{c9_par}::BIGINT", "h3_res8": f"{c8_blk}::BIGINT", "x_3812": "650000.0", "y_3812": "665000.0", "lon": "4.3550", "lat": "50.8120", "is_true_intersection": "TRUE", "flow_direction": "'TWOWAY'", "n_child_res12": "3"},
                {"origin_res11": f"{c11_orig_uncov}::BIGINT", "h3_res9": f"{c9_uncov}::BIGINT", "h3_res8": f"{c8_uncov}::BIGINT", "x_3812": "651400.0", "y_3812": "666400.0", "lon": "4.3750", "lat": "50.8250", "is_true_intersection": "TRUE", "flow_direction": "'TWOWAY'", "n_child_res12": "1"},
            ],
        )
        t0d_tbl_pf = self.given_table(
            "mock_val09_t0d_pf",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [
                {"entity_id": "'poi_mid_5km'", "tuple_slug": "'poi_government_office__town_hall'", "target_res11": f"{c11_mid}::BIGINT", "x_3812": "655000.0", "y_3812": "665000.0", "lon": "4.4100", "lat": "50.8500"},
                {"entity_id": "'poi_mid_margin_5_2km'", "tuple_slug": "'poi_government_office__town_hall'", "target_res11": f"{c11_mid_margin}::BIGINT", "x_3812": "655200.0", "y_3812": "665000.0", "lon": "4.4120", "lat": "50.8520"},
            ],
        )
        proc35_pf = RouteValhallaSparseRes11Processor(self.db, config=cfg)
        proc35_pf._prepare_sparse_blocks(orig_tbl2, t0d_tbl_pf, "tmp_empty_35_t1d", "tmp_empty_35_t2d_s1", "tmp_empty_35_t2d_sn", skip_py_fetch=True)
        _, _, pf_items = split_edge_cache_delta(
            self.db, None, "origin_res11", "tmp_sparse_block_srcs_flat", "tmp_sparse_block_tgts_flat",
            True, iso_prefilter_cfg=cfg,
        )
        kept_pairs = {(s[0], t_id, m) for _, m, s_list, _ in pf_items for s in s_list for t_id in s[3]}
        assert (c11_orig, c11_mid, "auto") in kept_pairs
        assert (c11_orig, c11_mid_margin, "auto") not in kept_pairs
        assert (c11_orig, c11_mid, "bicycle") in kept_pairs and (c11_orig, c11_mid_margin, "bicycle") in kept_pairs
        assert c8_uncov != c8_blk and (c11_orig_uncov, c11_mid_margin, "auto") in kept_pairs
