# tests/tool/devex_cli/test_TOOL_DEVEX_06_capsule_widget.py

import json
from pathlib import Path
import re
import subprocess
from typing import Dict, List
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin
from tools.capsule_widget import CapsuleWidgetTool


class TestToolDevex06CapsuleWidget(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [TOOL-DEVEX-06], [TOOL-DEVEX-01], [GLOBAL-ARC-10], [GLOBAL-ARC-27] & [GLOBAL-ARC-28]
    Validates CapsuleWidgetTool end-to-end on a synthetic ISO Time Capsule (stages 10..52,
    reports/audit_*.parquet, csv/*_cfg.csv), zero external URLs, hex/int focus_h3, Fail-Fast,
    and Makefile dry-run invocation.
    """

    def test_TOOL_DEVEX_06_capsule_widget_explorer_and_fail_fast(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        c12_a, c11_a, c9_a, c8_a, hex_a = self.resolve_h3_hierarchy(50.8466, 4.3528)
        c12_b, c11_b, c9_b, c8_b, hex_b = self.resolve_h3_hierarchy(50.8505, 4.3610)
        assert c12_a != c12_b and c9_a != c9_b

        stages = (
            "build_entity_store", "filter_entity_store", "build_road_magnets_res12",
            "snap_facade_entities_res12", "build_daas_index_res12", "build_pyramid_poles_nms",
            "prep_targets_0d_point", "prep_targets_1d_line", "prep_targets_2d_single_street",
            "prep_targets_2d_multi_street", "backprop_tt_edges_res12", "compute_tt_matrix_res12",
            "build_wide_feature_table_res12",
        )
        run_dir, dirs = self.create_wide_stage_dirs("ISO_20261129T130000_SYNTH_WIDGET", stages)
        assert dirs["build_daas_index_res12"].name == get_stage_dir_name(self.config, "build_daas_index_res12")

        pt_a = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        pt_b = "ST_Multi(ST_GeomFromText('POINT(3924600 3093400)'))::GEOMETRY('EPSG:3035')"
        ln_a = "ST_Multi(ST_GeomFromText('LINESTRING(3923900 3092950, 3924150 3093080)'))::GEOMETRY('EPSG:3035')"

        self.write_contract_parquet(
            "w_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {
                    "magnet_id": f"'{hex_a}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT",
                    "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT",
                    "div_hash_id": "101::BIGINT", "segment_id": "'seg_1'", "road_class": "'primary'",
                    "road_subclass": "'street'", "street_fr": "'Rue https://evil.example/leak Royale'",
                    "n_buildings": "4::SMALLINT", "n_bosa_units": "12::SMALLINT", "n_pois": "5::SMALLINT",
                    "built_coverage_2d": "0.42", "floor_area_ratio_3d": "1.65", "geometry": pt_a,
                },
                {
                    "magnet_id": f"'{hex_b}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT",
                    "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_b}::BIGINT", "anchor_res9_h3_res12": f"{c12_b}::BIGINT",
                    "div_hash_id": "202::BIGINT", "segment_id": "'seg_2'", "road_class": "'residential'",
                    "road_subclass": "'street'", "street_fr": "'Avenue Louise'",
                    "n_buildings": "2::SMALLINT", "n_bosa_units": "3::SMALLINT", "n_pois": "1::SMALLINT",
                    "built_coverage_2d": "0.21", "floor_area_ratio_3d": "0.75", "geometry": pt_b,
                },
            ],
            dirs["build_daas_index_res12"] / "super_magnet_index.parquet",
        )
        self.write_contract_parquet(
            "w_div", ParquetContractValidator.get_division_lookup_contract(),
            [{"div_hash_id": "101::BIGINT", "country_iso2": "'BE'", "language_zone": "'FR'"}, {"div_hash_id": "202::BIGINT", "country_iso2": "'BE'", "language_zone": "'NL'"}],
            dirs["build_road_magnets_res12"] / "division_lookup.parquet",
        )
        self.write_contract_parquet(
            "w_road",
            ParquetContractValidator.get_road_topology_res12_contract(metric_crs="EPSG:3035"),
            [{"h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "segment_id": "'seg_1'", "road_class": "'primary'", "geometry": ln_a}],
            dirs["build_road_magnets_res12"] / "road_topology_res12.parquet",
        )
        self.write_contract_parquet(
            "w_bld3d",
            ParquetContractValidator.get_building_3d_bosa_res12_contract(),
            [{"entity_id": "'bld_1'", "primary_cat": "'residential'", "secondary_cat": "'apartments'", "is_residential_locked": "true", "n_addrs": "3::SMALLINT", "n_units": "12::SMALLINT", "area_2d_m2": "240.0", "raw_height_m": "14.5", "raw_floors": "4::SMALLINT", "est_floors": "4.0", "bld_3d_conf": "0.92", "h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT"}],
            dirs["snap_facade_entities_res12"] / "building_3d_bosa_res12.parquet",
        )
        self.write_contract_parquet(
            "w_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'bld_1'", "entity_role": "'BUILDING'", "h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT"},
                {"entity_id": "'poi_1'", "entity_role": "'POI'", "h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT"},
            ],
            dirs["snap_facade_entities_res12"] / "super_magnet_features.parquet",
        )
        self.write_contract_parquet(
            "w_poles",
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
            [{"pole_id": "'pole_1'", "pole_stratum_slug": "'nms_n2_quarter_commercial'", "level_id": "'LEVEL_2_RES10_RING3'", "r3_score_raw": "12.5", "r3_score_aff": "75.0", "r3_score_loco": "4.2", "x_3812": "3924050.0", "y_3812": "3093050.0"}],
            dirs["build_pyramid_poles_nms"] / "elected_nms_poles_res11.parquet",
        )
        self.write_contract_parquet(
            "w_t0d",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [{"entity_id": "'poi_1'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9_a}::BIGINT", "target_res8": f"{c8_a}::BIGINT", "x_3812": "3924080.0", "y_3812": "3093080.0", "lon": "4.353", "lat": "50.847"}],
            dirs["prep_targets_0d_point"] / "targets_0d_point_res11.parquet",
        )
        self.write_contract_parquet(
            "w_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_a}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "300"},
                {"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_b}::BIGINT", "mode": "'transit'", "travel_time_sec": "850::SMALLINT", "network_dist_m": "1200"},
            ],
            dirs["backprop_tt_edges_res12"] / "res12_tt_edges.parquet",
        )
        self.write_contract_parquet(
            "w_ttm",
            ParquetContractValidator.get_tt_matrix_res12_contract(),
            [{"h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "tt1_park_walk_s": "240::SMALLINT", "tt1_supermarket_walk_s": "320::SMALLINT"}],
            dirs["compute_tt_matrix_res12"] / "res12_tt_matrix.parquet",
        )
        self.write_contract_parquet(
            "w_wb",
            {"h3_res12": "BIGINT", "h3_res9": "BIGINT", "has_route_tram": "BOOLEAN", "has_route_bus": "BOOLEAN"},
            [{"h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "has_route_tram": "true", "has_route_bus": "true"}],
            dirs["build_wide_feature_table_res12"] / "wide_feature_bool_res12.parquet",
        )
        self.write_contract_parquet(
            "w_wc",
            {"h3_res12": "BIGINT", "h3_res9": "BIGINT", "total_local_pois_count": "INTEGER", "total_local_bosa_units_count": "INTEGER"},
            [{"h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "total_local_pois_count": "5", "total_local_bosa_units_count": "12"}],
            dirs["build_wide_feature_table_res12"] / "wide_feature_count_res12.parquet",
        )

        # Stage 10 vs 12 synthetic places_place (1 retained, 1 low-confidence filtered)
        s10_schema = {"entity_id": "VARCHAR", "theme": "VARCHAR", "has_name": "BOOLEAN", "siblings_ids": "VARCHAR[]", "h3_res9": "BIGINT[]", "misc": "STRUCT(confidence DOUBLE)"}
        self.write_contract_parquet(
            "w_s10_p", s10_schema,
            [
                {"entity_id": "'p_ok'", "theme": "'places'", "has_name": "true", "siblings_ids": "['p_ok']::VARCHAR[]", "h3_res9": f"[{c9_a}]::BIGINT[]", "misc": "{'confidence': 0.95}"},
                {"entity_id": "'p_drop'", "theme": "'places'", "has_name": "false", "siblings_ids": "['p_drop']::VARCHAR[]", "h3_res9": f"[{c9_a}]::BIGINT[]", "misc": "{'confidence': 0.25}"},
            ],
            dirs["build_entity_store"] / "places_place.parquet",
        )
        self.write_contract_parquet(
            "w_s12_p", s10_schema,
            [{"entity_id": "'p_ok'", "theme": "'places'", "has_name": "true", "siblings_ids": "['p_ok']::VARCHAR[]", "h3_res9": f"[{c9_a}]::BIGINT[]", "misc": "{'confidence': 0.95}"}],
            dirs["filter_entity_store"] / "places_place.parquet",
        )

        # Pre-aggregated audit Parquets + capsule CSV snapshots
        for st_key, fname, rows in (
            ("build_daas_index_res12", "audit_poi_brands_inventory.parquet", [{"brand_label": "Delhaize", "poi_count": 42}]),
            ("build_daas_index_res12", "audit_bosa_3d_cascade.parquet", [{"bosa_unit_tier": "3_LARGE_10_PLUS_UNITS", "buildings": 15}]),
            ("prep_targets_0d_point", "audit_targets_0d_point.parquet", [{"tuple_slug": "poi_hospital__hospital", "ent_cnt": 7}]),
            ("snap_facade_entities_res12", "audit_tuples_inventory_stage19.parquet", [{"entity_role": "BUILDING", "entity_count": 120}]),
        ):
            rep_dir = dirs[st_key] / "reports"
            rep_dir.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pylist(rows), rep_dir / fname)

        csv_dir = run_dir / "csv"
        csv_dir.mkdir(parents=True, exist_ok=True)
        (csv_dir / "brands_affluence_cfg.csv").write_text("brand_pattern,country_iso2,affluence_tier,affluence_score,gravity_weight,fallback_category,enabled\nDelhaize,BE,premium,85,1.7,grocery,True\n", encoding="utf-8")
        (csv_dir / "targets_0d_hygiene_cfg.csv").write_text("rule_id,country_iso2,tuple_slug,corrob_roles_pipe,enabled\nR1,BE,poi_hospital__hospital,BUILDING,True\n", encoding="utf-8")

        tool = CapsuleWidgetTool(root_dir=Path.cwd(), config=self.config)
        res_hex = tool.execute(run_override=run_dir.name, focus_h3=hex_a, runs_base_dir=run_dir.parent)
        html_path: Path = res_hex["widget_html"]
        assert html_path.is_file() and html_path.name == "capsule_widget.html"
        html = html_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html and "<svg id='map-svg'" in html and "<svg id='onion-svg'" in html
        assert "namespaceURI" in html and "layer-admin-l4" in html and "layer-h3-res12" in html
        assert "http://" not in html.lower() and "https://" not in html.lower()

        m = re.search(r"<script id='widget-data' type='application/json'>(.*?)</script>", html, re.S)
        assert m is not None
        data: Dict[str, object] = json.loads(m.group(1))
        assert res_hex["payload"]["xray"]["stage10_to_12"]["themes"][0]["filtered"] == 1
        assert res_hex["payload"]["xray"]["by_r12"][hex_a]["onion"]["pedestrian"][0] == 1
        assert res_hex["payload"]["xray"]["by_r12"][hex_a]["onion"]["transit"][2] == 1
        assert any(r["rule_id"] == "Delhaize" and r["audit_matches"] == 42 for r in res_hex["payload"]["rules"]["rows"])
        assert "meta" in data

        # Nominal integer BIGINT focus_h3 + custom output path
        custom_out = self.tmp_path / "custom_widget.html"
        res_int = tool.execute(run_override=run_dir.name, out_override=custom_out.as_posix(), focus_h3=str(c12_a), runs_base_dir=run_dir.parent)
        assert res_int["widget_html"] == custom_out and custom_out.is_file()

        # Fail-Fast: missing run, missing Stage 21, invalid focus_h3
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\]"):
            tool.execute(run_override="ISO_DOES_NOT_EXIST", runs_base_dir=run_dir.parent)
        (dirs["build_daas_index_res12"] / "super_magnet_index.parquet").unlink()
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-06\].*\[GLOBAL-ARC-27\]"):
            tool.execute(run_override=run_dir.name, runs_base_dir=run_dir.parent)
        self.write_contract_parquet(
            "w_idx_re", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [{"magnet_id": f"'{hex_a}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "geometry": pt_a}],
            dirs["build_daas_index_res12"] / "super_magnet_index.parquet",
        )
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-06\].*\[GLOBAL-ARC-27\]"):
            tool.execute(run_override=run_dir.name, focus_h3="not_a_valid_h3", runs_base_dir=run_dir.parent)

        dry = subprocess.run(["make", "-n", "capsule-widget", "run=ISO_DEMO", f"focus_h3={hex_a}"], capture_output=True, text=True, check=True)
        assert "tools/capsule_widget.py" in dry.stdout and "--focus-h3" in dry.stdout
        empty_check: List[str] = []
        assert len(empty_check) == 0
