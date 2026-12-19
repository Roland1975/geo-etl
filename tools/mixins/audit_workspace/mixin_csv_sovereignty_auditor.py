# tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py

import ast, csv, re
from pathlib import Path
from typing import Dict, List, Set, Tuple
from core.utils.config.ssot_footprint_resolver import ALLOWED_METRIC_CRS

_CSV_TRANSVERSE_CONSUMERS: Dict[str, List[str]] = {"road_magnets_cfg.csv": ["build_daas_index_res12"], "wide_isochrone_tuples_cfg.csv": ["compute_tt_matrix_res12"], "gtfs_sources_cfg.csv": ["enrich_gtfs_layer_res12", "infra_prep_gtfs", "infra_build_transit_baseline"], "gtfs_route_types_cfg.csv": ["infra_build_transit_baseline"], "valhalla_routing_profiles_cfg.csv": ["build_wide_feature_table_res12", "infra_build_isochrones_res9"]}
_CSV_EXTRA_FILES: Dict[str, List[str]] = {"routing_tuples_cfg.csv": ["core/base_processor.py", "core/mixins/base_processor/mixin_empty_contract.py", "core/mixins/base_processor/mixin_relation_introspection.py"], "valhalla_routing_profiles_cfg.csv": ["core/utils/execution/exec_valhalla_isochrone_mask.py"], "gtfs_profiles_cfg.csv": ["core/utils/execution/exec_gtfs_profiles.py", "core/utils/config/ssot_footprint_resolver.py"], "gtfs_prune_polygons_cfg.csv": ["core/utils/execution/exec_gtfs_profiles.py"], "gtfs_sources_cfg.csv": ["core/utils/config/ssot_footprint_resolver.py", "core/utils/config/ssot_footprint_preflight.py", "core/utils/execution/exec_gtfs_catalog.py", "tools/mixins/prepare_infra_sources/mixin_infra_sources_gtfs.py"], "gtfs_route_types_cfg.csv": ["core/utils/config/ssot_footprint_preflight.py"], "perimeters_toi_cfg.csv": ["core/utils/config/ssot_footprint_resolver.py", "core/utils/geometry/halo_envelope.py", "tools/mixins/toggle_aliases/mixin_cli_actions.py", "tools/mixins/toggle_aliases/mixin_override_builder.py"], "osm_sources_cfg.csv": ["core/utils/config/ssot_footprint_resolver.py", "core/utils/execution/exec_valhalla_cache.py", "core/logic_infra_build_valhalla_graph.py"], "school_holidays_cfg.csv": ["tools/prepare_infra_sources.py", "tools/mixins/prepare_infra_sources/mixin_infra_sources_calendar.py"]}
_SIMPLE_FK_RULES: Tuple[Tuple[str, str, str, str, Tuple[str, ...], str], ...] = (
    ("filter_entity_store_cfg.csv", "schema_key", "ingest_overture_transit_cfg.csv", "schema_key", (), "filter_entity_store_cfg.schema_key -> ingest"),
    ("local_nuisances_cfg.csv", "dist_col_name", "daas_variables_cfg.csv", "var_name", (), "local_nuisances_cfg.dist_col_name -> daas_variables_cfg"),
    ("targets_0d_hygiene_cfg.csv", "tuple_slug", "routing_tuples_cfg.csv", "tuple_slug", (), "targets_0d_hygiene_cfg.tuple_slug -> routing_tuples_cfg"),
    ("wide_isochrone_tuples_cfg.csv", "macro_feature_group", "macro_feature_groups_cfg.csv", "macro_feature_group", ("NONE",), "wide_isochrone_tuples_cfg.macro_feature_group -> macro_feature_groups_cfg"),
    ("gtfs_profiles_cfg.csv", "prune_polygon_scope", "gtfs_prune_polygons_cfg.csv", "prune_polygon_scope", (), "gtfs_profiles_cfg.prune_polygon_scope -> gtfs_prune_polygons_cfg"),
    ("gtfs_profiles_cfg.csv", "osm_bundle_id", "osm_sources_cfg.csv", "osm_bundle_id", (), "gtfs_profiles_cfg.osm_bundle_id -> osm_sources_cfg"),
    ("gtfs_sources_cfg.csv", "prune_polygon_scope", "gtfs_prune_polygons_cfg.csv", "prune_polygon_scope", ("INHERIT",), "gtfs_sources_cfg.prune_polygon_scope -> gtfs_prune_polygons_cfg"),
    ("gtfs_sources_cfg.csv", "default_stop_label", "gtfs_route_types_cfg.csv", "stop_label", (), "gtfs_sources_cfg default labels -> gtfs_route_types_cfg"),
    ("gtfs_sources_cfg.csv", "default_route_label", "gtfs_route_types_cfg.csv", "route_label", (), "gtfs_sources_cfg default labels -> gtfs_route_types_cfg"),
    ("wide_daas_kpis_cfg.csv", "routing_mode", "valhalla_routing_profiles_cfg.csv", "mode", ("NONE", "local", "pedestrian_vs_auto", "transit_vs_auto", "pedestrian_vs_transit"), "wide_daas_kpis_cfg.routing_mode -> valhalla_routing_profiles_cfg"),
    ("perimeters_toi_cfg.csv", "default_gtfs_profile", "gtfs_profiles_cfg.csv", "profile_id", (), "perimeters_toi_cfg.default_gtfs_profile -> gtfs_profiles_cfg"),
    ("perimeters_toi_cfg.csv", "osm_bundle_id", "osm_sources_cfg.csv", "osm_bundle_id", (), "perimeters_toi_cfg.osm_bundle_id -> osm_sources_cfg"),
)
_ENUM_RULES: Tuple[Tuple[str, str, Set[str], bool, str], ...] = (
    ("street_lexical_rules_cfg.csv", "rule_kind", {"PREFIX", "SUFFIX", "STOPWORD", "POSTCODE_CLEAN_RE", "HOUSE_NUM_STRIP_RE", "HOUSE_NUM_EXTRACT_RE", "BILINGUAL_SPLIT_SEP"}, False, "invalid rule_kind values"),
    ("poi_to_building_cat_cfg.csv", "match_mode", {"EXACT", "SUFFIX", "DEFAULT"}, True, "invalid match_mode values"),
    ("building_3d_rules_cfg.csv", "rule_family", {"UNIT_EXCLUDE_RE", "UNIT_HUNDRED_RE", "UNIT_PREFIX_RE", "FLOOR_BOUNDS", "DEFAULT_FLOORS_BY_CAT", "CONFIDENCE_SCORE", "MORPHOLOGY_PARAM"}, False, "invalid rule_family values"),
    ("perimeters_toi_cfg.csv", "metric_crs", set(ALLOWED_METRIC_CRS), False, "invalid metric_crs values"),
    ("perimeters_toi_cfg.csv", "scale_order", {"1", "2", "3", "4", "5", "6"}, False, "invalid scale_order values"),
    ("school_holidays_cfg.csv", "holiday_kind", {"PUBLIC_HOLIDAY", "SCHOOL_HOLIDAY"}, False, "invalid holiday_kind values"),
)
_BOOL_RULES: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (("targets_0d_hygiene_cfg.csv", ("allow_explicit_brand", "guard_in_tt_matrix", "guard_in_wide_res12"), "invalid boolean value"),)
_SQL_KW = {"WHERE", "ON", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "CROSS", "GROUP", "ORDER", "QUALIFY", "UNION", "SET", "LIMIT"}
_CSV_DICT_VARS = {"row_cfg", "cfg_row", "schema_cfg", "cfg_rows", "r_cfg", "raw_row", "rows_by_pk"}
_CSV_LOADERS = {"load_cfg_csv_to_temp_table", "DictReader", "load_ssot_csv_rows", "load_gtfs_sources_cfg", "load_gtfs_route_types_cfg", "load_gtfs_profiles_cfg", "load_gtfs_prune_polygons_cfg", "load_valhalla_routing_profiles_csv", "load_school_holidays_cfg", "resolve_toi_context", "load_perimeter_spec", "resolve_active_gtfs_profile", "resolve_toi_active_operators"}
_UNIVERSAL_CSV_COLS = {"contract_ref", "code_entrypoint", "country_iso2", "enabled"}
_FK_TRACEABILITY_COLS: Dict[str, Set[str]] = {"brands_affluence_cfg.csv": {"fallback_category"}}
_SQL_STR_HINT_RE = re.compile(r"\b(?:SELECT|FROM|JOIN|WHERE|TRIM|CAST|GROUP\s+BY|ORDER\s+BY)\b", re.IGNORECASE)


class CsvSovereigntyAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Scoped CSV column coverage, 25-CSV FK graph & AST/SQL silent-fallback audit."""

    @staticmethod
    def _collect_csv_fk_issues(root_dir: Path, csv_rows: Dict[str, List[Dict[str, str]]]) -> List[str]:
        issues: List[str] = []
        if (root_dir / "config/contracts").is_dir() and "daas_variables_cfg.csv" in csv_rows:
            from core.parquet_contracts import ParquetContractValidator
            daas_vars, daas_cols = {r["var_name"].strip() for r in csv_rows["daas_variables_cfg.csv"]}, set(ParquetContractValidator.get_super_magnet_index_contract().keys())
            if not daas_vars.issubset(daas_cols): issues.append(f"daas_variables_cfg.csv not subset of super_magnet_index: {sorted(daas_vars - daas_cols)}")
            if "wide_daas_kpis_cfg.csv" in csv_rows and [(r["kpi_col_name"].strip(), r["output_dtype"].strip().upper()) for r in csv_rows["wide_daas_kpis_cfg.csv"]] != [(k, v.upper()) for k, v in ParquetContractValidator.get_tt_matrix_res12_contract().items()]: issues.append("wide_daas_kpis_cfg.csv (kpi_col_name, output_dtype) != res12_tt_matrix contract")
        if "routing_tuples_cfg.csv" in csv_rows and "wide_isochrone_tuples_cfg.csv" in csv_rows:
            sh = ("entity_role", "primary_cat", "secondary_cat", "routing_stratum", "quota_group_slug")
            if {r["tuple_slug"].strip(): tuple(r[k].strip() for k in sh if k in r) for r in csv_rows["routing_tuples_cfg.csv"]} != {r["tuple_slug"].strip(): tuple(r[k].strip() for k in sh if k in r) for r in csv_rows["wide_isochrone_tuples_cfg.csv"]}: issues.append("routing_tuples_cfg.csv != wide_isochrone_tuples_cfg.csv 5-col bijection mismatch")
        for src_c, s_col, tgt_c, t_col, extra, label in _SIMPLE_FK_RULES:
            if src_c in csv_rows and tgt_c in csv_rows:
                bad = sorted({r[s_col].strip() for r in csv_rows[src_c]} - ({r[t_col].strip() for r in csv_rows[tgt_c]} | set(extra)))
                if bad: issues.append(f"FK violation {label}: {bad}")
        if "filter_entity_store_cfg.csv" in csv_rows:
            flt_sk = {r["schema_key"].strip(): r for r in csv_rows["filter_entity_store_cfg.csv"]}
            if "brands_affluence_cfg.csv" in csv_rows and "places_place" in flt_sk and csv_rows["brands_affluence_cfg.csv"] and "fallback_basic_category" in csv_rows["brands_affluence_cfg.csv"][0]:
                alw_p = {c.strip() for c in flt_sk["places_place"]["allowed_dim1_pipe"].split("|") if c.strip()}
                bad_b = sorted({(r["fallback_basic_category"].strip(), r["fallback_category"].strip() if "fallback_category" in r else "NONE") for r in csv_rows["brands_affluence_cfg.csv"] if not (r["fallback_basic_category"].strip() == "NONE" and (r["fallback_category"].strip() if "fallback_category" in r else "NONE") == "NONE") and r["fallback_basic_category"].strip() not in alw_p and ("fallback_category" not in r or r["fallback_category"].strip() not in alw_p)})
                if bad_b: issues.append(f"FK violation brands_affluence_cfg.fallback_basic_category -> filter_entity_store_cfg: {bad_b}")
            if "road_magnets_cfg.csv" in csv_rows and "transportation_segment" in flt_sk:
                bad_r = {r["road_class"].strip() for r in csv_rows["road_magnets_cfg.csv"]} - ({c.strip() for c in flt_sk["transportation_segment"]["allowed_dim1_pipe"].split("|") if c.strip()} | {"motorway_link", "trunk_link"})
                if bad_r: issues.append(f"FK violation road_magnets_cfg.road_class -> filter_entity_store_cfg: {sorted(bad_r)}")
            if "poi_to_building_cat_cfg.csv" in csv_rows and "buildings_building" in flt_sk:
                bad_p = {r["building_primary_cat"].strip() for r in csv_rows["poi_to_building_cat_cfg.csv"]} - {c.strip() for c in flt_sk["buildings_building"]["allowed_dim1_pipe"].split("|") if c.strip()}
                if bad_p: issues.append(f"FK violation poi_to_building_cat_cfg.building_primary_cat -> filter_entity_store_cfg: {sorted(bad_p)}")
        if "routing_tuples_cfg.csv" in csv_rows:
            rt_by = {r["tuple_slug"].strip(): r for r in csv_rows["routing_tuples_cfg.csv"]}
            rt_slugs, rt_strata, rt_qg = set(rt_by), {r["routing_stratum"].strip() for r in rt_by.values()}, {r["quota_group_slug"].strip() for r in rt_by.values()}
            if any("is_2d_terminal_node" in r and r["is_2d_terminal_node"].strip().lower() not in ("true", "false") for r in rt_by.values()): issues.append("routing_tuples_cfg.csv: invalid is_2d_terminal_node boolean")
            if any("canonical_cat_key" in r and r["canonical_cat_key"].strip() not in (rt_qg | {"NONE"}) for r in rt_by.values()): issues.append("routing_tuples_cfg.csv: invalid canonical_cat_key not in quota_group_slug|NONE")
            if "road_magnets_cfg.csv" in csv_rows and (not {r["highway_target_slug"].strip() for r in csv_rows["road_magnets_cfg.csv"] if r["highway_target_slug"].strip() != "NONE"}.issubset(rt_slugs) or not {r["routing_stratum"].strip() for r in csv_rows["road_magnets_cfg.csv"]}.issubset(rt_strata)): issues.append("FK violation road_magnets_cfg -> routing_tuples_cfg")
            if "brands_affluence_cfg.csv" in csv_rows and csv_rows["brands_affluence_cfg.csv"] and {"fallback_basic_category", "fallback_category"}.issubset(csv_rows["brands_affluence_cfg.csv"][0]) and rt_by and {"entity_role", "primary_cat", "secondary_cat"}.issubset(next(iter(rt_by.values()))):
                rt_poi = {(r["primary_cat"].strip(), r["secondary_cat"].strip()) for r in rt_by.values() if r["entity_role"].strip() == "POI" and r["routing_stratum"].strip() != "STRATUM_0_NON_ROUTED"}
                bad_rt_b = sorted({(r["fallback_basic_category"].strip(), r["fallback_category"].strip()) for r in csv_rows["brands_affluence_cfg.csv"] if (r["fallback_basic_category"].strip(), r["fallback_category"].strip()) != ("NONE", "NONE")} - rt_poi)
                if bad_rt_b: issues.append(f"FK violation brands_affluence_cfg -> routing_tuples_cfg: {bad_rt_b}")
            if "pyramid_strata_nms_cfg.csv" in csv_rows:
                ps_qg = {q.strip() for r in csv_rows["pyramid_strata_nms_cfg.csv"] for q in r["input_quota_groups_pipe"].split("|") if q.strip() not in ("", "*")}
                if not {r["routing_stratum"].strip() for r in csv_rows["pyramid_strata_nms_cfg.csv"]}.issubset(rt_strata) or not ps_qg.issubset(rt_qg): issues.append("FK violation pyramid_strata_nms_cfg -> routing_tuples_cfg")
                nms_c = ("routing_stratum", "walk_s_m", "bike_s_m", "tc_s_m", "auto_s_m", "knn_quota", "knn_safety_margin", "enabled")
                issues.extend(f"FK violation pyramid_strata_nms_cfg '{pr['pole_stratum_slug'].strip()}' != routing_tuples_cfg" for pr in csv_rows["pyramid_strata_nms_cfg.csv"] if pr["pole_stratum_slug"].strip() not in rt_by or any(pr[k].strip() != rt_by[pr["pole_stratum_slug"].strip()][k].strip() for k in nms_c if k in pr and k in rt_by[pr["pole_stratum_slug"].strip()]))
            if "wide_daas_kpis_cfg.csv" in csv_rows:
                v_tgts = rt_slugs | rt_qg | {r["pole_stratum_slug"].strip() for r in csv_rows.get("pyramid_strata_nms_cfg.csv", [])} | {r["gravity_group"].strip() for r in csv_rows.get("wide_isochrone_tuples_cfg.csv", [])} | {"NONE", "central_hub", "ALL_LOCAL", "campus"}
                nuis_c = {r["dist_col_name"].strip() for r in csv_rows.get("local_nuisances_cfg.csv", [])} | {"NONE", "euclid_dist_m"}
                bad_t, bad_n = {r["target_group_or_slug"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - v_tgts, {r["nuisance_or_perim_col"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - nuis_c
                if bad_t or bad_n: issues.append(f"FK violation wide_daas_kpis_cfg (targets={sorted(bad_t)}, nuis={sorted(bad_n)})")
            pivot_sql = root_dir / "core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql"
            if pivot_sql.is_file():
                ptxt = pivot_sql.read_text(encoding="utf-8", errors="replace")
                sql_ck = set(re.findall(r"\bcat_key\s*=\s*'([^']+)'", ptxt)) | {m for grp in re.findall(r"\bcat_key\s+IN\s*\(([^)]+)\)", ptxt, re.IGNORECASE) for m in re.findall(r"'([^']+)'", grp)}
                valid_ck = rt_qg | {r["canonical_cat_key"].strip() for r in rt_by.values() if "canonical_cat_key" in r} | {r["target_group_or_slug"].strip() for r in csv_rows.get("wide_daas_kpis_cfg.csv", [])}
                bad_ck = sorted(sql_ck - valid_ck)
                if bad_ck: issues.append(f"03_tt_matrix_pivot.sql: unknown cat_key literals {bad_ck}")
        if "division_levels_cfg.csv" in csv_rows:
            d_rows, lvls = csv_rows["division_levels_cfg.csv"], {int(r["hierarchy_level"].strip()) for r in csv_rows["division_levels_cfg.csv"]}
            if [r["rule_id"].strip() for r in d_rows if not (0 <= int(r["fallback_to_level"].strip()) < int(r["hierarchy_level"].strip()) and int(r["fallback_to_level"].strip()) in (lvls | {0}))]: issues.append("FK violation division_levels_cfg.fallback_to_level")
            if d_rows and ("country_iso2" not in d_rows[0] or "is_extra_provincial_fallback" not in d_rows[0] or any(r["is_extra_provincial_fallback"].strip().lower() not in ("true", "false") for r in d_rows)): issues.append("division_levels_cfg.csv: missing country_iso2 or invalid is_extra_provincial_fallback boolean")
            if any(r["region_scope"].strip().upper() == "ALL" or "ANY" in [t.strip().upper() for t in r["parent_subtypes_pipe"].split("|")] for r in d_rows): issues.append("division_levels_cfg.csv: forbidden ALL/ANY sentinel (use '*')")
        if "valhalla_routing_profiles_cfg.csv" in csv_rows:
            bad_m = [r["mode"].strip() for r in csv_rows["valhalla_routing_profiles_cfg.csv"] if (r["is_matrix_routable"].strip() == "true") != (r["valhalla_costing"].strip() != "multimodal")]
            if bad_m: issues.append(f"valhalla_routing_profiles_cfg.csv matrix/multimodal mismatch: {bad_m}")
        if "gtfs_prune_polygons_cfg.csv" in csv_rows and any(not r["polygon_wkt"].strip().upper().startswith("POLYGON((") for r in csv_rows["gtfs_prune_polygons_cfg.csv"]): issues.append("gtfs_prune_polygons_cfg.csv: invalid polygon_wkt prefix (expected POLYGON(()")
        from tools.mixins.audit_workspace.mixin_csv_footprint_auditor import CsvFootprintAuditorMixin
        issues.extend(CsvFootprintAuditorMixin.collect_active_footprint_issues(csv_rows))
        for cname, rows in csv_rows.items():
            if not rows: continue
            pk_col = next(iter(rows[0].keys()))
            if len([r[pk_col].strip() for r in rows]) != len({r[pk_col].strip() for r in rows}): issues.append(f"{cname}: duplicate primary key in col 0 '{pk_col}'")
            if "country_iso2" in rows[0]:
                bad_c = sorted({r["country_iso2"].strip() for r in rows if not re.fullmatch(r"\*|[A-Z]{2}", r["country_iso2"].strip())})
                if bad_c: issues.append(f"{cname}: invalid country_iso2 values {bad_c}")
            if "enabled" not in rows[0] or any(r["enabled"].strip().lower() not in ("true", "false") for r in rows): issues.append(f"{cname}: invalid enabled boolean")
        for cname, col, allowed, to_upper, msg in _ENUM_RULES:
            if cname in csv_rows:
                bad_e = sorted({(r[col].strip().upper() if to_upper else r[col].strip()) for r in csv_rows[cname]} - allowed)
                if bad_e: issues.append(f"{cname}: {msg} {bad_e}")
        if "poi_to_building_cat_cfg.csv" in csv_rows and (any(r["poi_primary_cat_pattern"].strip() == "<DEFAULT>" for r in csv_rows["poi_to_building_cat_cfg.csv"]) or not any(r["match_mode"].strip().upper() == "DEFAULT" and r["poi_primary_cat_pattern"].strip() == "*" and r["enabled"].strip().lower() == "true" for r in csv_rows["poi_to_building_cat_cfg.csv"])): issues.append("poi_to_building_cat_cfg.csv: missing enabled DEFAULT '*' rule or forbidden <DEFAULT>")
        if "brands_affluence_cfg.csv" in csv_rows and (any(r["brand_pattern"].strip() == "<DEFAULT_NEUTRAL>" for r in csv_rows["brands_affluence_cfg.csv"]) or not any(r["brand_pattern"].strip() == "*" and r["enabled"].strip().lower() == "true" for r in csv_rows["brands_affluence_cfg.csv"])): issues.append("brands_affluence_cfg.csv: forbidden <DEFAULT_NEUTRAL> or missing enabled '*' neutral row")
        if "brands_affluence_cfg.csv" in csv_rows and any("fallback_basic_category" in r and "fallback_category" in r and (r["fallback_basic_category"].strip() == "NONE") != (r["fallback_category"].strip() == "NONE") for r in csv_rows["brands_affluence_cfg.csv"]): issues.append("brands_affluence_cfg.csv: asymmetric NONE fallback_basic_category/fallback_category")
        if "building_3d_rules_cfg.csv" in csv_rows and any("regex_or_cats_pipe" in r and r["regex_or_cats_pipe"].strip().upper() == "DEFAULT" for r in csv_rows["building_3d_rules_cfg.csv"]): issues.append("building_3d_rules_cfg.csv: forbidden DEFAULT sentinel in regex_or_cats_pipe (use '*')")
        for cname in ("wide_isochrone_tuples_cfg.csv", "macro_feature_groups_cfg.csv"):
            if cname in csv_rows and any(r[k].strip().upper() == "OFF" for r in csv_rows[cname] for k in ("walk_contours_min_m", "bike_contours_min_m", "tc_contours_min_m", "auto_contours_min_m") if k in r): issues.append(f"{cname}: forbidden OFF contour sentinel (use NONE)")
        for cname, cols_b, msg in _BOOL_RULES:
            if cname in csv_rows and any(r[k].strip().lower() not in ("true", "false") for r in csv_rows[cname] for k in cols_b): issues.append(f"{cname}: {msg}")
        return issues

    @classmethod
    def collect_csv_column_coverage_and_fk_issues(cls, root_dir: Path) -> List[str]:
        if not (csv_dir := root_dir / "config/csv").is_dir(): return []
        issues: List[str] = []
        csv_rows: Dict[str, List[Dict[str, str]]] = {cf.name: list(csv.DictReader([ln for ln in cf.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])) for cf in sorted(csv_dir.glob("*.csv"))}
        ini_consumers: Dict[str, Set[str]] = {}
        for ini_f in sorted((root_dir / "config/ini").glob("*.ini")) if (root_dir / "config/ini").is_dir() else []:
            txt = ini_f.read_text(encoding="utf-8", errors="replace")
            for cname in csv_rows:
                if cname in txt: ini_consumers.setdefault(cname, set()).add(ini_f.stem.removeprefix("iso_").removeprefix("common_"))
        for cname, rows in csv_rows.items():
            cols = list(rows[0].keys()) if rows else []
            if "contract_ref" not in cols or "code_entrypoint" not in cols: issues.append(f"{cname}: missing contract_ref or code_entrypoint")
            stages = set(ini_consumers.get(cname, set())) | set(_CSV_TRANSVERSE_CONSUMERS.get(cname, []))
            scoped: Set[Path] = {root_dir / p for p in _CSV_EXTRA_FILES.get(cname, []) if (root_dir / p).is_file()}
            for ep in {(r.get("code_entrypoint") or "").strip() for r in rows if (r.get("code_entrypoint") or "").strip()}:
                if (root_dir / ep).is_file(): scoped.add(root_dir / ep)
                if ep.startswith("tools/") and (root_dir / "tools/mixins" / Path(ep).stem).is_dir(): scoped.update((root_dir / "tools/mixins" / Path(ep).stem).glob("*.py"))
            for sid in stages:
                scoped.update(p for p in (root_dir / f"core/logic_{sid}.py", root_dir / f"executors/exec_{sid}.py") if p.is_file())
                for sub_dir, pat in ((root_dir / f"core/mixins/{sid}", "*.py"), (root_dir / f"core/sql/{sid}", "*.sql")):
                    if sub_dir.is_dir(): scoped.update(sub_dir.glob(pat))
            exact_keys, sql_chunks = set(), []
            for sf in sorted(scoped):
                if "tools/mixins/audit_workspace" in sf.as_posix(): continue
                raw = sf.read_text(encoding="utf-8", errors="replace")
                if sf.suffix == ".sql": sql_chunks.append("\n".join(re.sub(r"--.*$", "", ln) for ln in raw.splitlines()))
                elif sf.suffix == ".py":
                    tree = ast.parse(raw, filename=sf.as_posix())
                    doc_ids = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
                    for n in ast.walk(tree):
                        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids:
                            sv = n.value.strip()
                            if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", sv): exact_keys.add(sv)
                            elif _SQL_STR_HINT_RE.search(sv): sql_chunks.append(sv)
            sql_blob = "\n".join(sql_chunks)
            dead = [c for c in cols if c not in _UNIVERSAL_CSV_COLS and c not in _FK_TRACEABILITY_COLS.get(cname, set()) and c not in exact_keys and not re.search(rf"\b{re.escape(c)}\b", sql_blob)]
            if dead: issues.append(f"{cname}: dead CSV columns {dead} (scoped stages={sorted(stages)})")
        return issues + cls._collect_csv_fk_issues(root_dir, csv_rows)

    @staticmethod
    def collect_csv_silent_fallback_issues(root_dir: Path) -> List[str]:
        issues: List[str] = []
        for base in ("core", "executors", "tools"):
            for pf in sorted((root_dir / base).rglob("*.py")) if (root_dir / base).is_dir() else []:
                rel = pf.relative_to(root_dir).as_posix()
                if "tools/mixins/audit_workspace" in rel: continue
                tree = ast.parse(pf.read_text(encoding="utf-8", errors="replace"), filename=rel)
                csv_vars: Set[str] = set(_CSV_DICT_VARS)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                        fn = node.value.func.attr if isinstance(node.value.func, ast.Attribute) else (node.value.func.id if isinstance(node.value.func, ast.Name) else "")
                        if fn in _CSV_LOADERS or (fn.startswith("get_") and fn.endswith("_cfg")):
                            csv_vars.update(t.id for t in node.targets if isinstance(t, ast.Name))
                    elif isinstance(node, (ast.For, ast.comprehension)) and ((isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Attribute) and node.iter.func.attr in ("items", "values") and isinstance(node.iter.func.value, ast.Name) and node.iter.func.value.id in csv_vars) or (isinstance(node.iter, ast.Name) and node.iter.id in csv_vars)):
                        elts = node.target.elts if isinstance(node.target, ast.Tuple) else [node.target]
                        csv_vars.update(e.id for e in elts if isinstance(e, ast.Name) and e.id not in ("_", "idx", "k", "key", "pk", "col_name"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "setdefault"):
                        recv = node.func.value
                        r_name = recv.id if isinstance(recv, ast.Name) else (recv.value.id if (isinstance(recv, ast.Subscript) and isinstance(recv.value, ast.Name)) else "")
                        if r_name in csv_vars or r_name == "_STRATUM_TO_LEVEL_ID": issues.append(f"{rel}:{node.lineno}: forbidden .{node.func.attr}() on CSV dict '{r_name}'")
                    elif isinstance(node, ast.IfExp) and isinstance(node.test, ast.Compare) and any(isinstance(op, ast.In) for op in node.test.ops) and any(isinstance(c, ast.Name) and c.id in csv_vars for c in node.test.comparators): issues.append(f"{rel}:{node.lineno}: forbidden silent IfExp fallback on CSV dict")
                    elif isinstance(node, ast.Assign) and node.targets and all(isinstance(t, ast.Name) and t.id == "_" for t in node.targets) and any(isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name) and sub.value.id in csv_vars for sub in ast.walk(node.value)): issues.append(f"{rel}:{node.lineno}: forbidden throwaway '_ = ...' read on CSV dict")
                    elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) >= 2:
                        lhs = node.values[0]
                        sub = lhs.func.value if (isinstance(lhs, ast.Call) and isinstance(lhs.func, ast.Attribute) and lhs.func.attr == "strip" and isinstance(lhs.func.value, ast.Subscript)) else (lhs if isinstance(lhs, ast.Subscript) else None)
                        if sub is not None and isinstance(sub.value, ast.Name) and sub.value.id in csv_vars: issues.append(f"{rel}:{node.lineno}: forbidden silent fallback '{sub.value.id}[...] or ...'")
        for sf in sorted((root_dir / "core/sql").rglob("*.sql")) if (root_dir / "core/sql").is_dir() else []:
            rel = sf.relative_to(root_dir).as_posix()
            clean = "\n".join(re.sub(r"--.*$", "", ln) for ln in sf.read_text(encoding="utf-8", errors="replace").splitlines())
            aliases = sorted({a for a in re.findall(r"\b(?:FROM|JOIN)\s+tmp_cfg_[a-zA-Z0-9_]+(?:\s+AS)?\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", clean, re.IGNORECASE) if a.upper() not in _SQL_KW})
            for al in aliases:
                if re.search(rf"\bTRY_CAST\s*\([^)]*\b{re.escape(al)}\.[a-zA-Z0-9_]+", clean, re.IGNORECASE): issues.append(f"{rel}: forbidden TRY_CAST on CSV alias '{al}'")
                if re.search(rf"\b(?:COALESCE|IFNULL)\s*\(\s*(?:(?:NULLIF|TRIM|LOWER|UPPER)\s*\(\s*)*\b{re.escape(al)}\.[a-zA-Z0-9_]+\s*(?:\)\s*,\s*'[^']*'\s*|\)\s*)*,", clean, re.IGNORECASE): issues.append(f"{rel}: forbidden COALESCE/IFNULL on CSV alias '{al}'")
                if re.search(rf"\bCASE\s+WHEN\s+NULLIF\s*\(\s*TRIM\s*\(\s*{re.escape(al)}\.[a-zA-Z0-9_]+\s*\)\s*,\s*''\s*\)\s+IS\s+NULL\b", clean, re.IGNORECASE): issues.append(f"{rel}: forbidden CASE WHEN NULLIF(TRIM(...)) IS NULL on CSV alias '{al}'")
            for sub_q in re.findall(r"\bSELECT\b(?:(?!\bSELECT\b)[\s\S]){0,600}?\bFROM\s+tmp_cfg_[a-zA-Z0-9_]+\s*(?:WHERE|GROUP|ORDER|LIMIT|\)|;|$)", clean, re.IGNORECASE):
                if re.search(r"\bTRY_CAST\s*\(", sub_q, re.IGNORECASE): issues.append(f"{rel}: forbidden TRY_CAST on unaliased tmp_cfg_* query")
                if re.search(r"\b(?:COALESCE|IFNULL)\s*\(\s*NULLIF\s*\(\s*TRIM\s*\(", sub_q, re.IGNORECASE): issues.append(f"{rel}: forbidden COALESCE(NULLIF(TRIM(...))) on unaliased tmp_cfg_* query")
        return issues
