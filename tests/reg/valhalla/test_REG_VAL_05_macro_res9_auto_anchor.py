# tests/reg/valhalla/test_REG_VAL_05_macro_res9_auto_anchor.py

from pathlib import Path
from typing import Dict, List, Tuple
from unittest.mock import MagicMock, patch
import h3
import requests

from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.mixins.infra_build_routing_pillars import InfraProbesAndManifestMixin
from tests.base_test import BaseValhallaTest


class TestRegVal05MacroRes9AutoAnchor(BaseValhallaTest):
    """[REG-VAL-05] Validates INFRA Stage 50 parent_res9 auto-routable anchor election, fallback preservation and /route failover."""

    @patch("requests.Session.post")
    def test_REG_VAL_05_macro_res9_auto_anchor_election_and_coverage(self, mock_post: MagicMock) -> None:
        sql_macro = Path("core/sql/infra_build_routing_pillars/02_macro_hybrid_and_p3.sql").read_text(encoding="utf-8")
        sql_probe = Path("core/sql/infra_build_routing_pillars/03_transit_probes_iso60.sql").read_text(encoding="utf-8")
        macro_body = sql_macro.split("-- [MACRO_WAVE_START]", 1)[1]
        probe_body = sql_probe.split("ranked_p", 1)[1]
        assert macro_body.index("PEDESTRIAN_ONLY") < macro_body.index("is_true_intersection")
        assert probe_body.index("PEDESTRIAN_ONLY") < probe_body.index("is_true_intersection")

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
        r6_cells: List[int] = []
        r11_by_r9: List[List[int]] = []
        for lat_p, lon_p in base_pts:
            raw9 = lat_fn(lat_p, lon_p, 9)
            r9_hex = raw9 if isinstance(raw9, str) else hex(raw9)[2:]
            r9_int = int(r9_hex, 16)
            raw8 = parent_fn(r9_hex, 8)
            raw6 = parent_fn(r9_hex, 6)
            r8_int = raw8 if isinstance(raw8, int) else int(raw8, 16)
            r6_int = raw6 if isinstance(raw6, int) else int(raw6, 16)
            kids = sorted(c if isinstance(c, int) else int(c, 16) for c in children_fn(r9_hex, 11))
            r9_cells.append(r9_int)
            r8_cells.append(r8_int)
            r6_cells.append(r6_int)
            r11_by_r9.append(kids)
        assert len(set(r9_cells)) == 6

        p_a, p_b, p_c, p_d, p_e, p_f = r9_cells
        b_a, b_b, b_c, b_d, b_e, b_f = r8_cells
        t_a, t_b, t_c, t_d, t_e, t_f = r6_cells
        k_a, k_b, k_c, k_d, k_e, k_f = r11_by_r9

        raw_specs: List[Tuple[int, int, int, int, str, str, bool, int, float]] = [
            # Parent A: PEDESTRIAN_ONLY intersection (n=10) beaten by residential TWOWAY non-intersection (n=1)
            (k_a[0], p_a, b_a, t_a, "pedestrian", "PEDESTRIAN_ONLY", True, 10, 50.7501),
            (k_a[1], p_a, b_a, t_a, "residential", "TWOWAY", False, 1, 50.8101),
            # Parent B: PEDESTRIAN_ONLY intersection beaten by secondary ONEWAY_FWD non-intersection
            (k_b[0], p_b, b_b, t_b, "pedestrian", "PEDESTRIAN_ONLY", True, 8, 50.7502),
            (k_b[1], p_b, b_b, t_b, "secondary", "ONEWAY_FWD", False, 1, 50.8161),
            # Parent C: Tier 0 (residential ONEWAY_FWD) beats Tier 1 (living_street TWOWAY) and Tier 2 (unclassified TWOWAY intersection)
            (k_c[0], p_c, b_c, t_c, "unclassified", "TWOWAY", True, 9, 50.8220),
            (k_c[1], p_c, b_c, t_c, "living_street", "TWOWAY", True, 6, 50.8221),
            (k_c[2], p_c, b_c, t_c, "residential", "ONEWAY_FWD", False, 1, 50.8222),
            # Parent D: cycleway TWOWAY intersection beaten by living_street ONEWAY_FWD
            (k_d[0], p_d, b_d, t_d, "cycleway", "TWOWAY", True, 7, 50.7504),
            (k_d[1], p_d, b_d, t_d, "living_street", "ONEWAY_FWD", False, 1, 50.8281),
            # Parent E: intra-Tier 0 (TWOWAY > ONEWAY_FWD, then is_true_intersection > n_child_res12 DESC > origin_res11 ASC)
            (k_e[0], p_e, b_e, t_e, "primary", "ONEWAY_FWD", True, 12, 50.8340),
            (k_e[1], p_e, b_e, t_e, "residential", "TWOWAY", False, 15, 50.8341),
            (k_e[2], p_e, b_e, t_e, "residential", "TWOWAY", True, 3, 50.8342),
            (k_e[3], p_e, b_e, t_e, "residential", "TWOWAY", True, 5, 50.8343),
            (k_e[4], p_e, b_e, t_e, "residential", "TWOWAY", True, 5, 50.8344),
            # Parent F: 100% PEDESTRIAN_ONLY cell preserved with is_auto_routable=FALSE
            (k_f[0], p_f, b_f, t_f, "pedestrian", "PEDESTRIAN_ONLY", True, 4, 50.7506),
        ]
        wave_schema = {
            "origin_res11": "BIGINT", "h3_res9": "BIGINT", "block_res8": "BIGINT", "h3_res6": "BIGINT",
            "road_class": "VARCHAR", "flow_direction": "VARCHAR", "is_true_intersection": "BOOLEAN",
            "n_child_res12": "SMALLINT", "x_3812": "DOUBLE", "y_3812": "DOUBLE", "lon": "DOUBLE", "lat": "DOUBLE",
        }
        orig_rows: List[Dict[str, str]] = [
            {
                "origin_res11": f"{o11}::BIGINT", "h3_res9": f"{r9}::BIGINT", "block_res8": f"{r8}::BIGINT",
                "h3_res6": f"{r6}::BIGINT", "road_class": f"'{rcls}'", "flow_direction": f"'{fdir}'",
                "is_true_intersection": "TRUE" if is_int else "FALSE", "n_child_res12": f"{n_c}::SMALLINT",
                "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.3500", "lat": f"{lat_v}",
            }
            for o11, r9, r8, r6, rcls, fdir, is_int, n_c, lat_v in raw_specs
        ]
        self.given_table("tmp_infra_wave_origins", wave_schema, orig_rows)

        proc = InfraBuildRoutingPillarsProcessor(self.db, config=self.config)
        try:
            proc.load_cfg_csv_to_temp_table("infra_build_routing_pillars.road_magnets_cfg_csv", "tmp_cfg_road_magnets_36")
            macro_wave = sql_macro.split("-- [MACRO_WAVE_START]", 1)[1]
            stmt_macro_parents = [s.strip() for s in macro_wave.split(";") if s.strip()][0]
            self.db.execute(stmt_macro_parents)
            elected_macro = {
                int(r[0]): int(r[1])
                for r in self.db.execute("SELECT parent_res9, origin_res11 FROM tmp_infra_macro_parents").fetchall()
            }
            assert elected_macro == {p_a: k_a[1], p_b: k_b[1], p_c: k_c[2], p_d: k_d[1], p_e: k_e[3], p_f: k_f[0]}

            probe_stmts = [s.strip() for s in sql_probe.split("-- [PROBES_FINALIZE_START]", 1)[0].split(";") if s.strip()]
            stmt_probe_parents = next(s for s in probe_stmts if "tmp_infra_probe_parents AS" in s)
            self.db.execute(stmt_probe_parents)
            elected_probe = {
                int(r[0]): (int(r[1]), bool(r[2]))
                for r in self.db.execute("SELECT parent_res9, origin_res11, is_auto_routable FROM tmp_infra_probe_parents").fetchall()
            }
            assert elected_probe == {
                p_a: (k_a[1], True), p_b: (k_b[1], True), p_c: (k_c[2], True),
                p_d: (k_d[1], True), p_e: (k_e[3], True), p_f: (k_f[0], False),
            }
        finally:
            proc.cleanup()

        # Verify Dual-Valhalla failover on _probe_single_route_http and deterministic r_auto.close() on 2nd POST failure
        r_ok = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 300, "length": 3.0}}})
        r_tc_ok = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 600, "length": 3.0}}})
        mock_post.reset_mock()
        mock_post.side_effect = [requests.ConnectionError("v1 down"), r_ok, r_tc_ok]
        res_fo = InfraProbesAndManifestMixin._probe_single_route_http(
            ["http://v1:8002", "http://v2:8002"], "2026-05-12T08:00",
            (p_a, 4.35, 50.81), (k_e[3], 4.36, 50.84), True, True, 10, 10.0, 1000, 0,
        )
        assert res_fo == (p_a, k_e[3], 600, 300, 3000)
        assert r_ok.close.called and r_tc_ok.close.called

        r_auto_leak = MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 200, "length": 2.0}}})
        mock_post.reset_mock()
        mock_post.side_effect = [r_auto_leak, requests.Timeout("tc timeout")]
        res_to = InfraProbesAndManifestMixin._probe_single_route_http(
            ["http://v1:8002"], "2026-05-12T08:00",
            (p_a, 4.35, 50.81), (k_e[3], 4.36, 50.84), True, True, 10, 10.0, 1000, 0,
        )
        assert res_to == (p_a, k_e[3], 0, 0, 0)
        r_auto_leak.close.assert_called_once()
