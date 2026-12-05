# tests/reg/valhalla/test_REG_VAL_07_knn_tuple_selection_and_no_shadowing.py

import csv
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int

from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from tests.base_test import BaseValhallaTest


class TestRegVal07KnnTupleSelectionAndNoShadowing(BaseValhallaTest):
    """[REG-VAL-07] Validates CSV/INI 813-tuple contract, INFRA Stage 50 anti-shadowing & Zero-HTTP Stage 37 K-NN preservation."""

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
        assert int(self.config["infra_build_routing_pillars.valhalla_fetch_margin_cap"]) == 2
        for k in ("route_valhalla_sparse_res11.max_local_targets", "probe_regional_macro_routes.max_macro_targets", "probe_regional_macro_routes.macro_max_per_cat"):
            assert k not in self.config

        sql_s50 = Path("core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql").read_text(encoding="utf-8")
        assert "PARTITION BY bc.block_res8, u.quota_group_slug, u.entity_id" in sql_s50
        assert "PARTITION BY block_res8, quota_group_slug, target_res11" in sql_s50
        assert "rk_topo <= knn_quota" in sql_s50 and "{valhalla_fetch_margin_cap}" in sql_s50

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
        c11_orig, c9, c8, c6 = (int(h3_int.cell_to_parent(c12_orig, r)) for r in (11, 9, 8, 6))
        c12_child = next(c for c in sorted(int(x) for x in h3_int.cell_to_children(c11_orig, 12)) if c != c12_orig)
        tile_hex = f"{c6:x}"
        self.config["global.pinned_res6_scope"] = tile_hex

        self.given_table(
            "mock_v07_orig", ParquetContractValidator.get_origins_res11_contract(),
            [{"origin_res11": f"{c11_orig}::BIGINT", "anchor_res12": f"{c12_orig}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "2::SMALLINT", "max_orig_offset_m": "133.0", "x_3812": "649000.0", "y_3812": "665000.0", "lon": "4.3500", "lat": "50.8000"}],
        )
        self.db.execute(f"COPY mock_v07_orig TO '{(orig_dir / 'origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_v07_map", ParquetContractValidator.get_origin_res12_to_res11_map_contract(),
            [
                {"h3_res12": f"{c12_orig}::BIGINT", "origin_res11": f"{c11_orig}::BIGINT", "anchor_res12": f"{c12_orig}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0", "oneway_penalty_factor": "1.0"},
                {"h3_res12": f"{c12_child}::BIGINT", "origin_res11": f"{c11_orig}::BIGINT", "anchor_res12": f"{c12_orig}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "133.0", "oneway_penalty_factor": "1.0"},
            ],
        )
        self.db.execute(f"COPY mock_v07_map TO '{(orig_dir / 'origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")

        hosp_near_cells = [int(h3_int.latlng_to_cell(50.8150 + i * 0.0020, 4.3600, 11)) for i in range(2)]
        coloc_lats = [50.8300 + i * 0.0020 for i in range(3)]
        coloc_cells = [int(h3_int.latlng_to_cell(lat, 4.3700, 11)) for lat in coloc_lats]
        coloc_r12_cells = [int(h3_int.latlng_to_cell(lat, 4.3700, 12)) for lat in coloc_lats]

        t0d_rows: List[Dict[str, Any]] = [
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

        v3p = resolve_valhalla_v3_cache_paths(self.config)
        for dk in ("edges_res11_dir", "macro_edges_res9_dir"):
            Path(v3p[dk]).mkdir(parents=True, exist_ok=True)
        sp_rows = [
            {"origin_res11": c11_orig, "target_res11": tc, "mode": f"'{m}'", "travel_time_sec": tt, "network_dist_m": dist}
            for tc, tt, dist in ([(hc, 2000, 2500) for hc in hosp_near_cells] + [(cc, 2400, 3000) for cc in coloc_cells[:2]])
            for m in ("auto", "bicycle", "pedestrian")
        ]
        mc_rows = [{"parent_res9": c9, "target_res11": coloc_cells[0], "mode": "'auto'", "travel_time_sec": 2400, "network_dist_m": 3000}]
        p_sp = self.given_parquet("v07_sp_v3", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), sp_rows, filename="v07_sp_v3.parquet")
        p_mc = self.given_parquet("v07_mc_v3", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), mc_rows, filename="v07_mc_v3.parquet")
        (Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "edges_res11", str(v3p["osm_graph_hash"]))).write_bytes(p_sp.read_bytes())
        (Path(v3p["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "macro_edges_res9", str(v3p["osm_graph_hash"]))).write_bytes(p_mc.read_bytes())

        mock_post.side_effect = AssertionError("0 HTTP allowed in ISO Stage 37")
        deps = {"prep_origins_res11": orig_dir, "prep_targets_0d_point": t0d_dir, "prep_targets_1d_line": t1d_dir, "prep_targets_2d_single_street": t2d_s1_dir, "prep_targets_2d_multi_street": t2d_sn_dir}
        run_backprop_tt_edges_res12(self.config, run_dir, "backprop_tt_edges_res12", deps)
        assert mock_post.call_count == 0
        bp_pq = (get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12") / "res12_tt_edges.parquet").as_posix()
        bp_targets = {int(r[0]) for r in self.db.execute(f"SELECT DISTINCT target_res12 FROM read_parquet('{bp_pq}')").fetchall()}
        assert set(coloc_r12_cells[:2]).issubset(bp_targets) and coloc_r12_cells[2] not in bp_targets
        hosp_r12_0 = int(h3_int.latlng_to_cell(50.8150, 4.3600, 12))
        tc_row = self.db.execute(
            f"SELECT travel_time_sec FROM read_parquet('{bp_pq}') WHERE origin_res12 = {c12_child} AND target_res12 = {hosp_r12_0} AND mode = 'transit'"
        ).fetchone()
        assert tc_row == (round(133.0 / 1.33) + 180 + round(2500.0 / 6.5),)
