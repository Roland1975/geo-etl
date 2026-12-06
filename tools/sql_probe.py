# tools/sql_probe.py

import argparse, json, re, sys, duckdb
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_pillars_guard import resolve_overture_v3_routing_path
from core.utils.utils_dag_routing import get_all_dag_stage_ids
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool

_UNBOUNDED_CROSS_JOIN_RE = re.compile(r"\bCROSS\s+JOIN\b(?!\s*\(\s*(?:VALUES|SELECT\s+unnest\(\[)|\s+tmp_cfg_)", re.IGNORECASE)
_JOIN_ALWAYS_TRUE_RE = re.compile(r"\bJOIN\b[^;]{0,300}?\bON\s+(?:TRUE|1\s*=\s*1)\b", re.IGNORECASE)
_COMMA_JOIN_RE = re.compile(r"\bFROM\s+[a-zA-Z_0-9.{}]+(?:\s+(?:AS\s+)?(?!WHERE\b|JOIN\b|LEFT\b|RIGHT\b|INNER\b|OUTER\b|CROSS\b|ON\b|GROUP\b|ORDER\b|LIMIT\b|UNION\b|QUALIFY\b)[a-zA-Z_][a-zA-Z0-9_]*)?\s*,\s*(?!LATERAL\b)(?!\s*\(\s*VALUES\b)[a-zA-Z_0-9.{}]+", re.IGNORECASE)
_SPATIAL_PRED_RE = re.compile(r"\bST_(?:DWithin|Intersects|Contains|Within|Distance|Touches|Overlaps|Covers)\s*\(", re.IGNORECASE)
_SPATIAL_PAIRING_SCRIPTS = {"01_unify_targets_and_blocks.sql", "01_macro_parents_and_targets.sql", "01_local_nuisances_and_perimeters.sql", "01_transit_and_land_use_links.sql", "02_buildings_addresses_pois_links.sql", "01_poly_perimeter_candidates.sql", "01_targets_1d_onramps_and_intersections.sql"}
_SPATIAL_GUARD_TOKENS = ("gx", "gy", "h3_res8", "block_res8", "ring_r9", "&&", "max_walk_d2", "max_bike_d2", "max_auto_d2", "h3_cell", "ST_MakeEnvelope", "BETWEEN..xmin")
_SPATIAL_GUARD_RE = re.compile(r"&&|(?i:\bBETWEEN\b[\s\S]{0,60}\bxmin\b)|\b(?:" + "|".join(re.escape(t) for t in _SPATIAL_GUARD_TOKENS if t not in ("&&", "BETWEEN..xmin")) + r")\b")
_JOIN_ON_STOP_RE = re.compile(r"\b(?:LEFT|RIGHT|FULL|INNER|CROSS|OUTER|JOIN|WHERE|GROUP|ORDER|QUALIFY|UNION|HAVING|LIMIT|WINDOW)\b", re.IGNORECASE)

class SqlProbeTool(BaseCLITool):
    """[GLOBAL-ARC-51] & [TOOL-DEVEX-06] Read-only SQL Plan Probe & Spatial Join Auditor (EXPLAIN FORMAT JSON under 4GB ceiling)."""
    def audit_static_sql_joins(self, sql_paths: Optional[List[Path]] = None) -> List[str]:
        targets = sql_paths if sql_paths is not None else sorted((self.root_dir / "core/sql").rglob("*.sql"))
        violations: List[str] = []
        for sf in (p for p in targets if p.is_file()):
            clean_sql = "\n".join(re.sub(r"--.*$", "", ln) for ln in sf.read_text(encoding="utf-8", errors="replace").splitlines())
            if _UNBOUNDED_CROSS_JOIN_RE.search(clean_sql) or _JOIN_ALWAYS_TRUE_RE.search(clean_sql) or _COMMA_JOIN_RE.search(clean_sql):
                violations.append(f"[GLOBAL-ARC-51] {sf.as_posix()}: forbidden unbounded CROSS/TRUE/comma JOIN detected.")
            if sf.name in _SPATIAL_PAIRING_SCRIPTS and not _SPATIAL_GUARD_RE.search(clean_sql):
                violations.append(f"[GLOBAL-ARC-51] {sf.as_posix()}: missing spatial partitioning guard ({_SPATIAL_GUARD_TOKENS}).")
            for idx, stmt in enumerate([s.strip() for s in clean_sql.split(";") if s.strip()], start=1):
                if not (re.search(r"\bJOIN\b", stmt, re.IGNORECASE) and _SPATIAL_PRED_RE.search(stmt)): continue
                on_clauses: List[str] = []
                for m_on in re.finditer(r"\bON\b", stmt, re.IGNORECASE):
                    pos, depth, n = m_on.end(), 0, len(stmt)
                    while pos < n:
                        ch = stmt[pos]
                        if ch == "(": depth += 1
                        elif ch == ")":
                            if depth == 0: break
                            depth -= 1
                        elif depth == 0 and (ch == "," or _JOIN_ON_STOP_RE.match(stmt, pos)): break
                        pos += 1
                    on_clauses.append(stmt[m_on.end():pos])
                sp_ons = [(oi, oc) for oi, oc in enumerate(on_clauses, start=1) if _SPATIAL_PRED_RE.search(oc)]
                if sp_ons: violations.extend(f"[GLOBAL-ARC-51] {sf.as_posix()}#{idx} (ON#{oi}): missing spatial partitioning guard ({_SPATIAL_GUARD_TOKENS})." for oi, oc in sp_ons if not _SPATIAL_GUARD_RE.search(oc))
                elif not _SPATIAL_GUARD_RE.search(stmt): violations.append(f"[GLOBAL-ARC-51] {sf.as_posix()}#{idx}: missing spatial partitioning guard ({_SPATIAL_GUARD_TOKENS}).")
        return violations

    def _hydrate_stage_context(self, conn: duckdb.DuckDBPyConnection, proc: BaseProcessor, stage_id: str, run_dir: Optional[Path], sample_blocks: int = 0) -> Dict[str, Any]:
        conn.execute("SET memory_limit='4GB'; SET threads=4;")
        proc.register_street_lexical_macro(conn, self.config, "overture_build_morphology_store")
        loaded_csv_tbl: Dict[str, str] = {}
        csv_pairs: Tuple[Tuple[str, str], ...] = (
            *(("backprop_tt_edges_res12.routing_tuples_cfg_csv", f"tmp_cfg_routing_tuples{sfx}") for sfx in ("", "_25", "_1d", "_35", "_36", "_37", "_38", "_52")),
            ("compute_tt_matrix_res12.wide_daas_kpis_cfg_csv", "tmp_cfg_wide_daas_kpis_38"), ("build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_isochrone_tuples_52"), ("build_wide_feature_table_res12.macro_feature_groups_cfg_csv", "tmp_cfg_macro_feature_groups_52"), ("build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_iso_38"), ("overture_build_division_store.division_levels_cfg_csv", "tmp_cfg_overture_division_levels"), ("build_daas_index_res12.road_magnets_cfg_csv", "tmp_cfg_road_magnets"), ("overture_build_routing_targets.road_magnets_cfg_csv", "tmp_cfg_road_magnets_30"), ("build_daas_index_res12.road_magnets_cfg_csv", "tmp_cfg_road_magnets_36"), ("build_daas_index_res12.brands_affluence_cfg_csv", "tmp_cfg_brands_affluence"), ("build_daas_index_res12.brands_affluence_cfg_csv", "tmp_cfg_brands_affluence_25"), ("build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv", "tmp_cfg_pyramid_strata_25"), ("overture_build_morphology_store.poi_to_building_cat_cfg_csv", "tmp_cfg_poi_to_bld_19"), ("prep_targets_0d_point.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene"), ("compute_tt_matrix_res12.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene_38"), ("build_wide_feature_table_res12.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene_52"), ("backprop_tt_edges_res12.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_36"), ("backprop_tt_edges_res12.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_37"),
        )
        for key, tbl in csv_pairs:
            csv_path = str(self.config[key]).strip().strip('"').strip("'")
            if csv_path in loaded_csv_tbl: conn.execute(f"CREATE OR REPLACE TEMP VIEW {tbl} AS SELECT * FROM {loaded_csv_tbl[csv_path]}")
            else: proc.load_cfg_csv_to_temp_table(key, tbl); loaded_csv_tbl[csv_path] = tbl
        V, crs = ParquetContractValidator, proc.metric_crs
        v3 = V(metric_crs=crs)
        bosa_ctr = {**v3.get_contract("ov_magnet_bosa_stats_res12"), "n_stops": "SMALLINT", "n_routes": "SMALLINT", "has_tram": "BOOLEAN", "has_bus": "BOOLEAN"}
        nuis_ctr = {**v3.get_contract("ov_magnet_nuisances_res12"), "dist_rail_track_m": "DOUBLE", "dist_tram_track_m": "DOUBLE", "dist_bus_route_m": "DOUBLE"}
        specs: Tuple[Tuple[str, str, str, Dict[str, str]], ...] = (
            ("origins_res11_expr", "ov_origins_res11.parquet", "tmp_prb_orig", v3.get_contract("ov_origins_res11")), ("origin_map_expr", "ov_origin_res12_to_res11_map.parquet", "tmp_prb_omap", v3.get_contract("ov_origin_res12_to_res11_map")), ("targets_0d_expr", "targets_0d_point_res11.parquet", "tmp_prb_t0d", V.get_targets_0d_point_res11_contract()), ("targets_1d_expr", "ov_targets_1d_line_res11.parquet", "tmp_prb_t1d", v3.get_contract("ov_targets_1d_line_res11")), ("targets_2d_s1_expr", "ov_targets_2d_single_street.parquet", "tmp_prb_t2s1", v3.get_contract("ov_targets_2d_single_street")), ("targets_2d_sn_expr", "ov_targets_2d_multi_street.parquet", "tmp_prb_t2sn", v3.get_contract("ov_targets_2d_multi_street")), ("sparse_edges_expr", "sparse_edges_res11.parquet", "tmp_prb_sp", V.get_valhalla_edges_res11_cache_contract()),
            ("macro_edges_expr", "macro_edges_res9.parquet", "tmp_prb_mac", V.get_valhalla_macro_edges_res9_cache_contract()), ("probes_expr", "transit_hub_probes_res9.parquet", "tmp_prb_prb", V.get_valhalla_transit_probes_res9_cache_contract()), ("tt_edges_expr", "res12_tt_edges.parquet", "tmp_prb_tte", V.get_tt_edges_res12_contract()), ("magnet_index_expr", "super_magnet_index.parquet", "tmp_prb_midx", V.get_super_magnet_index_contract(metric_crs=crs)), ("magnet_features_expr", "ov_super_magnet_features.parquet", "tmp_prb_mfeat", v3.get_contract("ov_super_magnet_features")), ("hw_targets_expr", "ov_highway_access_targets.parquet", "tmp_prb_hw", v3.get_contract("ov_highway_access_targets")), ("nuisances_expr", "ov_magnet_nuisances_res12.parquet", "tmp_prb_nuis", nuis_ctr),
            ("pyramid_scores_expr", "magnet_pyramid_scores_res12.parquet", "tmp_prb_pscr", V.get_magnet_pyramid_scores_res12_contract()), ("elected_poles_expr", "elected_nms_poles_res11.parquet", "tmp_prb_epol", V.get_elected_nms_poles_res11_contract()), ("road_topo_expr", "ov_road_topology_res12.parquet", "tmp_prb_rtopo", v3.get_contract("ov_road_topology_res12")), ("magnets_src_expr", "ov_road_magnets_res12.parquet", "tmp_prb_rmag", v3.get_contract("ov_road_magnets_res12")), ("div_bridge_expr", "division_h3_res9_bridge.parquet", "tmp_prb_dbrid", V.get_division_bridge_contract()), ("iso_res9_expr", "valhalla_isochrones_res9.parquet", "tmp_prb_iso_r9", V.get_valhalla_isochrones_res9_contract()),
        )
        params: Dict[str, Any] = {}
        for param_key, pq_name, empty_view, contract in specs:
            matches = sorted(run_dir.rglob(pq_name)) if (run_dir and run_dir.is_dir()) else []
            if not matches and pq_name.startswith("ov_") and run_dir and run_dir.is_dir(): matches = sorted(run_dir.rglob(pq_name[3:]))
            ov_p = (resolve_overture_v3_routing_path(self.config, pq_name) or resolve_overture_v3_routing_path(self.config, pq_name, subdir="morphology")) if (not matches and pq_name.startswith("ov_")) else None
            if not matches and ov_p is None: proc.create_empty_contract_relation(empty_view, contract, is_view=True)
            params[param_key] = f"read_parquet('{matches[0].as_posix()}')" if matches else (f"read_parquet('{ov_p.as_posix()}')" if ov_p is not None else empty_view)
        params["road_topo_src_expr"] = params["road_topo_expr"]
        if sample_blocks > 0:
            base_orig = params["origins_res11_expr"]
            conn.execute(f"CREATE OR REPLACE TEMP VIEW v_sampled_origins_res11 AS SELECT * FROM {base_orig} WHERE COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8)) IN (SELECT COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8)) FROM {base_orig} GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT {int(sample_blocks)}); CREATE OR REPLACE TEMP VIEW v_sampled_origin_map AS SELECT * FROM {params['origin_map_expr']} WHERE origin_res11 IN (SELECT origin_res11 FROM v_sampled_origins_res11); CREATE OR REPLACE TEMP VIEW v_sampled_tt_edges AS SELECT * FROM {params['tt_edges_expr']} LIMIT 50000; CREATE OR REPLACE TEMP VIEW v_sampled_road_topo AS SELECT * FROM {params['road_topo_expr']} WHERE h3_res8 IN (SELECT DISTINCT h3_res8 FROM v_sampled_origins_res11);")
            params.update({"origins_res11_expr": "v_sampled_origins_res11", "origin_map_expr": "v_sampled_origin_map", "tt_edges_expr": "v_sampled_tt_edges", "road_topo_expr": "v_sampled_road_topo", "road_topo_src_expr": "v_sampled_road_topo"})
        _, chunks_dir = proc.create_temp_workspace("sql_probe"); prb_pq = (chunks_dir / "prb_ent.parquet").as_posix()
        conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_prb_ent AS SELECT 'id'::VARCHAR AS id, 'id'::VARCHAR AS entity_id, 0::INTEGER AS batch_id, 0::BIGINT AS h3_cell, []::VARCHAR[] AS siblings_ids, NULL::GEOMETRY AS geometry, 'places'::VARCHAR AS theme, 'place'::VARCHAR AS type, 1::INTEGER AS version, TRUE::BOOLEAN AS has_name, 'rail'::VARCHAR AS subtype, 'standard_gauge'::VARCHAR AS \"class\", 'BE'::VARCHAR AS country, 'BE-BRU'::VARCHAR AS region, 'x'::VARCHAR AS parent_division_id, 1::INTEGER AS admin_level, {'primary': 'n', 'common': MAP {'fr': 'n'}} AS names, [[{'division_id': 'd', 'subtype': 'locality', 'name': 'n'}]] AS hierarchies, MAP {'fr': 'commune'} AS local_type, "
            f"[]::BIGINT[] AS h3_index_res9, []::BIGINT[] AS h3_index_res10, []::BIGINT[] AS h3_res9, []::BIGINT[] AS h3_res10, {{'subtype': 'x', 'subclass': 'x', 'class': 'x', 'basic_category': 'x', 'category': 'x', 'route_type': 'x', 'operator': 'x', 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'x', 'admin_level': 1, 'name': 'x', 'name_fr': 'x', 'name_nl': 'x', 'number': '1', 'unit': '1', 'postcode': '1000', 'hierarchy': [{{'division_id': 'd', 'subtype': 'locality', 'name': 'n'}}]}} AS misc WHERE 1=0; COPY (SELECT * EXCLUDE (geometry), ST_GeomFromText('MULTIPOLYGON(((4.35 50.81,4.36 50.81,4.36 50.82,4.35 50.81)))') AS geometry FROM (SELECT 1) LEFT JOIN tmp_prb_ent ON TRUE) TO '{prb_pq}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE 100000); CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS SELECT *, 4::SMALLINT AS class_prio, ['']::VARCHAR[] AS all_norms_fr, ['']::VARCHAR[] AS all_norms_nl, ST_Centroid(geometry)::GEOMETRY('{crs}') AS pt_0d_3812, ST_X(ST_Centroid(geometry))::DOUBLE AS x_3812, ST_Y(ST_Centroid(geometry))::DOUBLE AS y_3812, TRUE::BOOLEAN AS is_in_toi FROM {params['magnets_src_expr']} LIMIT 500; "
            "CREATE OR REPLACE TEMP TABLE tmp_ingest_mapped AS SELECT 'id'::VARCHAR AS id, 0::BIGINT AS h3_cell, NULL::GEOMETRY AS geometry, 'transit'::VARCHAR AS theme, 'route'::VARCHAR AS type, 1::INTEGER AS version, TRUE::BOOLEAN AS has_name, {'operator': 'MOCK_OP', 'route_short_name': 'MOCK_OP', 'route_long_name': 'MOCK_OP', 'route_type': 'route_rail'} AS misc WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_ingest_audit_summary (schema_key VARCHAR, source_kind VARCHAR, cardinality VARCHAR, total_rows BIGINT, distinct_ids BIGINT, distinct_h3_res9 BIGINT, geom_types_found VARCHAR, null_name_pct DOUBLE, top_dim1_dim2_sample VARCHAR, hygiene_rule_applied VARCHAR, anomaly_status VARCHAR); CREATE OR REPLACE TEMP TABLE tmp_ingest_top5_pairs (schema_key VARCHAR, dim1_val VARCHAR, dim2_val VARCHAR, row_cnt BIGINT); "
            "CREATE OR REPLACE TEMP TABLE tmp_entity_store_audit (schema_key VARCHAR, h3_index_strategy VARCHAR, input_rows BIGINT, kept_rows BIGINT, pruned_rows BIGINT, avg_h3_res9_per_entity DOUBLE, p90_h3_res10_per_entity DOUBLE, zero_h3_cell_cnt BIGINT); CREATE OR REPLACE TEMP TABLE tmp_clipped_fragmentation_audit (schema_key VARCHAR, distinct_master_entities BIGINT, total_clipped_fragments BIGINT, fragmentation_ratio DOUBLE, single_cell_bypass_pct DOUBLE, multi_cell_intersected_pct DOUBLE, max_fragments_per_entity BIGINT); CREATE OR REPLACE TEMP TABLE tmp_clipped_top5_entities (schema_key VARCHAR, entity_id VARCHAR, fragments_cnt BIGINT, distinct_h3_cells BIGINT); CREATE OR REPLACE TEMP TABLE tmp_filter_2d_cross_matrix (schema_key VARCHAR, dim1_val VARCHAR, dim2_val VARCHAR, fragments_cnt BIGINT, distinct_entities BIGINT, unpacked_with_siblings BIGINT, pct_entities DOUBLE, cum_pct DOUBLE); "
            "CREATE OR REPLACE TEMP TABLE tmp_div_areas AS SELECT 'd'::VARCHAR AS division_id, 'locality'::VARCHAR AS subtype, 8::INTEGER AS admin_level, 'BE'::VARCHAR AS country, 'BE-BRU'::VARCHAR AS region, 'n'::VARCHAR AS name, 'n'::VARCHAR AS name_fr, 'n'::VARCHAR AS name_nl, 'n'::VARCHAR AS name_de, 'n'::VARCHAR AS name_lb, NULL::GEOMETRY AS area_geom_wgs84 WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_canopy_lu AS SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS area_m2 WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_daas_pois AS SELECT 'id'::VARCHAR AS entity_id, 0::BIGINT AS h3_res9, 0::BIGINT AS h3_res10, 'cafe'::VARCHAR AS primary_cat, 'cafe'::VARCHAR AS secondary_cat, ''::VARCHAR AS brand_label, ''::VARCHAR AS clean_label, FALSE::BOOLEAN AS has_explicit_brand WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_nuis_roads AS SELECT 0::BIGINT AS r8, 'primary'::VARCHAR AS road_class, NULL::GEOMETRY AS geometry WHERE 1=0; "
            "CREATE OR REPLACE TEMP TABLE tmp_nuis_routes AS SELECT 0::BIGINT AS r8, 'route_bus'::VARCHAR AS route_type, NULL::GEOMETRY AS geometry WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_nuis_polys AS SELECT 0::BIGINT AS r8, 'base_land_use'::VARCHAR AS src_kind, 'park'::VARCHAR AS sub_cls, 'park'::VARCHAR AS cls_val, NULL::GEOMETRY AS geometry WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_nuis_pois AS SELECT 0::BIGINT AS r8, 'bar'::VARCHAR AS cat_1, 'bar'::VARCHAR AS cat_2, NULL::GEOMETRY AS pt_3812 WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS SELECT 0::BIGINT AS center_cell, 0::BIGINT AS neighbor_cell, 0::INTEGER AS ring_dist WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_nms_k3_pairs AS SELECT 0::BIGINT AS center_cell, 0::BIGINT AS neighbor_cell, 1::INTEGER AS ring_dist WHERE 1=0; CREATE OR REPLACE TEMP VIEW v_sparse_valhalla_raw AS SELECT 0::BIGINT AS origin_res11, 0::BIGINT AS target_res11, 'auto'::VARCHAR AS mode, 0::INTEGER AS travel_time_sec, 0::INTEGER AS network_dist_m WHERE 1=0; "
            "CREATE OR REPLACE TEMP VIEW v_macro_valhalla_raw AS SELECT 0::BIGINT AS parent_res9, 0::BIGINT AS target_res11, 'auto'::VARCHAR AS mode, 0::INTEGER AS travel_time_sec, 0::INTEGER AS network_dist_m WHERE 1=0; CREATE OR REPLACE TEMP VIEW v_macro_tc_probes AS SELECT 0::BIGINT AS parent_res9, 0::INTEGER AS tt_transit_hub_s, 0::INTEGER AS tt_auto_hub_s, 1.0::DOUBLE AS tc_vs_car_ratio, 1000::INTEGER AS d_auto_m WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_origins AS SELECT 0::INTEGER AS o_idx, 0::BIGINT AS origin_h3 WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_uncovered_origins AS SELECT 0::INTEGER AS o_idx, 0::BIGINT AS target_h3 WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_wide12_cell_coords AS SELECT 0::BIGINT AS h3_cell, 0.0::DOUBLE AS cx, 0.0::DOUBLE AS cy WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_ov_div_h3_res9 AS SELECT 0::BIGINT AS h3_res9, 'BE'::VARCHAR AS country_iso2, 'BE-BRU'::VARCHAR AS region_scope WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_ov_bld_3d_cal AS SELECT 'BE'::VARCHAR AS country_iso2, 'BE-BRU'::VARCHAR AS region_scope, 'unknown'::VARCHAR AS subtype, 'unknown'::VARCHAR AS bld_class, 0::BIGINT AS n_total_entities, 3.1::DOUBLE AS med_floor_height_m WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds AS SELECT ''::VARCHAR AS road_class, 'BE'::VARCHAR AS country_iso2, 30::INTEGER AS speed_kmh WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_poi_wikidata AS SELECT ''::VARCHAR AS entity_id, NULL::VARCHAR AS brand_wikidata WHERE 1=0; CREATE OR REPLACE TEMP TABLE tmp_ov_poi_brand_catalog AS SELECT ''::VARCHAR AS brand_key, FALSE::BOOLEAN AS is_chain, 0::BIGINT AS occurrence_count, 0::INTEGER AS n_countries, ''::VARCHAR AS norm_name, 'SERVICE_UTILITY'::VARCHAR AS inferred_brand_kind WHERE 1=0; CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog_25 AS SELECT * FROM tmp_ov_poi_brand_catalog; "
            "CREATE OR REPLACE TEMP TABLE tmp_prb_ov_raw AS SELECT 'id'::VARCHAR AS id, 'BE'::VARCHAR AS country, [{'dataset': 'osm'}] AS sources, 'Rue'::VARCHAR AS street, '1'::VARCHAR AS number, '1'::VARCHAR AS unit, '1000'::VARCHAR AS postcode, 'residential'::VARCHAR AS subtype, 'house'::VARCHAR AS \"class\", 10.0::DOUBLE AS height, 3::INTEGER AS num_floors, {'wikidata': 'Q1', 'names': {'primary': 'b'}} AS brand, {'primary': 'n'} AS names, 'cafe'::VARCHAR AS basic_category, 0.9::DOUBLE AS confidence, 'open'::VARCHAR AS operating_status, NULL::GEOMETRY AS geometry WHERE 1=0;"
        )
        params["magnets_src_expr"] = "tmp_road_magnets"
        for tbl, ctr in (("tmp_bld_3d_enriched", v3.get_contract("ov_building_3d_bosa_res12")), ("tmp_magnet_bosa_stats", bosa_ctr), ("tmp_magnet_nuisances", nuis_ctr), ("tmp_div_contours_all", {**V.get_division_contour_contract(metric_crs=crs), "country_iso2": "VARCHAR", "region_scope": "VARCHAR"})):
            proc.create_empty_contract_relation(tbl, ctr, is_view=False)
        proc.prepare_2d_polygon_target_sources("tmp_prb_ent", {}, None, "tmp_cfg_routing_tuples", include_terminals=True)
        c = self.config
        w_key, b_key, a_key = (f"{stage_id}.max_{m}_euclid_m" if f"{stage_id}.max_{m}_euclid_m" in c else f"infra_build_routing_pillars.max_{m}_euclid_m" for m in ("walk", "bike", "auto"))
        for k in ("out_sparse_table", "out_macro_edges_table", "out_probes_table", "out_edges_table", "output_table_name", "out_road_topo_table", "out_div_lookup_table", "out_road_magnets_table", "out_highway_targets_table", "out_building_3d_table", "out_magnet_bosa_stats_table", "out_magnet_features_table", "out_nuisances_table", "out_magnet_index_table", "out_pyramid_scores_table", "out_elected_poles_table", "out_origins_table", "out_map_table", "out_targets_0d_table", "out_targets_1d_table", "out_targets_2d_table", "out_addr_profile_table", "out_addr_residuals_table", "out_bld_cal_table", "out_poi_catalog_table", "out_poi_chains_table", "out_places_quality_table"):
            params[k] = f"tmp_prb_{k}"
        for val, keys in (
            ("tmp_prb_ent", ("prepped_expr", "source_expression", "div_expr", "road_src_expr", "hw_road_expr", "flt_route_expr", "flt_stop_expr", "flt_lu_expr", "flt_bld_expr", "ent_bld_expr", "flt_addr_expr", "flt_poi_expr")), ("tmp_prb_ov_raw", ("addr_expr", "bld_expr", "places_expr")), ("id", ("route_id_expr", "stop_id_expr", "lu_id_expr", "flt_bld_id_expr", "addr_id_expr", "poi_id_expr", "road_id_expr", "hw_id_expr", "entity_id_expr", "dedup_key_expr")),
            ("TRUE", ("route_enabled_sql", "stop_enabled_sql", "lu_enabled_sql", "bld_enabled_sql", "addr_enabled_sql", "poi_enabled_sql", "has_surf_expr", "has_spd_expr", "addr_agg_by_hn_sql", "enable_hygiene_sql", "has_topo_sql", "enable_transit_synthesis_sql")), ("", ("null_h3_clause", "raw_h3_clause", "u_h3_clause", "clip_h3_clause", "h3_aggs_str", "h3_cols_str", "extra_rail_filters")),
            (5000.0, ("fb_mw", "fb_pr", "fb_rl", "fb_tr", "fb_bu", "fb_in", "fb_nl", "fb_pk", "fb_cp", "fb_ae", "min_unnamed_green_area_m2")), (50.0, ("route_bbox_pad_m", "route_snap_max_dist_m", "stop_snap_max_dist_m", "lu_bbox_pad_m", "lu_snap_max_dist_m", "bld_bbox_pad_m", "bld_snap_max_dist_m", "addr_snap_max_dist_m", "poi_snap_max_dist_m")),
            ("'n'", ("lu_name_fr_expr", "lu_name_nl_expr", "bld_name_fr_expr", "bld_name_nl_expr", "poi_name_fr_expr", "poi_name_nl_expr")), ("'Rue'", ("st_fr_expr", "addr_street_fr_expr", "poi_street_fr_expr")), ("'Straat'", ("st_nl_expr", "addr_street_nl_expr", "poi_street_nl_expr")),
        ): params.update(dict.fromkeys(keys, val))
        params.update({
            "max_walk_d2": float(c[w_key]) ** 2, "max_bike_d2": float(c[b_key]) ** 2, "max_auto_d2": float(c[a_key]) ** 2, "oneway_detour_factor": float(c["backprop_tt_edges_res12.oneway_detour_factor"]), "offset_walk_mps": float(c["compute_tt_matrix_res12.offset_walk_speed_mps"]), "offset_bike_mps": float(c["compute_tt_matrix_res12.offset_bike_speed_mps"]), "offset_auto_mps": float(c["compute_tt_matrix_res12.offset_auto_speed_mps"]), "transit_wait_penalty_sec": int(c["compute_tt_matrix_res12.transit_wait_penalty_sec"]), "transit_tram_rail_speed_mps": float(c["compute_tt_matrix_res12.transit_tram_rail_speed_mps"]), "transit_bus_speed_mps": float(c["compute_tt_matrix_res12.transit_bus_speed_mps"]), "max_edge_tt_sec": int(c["compute_tt_matrix_res12.max_edge_tt_sec"]), "circ_min_net_m": float(c["compute_tt_matrix_res12.circuity_min_net_dist_m"]), "circ_min_euclid_m": 25.0,
            "circ_max_euclid_m": 600.0, "circ_max_cap": 4.0, "default_circ_walk": float(c["compute_tt_matrix_res12.default_circuity_walk"]), "hansen_beta": 0.0025, "max_food_tt_s": 900, "barrier_floor_m": 15.0, "enclave_perim_max_m": float(c["compute_tt_matrix_res12.barrier_enclave_perim_max_m"]), "enclave_tt_min_s": int(c["compute_tt_matrix_res12.barrier_enclave_tt_min_s"]), "tot_res9": 1, "min_footprint_pct": float(c["build_wide_feature_table_res12.min_footprint_pct"]), "start_idx": 0, "end_idx": 4999, "r12_lo": 0, "r12_hi": 9223372036854775807, "o11_lo": 0, "o11_hi": 9223372036854775807, "b8_lo": 0, "b8_hi": 9223372036854775807, "m_name": "pedestrian", "max_sec": 900, "max_dist_m": 1500, "cnt_proj": "SUM(entity_weight) FILTER (WHERE min_tt <= 900 AND min_dist <= 1500)::INTEGER AS c0",
            "centroid_geom": "geometry", "seg_str": prb_pq, "pq_str": prb_pq, "schema_key": "places_place", "source_kind": "OVERTURE", "cardinality": "0..N", "hygiene_rule": "NONE", "dim1_expr": "misc.subtype", "dim2_expr": "misc.class", "batch_ids_str": "0", "segmentize_step_m": 10.0, "max_res": 10, "h3_agg_cols": "list_distinct(list(0::BIGINT)) AS h3_index_res9", "h3_select_cols": "COALESCE(h.h3_index_res9, []::BIGINT[]) AS h3_index_res9", "res9_len_expr": "1", "res10_len_expr": "1", "h3_strategy": "POINT", "input_rows": 0, "target_h3_col": "h3_index_res9", "p7_res": 7, "p7_preclip_min_cells": 64, "strategy": "polygon", "has_name_in": "has_name", "h3_cell_expr": "h3_cell", "has_name_expr": "has_name", "full_where": "1=1", "dedup_h3_resolution": 15, "bbox_cond": "1=1", "point_fallback_buffer_m": 500.0, "bbox_wkt": "POLYGON((4.3 50.8,4.4 50.8,4.4 50.9,4.3 50.9,4.3 50.8))", "dataset_bbox_wkt": "POLYGON((4.3 50.8,4.4 50.8,4.4 50.9,4.3 50.9,4.3 50.8))", "flow_dir_expr": "'TWOWAY'", "conn_ids_expr": "[]::VARCHAR[]",
            "speed_expr": "30", "cobble_expr": "FALSE", "road_densify_step_m": 10.0, "true_intersection_max_dist_m": 15.0, "mag_halo_r8_filter": "h3_res8 >= 0", "mag_owner_r8_filter": "m.h3_res8 >= 0", "halo_r8_filter": "h3_cell >= 0", "owner_r8_filter": "h3_cell >= 0", "owner_lu_r8_filter": "h3_r9 >= 0", "bld_halo_r8_filter": "b.h3_cell >= 0", "bld_owner_r8_filter": "b.h3_cell >= 0", "ent_bld_id_expr": "b.id", "lu_boundary_simplify_tol_m": 0.5, "lu_active_facade_max_dist_m": 25.0, "bld_height_expr": "10.0", "bld_floors_expr": "3", "bld_boundary_simplify_tol_m": 0.5, "bld_active_facade_max_dist_m": 25.0, "addr_country_expr": "'BE'", "addr_region_expr": "'BE-BRU'", "addr_via_bld_max_dist_m": 35.0, "addr_to_bld_max_dist_m": 15.0, "poi_brand_expr": "NULL::VARCHAR", "poi_to_bld_max_dist_m": 15.0, "min_bosa_units_lock_res": 2, "min_bosa_addrs_lock_res": 3, "gross_area_per_unit_m2": 85.0, "default_floor_height_m": 3.2, "halo_ring_k": 1, "mw_vals": "'motorway'",
            "pr_vals": "'primary'", "rl_vals": "'route_rail'", "tr_vals": "'route_tram'", "bu_vals": "'route_bus'", "in_vals": "'industrial'", "nl_vals": "'bar'", "pk_vals": "'park'", "cp_vals": "'university'", "ae_vals": "'aerodrome'", "h3_res9_avg_area_m2": 105332.5, "fb_conf_morpho": 0.35, "fb_calm": 0.5, "fb_stress": 0.5, "fb_conf_road": 0.5, "default_speed_case_sql": "30", "road_subclass_expr": "LOWER(COALESCE(CAST(r.misc.subclass AS VARCHAR), ''))", "dead_end_cte_sql": "SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS dead_end_node_ratio WHERE 1=0", "min_chain_occurrences": 3, "score_neutral": 2.0, "mag_flow_expr": "m.flow_direction", "mag_int_expr": "m.is_true_intersection", "toi_filter_sql": "TRUE", "onramp_junction_max_dist_m": 75.0, "facade_max_dist_m": 35.0, "courtyard_fallback_max_dist_m": 75.0, "bosa_door_max_dist_m": 15.0, "path_crossing_max_dist_m": 15.0,
            "valhalla_fetch_margin_cap": int(c["infra_build_routing_pillars.valhalla_fetch_margin_cap"]), "origin_res": 9, "target_res": 9, "iso_target_col": "i.target_res9", "iso_target_res_filter": "", "r_res_m": 174.4, "prev_c_case_sql": "0", "max_c_min": 15, "single_cnt_proj": "COALESCE(SUM(s.cnt_weight) FILTER (WHERE e.min_c <= 15), 0)::INTEGER AS c_15", "multi_cnt_proj": "COALESCE(SUM(entity_weight) FILTER (WHERE min_c <= 15), 0)::INTEGER AS c_15", "sum_cnt_proj": "COALESCE(SUM(c_15), 0)::INTEGER AS c_15", "res_primary_cat": "residential", "calm_max_speed_kmh": 30, "conf_road_w_surf": 0.5, "conf_road_w_spd": 0.5, "socio_ring_k": 3, "entropy_eps": 1e-9, "day_cats_in": "'cafe'", "day_night_cats_in": "'cafe', 'bar'", "med_spec_cats_in": "'dental_clinic'", "med_all_cats_in": "'dental_clinic', 'pharmacy'", "conf_socio_scale": 10.0, "grad_ring_k": 3, "fb_day_night": 0.5, "w_conf_morpho": 0.3333, "w_conf_road": 0.3333, "w_conf_socio": 0.3334, "w_conf_sum": 1.0, "fl_quiet_mw": 30.0, "fl_quiet_pr": 15.0, "fl_quiet_tr": 15.0, "fl_disp": 30.0, "fl_modal": 60.0, "fl_tc_car": 1.0, "fb_mw_au1": 300.0, "fb_pr_au1": 120.0, "fb_tr_tt1": 300.0, "fb_disp_num": 300.0, "fb_modal_num": 1800.0, "fb_modal_den": 600.0,
            "operator_name": "MOCK_OP", "id_prefix": "MOCK_OP_", "default_route_label": "route_rail", "fallback_line_label": "MOCK_OP Rail Line", "max_stored_tt_sec": int(c["global.valhalla_max_stored_tt_sec"]), "stop_access_grid_m": 3000.0, "transit_fallback_walk_sec": 300.0, "probe_fallback_tt_sec": 900, "exclude_road_subclasses_in": "'sidewalk', 'crosswalk'", "postcode_clean_re": r"^[A-Za-z\-\s]+", "house_num_strip_re": r"^\s*[0-9]+[A-Za-z]?\s+|\s+[0-9]+[A-Za-z]?\s*$", "house_num_extract_re": r"(?:^|\s)([0-9]+[A-Za-z]?)(?:\s|$)", "route_type_case_sql": "'route_bus'", "stop_default_op": "UNKNOWN", "stop_default_type": "stop_bus", "lu_exclude_in": "'residential'", "lu_green_in": "'park'", "address_tuple_slug": "addr_bosa", "rl_poly_cls_in": "'railway'", "poi_default_bld_cat": "commercial", "unit_exclude_sql": "", "unit_hundred_expr_sql": "NULL::INTEGER", "unit_pfx_expr_sql": "NULL::INTEGER", "hundred_u_min": 101, "hundred_u_max": 2529, "hundred_mod_min": 1, "hundred_mod_max": 29, "pfx_floor_min": 1, "pfx_floor_max": 25, "min_hundred_units": 2, "max_unit_decoded_floors": 25.0, "density_units_min_fl": 2.0, "density_units_max_fl": 12.0, "density_addrs_min_fl": 2.0, "density_addrs_max_fl": 6.0, "density_min_units": 2, "density_min_addrs": 3, "min_units_per_floor": 1.5, "nonres_default_cats_in": "'commercial', 'education', 'medical', 'civic'", "nonres_default_floors": 3.0, "default_floors_residential": 2.0, "conf_raw_measured": 1.0, "conf_unit_decoded": 0.95, "conf_density_est": 0.80, "conf_fallback": 0.35, "mixed_ground_floor_offset": 1.0, "mixed_min_res_floors": 1.0, "default_country_iso2": "BE", "default_region_scope": "BE-BRU", "bld_sub_expr": "'unknown'", "bld_cls_expr": "'unknown'", "bld_raw_h_expr": "NULL::DOUBLE", "bld_raw_fl_expr": "NULL::INTEGER", "has_ov_chains_sql": "FALSE", "eligible_loco_cats_in": "'supermarket'", "util_excl_rx": "locker|charging",
            "addr_lat_expr": "ST_Y(ST_Centroid(a.geometry))", "addr_lon_expr": "ST_X(ST_Centroid(a.geometry))", "bld_lat_expr": "ST_Y(ST_Centroid(b.geometry))", "bld_lon_expr": "ST_X(ST_Centroid(b.geometry))", "places_lat_expr": "ST_Y(ST_Centroid(p.geometry))", "places_lon_expr": "ST_X(ST_Centroid(p.geometry))", "active_res": int(c["global.active_h3_resolution"]), "unit_exclude_case_sql": "FALSE", "unit_hundred_case_sql": "FALSE", "unit_prefix_case_sql": "FALSE", "known_street_prefixes_in_sql": "'rue'", "unit_3d_signal_min_pct": float(c["overture_profile_territory_rules.unit_3d_signal_min_pct"]), "residuals_top_k": int(c["overture_profile_territory_rules.residuals_top_k"]), "bld_part_src_sql": "SELECT NULL::VARCHAR AS building_id, NULL::DOUBLE AS height, NULL::INTEGER AS num_floors, NULL::DOUBLE AS lat, NULL::DOUBLE AS lon WHERE FALSE",
        })
        return params

    @staticmethod
    def _inspect_plan_nodes(nodes: List[Dict[str, Any]], label: str, ops: List[str], violations: List[str], is_spatial: bool = False) -> None:
        for node in nodes:
            name = str(node.get("name") or node.get("operator_type") or node.get("operator_name") or "").strip()
            if name and name != "EXPLAIN_ANALYZE": ops.append(name)
            children = node.get("children", [])
            if name in ("CROSS_PRODUCT", "NESTED_LOOP_JOIN", "BLOCKWISE_NL_JOIN") and isinstance(children, list) and len(children) == 2:
                cards = [int(c["operator_cardinality"]) if isinstance(c.get("operator_cardinality"), int) else int(str(c.get("extra_info", {}).get("Estimated Cardinality", "0")).split()[0]) for c in children if isinstance(c, dict) and (isinstance(c.get("operator_cardinality"), int) or str(c.get("extra_info", {}).get("Estimated Cardinality", "0")).split()[0].isdigit())]
                if name == "CROSS_PRODUCT":
                    blob = json.dumps(node)
                    if not ((cards and min(cards) <= 64) or "COLUMN_DATA_SCAN" in blob or "is_rare_grp" in blob or "is_dense_grp" in blob): violations.append(f"[GLOBAL-ARC-51] {label}: unbounded CROSS_PRODUCT in execution plan (cards={cards}).")
                elif (is_spatial or label.split("#", 1)[0] in _SPATIAL_PAIRING_SCRIPTS) and cards and min(cards) > 64: violations.append(f"[GLOBAL-ARC-51] {label}: unbounded {name} in spatial pairing plan (cards={cards}).")
            if isinstance(children, list): SqlProbeTool._inspect_plan_nodes([c for c in children if isinstance(c, dict)], label, ops, violations, is_spatial)

    def probe_sql_explain(self, stage_id: str = "backprop_tt_edges_res12", sql_path: Optional[Path] = None, run_override: Optional[str] = None, sample_blocks: int = 0, analyze: bool = False) -> Tuple[List[str], List[str]]:
        if sample_blocks < 0: raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] sample_blocks must be >= 0, got {sample_blocks}.")
        if sql_path is not None and not sql_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] SQL file not found: '{sql_path.as_posix()}'.")
        try: run_dir: Optional[Path] = InspectCapsuleTool(root_dir=self.root_dir, config=self.config).resolve_run_dir(run_override, dag_name=(None if (run_override and run_override.strip()) else "iso"))
        except FileNotFoundError as exc:
            if run_override and run_override.strip(): raise FileNotFoundError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Time Capsule run directory not found: '{run_override}'.") from exc
            run_dir = None
        stage_sql_dir = sql_path.parent if sql_path is not None else (self.root_dir / "core/sql" / stage_id)
        all_scripts = sorted(stage_sql_dir.glob("*.sql")) if stage_sql_dir.is_dir() else ([sql_path] if sql_path else [])
        if not all_scripts: raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Unknown or SQL-less stage: '{stage_id}'.")
        target_set = {sql_path.resolve()} if sql_path is not None else {p.resolve() for p in all_scripts}
        conn, proc = get_duckdb_connection(self.config, context_id=f"sql_probe_{stage_id}"), None
        try:
            proc = BaseProcessor(conn, config=self.config, load_spatial=True)
            params = self._hydrate_stage_context(conn, proc, stage_id, run_dir, sample_blocks=sample_blocks)
            summaries: List[str] = []; violations: List[str] = []; exp_kw = "EXPLAIN (ANALYZE, FORMAT JSON)" if analyze else "EXPLAIN (FORMAT JSON)"
            for sf in all_scripts:
                raw_sql = sf.read_text(encoding="utf-8")
                is_sp = sf.name in _SPATIAL_PAIRING_SCRIPTS or bool(re.search(r"\bJOIN\b", raw_sql, re.IGNORECASE) and _SPATIAL_PRED_RE.search(raw_sql))
                is_target = sf.resolve() in target_set
                for idx, stmt in enumerate([s.strip() for s in proc.render_sql(raw_sql, **params).split(";") if s.strip()], start=1):
                    if is_target:
                        ops: List[str] = []
                        for _, plan_json_str in conn.execute(f"{exp_kw} {stmt}").fetchall():
                            parsed = json.loads(plan_json_str); nodes = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                            if nodes: self._inspect_plan_nodes(nodes, f"{sf.name}#{idx}", ops, violations, is_sp)
                        summaries.append(f"{sf.name}#{idx}: ops={ops[:8]}")
                    if not (is_target and analyze): conn.execute(stmt)
            return summaries, violations
        finally:
            try:
                if proc is not None: proc.cleanup()
            finally: conn.close()

    def execute(self, sql_override: Optional[str] = None, stage_override: Optional[str] = None, run_override: Optional[str] = None, sample_blocks: int = 0, analyze: bool = False) -> int:
        sql_p = Path(sql_override.strip()) if (sql_override and sql_override.strip()) else None
        stg = stage_override.strip() if (stage_override and stage_override.strip()) else (sql_p.parent.name if sql_p is not None else "backprop_tt_edges_res12")
        static_v = self.audit_static_sql_joins([sql_p] if sql_p else None)
        stages = sorted(s for s in get_all_dag_stage_ids(self.config) if (self.root_dir / "core/sql" / s).is_dir()) if (stg.lower() == "all" and sql_p is None) else [stg]
        summaries: List[str] = []; plan_v: List[str] = []
        for s_id in stages:
            s_sum, s_viol = self.probe_sql_explain(stage_id=s_id, sql_path=sql_p, run_override=run_override, sample_blocks=sample_blocks, analyze=analyze)
            summaries.extend(s_sum); plan_v.extend(s_viol)
        print(f"=== 🧪 SQL PLAN PROBE: stage={stg} | sample_blocks={sample_blocks} | analyze={analyze} ===\n" + "\n".join([*(f"  [PLAN] {s}" for s in summaries), *(f"  ❌ {v}" for v in static_v + plan_v)]))
        return 1 if (static_v or plan_v) else 0

def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Probe SQL join plans and spatial partitioning guards.")
    for flag in ("--sql", "--stage", "--run"): parser.add_argument(flag, type=str, default=None)
    parser.add_argument("--sample-blocks", type=int, default=0); parser.add_argument("--analyze", action="store_true")
    args = parser.parse_args(argv)
    if SqlProbeTool().execute(args.sql, args.stage, args.run, int(args.sample_blocks), bool(args.analyze)) != 0: sys.exit(1)

__all__ = ["SqlProbeTool", "main"]
if __name__ == "__main__": main()
