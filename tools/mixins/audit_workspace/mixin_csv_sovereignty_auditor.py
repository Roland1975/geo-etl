# tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py

import ast
import csv
from pathlib import Path
import re
from typing import Dict, List, Set

_CSV_TRANSVERSE_CONSUMERS: Dict[str, List[str]] = {"brands_affluence_cfg.csv": ["filter_entity_store"], "road_magnets_cfg.csv": ["build_daas_index_res12", "probe_regional_macro_routes"], "wide_isochrone_tuples_cfg.csv": ["compute_tt_matrix_res12"], "gtfs_sources_cfg.csv": ["ingest_overture_transit", "infra_prep_gtfs", "infra_build_transit_baseline"], "gtfs_route_types_cfg.csv": ["infra_build_transit_baseline"], "valhalla_routing_profiles_cfg.csv": ["build_wide_feature_table_res12", "infra_build_isochrones_res9"]}
_CSV_EXTRA_FILES: Dict[str, List[str]] = {"valhalla_routing_profiles_cfg.csv": ["core/utils/execution/exec_valhalla_isochrone_mask.py"]}
_VALID_LEX_RULE_KINDS = {"PREFIX", "SUFFIX", "STOPWORD", "POSTCODE_CLEAN_RE", "HOUSE_NUM_STRIP_RE", "HOUSE_NUM_EXTRACT_RE", "BILINGUAL_SPLIT_SEP"}
_SQL_KW = {"WHERE", "ON", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "CROSS", "GROUP", "ORDER", "QUALIFY", "UNION", "SET", "LIMIT"}
_CSV_DICT_VARS = {"row_cfg", "cfg_row", "schema_cfg", "cfg_rows", "r_cfg", "raw_row"}
_FORBIDDEN_DOC_REFS = ("tools/run_patches.py", "tools/night_auditor.py", "tools/run_om_agy.py", "config/nights_missions", "make night-audit", "export_table_to_parquet", "make agy-inv", "make agy-run", "make agy-tail", "make agy-stop", "tmp/agy_logs/", "tmp/audit_report_", "[cite:", "17-Stage")
_EXPLICIT_REPO_PATH_RE = re.compile(r"(?<![a-zA-Z0-9_./-])((?:core|executors|tools|config|tests)/[a-zA-Z0-9_/-]+\.(?:py|sql|yaml|ini|csv|sh))\b")
_SQL_STR_HINT_RE = re.compile(r"\b(?:SELECT|FROM|JOIN|WHERE|TRIM|CAST|GROUP\s+BY|ORDER\s+BY)\b", re.IGNORECASE)


class CsvSovereigntyAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Scoped CSV column coverage, 21-CSV FK graph, AST/SQL silent-fallback audit & doc coherence."""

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
        if "ingest_overture_transit_cfg.csv" in csv_rows:
            ing_sk = {r["schema_key"].strip() for r in csv_rows["ingest_overture_transit_cfg.csv"]}
            if "build_entity_store_cfg.csv" in csv_rows:
                bld_sk = {r["schema_key"].strip() for r in csv_rows["build_entity_store_cfg.csv"]}
                if not bld_sk.issubset(ing_sk): issues.append(f"FK violation build_entity_store_cfg.schema_key -> ingest: {sorted(bld_sk - ing_sk)}")
                if "filter_entity_store_cfg.csv" in csv_rows and not {r["schema_key"].strip() for r in csv_rows["filter_entity_store_cfg.csv"]}.issubset(bld_sk): issues.append("FK violation filter_entity_store_cfg.schema_key -> build_entity_store")
            if "facade_snapping_cfg.csv" in csv_rows and not {r["source_schema"].strip() for r in csv_rows["facade_snapping_cfg.csv"]}.issubset(ing_sk): issues.append("FK violation facade_snapping_cfg.source_schema -> ingest")
        if "filter_entity_store_cfg.csv" in csv_rows:
            flt_sk = {r["schema_key"].strip(): r for r in csv_rows["filter_entity_store_cfg.csv"]}
            if "brands_affluence_cfg.csv" in csv_rows and "places_place" in flt_sk:
                bad_b = {r["fallback_basic_category"].strip() for r in csv_rows["brands_affluence_cfg.csv"]} - ({c.strip() for c in flt_sk["places_place"]["allowed_dim1_pipe"].split("|") if c.strip()} | {"NONE"})
                if bad_b: issues.append(f"FK violation brands_affluence_cfg.fallback_basic_category -> filter_entity_store_cfg: {sorted(bad_b)}")
            if "road_magnets_cfg.csv" in csv_rows and "transportation_segment" in flt_sk:
                bad_r = {r["road_class"].strip() for r in csv_rows["road_magnets_cfg.csv"]} - ({c.strip() for c in flt_sk["transportation_segment"]["allowed_dim1_pipe"].split("|") if c.strip()} | {"motorway_link", "trunk_link"})
                if bad_r: issues.append(f"FK violation road_magnets_cfg.road_class -> filter_entity_store_cfg: {sorted(bad_r)}")
        if "local_nuisances_cfg.csv" in csv_rows and "daas_variables_cfg.csv" in csv_rows and not {r["dist_col_name"].strip() for r in csv_rows["local_nuisances_cfg.csv"]}.issubset({r["var_name"].strip() for r in csv_rows["daas_variables_cfg.csv"]}):
            issues.append("FK violation local_nuisances_cfg.dist_col_name -> daas_variables_cfg")
        if "routing_tuples_cfg.csv" in csv_rows:
            rt_by = {r["tuple_slug"].strip(): r for r in csv_rows["routing_tuples_cfg.csv"]}
            rt_slugs, rt_strata, rt_qg = set(rt_by), {r["routing_stratum"].strip() for r in rt_by.values()}, {r["quota_group_slug"].strip() for r in rt_by.values()}
            if any("is_2d_terminal_node" in r and r["is_2d_terminal_node"].strip().lower() not in ("true", "false") for r in rt_by.values()): issues.append("routing_tuples_cfg.csv: invalid is_2d_terminal_node boolean")
            if any("canonical_cat_key" in r and r["canonical_cat_key"].strip() not in (rt_qg | {"NONE"}) for r in rt_by.values()): issues.append("routing_tuples_cfg.csv: invalid canonical_cat_key not in quota_group_slug|NONE")
            if "targets_0d_hygiene_cfg.csv" in csv_rows:
                h_rows = csv_rows["targets_0d_hygiene_cfg.csv"]
                bad_hs = sorted({r["tuple_slug"].strip() for r in h_rows} - rt_slugs)
                if bad_hs: issues.append(f"FK violation targets_0d_hygiene_cfg.tuple_slug -> routing_tuples_cfg: {bad_hs}")
                if any(r[k].strip().lower() not in ("true", "false") for r in h_rows for k in ("allow_explicit_brand", "guard_in_tt_matrix", "guard_in_wide_res12", "enabled")): issues.append("targets_0d_hygiene_cfg.csv: invalid boolean value")
            if "road_magnets_cfg.csv" in csv_rows and (not {r["highway_target_slug"].strip() for r in csv_rows["road_magnets_cfg.csv"] if r["highway_target_slug"].strip() != "NONE"}.issubset(rt_slugs) or not {r["routing_stratum"].strip() for r in csv_rows["road_magnets_cfg.csv"]}.issubset(rt_strata)):
                issues.append("FK violation road_magnets_cfg -> routing_tuples_cfg")
            if "pyramid_strata_nms_cfg.csv" in csv_rows:
                ps_qg = {q.strip() for r in csv_rows["pyramid_strata_nms_cfg.csv"] for q in r["input_quota_groups_pipe"].split("|") if q.strip() not in ("", "*")}
                if not {r["routing_stratum"].strip() for r in csv_rows["pyramid_strata_nms_cfg.csv"]}.issubset(rt_strata) or not ps_qg.issubset(rt_qg): issues.append("FK violation pyramid_strata_nms_cfg -> routing_tuples_cfg")
                nms_c = ("routing_stratum", "walk_s_m", "bike_s_m", "tc_s_m", "auto_s_m", "knn_quota", "knn_safety_margin", "enabled")
                for pr in csv_rows["pyramid_strata_nms_cfg.csv"]:
                    ps = pr["pole_stratum_slug"].strip()
                    if ps not in rt_by or any(pr[k].strip() != rt_by[ps][k].strip() for k in nms_c if k in pr and k in rt_by[ps]): issues.append(f"FK violation pyramid_strata_nms_cfg '{ps}' != routing_tuples_cfg")
            if "wide_daas_kpis_cfg.csv" in csv_rows:
                v_tgts = rt_slugs | rt_qg | {r["pole_stratum_slug"].strip() for r in csv_rows.get("pyramid_strata_nms_cfg.csv", [])} | {r["gravity_group"].strip() for r in csv_rows.get("wide_isochrone_tuples_cfg.csv", [])} | {"NONE", "central_hub", "ALL_LOCAL", "campus"}
                nuis_c = {r["dist_col_name"].strip() for r in csv_rows.get("local_nuisances_cfg.csv", [])} | {"NONE", "euclid_dist_m"}
                bad_t, bad_n = {r["target_group_or_slug"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - v_tgts, {r["nuisance_or_perim_col"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - nuis_c
                if bad_t or bad_n: issues.append(f"FK violation wide_daas_kpis_cfg (targets={sorted(bad_t)}, nuis={sorted(bad_n)})")
                if "valhalla_routing_profiles_cfg.csv" in csv_rows:
                    bad_rm = {r["routing_mode"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - ({r["mode"].strip() for r in csv_rows["valhalla_routing_profiles_cfg.csv"]} | {"NONE", "local", "pedestrian_vs_auto", "transit_vs_auto", "pedestrian_vs_transit"})
                    if bad_rm: issues.append(f"FK violation wide_daas_kpis_cfg.routing_mode -> valhalla_routing_profiles_cfg: {sorted(bad_rm)}")
        if "division_levels_cfg.csv" in csv_rows:
            d_rows, lvls = csv_rows["division_levels_cfg.csv"], {int(r["hierarchy_level"].strip()) for r in csv_rows["division_levels_cfg.csv"]}
            if [r["rule_id"].strip() for r in d_rows if not (0 <= int(r["fallback_to_level"].strip()) < int(r["hierarchy_level"].strip()) and int(r["fallback_to_level"].strip()) in (lvls | {0}))]: issues.append("FK violation division_levels_cfg.fallback_to_level")
            if d_rows and ("country_iso2" not in d_rows[0] or "is_extra_provincial_fallback" not in d_rows[0] or any(r["is_extra_provincial_fallback"].strip().lower() not in ("true", "false") for r in d_rows)): issues.append("division_levels_cfg.csv: missing country_iso2 or invalid is_extra_provincial_fallback boolean")
        if "gtfs_sources_cfg.csv" in csv_rows and "gtfs_route_types_cfg.csv" in csv_rows and (not {r["default_stop_label"].strip() for r in csv_rows["gtfs_sources_cfg.csv"]}.issubset({r["stop_label"].strip() for r in csv_rows["gtfs_route_types_cfg.csv"]}) or not {r["default_route_label"].strip() for r in csv_rows["gtfs_sources_cfg.csv"]}.issubset({r["route_label"].strip() for r in csv_rows["gtfs_route_types_cfg.csv"]})):
            issues.append("FK violation gtfs_sources_cfg default labels -> gtfs_route_types_cfg")
        if "valhalla_routing_profiles_cfg.csv" in csv_rows:
            bad_m = [r["mode"].strip() for r in csv_rows["valhalla_routing_profiles_cfg.csv"] if (r["is_matrix_routable"].strip() == "true") != (r["valhalla_costing"].strip() != "multimodal")]
            if bad_m: issues.append(f"valhalla_routing_profiles_cfg.csv matrix/multimodal mismatch: {bad_m}")
        for cname, rows in csv_rows.items():
            if not rows: continue
            pk_col = next(iter(rows[0].keys()))
            if len([r[pk_col].strip() for r in rows]) != len({r[pk_col].strip() for r in rows}): issues.append(f"{cname}: duplicate primary key in col 0 '{pk_col}'")
            if "country_iso2" in rows[0]:
                bad_c = sorted({r["country_iso2"].strip() for r in rows if not re.fullmatch(r"\*|[A-Z]{2}", r["country_iso2"].strip())})
                if bad_c: issues.append(f"{cname}: invalid country_iso2 values {bad_c}")
        if "street_lexical_rules_cfg.csv" in csv_rows:
            bad_rk = sorted({r["rule_kind"].strip() for r in csv_rows["street_lexical_rules_cfg.csv"]} - _VALID_LEX_RULE_KINDS)
            if bad_rk: issues.append(f"street_lexical_rules_cfg.csv: invalid rule_kind values {bad_rk}")
        if "poi_to_building_cat_cfg.csv" in csv_rows:
            p_rows = csv_rows["poi_to_building_cat_cfg.csv"]
            bad_mm = sorted({r["match_mode"].strip().upper() for r in p_rows} - {"EXACT", "SUFFIX", "DEFAULT"})
            if bad_mm: issues.append(f"poi_to_building_cat_cfg.csv: invalid match_mode values {bad_mm}")
            if not any(r["match_mode"].strip().upper() == "DEFAULT" and r["enabled"].strip().lower() == "true" for r in p_rows): issues.append("poi_to_building_cat_cfg.csv: missing enabled DEFAULT rule")
        if "building_3d_rules_cfg.csv" in csv_rows:
            bad_rf = sorted({r["rule_family"].strip() for r in csv_rows["building_3d_rules_cfg.csv"]} - {"UNIT_EXCLUDE_RE", "UNIT_HUNDRED_RE", "UNIT_PREFIX_RE", "FLOOR_BOUNDS", "DEFAULT_FLOORS_BY_CAT", "CONFIDENCE_SCORE", "MORPHOLOGY_PARAM"})
            if bad_rf: issues.append(f"building_3d_rules_cfg.csv: invalid rule_family values {bad_rf}")
        if "macro_feature_groups_cfg.csv" in csv_rows:
            mg_rows = csv_rows["macro_feature_groups_cfg.csv"]
            if any(r["enabled"].strip().lower() not in ("true", "false") for r in mg_rows): issues.append("macro_feature_groups_cfg.csv: invalid enabled boolean")
            if "wide_isochrone_tuples_cfg.csv" in csv_rows and not {r["macro_feature_group"].strip() for r in csv_rows["wide_isochrone_tuples_cfg.csv"] if r["macro_feature_group"].strip() != "NONE"}.issubset({r["macro_feature_group"].strip() for r in mg_rows}): issues.append("FK violation wide_isochrone_tuples_cfg.macro_feature_group -> macro_feature_groups_cfg")
        return issues

    @classmethod
    def collect_csv_column_coverage_and_fk_issues(cls, root_dir: Path) -> List[str]:
        csv_dir = root_dir / "config/csv"
        if not csv_dir.is_dir(): return []
        issues: List[str] = []
        csv_rows: Dict[str, List[Dict[str, str]]] = {cf.name: list(csv.DictReader([ln for ln in cf.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])) for cf in sorted(csv_dir.glob("*.csv"))}
        ini_consumers: Dict[str, Set[str]] = {}
        for ini_f in sorted((root_dir / "config/ini").glob("*.ini")) if (root_dir / "config/ini").is_dir() else []:
            txt = ini_f.read_text(encoding="utf-8", errors="replace")
            for cname in csv_rows:
                if cname in txt: ini_consumers.setdefault(cname, set()).add(ini_f.stem)
        base_files = [p for p in ([root_dir / "core/base_processor.py"] + (sorted((root_dir / "core/mixins/base_processor").glob("*.py")) if (root_dir / "core/mixins/base_processor").is_dir() else [])) if p.is_file()]
        for cname, rows in csv_rows.items():
            cols = list(rows[0].keys()) if rows else []
            if "contract_ref" not in cols or "code_entrypoint" not in cols: issues.append(f"{cname}: missing contract_ref or code_entrypoint")
            stages = set(ini_consumers.get(cname, set())) | set(_CSV_TRANSVERSE_CONSUMERS.get(cname, []))
            scoped: Set[Path] = set(base_files) | {root_dir / p for p in _CSV_EXTRA_FILES.get(cname, []) if (root_dir / p).is_file()}
            for ep in {(r.get("code_entrypoint") or "").strip() for r in rows if (r.get("code_entrypoint") or "").strip()}:
                if (root_dir / ep).is_file(): scoped.add(root_dir / ep)
                if ep.startswith("tools/") and (root_dir / "tools/mixins" / Path(ep).stem).is_dir(): scoped.update((root_dir / "tools/mixins" / Path(ep).stem).glob("*.py"))
            for sid in stages:
                scoped.update(p for p in (root_dir / f"core/logic_{sid}.py", root_dir / f"executors/exec_{sid}.py") if p.is_file())
                for sub_dir, pat in ((root_dir / f"core/mixins/{sid}", "*.py"), (root_dir / f"core/sql/{sid}", "*.sql")):
                    if sub_dir.is_dir():
                        scoped.update(sub_dir.glob(pat))
            exact_keys: Set[str] = set()
            sql_chunks: List[str] = []
            for sf in sorted(scoped):
                if "tools/mixins/audit_workspace" in sf.as_posix():
                    continue
                raw = sf.read_text(encoding="utf-8", errors="replace")
                if sf.suffix == ".sql":
                    sql_chunks.append("\n".join(re.sub(r"--.*$", "", ln) for ln in raw.splitlines()))
                elif sf.suffix == ".py":
                    tree = ast.parse(raw, filename=sf.as_posix())
                    doc_ids = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
                    for n in ast.walk(tree):
                        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids:
                            sv = n.value.strip()
                            if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", sv):
                                exact_keys.add(sv)
                            elif _SQL_STR_HINT_RE.search(sv):
                                sql_chunks.append(sv)
            sql_blob = "\n".join(sql_chunks)
            dead = [c for c in cols if c not in ("contract_ref", "code_entrypoint") and c not in exact_keys and not re.search(rf"\b{re.escape(c)}\b", sql_blob)]
            if dead:
                issues.append(f"{cname}: dead CSV columns {dead} (scoped stages={sorted(stages)})")
        return issues + cls._collect_csv_fk_issues(root_dir, csv_rows)

    @staticmethod
    def collect_csv_silent_fallback_issues(root_dir: Path) -> List[str]:
        issues: List[str] = []
        for base in ("core", "executors", "tools"):
            for pf in sorted((root_dir / base).rglob("*.py")) if (root_dir / base).is_dir() else []:
                rel = pf.relative_to(root_dir).as_posix()
                if "tools/mixins/audit_workspace" in rel:
                    continue
                tree = ast.parse(pf.read_text(encoding="utf-8", errors="replace"), filename=rel)
                csv_vars: Set[str] = set(_CSV_DICT_VARS)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                        fn = node.value.func.attr if isinstance(node.value.func, ast.Attribute) else (node.value.func.id if isinstance(node.value.func, ast.Name) else "")
                        if fn in ("load_cfg_csv_to_temp_table", "DictReader") or (fn.startswith("get_") and fn.endswith("_cfg")):
                            csv_vars.update(t.id for t in node.targets if isinstance(t, ast.Name))
                    elif isinstance(node, ast.For) and isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Attribute) and node.iter.func.attr in ("items", "values") and isinstance(node.iter.func.value, ast.Name) and node.iter.func.value.id in csv_vars:
                        elts = node.target.elts if isinstance(node.target, ast.Tuple) else [node.target]
                        csv_vars.update(e.id for e in elts if isinstance(e, ast.Name) and e.id not in ("_", "idx", "k", "key", "pk", "col_name"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and isinstance(node.func.value, ast.Name) and (node.func.value.id in csv_vars or node.func.value.id == "_STRATUM_TO_LEVEL_ID"):
                        issues.append(f"{rel}:{node.lineno}: forbidden .get() on CSV dict '{node.func.value.id}'")
                    elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) >= 2:
                        lhs = node.values[0]
                        sub = lhs.func.value if (isinstance(lhs, ast.Call) and isinstance(lhs.func, ast.Attribute) and lhs.func.attr == "strip" and isinstance(lhs.func.value, ast.Subscript)) else (lhs if isinstance(lhs, ast.Subscript) else None)
                        if sub is not None and isinstance(sub.value, ast.Name) and sub.value.id in csv_vars:
                            issues.append(f"{rel}:{node.lineno}: forbidden silent fallback '{sub.value.id}[...] or ...'")
        for sf in sorted((root_dir / "core/sql").rglob("*.sql")) if (root_dir / "core/sql").is_dir() else []:
            rel = sf.relative_to(root_dir).as_posix()
            clean = "\n".join(re.sub(r"--.*$", "", ln) for ln in sf.read_text(encoding="utf-8", errors="replace").splitlines())
            for al in sorted({a for a in re.findall(r"\b(?:FROM|JOIN)\s+tmp_cfg_[a-zA-Z0-9_]+(?:\s+AS)?\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", clean, re.IGNORECASE) if a.upper() not in _SQL_KW}):
                if re.search(rf"\bTRY_CAST\s*\([^)]*\b{re.escape(al)}\.[a-zA-Z0-9_]+", clean, re.IGNORECASE):
                    issues.append(f"{rel}: forbidden TRY_CAST on CSV alias '{al}'")
                if re.search(rf"\b(?:COALESCE|IFNULL)\s*\(\s*(?:(?:NULLIF|TRIM|LOWER|UPPER)\s*\(\s*)*\b{re.escape(al)}\.[a-zA-Z0-9_]+\s*(?:\)\s*,\s*'[^']*'\s*|\)\s*)*,", clean, re.IGNORECASE):
                    issues.append(f"{rel}: forbidden COALESCE/IFNULL on CSV alias '{al}'")
        return issues

    @staticmethod
    def collect_doc_coherence_issues(root_dir: Path) -> List[str]:
        ver_dirs = sorted(d.name for d in (root_dir / "docs").glob("v*.*") if d.is_dir()) if (root_dir / "docs").is_dir() else []
        if not ver_dirs:
            return []
        latest_ver = ver_dirs[-1]
        targets = [root_dir / p for p in ("meta_prompt.yaml", "README.md") if (root_dir / p).is_file()] + [f for sub, pat in (("docs/prompts", "*.txt"), ("docs/guides", "*.md"), (f"docs/{latest_ver}/yaml", "*.yaml")) if (root_dir / sub).is_dir() for f in sorted((root_dir / sub).rglob(pat))]
        check_disk = (root_dir / "Makefile").is_file()
        issues: List[str] = []
        for tf in targets:
            rel, txt = tf.relative_to(root_dir).as_posix(), tf.read_text(encoding="utf-8", errors="replace")
            issues.extend(f"{rel}: obsolete version path 'docs/{m}/' (expected 'docs/{latest_ver}/')" for m in re.findall(r"docs/(v\d+\.\d+)/", txt) if m != latest_ver)
            issues.extend(f"{rel}: obsolete removed reference '{b}'" for b in _FORBIDDEN_DOC_REFS if b in txt)
            if check_disk:
                issues.extend(f"{rel}: dangling file path '{p}'" for p in sorted(set(_EXPLICIT_REPO_PATH_RE.findall(txt))) if not (root_dir / p).exists())
        return issues
