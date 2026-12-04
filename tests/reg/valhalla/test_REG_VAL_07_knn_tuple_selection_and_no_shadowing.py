# tests/reg/valhalla/test_REG_VAL_07_knn_tuple_selection_and_no_shadowing.py

import csv
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from executors.exec_probe_regional_macro_routes import run as run_probe_regional_macro_routes
from executors.exec_route_valhalla_sparse_res11 import run as run_route_valhalla_sparse_res11
from tests.base_test import BaseValhallaTest


class TestRegVal07KnnTupleSelectionAndNoShadowing(BaseValhallaTest):
    """[REG-VAL-07] Validates CSV/INI 813-tuple contract, Variant B 2D polygon quotas, and intra-cell/co-located deduplication."""

    @patch("requests.Session.post")
    def test_REG_VAL_07_knn_tuple_selection_and_no_shadowing(self, mock_post: MagicMock) -> None:
        csv_lines = [ln for ln in Path("config/csv/routing_tuples_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        rows = list(csv.DictReader(csv_lines))
        assert len(rows) == 813 and "knn_safety_margin" in rows[0] and "quota_group_slug" in rows[0]
        s0_active = [r for r in rows if r["routing_stratum"] == "STRATUM_0_DISCRETE_POLE"]
        nms_active = [r for r in rows if r["entity_role"] == "NMS_POLE"]
        assert len(s0_active) == 69 and len(nms_active) == 6
        assert all(r["enabled"].lower() == "true" and int(r["knn_quota"]) >= 1 and int(r["knn_safety_margin"]) in (0, 1, 2) for r in (*s0_active, *nms_active))
        assert sum(int(r["knn_quota"]) for r in s0_active) == 122 and sum(int(r["knn_quota"]) + int(r["knn_safety_margin"]) for r in s0_active) == 150
        grp_quotas = {r["quota_group_slug"]: (int(r["knn_quota"]), int(r["knn_safety_margin"])) for r in s0_active}
        assert len(grp_quotas) == 21 and sum(q for q, _ in grp_quotas.values()) == 35 and sum(q + m for q, m in grp_quotas.values()) == 46
        assert grp_quotas["supermarket_anchor"] == (2, 1) and grp_quotas["edu_kindergarten_primary"] == (2, 1)
        assert int(self.config["route_valhalla_sparse_res11.valhalla_fetch_margin_cap"]) == 2
        for k in ("route_valhalla_sparse_res11.max_local_targets", "probe_regional_macro_routes.max_macro_targets", "probe_regional_macro_routes.macro_max_per_cat"):
            assert k not in self.config

        self.config["global.export_parquet"] = True
        self.config["backprop_tt_edges_res12.max_edge_tt_sec"] = 1800
        run_dir = self.tmp_path / "data" / "runs" / "ISO_VAL07_TEST"
        orig_dir = get_stage_run_dir(self.config, run_dir, "prep_origins_res11")
        t0d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point")
        t1d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_1d_line")
        t2d_s1_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_2d_single_street")
        t2d_sn_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_2d_multi_street")
        for d in (orig_dir, t0d_dir, t1d_dir, t2d_s1_dir, t2d_sn_dir):
            d.mkdir(parents=True, exist_ok=True)

        c12_orig = int(h3_int.latlng_to_cell(50.8000, 4.3500, 12))
        c11_orig, c9, c8 = (int(h3_int.cell_to_parent(c12_orig, r)) for r in (11, 9, 8))
        c12_child = next(c for c in sorted(int(x) for x in h3_int.cell_to_children(c11_orig, 12)) if c != c12_orig)

        self.given_table(
            "mock_v07_orig",
            ParquetContractValidator.get_origins_res11_contract(),
            [{"origin_res11": f"{c11_orig}::BIGINT", "anchor_res12": f"{c12_orig}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "2::SMALLINT", "max_orig_offset_m": "133.0", "x_3812": "649000.0", "y_3812": "665000.0", "lon": "4.3500", "lat": "50.8000"}],
        )
        self.db.execute(f"COPY mock_v07_orig TO '{(orig_dir / 'origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_v07_map",
            ParquetContractValidator.get_origin_res12_to_res11_map_contract(),
            [
                {"h3_res12": f"{c12_orig}::BIGINT", "origin_res11": f"{c11_orig}::BIGINT", "anchor_res12": f"{c12_orig}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0", "oneway_penalty_factor": "1.0"},
                {"h3_res12": f"{c12_child}::BIGINT", "origin_res11": f"{c11_orig}::BIGINT", "anchor_res12": f"{c12_orig}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "133.0", "oneway_penalty_factor": "1.0"},
            ],
        )
        self.db.execute(f"COPY mock_v07_map TO '{(orig_dir / 'origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")

        c11_bar = int(h3_int.latlng_to_cell(50.8015, 4.3500, 11))
        park_coords = [
            ("park_1", 50.8030, 4.3500, 649100.0), ("park_1", 50.8045, 4.3500, 649110.0), ("park_1", 50.8060, 4.3500, 649120.0),
            ("park_2", 50.8075, 4.3500, 649200.0), ("park_3", 50.8090, 4.3500, 649300.0), ("park_4", 50.8105, 4.3500, 649400.0), ("park_5", 50.8120, 4.3500, 649500.0),
        ]
        park_cells = [int(h3_int.latlng_to_cell(lat, lon, 11)) for _, lat, lon, _ in park_coords]
        sn_rows: List[Dict[str, Any]] = [
            {
                "target_node_id": f"{idx + 1}::BIGINT", "entity_id": f"'{pid}'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'",
                "entry_strategy": "'PATH_CROSSING_OR_FACADE'", "tier_rule": "'R2_3_AT_RES11'", "target_h3_res": "11::SMALLINT",
                "target_h3_cell": f"{park_cells[idx]}::BIGINT", "anchor_res11": f"{park_cells[idx]}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                "x_3812": f"{xv}", "y_3812": "665000.0", "lon": f"{lon}", "lat": f"{lat}",
                "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'1200:4500'", "auto_s_m": "'600:4500'",
            }
            for idx, (pid, lat, lon, xv) in enumerate(park_coords)
        ]
        hosp_near_cells = [int(h3_int.latlng_to_cell(50.8150 + i * 0.0020, 4.3600, 11)) for i in range(6)]
        sn_rows.append({
            "target_node_id": "99::BIGINT", "entity_id": "'hosp_bld_near_1'", "entity_role": "'BUILDING'", "tuple_slug": "'bld_medical__hospital'",
            "entry_strategy": "'ADDR_OR_FACADE'", "tier_rule": "'R1_1_AT_RES11'", "target_h3_res": "11::SMALLINT",
            "target_h3_cell": f"{hosp_near_cells[0]}::BIGINT", "anchor_res11": f"{hosp_near_cells[0]}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
            "x_3812": "649600.0", "y_3812": "665000.0", "lon": "4.3600", "lat": "50.8150",
            "walk_s_m": "'900:1200'", "bike_s_m": "'900:4000'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:8000'",
        })
        self.given_table("mock_v07_sn", ParquetContractValidator.get_targets_2d_multi_street_contract(), sn_rows)
        self.db.execute(f"COPY mock_v07_sn TO '{(t2d_sn_dir / 'targets_2d_multi_street.parquet').as_posix()}' (FORMAT PARQUET)")

        coloc_lats = [50.8300 + i * 0.0020 for i in range(3)]
        coloc_cells = [int(h3_int.latlng_to_cell(lat, 4.3700, 11)) for lat in coloc_lats]
        coloc_r12_cells = [int(h3_int.latlng_to_cell(lat, 4.3700, 12)) for lat in coloc_lats]

        t0d_rows: List[Dict[str, Any]] = [
            {
                "entity_id": "'bar_10m'", "entity_role": "'POI'", "tuple_slug": "'poi_bar__bar'",
                "target_res11": f"{c11_bar}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                "x_3812": "649010.0", "y_3812": "665000.0", "lon": "4.3500", "lat": "50.8015",
                "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'0:0'", "auto_s_m": "'0:0'",
            },
            {
                "entity_id": "'tram_stop_0'", "entity_role": "'TRANSIT_STOP'", "tuple_slug": "'stop_stib__stop_tram'",
                "target_res11": f"{c11_orig}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                "x_3812": "649000.0", "y_3812": "665000.0", "lon": "4.3500", "lat": "50.8000",
                "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'0:0'", "auto_s_m": "'0:0'",
            },
        ]
        for i, hc in enumerate(hosp_near_cells):
            t0d_rows.append({
                "entity_id": f"'hosp_near_{i + 1}'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'",
                "target_res11": f"{hc}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                "x_3812": f"{649600.0 + i * 10.0}", "y_3812": "665000.0", "lon": "4.3600", "lat": f"{50.8150 + i * 0.0020}",
                "walk_s_m": "'900:1200'", "bike_s_m": "'900:4000'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:8000'",
            })
        for i, cc in enumerate(coloc_cells):
            for eid, slug, wm, bm, tm, am in (
                (f"hosp_far_{i + 1}", "poi_hospital__hospital", "900:1200", "900:4000", "1800:8000", "900:8000"),
                (f"pharm_{i + 1}", "poi_pharmacy_and_drug_store__pharmacy", "600:800", "600:2000", "0:0", "600:3500"),
                (f"th_{i + 1}", "poi_government_office__town_hall", "900:1200", "900:3500", "1800:8000", "900:6000"),
            ):
                t0d_rows.append({
                    "entity_id": f"'{eid}'", "entity_role": "'POI'", "tuple_slug": f"'{slug}'",
                    "target_res11": f"{cc}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                    "x_3812": f"{649700.0 + i * 10.0}", "y_3812": "665000.0", "lon": "4.3700", "lat": f"{coloc_lats[i]}",
                    "walk_s_m": f"'{wm}'", "bike_s_m": f"'{bm}'", "tc_s_m": f"'{tm}'", "auto_s_m": f"'{am}'",
                })
        self.given_table("mock_v07_0d", ParquetContractValidator.get_targets_0d_point_res11_contract(), t0d_rows)
        self.db.execute(f"COPY mock_v07_0d TO '{(t0d_dir / 'targets_0d_point_res11.parquet').as_posix()}' (FORMAT PARQUET)")

        def _valhalla_side_effect(url: str, json: Any = None, timeout: int = 30) -> MagicMock:
            resp = MagicMock(status_code=200)
            if url.endswith("/sources_to_targets") and isinstance(json, dict):
                srcs, tgts = json.get("sources", []), json.get("targets", [])
                mat = [
                    [
                        {"to_index": ti, "time": (300 if float(t_pt["lat"]) < 50.8140 else (2000 if float(t_pt["lat"]) < 50.8280 else 2400)), "distance": (0.4 if float(t_pt["lat"]) < 50.8140 else (2.5 if float(t_pt["lat"]) < 50.8280 else 3.0))}
                        for ti, t_pt in enumerate(tgts)
                    ]
                    for _ in srcs
                ]
                resp.json.return_value = {"sources_to_targets": mat}
            else:
                resp.json.return_value = {"trip": {"summary": {"time": 600, "length": 5.0}}}
            return resp

        mock_post.side_effect = _valhalla_side_effect
        deps = {"prep_origins_res11": orig_dir, "prep_targets_0d_point": t0d_dir, "prep_targets_1d_line": t1d_dir, "prep_targets_2d_single_street": t2d_s1_dir, "prep_targets_2d_multi_street": t2d_sn_dir}
        run_route_valhalla_sparse_res11(self.config, run_dir, "route_valhalla_sparse_res11", deps)
        run_probe_regional_macro_routes(self.config, run_dir, "probe_regional_macro_routes", deps)
        sp_dir = get_stage_run_dir(self.config, run_dir, "route_valhalla_sparse_res11")
        mac_dir = get_stage_run_dir(self.config, run_dir, "probe_regional_macro_routes")
        run_backprop_tt_edges_res12(self.config, run_dir, "backprop_tt_edges_res12", {**deps, "route_valhalla_sparse_res11": sp_dir, "probe_regional_macro_routes": mac_dir})
        bp_dir = get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12")

        sp_targets = {int(r[0]) for r in self.db.execute(f"SELECT DISTINCT target_res11 FROM read_parquet('{(sp_dir / 'sparse_edges_res11.parquet').as_posix()}')").fetchall()}
        assert c11_bar not in sp_targets and park_cells[0] in sp_targets and park_cells[1] not in sp_targets and park_cells[2] not in sp_targets
        assert set(park_cells[3:6]).issubset(sp_targets) and park_cells[6] not in sp_targets
        assert set(hosp_near_cells[:2]).issubset(sp_targets) and set(coloc_cells[:2]).issubset(sp_targets)
        rep_35 = (sp_dir / "reports" / "01_report_valhalla_sparse_and_shortcircuits.txt").read_text(encoding="utf-8")
        assert "CROSS_MATRIX_LEVEL_STRATUM_FUNCTIONAL_GROUPS" in rep_35 and "VALHALLA_TARGETS_IMPACT_PER_BLOCK_RES8" in rep_35

        mac_th_targets = {int(r[0]) for r in self.db.execute(f"SELECT DISTINCT target_res11 FROM read_parquet('{(mac_dir / 'macro_edges_res9.parquet').as_posix()}') WHERE tuple_slug = 'poi_government_office__town_hall'").fetchall()}
        assert coloc_cells[0] in mac_th_targets
        bp_pq = (bp_dir / "res12_tt_edges.parquet").as_posix()
        bp_targets = {int(r[0]) for r in self.db.execute(f"SELECT DISTINCT target_res12 FROM read_parquet('{bp_pq}')").fetchall()}
        assert set(coloc_r12_cells[:2]).issubset(bp_targets) and coloc_r12_cells[2] not in bp_targets
        hosp_r12_0 = int(h3_int.latlng_to_cell(50.8150, 4.3600, 12))
        tc_row = self.db.execute(
            f"SELECT travel_time_sec FROM read_parquet('{bp_pq}') WHERE origin_res12 = {c12_child} AND target_res12 = {hosp_r12_0} AND mode = 'transit'"
        ).fetchone()
        assert tc_row == (round(133.0 / 1.33) + 180 + round(2500.0 / 6.5),)
