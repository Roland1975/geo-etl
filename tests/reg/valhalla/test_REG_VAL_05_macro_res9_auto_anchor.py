# tests/reg/valhalla/test_REG_VAL_05_macro_res9_auto_anchor.py

from pathlib import Path
from typing import Dict, List, Tuple
from unittest.mock import MagicMock, patch
import h3
import requests

from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseValhallaTest


class TestRegVal05MacroRes9AutoAnchor(BaseValhallaTest):
    """[REG-VAL-05] Validates Stage 36 parent_res9 auto-routable anchor election, fallback preservation and coverage probe."""

    @patch("requests.Session.post")
    def test_REG_VAL_05_macro_res9_auto_anchor_election_and_coverage(self, mock_post: MagicMock) -> None:
        sql_text = Path("core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql").read_text(encoding="utf-8")
        assert sql_text.index("PEDESTRIAN_ONLY") < sql_text.index("is_true_intersection")

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        children_fn = h3.cell_to_children if hasattr(h3, "cell_to_children") else getattr(h3, "h3_to_children")

        base_pts = [
            (50.810, 4.350),
            (50.816, 4.350),
            (50.822, 4.350),
            (50.828, 4.350),
            (50.834, 4.350),
            (50.840, 4.350),
        ]
        r9_cells: List[int] = []
        r8_cells: List[int] = []
        r11_by_r9: List[List[int]] = []
        for lat_p, lon_p in base_pts:
            raw9 = lat_fn(lat_p, lon_p, 9)
            r9_hex = raw9 if isinstance(raw9, str) else hex(raw9)[2:]
            r9_int = int(r9_hex, 16)
            raw8 = parent_fn(r9_hex, 8)
            r8_int = raw8 if isinstance(raw8, int) else int(raw8, 16)
            kids = sorted(c if isinstance(c, int) else int(c, 16) for c in children_fn(r9_hex, 11))
            r9_cells.append(r9_int)
            r8_cells.append(r8_int)
            r11_by_r9.append(kids)
        assert len(set(r9_cells)) == 6

        p_a, p_b, p_c, p_d, p_e, p_f = r9_cells
        b_a, b_b, b_c, b_d, b_e, b_f = r8_cells
        k_a, k_b, k_c, k_d, k_e, k_f = r11_by_r9

        # lat < 50.80 encodes non-auto-routable coordinates for the Valhalla mock
        raw_specs: List[Tuple[int, int, int, str, str, bool, int, float]] = [
            # Parent A: PEDESTRIAN_ONLY intersection (n=10) beaten by residential TWOWAY non-intersection (n=1)
            (k_a[0], p_a, b_a, "pedestrian", "PEDESTRIAN_ONLY", True, 10, 50.7501),
            (k_a[1], p_a, b_a, "residential", "TWOWAY", False, 1, 50.8101),
            # Parent B: PEDESTRIAN_ONLY intersection beaten by secondary ONEWAY_FWD non-intersection
            (k_b[0], p_b, b_b, "pedestrian", "PEDESTRIAN_ONLY", True, 8, 50.7502),
            (k_b[1], p_b, b_b, "secondary", "ONEWAY_FWD", False, 1, 50.8161),
            # Parent C: Tier 0 (residential ONEWAY_FWD) beats Tier 1 (living_street TWOWAY) and Tier 2 (unclassified TWOWAY intersection)
            (k_c[0], p_c, b_c, "unclassified", "TWOWAY", True, 9, 50.8220),
            (k_c[1], p_c, b_c, "living_street", "TWOWAY", True, 6, 50.8221),
            (k_c[2], p_c, b_c, "residential", "ONEWAY_FWD", False, 1, 50.8222),
            # Parent D: cycleway TWOWAY intersection beaten by living_street ONEWAY_FWD
            (k_d[0], p_d, b_d, "cycleway", "TWOWAY", True, 7, 50.7504),
            (k_d[1], p_d, b_d, "living_street", "ONEWAY_FWD", False, 1, 50.8281),
            # Parent E: intra-Tier 0 (TWOWAY > ONEWAY_FWD, then is_true_intersection > n_child_res12 DESC > origin_res11 ASC)
            (k_e[0], p_e, b_e, "primary", "ONEWAY_FWD", True, 12, 50.8340),
            (k_e[1], p_e, b_e, "residential", "TWOWAY", False, 15, 50.8341),
            (k_e[2], p_e, b_e, "residential", "TWOWAY", True, 3, 50.8342),
            (k_e[3], p_e, b_e, "residential", "TWOWAY", True, 5, 50.8343),
            (k_e[4], p_e, b_e, "residential", "TWOWAY", True, 5, 50.8344),
            # Parent F: 100% PEDESTRIAN_ONLY cell preserved with is_auto_routable=FALSE
            (k_f[0], p_f, b_f, "pedestrian", "PEDESTRIAN_ONLY", True, 4, 50.7506),
        ]
        orig_rows: List[Dict[str, str]] = [
            {
                "origin_res11": f"{o11}::BIGINT",
                "anchor_res12": f"{o11}::BIGINT",
                "h3_res9": f"{r9}::BIGINT",
                "h3_res8": f"{r8}::BIGINT",
                "road_class": f"'{rcls}'",
                "flow_direction": f"'{fdir}'",
                "is_true_intersection": "TRUE" if is_int else "FALSE",
                "n_child_res12": f"{n_c}::SMALLINT",
                "max_orig_offset_m": "5.0",
                "x_3812": "649000.0",
                "y_3812": "665000.0",
                "lon": "4.3500",
                "lat": f"{lat_v}",
            }
            for o11, r9, r8, rcls, fdir, is_int, n_c, lat_v in raw_specs
        ]
        self.given_table("mock_v05_origins_r11", ParquetContractValidator.get_origins_res11_contract(), orig_rows)

        tgt_raw = lat_fn(50.850, 4.365, 11)
        tgt_r11 = tgt_raw if isinstance(tgt_raw, int) else int(tgt_raw, 16)
        tgt_r9 = parent_fn(hex(tgt_r11)[2:], 9)
        tgt_r9_i = tgt_r9 if isinstance(tgt_r9, int) else int(tgt_r9, 16)
        tgt_r8 = parent_fn(hex(tgt_r11)[2:], 8)
        tgt_r8_i = tgt_r8 if isinstance(tgt_r8, int) else int(tgt_r8, 16)
        self.given_table(
            "mock_v05_t0d",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [{
                "entity_id": "'nms_n3_hub_1'",
                "tuple_slug": "'nms_n3_urban_core_hub'",
                "target_res11": f"{tgt_r11}::BIGINT",
                "target_res9": f"{tgt_r9_i}::BIGINT",
                "target_res8": f"{tgt_r8_i}::BIGINT",
                "x_3812": "650500.0",
                "y_3812": "668000.0",
                "lon": "4.3650",
                "lat": "50.8500",
            }],
        )

        mock_post.side_effect = lambda url, json=None, timeout=30: (
            MagicMock(
                status_code=200,
                json=lambda j=json: {
                    "sources_to_targets": [
                        [
                            {"to_index": ti, "time": None, "distance": None}
                            if (j.get("costing") == "auto" and float(src["lat"]) < 50.80)
                            else {"to_index": ti, "time": 240, "distance": 2.4}
                            for ti in range(len(j.get("targets", [])))
                        ]
                        for src in j.get("sources", [])
                    ]
                },
            )
            if url.endswith("/sources_to_targets")
            else MagicMock(
                status_code=200,
                json=lambda j=json: {"trip": {"summary": {"time": 600 if j.get("costing") == "multimodal" else 300, "length": 3.0}}},
            )
        )

        self.config["probe_regional_macro_routes.use_valhalla_cache"] = False
        self.config["probe_regional_macro_routes.export_ascii_reports"] = True
        reports_dir = self.tmp_path / "stage36_auto_anchor_reports"
        proc = ProbeRegionalMacroRoutesProcessor(self.db, config=self.config)
        try:
            proc.process_regional_macro_routes(
                "mock_v05_origins_r11", "mock_v05_t0d", None, None, None,
                "out_macro_edges_v05", "out_probes_v05", reports_out_dir=reports_dir,
            )

            elected = {
                int(r[0]): (int(r[1]), bool(r[2]))
                for r in self.db.execute("SELECT parent_res9, origin_res11, is_auto_routable FROM tmp_macro_sampled_parents").fetchall()
            }
            assert elected == {
                p_a: (k_a[1], True),
                p_b: (k_b[1], True),
                p_c: (k_c[2], True),
                p_d: (k_d[1], True),
                p_e: (k_e[3], True),
                p_f: (k_f[0], False),
            }

            auto_parents = {
                int(r[0])
                for r in self.db.execute("SELECT DISTINCT parent_res9 FROM out_macro_edges_v05 WHERE mode = 'auto'").fetchall()
            }
            assert auto_parents == {p_a, p_b, p_c, p_d, p_e}
            probe_cnt = self.db.execute("SELECT COUNT(*) FROM out_probes_v05").fetchone()
            assert probe_cnt == (6,)

            rep_txt = (reports_dir / "reports" / "01_report_macro_routes_and_transit_probes.txt").read_text(encoding="utf-8")
            assert "PROBE_MACRO_RES9_COVERAGE" in rep_txt
            assert "non_auto_anchors=1/6" in rep_txt
            ref_edges = self.db.execute("SELECT * FROM out_macro_edges_v05 ORDER BY 1, 2, 3").fetchall()
            ref_tgts = self.db.execute("SELECT * FROM tmp_macro_tgts_flat ORDER BY 1, 2").fetchall()
        finally:
            proc.cleanup()

        self.db.execute("DROP VIEW IF EXISTS tmp_empty_36_t1d; DROP VIEW IF EXISTS tmp_empty_36_t2d_s1; DROP VIEW IF EXISTS tmp_empty_36_t2d_sn; DROP VIEW IF EXISTS v_macro_valhalla_raw")
        cfg_w1 = {**self.config, "probe_regional_macro_routes.block_res8_wave_size": 1}
        proc_w1 = ProbeRegionalMacroRoutesProcessor(self.db, config=cfg_w1)
        try:
            proc_w1.process_regional_macro_routes("mock_v05_origins_r11", "mock_v05_t0d", None, None, None, "out_macro_edges_w1", "out_probes_w1")
            assert self.db.execute("SELECT * FROM out_macro_edges_w1 ORDER BY 1, 2, 3").fetchall() == ref_edges
            assert self.db.execute("SELECT * FROM tmp_macro_tgts_flat ORDER BY 1, 2").fetchall() == ref_tgts
        finally:
            proc_w1.cleanup()

        # Verify Dual-Valhalla failover on _probe_single_parent_route and deterministic r_auto.close() on 2nd POST failure
        r_ok = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 300, "length": 3.0}}})
        r_tc_ok = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 600, "length": 3.0}}})
        mock_post.reset_mock()
        mock_post.side_effect = [requests.ConnectionError("v1 down"), r_ok, r_tc_ok]
        res_fo = ProbeRegionalMacroRoutesProcessor._probe_single_parent_route(
            ["http://v1:8002", "http://v2:8002"], "2026-05-12T08:00", (p_a, 4.35, 50.81), 50.84, 4.36, 10, 10.0, 1000, batch_idx=0
        )
        assert res_fo == (p_a, 600, 300, 2.0, 3000)
        assert r_ok.close.called and r_tc_ok.close.called

        r_auto_leak = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 200, "length": 2.0}}})
        mock_post.reset_mock()
        mock_post.side_effect = [r_auto_leak, requests.Timeout("tc timeout")]
        res_to = ProbeRegionalMacroRoutesProcessor._probe_single_parent_route(
            ["http://v1:8002"], "2026-05-12T08:00", (p_a, 4.35, 50.81), 50.84, 4.36, 10, 10.0, 1000
        )
        assert res_to is None
        r_auto_leak.close.assert_called_once()
