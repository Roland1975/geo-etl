# tests/reg/valhalla/test_REG_VAL_06_slug_prefix_and_macro_fallback.py

from typing import Any
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pytest

from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from executors.exec_compute_tt_matrix_res12 import run as run_compute_tt_matrix_res12
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d_point
from executors.exec_prep_targets_1d_line import run as run_prep_targets_1d_line
from executors.exec_probe_regional_macro_routes import run as run_probe_regional_macro_routes
from executors.exec_route_valhalla_sparse_res11 import run as run_route_valhalla_sparse_res11
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import check_valhalla_multimodal_health


class TestRegVal06SlugPrefixAndMacroFallback(BaseValhallaTest):
    """[REG-VAL-06] Validates Stage 32 axis dedup, Stage 36 multimodal fallback, Stage 38 parking immunity & Valhalla GTFS health guard."""

    @patch("requests.Session.post")
    def test_REG_VAL_06_axis_dedup_macro_400_fallback_and_parking_exclusion(self, mock_post: MagicMock) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        run_dir = self.tmp_path / "data" / "runs" / "ISO_VAL06_TEST"
        rm_dir, snap_dir, nuis_dir = [get_stage_run_dir(self.config, run_dir, s) for s in ("build_road_magnets_res12", "snap_facade_entities_res12", "compute_local_nuisances_res12")]
        daas_dir, orig_dir, pyr_dir = [get_stage_run_dir(self.config, run_dir, s) for s in ("build_daas_index_res12", "prep_origins_res11", "build_pyramid_poles_nms")]
        for d in (rm_dir, snap_dir, nuis_dir, daas_dir, orig_dir, pyr_dir):
            d.mkdir(parents=True, exist_ok=True)

        c12_a, c12_b = sorted((int(h3_int.latlng_to_cell(50.8120, 4.3550, 12)), int(h3_int.latlng_to_cell(50.8135, 4.3580, 12))))
        c11_a, c11_b = int(h3_int.cell_to_parent(c12_a, 11)), int(h3_int.cell_to_parent(c12_b, 11))
        c9, c8 = int(h3_int.cell_to_parent(c12_a, 9)), int(h3_int.cell_to_parent(c12_a, 8))

        self.given_table("mock_v06_orig", ParquetContractValidator.get_origins_res11_contract(), [
            {"origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "max_orig_offset_m": "5.0", "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.3550", "lat": "50.8120"},
            {"origin_res11": f"{c11_b}::BIGINT", "anchor_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "road_class": "'secondary'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "max_orig_offset_m": "5.0", "x_3812": "3924040.0", "y_3812": "3093030.0", "lon": "4.3580", "lat": "50.8135"},
        ])
        self.db.execute(f"COPY mock_v06_orig TO '{(orig_dir / 'origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table("mock_v06_map", ParquetContractValidator.get_origin_res12_to_res11_map_contract(), [
            {"h3_res12": f"{c12_a}::BIGINT", "origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0", "oneway_penalty_factor": "1.0"},
            {"h3_res12": f"{c12_b}::BIGINT", "origin_res11": f"{c11_b}::BIGINT", "anchor_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0", "oneway_penalty_factor": "1.0"},
        ])
        self.db.execute(f"COPY mock_v06_map TO '{(orig_dir / 'origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table("mock_v06_hw", ParquetContractValidator.get_highway_access_targets_contract(), [
            {"target_slug": "'highway_motorway_axis'", "entity_id": "'mw_axis_e19'", "road_class": "'motorway'", "target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "x_3812": "3924005.0", "y_3812": "3093005.0", "lon": "4.3551", "lat": "50.8121"},
        ])
        self.db.execute(f"COPY mock_v06_hw TO '{(rm_dir / 'highway_access_targets.parquet').as_posix()}' (FORMAT PARQUET)")
        run_prep_targets_1d_line(self.config, run_dir, "prep_targets_1d_line", {"build_road_magnets_res12": rm_dir, "prep_origins_res11": orig_dir})
        t1d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_1d_line")
        axis_cnt = self.db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{(t1d_dir / 'targets_1d_line_res11.parquet').as_posix()}') WHERE tuple_slug = 'highway_motorway_axis'"
        ).fetchone()
        assert axis_cnt == (1,)

        self.given_table(
            "mock_v06_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'proxi_1'", "entity_role": "'POI'", "primary_cat": "'parking'", "secondary_cat": "'parking'", "tuple_slug": "'poi_parking__parking'", "name_fr": "'Proxiparking'", "magnet_id": f"'{hex(c12_a)[2:]}'", "magnet_ids": f"['{hex(c12_a)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'real_park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Parc de Wolvendael'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'tram_stop_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'", "name_fr": "'Churchill'", "magnet_id": f"'{hex(c12_a)[2:]}'", "magnet_ids": f"['{hex(c12_a)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'tram_stop_2'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'", "name_fr": "'Wolvendael'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_v06_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_v06_poles",
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
            [{
                "pole_id": f"'nms_n3_urban_core_hub__{c9}'", "pole_stratum_slug": "'nms_n3_urban_core_hub'",
                "routing_stratum": "'STRATUM_3_CATCHMENT_R9'", "level_id": "'LEVEL_3_RES9_RING3'",
                "h3_res": "9::SMALLINT", "pole_h3_cell": f"{c9}::BIGINT", "selection_regime": "'URBAN_ABS'",
                "target_res11": f"{c11_b}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                "x_3812": "3924040.0", "y_3812": "3093030.0", "lon": "4.3580", "lat": "50.8135",
            }],
        )
        self.db.execute(f"COPY mock_v06_poles TO '{(pyr_dir / 'elected_nms_poles_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.config["prep_targets_0d_point.enable_sovereign_hygiene_filter"] = False
        run_prep_targets_0d_point(
            self.config, run_dir, "prep_targets_0d_point",
            {"snap_facade_entities_res12": snap_dir, "prep_origins_res11": orig_dir, "build_pyramid_poles_nms": pyr_dir},
        )
        t0d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point")

        def _valhalla_side_effect(url: str, json: Any = None, timeout: int = 30) -> MagicMock:
            if url.endswith("/sources_to_targets") and isinstance(json, dict):
                n_s, n_t = len(json.get("sources", [])), len(json.get("targets", []))
                resp = MagicMock(status_code=200)
                resp.json.return_value = {
                    "sources_to_targets": [[{"to_index": ti, "time": 240, "distance": 0.32} for ti in range(n_t)] for _ in range(n_s)]
                }
                return resp
            if isinstance(json, dict) and json.get("costing") == "multimodal":
                return MagicMock(status_code=400)
            resp_auto = MagicMock(status_code=200)
            resp_auto.json.return_value = {"trip": {"summary": {"time": 540, "length": 5.4}}}
            return resp_auto

        mock_post.side_effect = _valhalla_side_effect
        deps_routing = {"prep_origins_res11": orig_dir, "prep_targets_0d_point": t0d_dir, "prep_targets_1d_line": t1d_dir}
        run_route_valhalla_sparse_res11(self.config, run_dir, "route_valhalla_sparse_res11", deps_routing)
        sp_dir = get_stage_run_dir(self.config, run_dir, "route_valhalla_sparse_res11")
        run_probe_regional_macro_routes(self.config, run_dir, "probe_regional_macro_routes", deps_routing)
        mac_dir = get_stage_run_dir(self.config, run_dir, "probe_regional_macro_routes")

        probe_row = self.db.execute(
            f"SELECT tt_auto_hub_s, tt_transit_hub_s > 540, tc_vs_car_ratio > 1.5 "
            f"FROM read_parquet('{(mac_dir / 'transit_hub_probes_res9.parquet').as_posix()}')"
        ).fetchone()
        assert probe_row == (540, True, True)
        mac_cats = {
            str(r[0]) for r in self.db.execute(
                f"SELECT DISTINCT macro_cat FROM read_parquet('{(mac_dir / 'macro_edges_res9.parquet').as_posix()}')"
            ).fetchall()
        }
        assert "nms_n3_urban_core_hub" in mac_cats

        run_backprop_tt_edges_res12(
            self.config, run_dir, "backprop_tt_edges_res12",
            {**deps_routing, "route_valhalla_sparse_res11": sp_dir, "probe_regional_macro_routes": mac_dir},
        )
        bp_dir = get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12")

        pt_a = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        pt_b = "ST_Multi(ST_GeomFromText('POINT(3924040 3093030)'))::GEOMETRY('EPSG:3035')"
        self.given_table(
            "mock_v06_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {"magnet_id": f"'{hex(c12_a)[2:]}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Avenue Brugmann'", "road_class": "'residential'", "dist_park_perim_m": "10.0", "geometry": pt_a},
                {"magnet_id": f"'{hex(c12_b)[2:]}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_b}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Rue B'", "road_class": "'secondary'", "dist_park_perim_m": "10.0", "geometry": pt_b},
            ],
        )
        self.db.execute(f"COPY mock_v06_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        run_compute_tt_matrix_res12(
            self.config, run_dir, "compute_tt_matrix_res12",
            {
                **deps_routing, "build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir,
                "compute_local_nuisances_res12": nuis_dir, "build_daas_index_res12": daas_dir,
                "probe_regional_macro_routes": mac_dir, "backprop_tt_edges_res12": bp_dir,
            },
        )
        tt_dir = get_stage_run_dir(self.config, run_dir, "compute_tt_matrix_res12")
        tt_row = self.db.execute(
            f"SELECT tt1_park_walk_s FROM read_parquet('{(tt_dir / 'res12_tt_matrix.parquet').as_posix()}') WHERE h3_res12 = {c12_a}"
        ).fetchone()
        assert tt_row == (240,)
        rep_38 = (tt_dir / "reports" / "01_report_centrality_kpis_and_barrier_anomalies.txt").read_text(encoding="utf-8")
        assert "Proxiparking" not in rep_38

        mock_pbf = self.tmp_path / "belgium.osm.pbf"
        mock_pbf.write_bytes(b"pbf")
        mock_gtfs = self.tmp_path / "gtfs"
        mock_gtfs.mkdir(parents=True, exist_ok=True)
        self.config["global.gtfs_root_dir"] = mock_gtfs.as_posix()
        with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\].*\[GLOBAL-ARC-27\]"):
            check_valhalla_multimodal_health(self.config, osm_pbf_path=mock_pbf)
        r_avail_ok = MagicMock(status_code=200)
        r_avail_ok.json.return_value = [{"istransit": True}]
        r_route_ok = MagicMock(status_code=200)
        r_route_ok.json.return_value = {"trip": {"summary": {"time": 420, "length": 3.5}}}
        mock_post.side_effect = [r_avail_ok, r_route_ok, r_avail_ok, r_route_ok]
        health_res = check_valhalla_multimodal_health(self.config, osm_pbf_path=mock_pbf)
        assert health_res["prereqs_ok"] is True and len(health_res["endpoints"]) == 2
        mock_post.side_effect = [r_avail_ok, MagicMock(status_code=400, text="unconnected")]
        with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\].*\[GLOBAL-ARC-27\]"):
            check_valhalla_multimodal_health(self.config, osm_pbf_path=mock_pbf)

        self.config["global.valhalla_max_stored_tt_sec"] = 1000
        def _clamp_side_effect(url: str, json: Any = None, timeout: int = 30) -> MagicMock:
            resp = MagicMock(status_code=200)
            if url.endswith("/sources_to_targets") and isinstance(json, dict):
                resp.json.return_value = {"sources_to_targets": [[{"to_index": ti, "time": 240, "distance": 0.32} for ti in range(len(json.get("targets", [])))] for _ in range(len(json.get("sources", [])))]}
            else:
                t_s = 50000 if isinstance(json, dict) and json.get("costing") == "multimodal" else 200
                resp.json.return_value = {"trip": {"summary": {"time": t_s, "length": 2.0}}}
            return resp
        mock_post.side_effect = _clamp_side_effect
        proc_v06 = ProbeRegionalMacroRoutesProcessor(self.db, config=self.config)
        proc_v06.process_regional_macro_routes(
            "mock_v06_orig", f"read_parquet('{(t0d_dir / 'targets_0d_point_res11.parquet').as_posix()}')", None, None, None, "out_v06_mac_clamp", "out_v06_prb_clamp"
        )
        assert self.db.execute("SELECT tt_transit_hub_s, tt_auto_hub_s, tc_vs_car_ratio FROM out_v06_prb_clamp").fetchone() == (1000, 200, 5.0)
        self.given_table(
            "mock_v06_raw_probes",
            ParquetContractValidator.get_transit_hub_probes_res9_contract(),
            [{"parent_res9": f"{c9 + i}::BIGINT", "origin_res11": f"{c11_a}::BIGINT", "tt_transit_hub_s": "12000::SMALLINT", "tt_auto_hub_s": "200::SMALLINT", "tc_vs_car_ratio": "60.0::DOUBLE"} for i in range(105)],
        )
        _, rep_clamped_path = proc_v06.generate_macro_routes_audit_report(self.tmp_path / "rep_v06_clamped", "out_v06_mac_clamp", "mock_v06_raw_probes")
        clamped_line = next(ln for ln in rep_clamped_path.read_text(encoding="utf-8").splitlines() if "| PROBE_TRANSIT_VS_AUTO_HUB_RATIO" in ln)
        assert "probed_res9_parents=105" in clamped_line and "med_transit=1000.0s" in clamped_line and "max_tt_transit_s=12000.0s" in clamped_line
        assert "ratio(med/min/max)=5.00/5.00/5.00" in clamped_line and "extreme_ratio_cnt(>50x)=0" in clamped_line and "| OK" in clamped_line and "| WARN" not in clamped_line
        self.config["global.valhalla_max_stored_tt_sec"] = 32000
        _, rep_warn_path = proc_v06.generate_macro_routes_audit_report(self.tmp_path / "rep_v06_warn", "out_v06_mac_clamp", "mock_v06_raw_probes")
        warn_line = next(ln for ln in rep_warn_path.read_text(encoding="utf-8").splitlines() if "| PROBE_TRANSIT_VS_AUTO_HUB_RATIO" in ln)
        assert "max_tt_transit_s=12000.0s" in warn_line and "ratio(med/min/max)=60.00/60.00/60.00" in warn_line and "extreme_ratio_cnt(>50x)=105" in warn_line and "| WARN" in warn_line
