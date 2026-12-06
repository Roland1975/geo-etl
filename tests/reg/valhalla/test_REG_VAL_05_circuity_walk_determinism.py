# tests/reg/valhalla/test_REG_VAL_05_circuity_walk_determinism.py

from pathlib import Path
import random
import re
from typing import Any, Dict, List, Tuple
import h3.api.basic_int as h3_int

from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseValhallaTest


class TestRegVal05CircuityWalkDeterminism(BaseValhallaTest):
    """
    [REG-VAL-05], [GLOBAL-ARC-10], [GLOBAL-ARC-23], [GLOBAL-ARC-28] & [GLOBAL-ARC-45]
    Verifies strict bit-for-bit SQL determinism in Stage 38 (src_prio coordinate priority for circuity_walk,
    coupled FIRST(... ORDER BY ...) tie-breakers for barrier_ratio_park_walk & nearest_park_label,
    and ordered SUM(... ORDER BY entity_idx ASC) for IEEE-754 gravity_food_walk) under
    PRAGMA preserve_insertion_order=false and multi-threaded execution.
    """

    def test_REG_VAL_05_circuity_walk_and_stage38_determinism(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["global.active_countries"] = ["*", "BE"]

        c12_o = int(h3_int.latlng_to_cell(50.8120, 4.3550, 12))
        c11_o, c10_o, c9_o, c8_o = (int(h3_int.cell_to_parent(c12_o, r)) for r in (11, 10, 9, 8))

        c12_t1 = int(h3_int.latlng_to_cell(50.8138, 4.3568, 12))
        c11_t1, c10_t1, c9_t1, c8_t1 = (int(h3_int.cell_to_parent(c12_t1, r)) for r in (11, 10, 9, 8))

        c12_p1 = int(h3_int.latlng_to_cell(50.8126, 4.3560, 12))
        c11_p1 = int(h3_int.cell_to_parent(c12_p1, 11))
        c12_p2 = int(h3_int.latlng_to_cell(50.8129, 4.3563, 12))
        c11_p2 = int(h3_int.cell_to_parent(c12_p2, 11))

        food_cells: List[Tuple[int, int, int, int]] = []
        for idx in range(14):
            lat_i = 50.8145 + idx * 0.0004
            lon_i = 4.3575 + idx * 0.0004
            c12_f = int(h3_int.latlng_to_cell(lat_i, lon_i, 12))
            c11_f = int(h3_int.cell_to_parent(c12_f, 11))
            food_cells.append((c12_f, c11_f, 60 + idx * 55, 110 + idx * 40))

        self.given_table(
            "mock_det_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {
                    "magnet_id": f"'{hex(c12_o)[2:]}'", "h3_res12": f"{c12_o}::BIGINT", "h3_res11": f"{c11_o}::BIGINT",
                    "h3_res10": f"{c10_o}::BIGINT", "h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_o}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_o}::BIGINT", "anchor_res9_h3_res12": f"{c12_o}::BIGINT",
                    "street_fr": "'Rue Determinisme'", "road_class": "'residential'", "dist_park_perim_m": "50.0",
                    "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')",
                },
                {
                    "magnet_id": f"'{hex(c12_t1)[2:]}'", "h3_res12": f"{c12_t1}::BIGINT", "h3_res11": f"{c11_t1}::BIGINT",
                    "h3_res10": f"{c10_t1}::BIGINT", "h3_res9": f"{c9_t1}::BIGINT", "h3_res8": f"{c8_t1}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_t1}::BIGINT", "anchor_res9_h3_res12": f"{c12_t1}::BIGINT",
                    "street_fr": "'Rue Cible'", "road_class": "'secondary'", "dist_park_perim_m": "80.0",
                    "geometry": "ST_Multi(ST_GeomFromText('POINT(3924300 3093000)'))::GEOMETRY('EPSG:3035')",
                },
            ],
        )
        orig_rows: List[Dict[str, str]] = [
            {"origin_res11": f"{c11_o}::BIGINT", "anchor_res12": f"{c12_o}::BIGINT", "h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_o}::BIGINT", "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.3550", "lat": "50.8120"},
            {"origin_res11": f"{c11_t1}::BIGINT", "anchor_res12": f"{c12_t1}::BIGINT", "h3_res9": f"{c9_t1}::BIGINT", "h3_res8": f"{c8_t1}::BIGINT", "x_3812": "3924200.0", "y_3812": "3093000.0", "lon": "4.3568", "lat": "50.8138"},
            {"origin_res11": f"{c11_p1}::BIGINT", "anchor_res12": f"{c12_p1}::BIGINT", "h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_o}::BIGINT", "x_3812": "3924120.0", "y_3812": "3093000.0", "lon": "4.3560", "lat": "50.8126"},
            {"origin_res11": f"{c11_p2}::BIGINT", "anchor_res12": f"{c12_p2}::BIGINT", "h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_o}::BIGINT", "x_3812": "3924120.0", "y_3812": "3093000.0", "lon": "4.3563", "lat": "50.8129"},
        ]
        for idx, (c12_f, c11_f, _, _) in enumerate(food_cells):
            orig_rows.append({"origin_res11": f"{c11_f}::BIGINT", "anchor_res12": f"{c12_f}::BIGINT", "h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_o}::BIGINT", "x_3812": f"{3924700.0 + idx * 10.0}", "y_3812": "3093000.0", "lon": f"{4.3575 + idx * 0.0004}", "lat": f"{50.8145 + idx * 0.0004}"})
        self.given_table("mock_det_orig", ParquetContractValidator().get_contract("ov_origins_res11"), orig_rows)
        self.given_table(
            "mock_det_omap",
            ParquetContractValidator().get_contract("ov_origin_res12_to_res11_map"),
            [{"h3_res12": f"{c12_o}::BIGINT", "origin_res11": f"{c11_o}::BIGINT", "anchor_res12": f"{c12_o}::BIGINT", "h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_o}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"}],
        )

        t0d_base: List[Dict[str, str]] = [
            {"entity_id": "'pharm_prio1_b'", "entity_role": "'POI'", "tuple_slug": "'poi_pharmacy__pharmacy'", "label": "'Pharm B'", "target_res11": f"{c11_t1}::BIGINT", "target_res9": f"{c9_t1}::BIGINT", "target_res8": f"{c8_t1}::BIGINT", "x_3812": "3924250.0", "y_3812": "3093000.0", "lon": "4.3568", "lat": "50.8138"},
            {"entity_id": "'pharm_prio1_a'", "entity_role": "'POI'", "tuple_slug": "'poi_pharmacy__pharmacy'", "label": "'Pharm A'", "target_res11": f"{c11_t1}::BIGINT", "target_res9": f"{c9_t1}::BIGINT", "target_res8": f"{c8_t1}::BIGINT", "x_3812": "3924200.0", "y_3812": "3093000.0", "lon": "4.3568", "lat": "50.8138"},
        ]
        for idx, (_, c11_f, _, _) in enumerate(food_cells):
            t0d_base.append({"entity_id": f"'food_{idx:02d}'", "entity_role": "'POI'", "tuple_slug": "'poi_food_and_beverage_store__grocery_store'", "label": f"'Shop {idx:02d}'", "target_res11": f"{c11_f}::BIGINT", "target_res9": f"{c9_o}::BIGINT", "target_res8": f"{c8_o}::BIGINT", "x_3812": f"{3924700.0 + idx * 10.0}", "y_3812": "3093000.0", "lon": f"{4.3575 + idx * 0.0004}", "lat": f"{50.8145 + idx * 0.0004}"})

        t2d_base: List[Dict[str, str]] = [
            {"entity_id": "'park_01'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'", "label": "'Park Zebra'", "anchor_res11": f"{c11_p1}::BIGINT", "x_3812": "3924660.0", "y_3812": "3093000.0", "lon": "4.3560", "lat": "50.8126"},
            {"entity_id": "'park_01'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'", "label": "'Park Alpha'", "anchor_res11": f"{c11_p1}::BIGINT", "x_3812": "3924650.0", "y_3812": "3093000.0", "lon": "4.3560", "lat": "50.8126"},
            {"entity_id": "'park_01'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'", "label": "'Park Zebra'", "anchor_res11": f"{c11_p2}::BIGINT", "x_3812": "3924660.0", "y_3812": "3093000.0", "lon": "4.3563", "lat": "50.8129"},
        ]
        feat_base: List[Dict[str, str]] = [
            {"entity_id": "'mag_prio2_1'", "entity_role": "'POI'", "primary_cat": "'retail'", "secondary_cat": "'bakery'", "tuple_slug": "'poi_bakery__bakery'", "name_fr": "'Boulangerie'", "magnet_id": f"'{hex(c12_t1)[2:]}'", "magnet_ids": f"['{hex(c12_t1)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_t1}::BIGINT", "h3_res11": f"{c11_t1}::BIGINT", "h3_res9": f"{c9_t1}::BIGINT", "h3_res8": f"{c8_t1}::BIGINT"},
        ]
        hw_base: List[Dict[str, str]] = [
            {"entity_id": "'hw_prio3_1'", "target_slug": "'highway_motorway_onramp'", "target_res12": f"{c12_t1}::BIGINT", "x_3812": "3924400.0", "y_3812": "3093000.0"},
        ]
        edges_base: List[Dict[str, str]] = [
            {"origin_res12": f"{c12_o}::BIGINT", "target_res12": f"{c12_t1}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "195::SMALLINT", "network_dist_m": "260"},
            {"origin_res12": f"{c12_o}::BIGINT", "target_res12": f"{c12_p1}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "520::SMALLINT", "network_dist_m": "780"},
            {"origin_res12": f"{c12_o}::BIGINT", "target_res12": f"{c12_p2}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "520::SMALLINT", "network_dist_m": "780"},
        ]
        for c12_f, _, tt_s, dist_m in food_cells:
            edges_base.append({"origin_res12": f"{c12_o}::BIGINT", "target_res12": f"{c12_f}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": f"{tt_s}::SMALLINT", "network_dist_m": f"{dist_m}"})

        rng = random.Random(20260402)
        permutations: List[Tuple[List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]]]] = [
            (t0d_base, t2d_base, feat_base, hw_base, edges_base),
            (list(reversed(t0d_base)), list(reversed(t2d_base)), list(reversed(feat_base)), list(reversed(hw_base)), list(reversed(edges_base))),
            (rng.sample(t0d_base, len(t0d_base)), rng.sample(t2d_base, len(t2d_base)), list(feat_base), list(hw_base), rng.sample(edges_base, len(edges_base))),
        ]

        runs_res: List[Tuple[Any, ...]] = []
        prev_preserve = self.db.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
        prev_threads = self.db.execute("SELECT current_setting('threads')").fetchone()
        try:
            self.db.execute("PRAGMA preserve_insertion_order=false")
            self.db.execute("PRAGMA threads=4")
            for p_idx, (p_t0d, p_t2d, p_feat, p_hw, p_edges) in enumerate(permutations):
                t0d_tbl, t2d_tbl = f"mock_det_t0d_{p_idx}", f"mock_det_t2d_{p_idx}"
                feat_tbl, hw_tbl, edges_tbl = f"mock_det_feat_{p_idx}", f"mock_det_hw_{p_idx}", f"mock_det_edges_{p_idx}"
                self.given_table(t0d_tbl, ParquetContractValidator.get_targets_0d_point_res11_contract(), p_t0d)
                self.given_table(t2d_tbl, ParquetContractValidator().get_contract("ov_targets_2d_single_street"), p_t2d)
                self.given_table(feat_tbl, ParquetContractValidator().get_contract("ov_super_magnet_features"), p_feat)
                self.given_table(hw_tbl, ParquetContractValidator().get_contract("ov_highway_access_targets"), p_hw)
                self.given_table(edges_tbl, ParquetContractValidator.get_tt_edges_res12_contract(), p_edges)

                out_tbl = f"out_tt_det_{p_idx}"
                proc = ComputeTtMatrixRes12Processor(self.db, config=self.config)
                n_rows = proc._build_tt_matrix_res12(
                    magnet_index_expr="mock_det_idx",
                    magnet_features_expr=feat_tbl,
                    hw_targets_expr=hw_tbl,
                    output_table_name=out_tbl,
                    origins_res11_expr="mock_det_orig",
                    origin_map_expr="mock_det_omap",
                    targets_0d_expr=t0d_tbl,
                    targets_2d_s1_expr=t2d_tbl,
                    tt_edges_expr=edges_tbl,
                )
                assert n_rows == 1
                row = self.db.execute(
                    f"SELECT t.circuity_walk, t.barrier_ratio_park_walk, t.gravity_food_walk, a.nearest_park_label "
                    f"FROM {out_tbl} t LEFT JOIN tmp_tt_pivot_aux a ON t.h3_res12 = a.h3_res12 WHERE t.h3_res12 = {c12_o}"
                ).fetchone()
                assert row is not None
                runs_res.append(tuple(row))
                for vname in ("tmp_empty_38_nuis", "tmp_empty_38_t1d", "tmp_empty_38_t2d_sn", "tmp_empty_38_macro", "tmp_empty_38_probes", "tmp_empty_38_pscores", "tmp_empty_38_epoles"):
                    self.db.execute(f"DROP VIEW IF EXISTS {vname}")
                self.db.execute("DROP TABLE IF EXISTS tmp_tt_pivot_aux; DROP TABLE IF EXISTS tmp_tt_road_magnets")
        finally:
            restore_preserve = "true" if (prev_preserve and str(prev_preserve[0]).lower() == "true") else "false"
            restore_threads = int(prev_threads[0]) if prev_threads else 1
            self.db.execute(f"PRAGMA preserve_insertion_order={restore_preserve}")
            self.db.execute(f"PRAGMA threads={restore_threads}")

        assert len(runs_res) == 3 and all(r == runs_res[0] for r in runs_res[1:]), f"Non-deterministic Stage 38 outputs across permutations: {runs_res}"
        circ_val, barrier_val, grav_val, park_lbl = runs_res[0]
        assert circ_val == 1.3, f"Expected src_prio=1 circuity_walk=1.300, got {circ_val}"
        assert barrier_val >= 1.0 and grav_val > 0.0
        assert park_lbl == "Park Alpha", f"Expected deterministic nearest_park_label='Park Alpha', got {park_lbl!r}"

        sql_dir = Path("core/sql/compute_tt_matrix_res12")
        sql_files = sorted(sql_dir.glob("*.sql"))
        assert len(sql_files) >= 4
        for sf in sql_files:
            txt = sf.read_text(encoding="utf-8")
            assert re.search(r"\b(?:LAST|ANY_VALUE)\s*\(", txt, flags=re.IGNORECASE) is None, f"Forbidden unordered aggregate in {sf}"
            for m in re.finditer(r"\bFIRST\s*\(", txt, flags=re.IGNORECASE):
                depth, pos = 1, m.end()
                while pos < len(txt) and depth > 0:
                    depth += 1 if txt[pos] == "(" else (-1 if txt[pos] == ")" else 0)
                    pos += 1
                inner = txt[m.end() : pos - 1]
                assert "ORDER BY" in inner.upper(), f"Unordered FIRST() in {sf}: FIRST({inner})"

        s1_txt = (sql_dir / "01_targets_and_parents.sql").read_text(encoding="utf-8")
        assert "src_prio" in s1_txt
        s2_txt = (sql_dir / "02_tt_matrix_and_edges.sql").read_text(encoding="utf-8")
        assert re.search(r"SUM\([^\n]*ORDER\s+BY\s+entity_idx\s+ASC\)::DOUBLE\s+AS\s+gravity_food_walk", s2_txt, flags=re.IGNORECASE) is not None
