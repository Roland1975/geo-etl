# tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py

import ast
import csv
from pathlib import Path
import re
from typing import Dict, List, Set

_CSV_TRANSVERSE_CONSUMERS: Dict[str, List[str]] = {
    "brands_affluence_cfg.csv": ["filter_entity_store"],
    "road_magnets_cfg.csv": ["build_daas_index_res12"],
    "wide_isochrone_tuples_cfg.csv": ["compute_tt_matrix_res12"],
    "gtfs_sources_cfg.csv": ["ingest_overture_transit", "infra_prep_gtfs", "infra_build_transit_baseline"],
    "gtfs_route_types_cfg.csv": ["infra_build_transit_baseline"],
    "valhalla_routing_profiles_cfg.csv": ["build_wide_feature_table_res12", "infra_build_isochrones_res9"],
}
_CSV_EXTRA_FILES: Dict[str, List[str]] = {
    "valhalla_routing_profiles_cfg.csv": ["core/utils/execution/exec_valhalla_isochrone_mask.py"],
}
_SQL_KW = {"WHERE", "ON", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "CROSS", "GROUP", "ORDER", "QUALIFY", "UNION", "SET", "LIMIT"}
_CSV_DICT_VARS = {"row_cfg", "cfg_row", "schema_cfg", "cfg_rows", "r_cfg", "raw_row"}
_FORBIDDEN_DOC_REFS = ("tools/run_patches.py", "tools/night_auditor.py", "tools/run_om_agy.py", "config/nights_missions", "make night-audit", "export_table_to_parquet", "make agy-inv", "make agy-run", "make agy-tail", "make agy-stop", "tmp/agy_logs/", "tmp/audit_report_")
_EXPLICIT_REPO_PATH_RE = re.compile(r"(?<![a-zA-Z0-9_./-])((?:core|executors|tools|config|tests)/[a-zA-Z0-9_/-]+\.(?:py|sql|yaml|ini|csv|sh))\b")


class CsvSovereigntyAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Scoped CSV column coverage, 13-CSV FK graph, AST/SQL silent-fallback audit & doc coherence."""

    @staticmethod
    def collect_csv_column_coverage_and_fk_issues(root_dir: Path) -> List[str]:
        csv_dir = root_dir / "config/csv"
        if not csv_dir.is_dir():
            return []
        issues: List[str] = []
        csv_rows: Dict[str, List[Dict[str, str]]] = {
            cf.name: list(csv.DictReader([ln for ln in cf.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
            for cf in sorted(csv_dir.glob("*.csv"))
        }
        ini_consumers: Dict[str, Set[str]] = {}
        if (root_dir / "config/ini").is_dir():
            for ini_f in sorted((root_dir / "config/ini").glob("*.ini")):
                txt = ini_f.read_text(encoding="utf-8", errors="replace")
                for cname in csv_rows:
                    if cname in txt:
                        ini_consumers.setdefault(cname, set()).add(ini_f.stem)
        base_files = [p for p in ([root_dir / "core/base_processor.py"] + (sorted((root_dir / "core/mixins/base_processor").glob("*.py")) if (root_dir / "core/mixins/base_processor").is_dir() else [])) if p.is_file()]
        for cname, rows in csv_rows.items():
            cols = list(rows[0].keys()) if rows else []
            if "contract_ref" not in cols or "code_entrypoint" not in cols:
                issues.append(f"{cname}: missing contract_ref or code_entrypoint")
            stages = set(ini_consumers.get(cname, set())) | set(_CSV_TRANSVERSE_CONSUMERS.get(cname, []))
            scoped_files: Set[Path] = set(base_files)
            for ep in {(r.get("code_entrypoint") or "").strip() for r in rows if (r.get("code_entrypoint") or "").strip()}:
                if (root_dir / ep).is_file():
                    scoped_files.add(root_dir / ep)
                if ep.startswith("tools/") and (root_dir / "tools/mixins" / Path(ep).stem).is_dir():
                    scoped_files.update((root_dir / "tools/mixins" / Path(ep).stem).glob("*.py"))
            for extra_p in _CSV_EXTRA_FILES.get(cname, []):
                if (root_dir / extra_p).is_file():
                    scoped_files.add(root_dir / extra_p)
            for sid in stages:
                for p in (root_dir / f"core/logic_{sid}.py", root_dir / f"executors/exec_{sid}.py"):
                    if p.is_file():
                        scoped_files.add(p)
                for sub_dir, pat in ((root_dir / f"core/mixins/{sid}", "*.py"), (root_dir / f"core/sql/{sid}", "*.sql")):
                    if sub_dir.is_dir():
                        scoped_files.update(sub_dir.glob(pat))
            chunks: List[str] = []
            for sf in sorted(scoped_files):
                if "tools/mixins/audit_workspace" in sf.as_posix():
                    continue
                raw = sf.read_text(encoding="utf-8", errors="replace")
                pat_c = r"--.*$" if sf.suffix == ".sql" else r"#.*$"
                chunks.append("\n".join(re.sub(pat_c, "", ln) for ln in raw.splitlines()))
            blob = "\n".join(chunks)
            dead = [c for c in cols if c not in ("contract_ref", "code_entrypoint") and not re.search(rf"\b{re.escape(c)}\b", blob)]
            if dead:
                issues.append(f"{cname}: dead CSV columns {dead} (scoped stages={sorted(stages)})")

        if (root_dir / "config/contracts").is_dir() and "daas_variables_cfg.csv" in csv_rows:
            from core.parquet_contracts import ParquetContractValidator
            daas_cols = set(ParquetContractValidator.get_super_magnet_index_contract().keys())
            daas_vars = {r["var_name"].strip() for r in csv_rows["daas_variables_cfg.csv"]}
            if not daas_vars.issubset(daas_cols):
                issues.append(f"daas_variables_cfg.csv not subset of super_magnet_index: {sorted(daas_vars - daas_cols)}")
            if "wide_daas_kpis_cfg.csv" in csv_rows:
                tt_c = ParquetContractValidator.get_tt_matrix_res12_contract()
                if [(r["kpi_col_name"].strip(), r["output_dtype"].strip().upper()) for r in csv_rows["wide_daas_kpis_cfg.csv"]] != [(k, v.upper()) for k, v in tt_c.items()]:
                    issues.append("wide_daas_kpis_cfg.csv (kpi_col_name, output_dtype) != res12_tt_matrix contract")
        if "routing_tuples_cfg.csv" in csv_rows and "wide_isochrone_tuples_cfg.csv" in csv_rows:
            rt_map = {r["tuple_slug"].strip(): (r["routing_stratum"].strip(), r["quota_group_slug"].strip()) for r in csv_rows["routing_tuples_cfg.csv"]}
            wi_map = {r["tuple_slug"].strip(): (r["routing_stratum"].strip(), r["quota_group_slug"].strip()) for r in csv_rows["wide_isochrone_tuples_cfg.csv"]}
            if rt_map != wi_map:
                issues.append("routing_tuples_cfg.csv != wide_isochrone_tuples_cfg.csv 1:1 bijection mismatch")
        if "ingest_overture_transit_cfg.csv" in csv_rows:
            ing_sk = {r["schema_key"].strip() for r in csv_rows["ingest_overture_transit_cfg.csv"]}
            if "build_entity_store_cfg.csv" in csv_rows:
                bld_sk = {r["schema_key"].strip() for r in csv_rows["build_entity_store_cfg.csv"]}
                if not bld_sk.issubset(ing_sk):
                    issues.append(f"FK violation build_entity_store_cfg.schema_key -> ingest: {sorted(bld_sk - ing_sk)}")
                if "filter_entity_store_cfg.csv" in csv_rows:
                    flt_sk = {r["schema_key"].strip() for r in csv_rows["filter_entity_store_cfg.csv"]}
                    if not flt_sk.issubset(bld_sk):
                        issues.append(f"FK violation filter_entity_store_cfg.schema_key -> build_entity_store: {sorted(flt_sk - bld_sk)}")
            if "facade_snapping_cfg.csv" in csv_rows and not {r["source_schema"].strip() for r in csv_rows["facade_snapping_cfg.csv"]}.issubset(ing_sk):
                issues.append("FK violation facade_snapping_cfg.source_schema -> ingest")
        if "local_nuisances_cfg.csv" in csv_rows and "daas_variables_cfg.csv" in csv_rows:
            if not {r["dist_col_name"].strip() for r in csv_rows["local_nuisances_cfg.csv"]}.issubset({r["var_name"].strip() for r in csv_rows["daas_variables_cfg.csv"]}):
                issues.append("FK violation local_nuisances_cfg.dist_col_name -> daas_variables_cfg")
        if "routing_tuples_cfg.csv" in csv_rows:
            rt_slugs = {r["tuple_slug"].strip() for r in csv_rows["routing_tuples_cfg.csv"]}
            rt_strata = {r["routing_stratum"].strip() for r in csv_rows["routing_tuples_cfg.csv"]}
            rt_qgroups = {r["quota_group_slug"].strip() for r in csv_rows["routing_tuples_cfg.csv"]}
            if "road_magnets_cfg.csv" in csv_rows:
                hw_s = {r["highway_target_slug"].strip() for r in csv_rows["road_magnets_cfg.csv"] if r["highway_target_slug"].strip() != "NONE"}
                if not hw_s.issubset(rt_slugs) or not {r["routing_stratum"].strip() for r in csv_rows["road_magnets_cfg.csv"]}.issubset(rt_strata):
                    issues.append("FK violation road_magnets_cfg -> routing_tuples_cfg")
            if "pyramid_strata_nms_cfg.csv" in csv_rows:
                ps_qg = {q.strip() for r in csv_rows["pyramid_strata_nms_cfg.csv"] for q in r["input_quota_groups_pipe"].split("|") if q.strip() not in ("", "*")}
                if not {r["routing_stratum"].strip() for r in csv_rows["pyramid_strata_nms_cfg.csv"]}.issubset(rt_strata) or not ps_qg.issubset(rt_qgroups):
                    issues.append("FK violation pyramid_strata_nms_cfg -> routing_tuples_cfg")
            if "wide_daas_kpis_cfg.csv" in csv_rows:
                valid_tgts = rt_slugs | rt_qgroups | {r["pole_stratum_slug"].strip() for r in csv_rows.get("pyramid_strata_nms_cfg.csv", [])} | {r["gravity_group"].strip() for r in csv_rows.get("wide_isochrone_tuples_cfg.csv", [])} | {"NONE", "central_hub", "ALL_LOCAL", "campus"}
                nuis_c = {r["dist_col_name"].strip() for r in csv_rows.get("local_nuisances_cfg.csv", [])} | {"NONE", "euclid_dist_m"}
                bad_tgts = {r["target_group_or_slug"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - valid_tgts
                bad_nuis = {r["nuisance_or_perim_col"].strip() for r in csv_rows["wide_daas_kpis_cfg.csv"]} - nuis_c
                if bad_tgts or bad_nuis:
                    issues.append(f"FK violation wide_daas_kpis_cfg (targets={sorted(bad_tgts)}, nuis={sorted(bad_nuis)})")
        if "gtfs_sources_cfg.csv" in csv_rows and "gtfs_route_types_cfg.csv" in csv_rows:
            rt_stops = {r["stop_label"].strip() for r in csv_rows["gtfs_route_types_cfg.csv"]}
            rt_routes = {r["route_label"].strip() for r in csv_rows["gtfs_route_types_cfg.csv"]}
            if not {r["default_stop_label"].strip() for r in csv_rows["gtfs_sources_cfg.csv"]}.issubset(rt_stops) or not {r["default_route_label"].strip() for r in csv_rows["gtfs_sources_cfg.csv"]}.issubset(rt_routes):
                issues.append("FK violation gtfs_sources_cfg default labels -> gtfs_route_types_cfg")
        if "valhalla_routing_profiles_cfg.csv" in csv_rows:
            bad_m = [r["mode"].strip() for r in csv_rows["valhalla_routing_profiles_cfg.csv"] if (r["is_matrix_routable"].strip() == "true") != (r["valhalla_costing"].strip() != "multimodal")]
            if bad_m:
                issues.append(f"valhalla_routing_profiles_cfg.csv matrix/multimodal mismatch: {bad_m}")
        return issues

    @staticmethod
    def collect_csv_silent_fallback_issues(root_dir: Path) -> List[str]:
        issues: List[str] = []
        for base in ("core", "executors", "tools"):
            bp = root_dir / base
            for pf in sorted(bp.rglob("*.py")) if bp.is_dir() else []:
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
                    elif isinstance(node, ast.For) and isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Attribute):
                        if node.iter.func.attr in ("items", "values") and isinstance(node.iter.func.value, ast.Name) and node.iter.func.value.id in csv_vars:
                            elts = node.target.elts if isinstance(node.target, ast.Tuple) else [node.target]
                            csv_vars.update(e.id for e in elts if isinstance(e, ast.Name) and e.id not in ("_", "idx", "k", "key", "pk", "col_name"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                        if isinstance(node.func.value, ast.Name) and (node.func.value.id in csv_vars or node.func.value.id == "_STRATUM_TO_LEVEL_ID"):
                            issues.append(f"{rel}:{node.lineno}: forbidden .get() on CSV dict '{node.func.value.id}'")
                    elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) >= 2:
                        lhs, rhs = node.values[0], node.values[1]
                        if isinstance(lhs, ast.Subscript) and isinstance(lhs.value, ast.Name) and lhs.value.id in csv_vars and isinstance(rhs, ast.Constant):
                            issues.append(f"{rel}:{node.lineno}: forbidden silent fallback '{lhs.value.id}[...] or {rhs.value!r}'")
        sql_root = root_dir / "core/sql"
        for sf in sorted(sql_root.rglob("*.sql")) if sql_root.is_dir() else []:
            rel = sf.relative_to(root_dir).as_posix()
            clean = "\n".join(re.sub(r"--.*$", "", ln) for ln in sf.read_text(encoding="utf-8", errors="replace").splitlines())
            aliases = {a for a in re.findall(r"\b(?:FROM|JOIN)\s+tmp_cfg_[a-zA-Z0-9_]+(?:\s+AS)?\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", clean, re.IGNORECASE) if a.upper() not in _SQL_KW}
            for al in sorted(aliases):
                if re.search(rf"\bTRY_CAST\s*\([^)]*\b{re.escape(al)}\.[a-zA-Z0-9_]+", clean, re.IGNORECASE):
                    issues.append(f"{rel}: forbidden TRY_CAST on CSV alias '{al}'")
                if re.search(rf"\b(?:COALESCE|IFNULL)\s*\(\s*(?:TRIM\s*\(\s*)?\b{re.escape(al)}\.[a-zA-Z0-9_]+\s*\)?\s*,", clean, re.IGNORECASE):
                    issues.append(f"{rel}: forbidden COALESCE/IFNULL on CSV alias '{al}'")
        return issues

    @staticmethod
    def collect_doc_coherence_issues(root_dir: Path) -> List[str]:
        docs_dir = root_dir / "docs"
        ver_dirs = sorted(d.name for d in docs_dir.glob("v*.*") if d.is_dir()) if docs_dir.is_dir() else []
        if not ver_dirs:
            return []
        latest_ver = ver_dirs[-1]
        targets: List[Path] = [root_dir / "meta_prompt.yaml"] if (root_dir / "meta_prompt.yaml").is_file() else []
        for sub, pat in (("docs/prompts", "*.txt"), ("docs/guides", "*.md"), (f"docs/{latest_ver}/yaml", "*.yaml")):
            if (root_dir / sub).is_dir():
                targets.extend(sorted((root_dir / sub).rglob(pat)))
        check_disk = (root_dir / "Makefile").is_file()
        issues: List[str] = []
        for tf in targets:
            rel = tf.relative_to(root_dir).as_posix()
            txt = tf.read_text(encoding="utf-8", errors="replace")
            for m in re.findall(r"docs/(v\d+\.\d+)/", txt):
                if m != latest_ver:
                    issues.append(f"{rel}: obsolete version path 'docs/{m}/' (expected 'docs/{latest_ver}/')")
            for bad_ref in _FORBIDDEN_DOC_REFS:
                if bad_ref in txt:
                    issues.append(f"{rel}: obsolete removed reference '{bad_ref}'")
            if check_disk:
                for p_match in sorted(set(_EXPLICIT_REPO_PATH_RE.findall(txt))):
                    if not (root_dir / p_match).exists():
                        issues.append(f"{rel}: dangling file path '{p_match}'")
        return issues
