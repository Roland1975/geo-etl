# tests/reg/wide_tables/test_REG_WIDE_02_blind_spots_svg_audit.py

import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin
from tools.base_tool import BaseCLITool
from tools.capsule_audit import CapsuleAuditTool


class TestRegWide02BlindSpotsSvgAudit(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-02] & [TOOL-DEVEX-06] Validates the 5 DuckDB blind-spot probes on Stage 52 wide_feature_{bool,count}_res12,
    the standalone dark-mode HTML5/SVG report (0 external URLs), and the CapsuleAuditTool CLI (nominal + Fail-Fast).
    """

    def test_REG_WIDE_02_blind_spots_probes_svg_and_capsule_audit(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        c12_a, c11_a, c9_a, c8_a, hex_a = self.resolve_h3_hierarchy(50.812, 4.355)
        c12_b, c11_b, c9_b, c8_b, hex_b = self.resolve_h3_hierarchy(50.816, 4.362)
        c12_c, c11_c, c9_c, c8_c, hex_c = self.resolve_h3_hierarchy(50.850, 4.410)
        _, c11_ant, c9_ant, c8_ant, _ = self.resolve_h3_hierarchy(51.2194, 4.4025)
        assert len({c12_a, c12_b, c12_c}) == 3 and len({c11_a, c11_b, c11_c}) == 3

        morph_dir, rout_dir = self.init_overture_v3_dirs("ov_bs")
        run_dir, dirs = self.create_wide_stage_dirs(
            "ISO_20261129T120000_SYNTH_BLINDSPOTS",
            ("build_daas_index_res12", "prep_targets_0d_point", "backprop_tt_edges_res12", "build_wide_feature_table_res12"),
        )
        w52_dir = dirs["build_wide_feature_table_res12"]
        assert w52_dir.name == get_stage_dir_name(self.config, "build_wide_feature_table_res12")
        v3 = ParquetContractValidator(metric_crs="EPSG:3035")

        pt_a = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        pt_b = "ST_Multi(ST_GeomFromText('POINT(3924250 3093200)'))::GEOMETRY('EPSG:3035')"
        pt_c = "ST_Multi(ST_GeomFromText('POINT(3928000 3098000)'))::GEOMETRY('EPSG:3035')"
        self.write_contract_parquet(
            "mock_bs_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {"magnet_id": f"'{hex_a}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "div_hash_id": "101::BIGINT", "segment_id": "'s1'", "road_class": "'residential'", "road_subclass": "'street'", "n_buildings": "3::SMALLINT", "n_bosa_units": "5::SMALLINT", "geometry": pt_a},
                {"magnet_id": f"'{hex_b}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "anchor_res11_h3_res12": f"{c12_b}::BIGINT", "anchor_res9_h3_res12": f"{c12_b}::BIGINT", "div_hash_id": "202::BIGINT", "segment_id": "'s2'", "road_class": "'residential'", "road_subclass": "'street'", "n_buildings": "2::SMALLINT", "n_bosa_units": "4::SMALLINT", "geometry": pt_b},
                {"magnet_id": f"'{hex_c}'", "h3_res12": f"{c12_c}::BIGINT", "h3_res11": f"{c11_c}::BIGINT", "h3_res9": f"{c9_c}::BIGINT", "h3_res8": f"{c8_c}::BIGINT", "anchor_res11_h3_res12": f"{c12_c}::BIGINT", "anchor_res9_h3_res12": f"{c12_c}::BIGINT", "div_hash_id": "202::BIGINT", "segment_id": "'s3'", "road_class": "'residential'", "road_subclass": "'street'", "n_buildings": "2::SMALLINT", "n_bosa_units": "3::SMALLINT", "geometry": pt_c},
            ],
            dirs["build_daas_index_res12"] / "super_magnet_index.parquet",
        )
        self.write_contract_parquet(
            "mock_bs_div", ParquetContractValidator().get_contract("ov_division_lookup"),
            [
                {"div_hash_id": "101::BIGINT", "country_iso2": "'BE'", "language_zone": "'FR'"},
                {"div_hash_id": "202::BIGINT", "country_iso2": "'BE'", "language_zone": "'NL'"},
                {"div_hash_id": "303::BIGINT", "country_iso2": "'DE'", "language_zone": "'FR_DE_LB'"},
            ],
            morph_dir / "ov_division_lookup.parquet",
        )
        self.write_contract_parquet(
            "mock_bs_orig", v3.get_contract("ov_origins_res11"),
            [
                {"origin_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "lon": "4.355", "lat": "50.812"},
                {"origin_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "anchor_res12": f"{c12_b}::BIGINT", "lon": "4.362", "lat": "50.816"},
            ] + [{"origin_res11": f"{900001 + i}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "anchor_res12": f"{800001 + i}::BIGINT", "lon": "4.355", "lat": "50.812"} for i in range(20)],
            rout_dir / "ov_origins_res11.parquet",
        )
        t0d_routed = {"entity_id": "'e_routed'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9_a}::BIGINT", "target_res8": f"{c8_a}::BIGINT", "x_3812": "3924100.0", "y_3812": "3093100.0", "lon": "4.355", "lat": "50.812"}
        t0d_dead = {"entity_id": "'e_dead'", "entity_role": "'POI'", "tuple_slug": "'poi_cafe__cafe'", "target_res11": f"{c11_b}::BIGINT", "target_res9": f"{c9_b}::BIGINT", "target_res8": f"{c8_b}::BIGINT", "x_3812": "3924260.0", "y_3812": "3093210.0", "lon": "4.362", "lat": "50.816"}
        self.write_contract_parquet("mock_bs_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract(), [t0d_routed, t0d_dead], dirs["prep_targets_0d_point"] / "targets_0d_point_res11.parquet")
        t1d_sec = {"entity_id": "'e_sec'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_secondary_road'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9_c}::BIGINT", "target_res8": f"{c8_c}::BIGINT", "x_3812": "3928050.0", "y_3812": "3098050.0", "lon": "4.410", "lat": "50.850", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "TRUE"}
        t1d_mw_routed = [{"entity_id": f"'mw_ok_{i}'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_motorway_onramp'", "target_res11": f"{900001 + i}::BIGINT", "target_res9": f"{c9_a}::BIGINT", "target_res8": f"{c8_a}::BIGINT", "x_3812": "3924120.0", "y_3812": "3093120.0", "lon": "4.355", "lat": "50.812", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "TRUE"} for i in range(20)]
        t1d_mw_dead_nc = {"entity_id": "'mw_dead_nc'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_motorway_onramp'", "target_res11": f"{c11_b}::BIGINT", "target_res9": f"{c9_b}::BIGINT", "target_res8": f"{c8_b}::BIGINT", "x_3812": "3924270.0", "y_3812": "3093220.0", "lon": "4.362", "lat": "50.816", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "FALSE"}
        t1d_ant_out = {"entity_id": "'e_ant_out'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_primary_road'", "target_res11": f"{c11_ant}::BIGINT", "target_res9": f"{c9_ant}::BIGINT", "target_res8": f"{c8_ant}::BIGINT", "x_3812": "3930000.0", "y_3812": "3135000.0", "lon": "4.4025", "lat": "51.2194", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "TRUE"}
        self.write_contract_parquet("mock_bs_t1d", v3.get_contract("ov_targets_1d_line_res11"), [t1d_sec, t1d_mw_dead_nc, t1d_ant_out] + t1d_mw_routed, rout_dir / "ov_targets_1d_line_res11.parquet")
        self.write_contract_parquet(
            "mock_bs_edges", ParquetContractValidator.get_tt_edges_res12_contract(),
            [{"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_a}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "60::SMALLINT", "network_dist_m": "80"}]
            + [{"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{800001 + i}::BIGINT", "mode": "'auto'", "travel_time_sec": "90::SMALLINT", "network_dist_m": "500"} for i in range(20)],
            dirs["backprop_tt_edges_res12"] / "res12_tt_edges.parquet",
        )

        # Synthetic wide_feature_{bool,count}_res12 triggering all 5 probes:
        # 1) c12_b is a populated Spatial Orphan (all is_*_transit & is_*_pedestrian FALSE, target < 1 km)
        # 2) BE/FR (100% TRUE) vs BE/NL (0% TRUE) -> Territory Starvation >= 25 pp
        # 3) c12_a violates count_mono (5m=3 > 10m=1) & bool/count parity (10m count=1 but bool=FALSE)
        # 4) transit 15m -> 30m identical at 100% on c12_a -> Dead Horizon Plateau >= 98%
        # 5) poi_cafe__cafe target at c12_b is absent from res12_tt_edges -> Dead Target
        bool_schema = {
            "h3_res12": "BIGINT", "h3_res11": "BIGINT", "h3_res9": "BIGINT", "h3_res8": "BIGINT", "div_hash_id": "BIGINT",
            "has_route_tram": "BOOLEAN", "has_route_bus": "BOOLEAN", "has_macro_cat_healthcare": "BOOLEAN",
            "is_macro_cat_healthcare_5m_pedestrian": "BOOLEAN", "is_macro_cat_healthcare_10m_pedestrian": "BOOLEAN",
            "is_macro_cat_healthcare_15m_transit": "BOOLEAN", "is_macro_cat_healthcare_30m_transit": "BOOLEAN",
        }
        cnt_schema = {
            "h3_res12": "BIGINT", "h3_res11": "BIGINT", "h3_res9": "BIGINT", "h3_res8": "BIGINT", "div_hash_id": "BIGINT",
            "total_local_buildings_count": "INTEGER", "total_local_house_numbers_count": "INTEGER",
            "total_local_bosa_units_count": "INTEGER", "total_local_addresses_count": "INTEGER", "total_local_pois_count": "INTEGER",
            "macro_cat_healthcare_local_count": "INTEGER", "macro_cat_healthcare_5m_pedestrian_count": "INTEGER",
            "macro_cat_healthcare_10m_pedestrian_count": "INTEGER", "macro_cat_healthcare_15m_transit_count": "INTEGER",
            "macro_cat_healthcare_30m_transit_count": "INTEGER",
        }
        bool_a = [{"h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": "101::BIGINT", "has_route_tram": "TRUE", "has_route_bus": "TRUE", "has_macro_cat_healthcare": "TRUE", "is_macro_cat_healthcare_5m_pedestrian": "TRUE", "is_macro_cat_healthcare_10m_pedestrian": "FALSE", "is_macro_cat_healthcare_15m_transit": "TRUE", "is_macro_cat_healthcare_30m_transit": "TRUE"}] + [
            {"h3_res12": f"{100001 + i}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": "101::BIGINT", "has_route_tram": "TRUE", "has_route_bus": "TRUE", "has_macro_cat_healthcare": "TRUE", "is_macro_cat_healthcare_5m_pedestrian": "TRUE", "is_macro_cat_healthcare_10m_pedestrian": "TRUE", "is_macro_cat_healthcare_15m_transit": "TRUE", "is_macro_cat_healthcare_30m_transit": "TRUE"} for i in range(99)
        ]
        bool_b = [{"h3_res12": f"{cid}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "div_hash_id": "202::BIGINT", "has_route_tram": "FALSE", "has_route_bus": "FALSE", "has_macro_cat_healthcare": "FALSE", "is_macro_cat_healthcare_5m_pedestrian": "FALSE", "is_macro_cat_healthcare_10m_pedestrian": "FALSE", "is_macro_cat_healthcare_15m_transit": "FALSE", "is_macro_cat_healthcare_30m_transit": "FALSE"} for cid in [c12_b, c12_c] + list(range(200001, 200099))]
        bool_low = [{"h3_res12": f"{cid}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "div_hash_id": "303::BIGINT", "has_route_tram": "FALSE", "has_route_bus": "FALSE", "has_macro_cat_healthcare": "FALSE", "is_macro_cat_healthcare_5m_pedestrian": "FALSE", "is_macro_cat_healthcare_10m_pedestrian": "FALSE", "is_macro_cat_healthcare_15m_transit": "FALSE", "is_macro_cat_healthcare_30m_transit": "FALSE"} for cid in range(300001, 300004)]
        cnt_a = [{"h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": "101::BIGINT", "total_local_buildings_count": "3", "total_local_house_numbers_count": "2", "total_local_bosa_units_count": "5", "total_local_addresses_count": "5", "total_local_pois_count": "1", "macro_cat_healthcare_local_count": "1", "macro_cat_healthcare_5m_pedestrian_count": "3", "macro_cat_healthcare_10m_pedestrian_count": "1", "macro_cat_healthcare_15m_transit_count": "2", "macro_cat_healthcare_30m_transit_count": "2"}] + [
            {"h3_res12": f"{100001 + i}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": "101::BIGINT", "total_local_buildings_count": "1", "total_local_house_numbers_count": "1", "total_local_bosa_units_count": "1", "total_local_addresses_count": "1", "total_local_pois_count": "1", "macro_cat_healthcare_local_count": "1", "macro_cat_healthcare_5m_pedestrian_count": "1", "macro_cat_healthcare_10m_pedestrian_count": "2", "macro_cat_healthcare_15m_transit_count": "2", "macro_cat_healthcare_30m_transit_count": "2"} for i in range(99)
        ]
        cnt_b = [{"h3_res12": f"{cid}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "div_hash_id": "202::BIGINT", "total_local_buildings_count": "2", "total_local_house_numbers_count": "1", "total_local_bosa_units_count": "4", "total_local_addresses_count": "4", "total_local_pois_count": "0", "macro_cat_healthcare_local_count": "0", "macro_cat_healthcare_5m_pedestrian_count": "0", "macro_cat_healthcare_10m_pedestrian_count": "0", "macro_cat_healthcare_15m_transit_count": "0", "macro_cat_healthcare_30m_transit_count": "0"} for cid in [c12_b, c12_c] + list(range(200001, 200099))]
        cnt_low = [{"h3_res12": f"{cid}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "div_hash_id": "303::BIGINT", "total_local_buildings_count": "0", "total_local_house_numbers_count": "0", "total_local_bosa_units_count": "0", "total_local_addresses_count": "0", "total_local_pois_count": "0", "macro_cat_healthcare_local_count": "0", "macro_cat_healthcare_5m_pedestrian_count": "0", "macro_cat_healthcare_10m_pedestrian_count": "0", "macro_cat_healthcare_15m_transit_count": "0", "macro_cat_healthcare_30m_transit_count": "0"} for cid in range(300001, 300004)]
        self.write_contract_parquet("mock_bs_wide_bool", bool_schema, bool_a + bool_b + bool_low, w52_dir / "wide_feature_bool_res12.parquet")
        self.write_contract_parquet("mock_bs_wide_cnt", cnt_schema, cnt_a + cnt_b + cnt_low, w52_dir / "wide_feature_count_res12.parquet")

        assert issubclass(CapsuleAuditTool, BaseCLITool)
        tool = CapsuleAuditTool(root_dir=self.tmp_path, config=self.config)
        out_override = self.tmp_path / "custom_reports" / "blind_spots_custom.html"
        res = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")
        audit_pq, report_html = res["audit_parquet"], res["report_html"]
        assert audit_pq.is_file() and report_html == out_override and report_html.is_file()

        pq_rows = {
            str(r[0]): (str(r[1]), float(r[3]), str(r[4]))
            for r in self.db.execute(f"SELECT probe_id, status, metric_key, metric_value, detail FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        }
        expected_probes = {
            "PROBE_SPATIAL_ORPHANS", "PROBE_TERRITORY_STARVATION",
            "PROBE_MONOTONICITY_AND_BOOL_COUNT", "PROBE_DEAD_HORIZON_PLATEAUS", "PROBE_DEAD_TARGETS",
        }
        assert set(pq_rows.keys()) == expected_probes
        for pid in expected_probes:
            assert pq_rows[pid][0] == "WARN" and pq_rows[pid][1] > 0.0, f"Expected WARN > 0 for {pid}, got {pq_rows[pid]}"
        assert "zones=2/3" in pq_rows["PROBE_TERRITORY_STARVATION"][2] and "unknown=0" in pq_rows["PROBE_TERRITORY_STARVATION"][2]
        assert "low_n(<100)=[DE/FR_DE_LB (3)]" in pq_rows["PROBE_TERRITORY_STARVATION"][2]
        assert all("DE/FR_DE_LB" not in (a["min_zone"], a["max_zone"]) for a in res["payload"]["probes"]["territory_starvation"]["alerts"])
        # Calibration 1: c12_c near auto-only highway_secondary_road must NOT be counted as transit/pedestrian orphan
        assert res["payload"]["probes"]["spatial_orphans"]["transit_orphans"] == 1 and res["payload"]["probes"]["spatial_orphans"]["pedestrian_orphans"] == 1
        dt_nom = res["payload"]["probes"]["dead_targets"]
        assert dt_nom["actionable_dead_total"] == 1 and all(d["tuple_slug"] != "highway_primary_road" for d in dt_nom["by_slug"])

        html_txt = report_html.read_text(encoding="utf-8")
        assert html_txt.startswith("<!DOCTYPE html>") and html_txt.count("<svg") == 3
        assert ("<path" in html_txt or "stroke-dasharray" in html_txt) and "<circle" in html_txt
        assert "wide_isochrone_tuples_cfg.csv" in html_txt and "routing_tuples_cfg.csv" in html_txt
        assert "badge-lown" in html_txt and "LOW_N" in html_txt and "http://" not in html_txt and "https://" not in html_txt

        # Calibration 2: PROBE_DEAD_TARGETS actionable vs structural motorway (<5% OK, >=5% WARN, colocated WARN) + out-of-halo exclusion
        self.write_contract_parquet("mock_bs_t0d_ok", ParquetContractValidator.get_targets_0d_point_res11_contract(), [t0d_routed], dirs["prep_targets_0d_point"] / "targets_0d_point_res11.parquet")
        res_mw_ok = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")
        dt_ok = res_mw_ok["payload"]["probes"]["dead_targets"]
        assert dt_ok["status"] == "OK" and dt_ok["metric_value"] == 0.0 and dt_ok["actionable_dead_total"] == 0 and dt_ok["structural_motorway_dead"] == 1
        assert "structural_mw=1/21" in next(r["detail"] for r in res_mw_ok["payload"]["summary_rows"] if r["probe_id"] == "PROBE_DEAD_TARGETS")

        self.write_contract_parquet("mock_bs_t1d_hi", v3.get_contract("ov_targets_1d_line_res11"), [t1d_mw_dead_nc, t1d_ant_out] + t1d_mw_routed[:9], rout_dir / "ov_targets_1d_line_res11.parquet")
        dt_hi = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")["payload"]["probes"]["dead_targets"]
        assert dt_hi["status"] == "WARN" and dt_hi["structural_motorway_pct"] >= 5.0 and dt_hi["metric_value"] > 0.0

        t1d_mw_dead_coloc = dict(t1d_mw_dead_nc, entity_id="'mw_dead_coloc'", is_colocated_origin_res11="TRUE")
        self.write_contract_parquet("mock_bs_t1d_col", v3.get_contract("ov_targets_1d_line_res11"), [t1d_mw_dead_coloc, t1d_ant_out] + t1d_mw_routed, rout_dir / "ov_targets_1d_line_res11.parquet")
        dt_col = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")["payload"]["probes"]["dead_targets"]
        assert dt_col["status"] == "WARN" and dt_col["actionable_dead_total"] >= 1

        # Negative LOW_N scenario: only BE/FR (100) + DE/FR_DE_LB (3) -> PROBE_TERRITORY_STARVATION must be OK
        self.write_contract_parquet("mock_bs_wide_bool_ln", bool_schema, bool_a + bool_low, w52_dir / "wide_feature_bool_res12.parquet")
        self.write_contract_parquet("mock_bs_wide_cnt_ln", cnt_schema, cnt_a + cnt_low, w52_dir / "wide_feature_count_res12.parquet")
        res_ln = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")
        ln_row = self.db.execute(f"SELECT status, metric_value, detail FROM read_parquet('{res_ln['audit_parquet'].as_posix()}') WHERE probe_id = 'PROBE_TERRITORY_STARVATION'").fetchone()
        assert ln_row is not None and str(ln_row[0]) == "OK" and float(ln_row[1]) == 0.0 and "zones=1/2" in str(ln_row[2])

        # Calibration 3: 5-country 9 evaluated zones (median ref OK) + UNKNOWN <1% & >=1% WARN + SVG [:16]/[:200]
        zones_9 = [(401, "BE", "FR_NL", 100), (402, "BE", "FR", 60), (403, "BE", "NL", 62), (404, "BE", "DE", 61), (405, "DE", "DE", 63), (406, "FR", "FR", 60), (407, "LU", "FR_DE_LB", 61), (408, "NL", "NL", 62), (409, "NL", "FR", 61)]
        self.write_contract_parquet("mock_bs_div9", ParquetContractValidator().get_contract("ov_division_lookup"), [{"div_hash_id": f"{d}::BIGINT", "country_iso2": f"'{c}'", "language_zone": f"'{l}'"} for d, c, l, _ in zones_9], morph_dir / "ov_division_lookup.parquet")
        b9 = [{"h3_res12": f"{d * 1000 + i}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": f"{d}::BIGINT", "has_route_tram": "TRUE" if i < p else "FALSE", "has_route_bus": "TRUE" if i < p else "FALSE", "has_macro_cat_healthcare": "TRUE" if i < p else "FALSE", "is_macro_cat_healthcare_5m_pedestrian": "TRUE" if i < p else "FALSE", "is_macro_cat_healthcare_10m_pedestrian": "TRUE" if i < p else "FALSE", "is_macro_cat_healthcare_15m_transit": "TRUE" if i < p else "FALSE", "is_macro_cat_healthcare_30m_transit": "TRUE" if i < p else "FALSE"} for d, _, _, p in zones_9 for i in range(100)]
        b_unk2 = [{"h3_res12": f"{999000 + i}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": "0::BIGINT", "has_route_tram": "FALSE", "has_route_bus": "FALSE", "has_macro_cat_healthcare": "FALSE", "is_macro_cat_healthcare_5m_pedestrian": "FALSE", "is_macro_cat_healthcare_10m_pedestrian": "FALSE", "is_macro_cat_healthcare_15m_transit": "FALSE", "is_macro_cat_healthcare_30m_transit": "FALSE"} for i in range(2)]
        c9_rows = [{"h3_res12": r["h3_res12"], "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "div_hash_id": r["div_hash_id"], "total_local_buildings_count": "0", "total_local_house_numbers_count": "0", "total_local_bosa_units_count": "0", "total_local_addresses_count": "0", "total_local_pois_count": "0", "macro_cat_healthcare_local_count": "0", "macro_cat_healthcare_5m_pedestrian_count": "0", "macro_cat_healthcare_10m_pedestrian_count": "0", "macro_cat_healthcare_15m_transit_count": "0", "macro_cat_healthcare_30m_transit_count": "0"} for r in b9 + b_unk2]
        self.write_contract_parquet("mock_bs_w9_b", bool_schema, b9 + b_unk2, w52_dir / "wide_feature_bool_res12.parquet")
        self.write_contract_parquet("mock_bs_w9_c", cnt_schema, c9_rows, w52_dir / "wide_feature_count_res12.parquet")
        res9 = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")
        p2_9 = res9["payload"]["probes"]["territory_starvation"]
        assert p2_9["status"] == "OK" and p2_9["comparison_mode"] == "median" and p2_9["unknown_cells"] == 2 and not p2_9["unknown_warn"]
        html9 = out_override.read_text(encoding="utf-8")
        assert "NL/NL" in html9 and "LU/FR_DE_LB" in html9 and 'viewBox="0 0 788 280"' in html9

        b_unk15 = [dict(b_unk2[0], h3_res12=f"{999100 + i}::BIGINT") for i in range(15)]
        c_unk15 = [dict(c9_rows[-1], h3_res12=r["h3_res12"]) for r in b_unk15]
        self.write_contract_parquet("mock_bs_wu_b", bool_schema, b9[100:300] + b_unk15, w52_dir / "wide_feature_bool_res12.parquet")
        self.write_contract_parquet("mock_bs_wu_c", cnt_schema, c9_rows[100:300] + c_unk15, w52_dir / "wide_feature_count_res12.parquet")
        p2_u = tool.execute(run_override=run_dir.name, out_override=str(out_override), runs_base_dir=self.tmp_path / "data" / "runs")["payload"]["probes"]["territory_starvation"]
        assert p2_u["status"] == "WARN" and p2_u["unknown_warn"] is True and len(p2_u["alerts"]) == 0

        # Fail-Fast checks [TOOL-DEVEX-06] [GLOBAL-ARC-27]
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\].*\[GLOBAL-ARC-27\]"):
            tool.execute(run_override="ISO_NON_EXISTENT_RUN", runs_base_dir=self.tmp_path / "data" / "runs")
        empty_run = self.tmp_path / "data" / "runs" / "ISO_20261129T120001_EMPTY"
        empty_run.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\].*\[GLOBAL-ARC-27\]"):
            tool.execute(run_override=empty_run.name, runs_base_dir=self.tmp_path / "data" / "runs")
