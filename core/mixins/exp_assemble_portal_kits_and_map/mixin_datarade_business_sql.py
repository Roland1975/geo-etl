# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py

import html, os, re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_flat_catalog import DATARADE_PACK_THEME_MAP, DATARADE_SKU_FLAT_PACKS
from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_sql_svg_maps import PORTAL_ASSETS_SUBDIR, PORTAL_ROUTES_SUBDIR
from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import BANNED_VIOLET_HEX_CODES
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS

BUSINESS_SQL_DOC_FILENAME: str = "BUSINESS_USE_CASES_AND_SQL.md"
ROLLUP_RES9_THEME_SLUG: str = "06_neighborhood_res9"
CANONICAL_SECTOR_ANGLES: Tuple[str, ...] = ("PropTech", "Retail", "Mobility", "Insurance / ESG", "Industry / Logistics", "Cross-Border")
SPATIAL_SQL_TOKENS: Tuple[str, ...] = ("h3_res12", "h3_res9_hex", "pole_lat", "centroid_lat", "rep_h3_res12")
THEME_TO_CONTRACT_ID: Dict[str, str] = {
    "01_address_grid_res12": "pack_spine_res12", "02_buildings_street_res12": "pack_local_res12", "03_commerce_poi_res12": "pack_magnets_res12_pro",
    "04_urban_poles_res12": "pack_poles_hierarchy_res12", "04_urban_poles_ref": "poles_hierarchy_ref", "05_transit_travel_times_res12": "pack_gtfs_tt_res12_full",
    "05_transit_mobility_res12": "pack_gtfs_tt_res12_mob", "06_neighborhood_res9": "rollup_geo_res9",
}

_BANNED_CRS_RE, _UNRESOLVED_PH_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE), re.compile(r"\{[A-Za-z0-9_]+\}")
_SQL_IDENT_RE, _HARDCODED_LIMIT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b"), re.compile(r"\bLIMIT\s+\d+\b", re.IGNORECASE)
_PREVIEW_LIMIT_END_RE, _TBL_PH_RE = re.compile(r"\bLIMIT\s+\{preview_limit\}\s*;?\s*$", re.IGNORECASE), re.compile(r"\{tbl_([A-Za-z0-9_]+)\}")
_BV_QA_JARGON_RE = re.compile(r"\b(?:proves?|validates?|showcases?|illustrates?|confirms?|schema|geoparquet|parquet|qa|audits?|auditable|evaluators?)\b", re.IGNORECASE)
_SAMPLE_TERR_LEAK_RE = re.compile(r"\b(?:arlon|luxembourg(?:ish)?|be-lu|uccle|ixelles|brussels|stib|cfl|rgtr)\b", re.IGNORECASE)
_RAW_H3_FIRST_COL_RE = re.compile(r"\bSELECT\s+(?:DISTINCT\s+)?(?:[A-Za-z0-9_]+\.)?(?:h3_res12|h3_res9_hex)\b", re.IGNORECASE)
_FORBIDDEN_SQL_SYNTAX_RE = re.compile(r"\b(?:ROW_NUMBER|QUALIFY)\b|\bsplit_part\s*\(|\bNULLIF\s*\(\s*TRIM\s*\(|\bCOALESCE\s*\(|::\s*DOUBLE\b", re.IGNORECASE)
_UNKNOWN_EXCL_RE = re.compile(r"(?:[A-Za-z0-9_]+\.)?country_iso2(?:_dominant)?\s*(?:!=|<>)\s*'UNKNOWN'|(?:[A-Za-z0-9_]+\.)?qa_status_code\s*=\s*'OK'", re.IGNORECASE)
_RAIL_NOT_NULL_RE, _OUTER_SELECT_WRAP_RE = re.compile(r"(?:[A-Za-z0-9_]+\.)?tt1_rail_station_transit_s\s+IS\s+NOT\s+NULL", re.IGNORECASE), re.compile(r"\bSELECT\s+\*\s+FROM\s*\(", re.IGNORECASE)
_MD_BACKTICK_RE, _MD_CODE_REPL = re.compile(r"`([^`]+)`"), r"<code>\1</code>"
_CANONICAL_SECTOR_SET, _BRUSSELS_FORBIDDEN_RE = frozenset(CANONICAL_SECTOR_ANGLES), re.compile(r"\b(?:luxembourg|cross-border)\b", re.IGNORECASE)
_MONO_COUNTRY_TERRITORIES: frozenset[str] = frozenset({"be_national", "lu_national", "sample_brussels_uccle"})
_COORD_COLS: frozenset[str] = frozenset({"lat", "lon", "centroid_lat", "centroid_lon", "pole_lat", "pole_lon"})


class DataradeBusinessSqlMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Validates SSOT 15-model (+6 alt) ML-ready B2B SQL templates (7..14 L, 41 SQL / 33 SVGs) and renders BUSINESS_USE_CASES_AND_SQL.md."""

    def validate_business_sql_templates(self: Any, templates: Mapping[str, Any]) -> Dict[str, int]:
        """1. Fail-Fast validates territory_context and the 8-SKU / 15+6 multi-table YAML (6/3/1 topology, 7..14 L, 'This demonstrates', clean SQL syntax)."""
        if not isinstance(templates, Mapping) or "markdown_header" not in templates or not str(templates["markdown_header"]).strip(): raise ValueError("[REG-EXP-03] Invalid business SQL templates payload: missing non-empty 'markdown_header'.")
        hdr_txt = str(templates["markdown_header"])
        if _BANNED_CRS_RE.search(hdr_txt) or any(hx.upper() in hdr_txt.upper() for hx in BANNED_VIOLET_HEX_CODES): raise ValueError("[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS or palette hex detected in business SQL markdown_header.")
        tc = templates["territory_context"] if "territory_context" in templates and isinstance(templates["territory_context"], Mapping) else None
        if tc is None or len(tc) < 8: raise ValueError(f"[REG-EXP-03] Invalid or incomplete 'territory_context' mapping (expected >= 8 entries, got {len(tc) if tc else 0}).")
        for t_slug, t_desc in tc.items():
            tk, tv = (t_slug.strip() if isinstance(t_slug, str) else ""), (t_desc.strip() if isinstance(t_desc, str) else "")
            if not tk or not tv or _UNRESOLVED_PH_RE.search(tv) or _BANNED_CRS_RE.search(tv) or any(hx.upper() in tv.upper() for hx in BANNED_VIOLET_HEX_CODES): raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Invalid territory_context entry for '{t_slug}'.")
            if (tk == "sample_brussels_uccle" and (_BRUSSELS_FORBIDDEN_RE.search(tv) or "arlon" in tv.lower())) or (tk == "sample_arlon_lux_border" and any(x in tv.lower() for x in ("brussels", "uccle", "ixelles"))): raise ValueError(f"[REG-EXP-03] Cross-sample territory_context leak in '{tk}'.")
        skus = templates["skus"] if "skus" in templates and isinstance(templates["skus"], Mapping) else None
        if skus is None or set(skus.keys()) != set(DATARADE_SKU_FLAT_PACKS.keys()): raise ValueError(f"[REG-EXP-03] Business SQL YAML 'skus' mismatch: got {sorted(skus.keys()) if skus else []}, expected {sorted(DATARADE_SKU_FLAT_PACKS.keys())}.")
        seen_ids: Set[str] = set(); active_tables_cnt = table_q_cnt = multi_q_cnt = alt_q_cnt = 0
        for sku_id, flat_packs in DATARADE_SKU_FLAT_PACKS.items():
            sku_cfg = skus[sku_id]
            if not isinstance(sku_cfg, Mapping) or not str(sku_cfg["sku_label"]).strip() or not str(sku_cfg["decision_focus"]).strip(): raise ValueError(f"[REG-EXP-03] Missing 'sku_label' or 'decision_focus' for SKU '{sku_id}'.")
            if sku_id == "FREE_SAMPLE" and _SAMPLE_TERR_LEAK_RE.search(f"{sku_cfg['sku_label']}\n{sku_cfg['decision_focus']}"): raise ValueError("[REG-EXP-03] Territory-specific leak in FREE_SAMPLE sku_label or decision_focus.")
            active_set = set([DATARADE_PACK_THEME_MAP[p] for p in flat_packs] + [ROLLUP_RES9_THEME_SLUG])
            tables_cfg = sku_cfg["tables"] if "tables" in sku_cfg and isinstance(sku_cfg["tables"], Mapping) else None
            multi_cfg = sku_cfg["multi_table"] if "multi_table" in sku_cfg and isinstance(sku_cfg["multi_table"], list) else None
            if tables_cfg is None or multi_cfg is None or not set(tables_cfg.keys()).issubset(active_set): raise ValueError(f"[REG-EXP-03] SKU '{sku_id}' tables/multi_table invalid or outside active themes {sorted(active_set)}.")
            entry_specs: List[Tuple[bool, str, Any]] = []; sku_single_cnt = 0
            for theme, entries in tables_cfg.items():
                if not isinstance(entries, list): raise ValueError(f"[REG-EXP-03] SKU '{sku_id}' table '{theme}' entries must be a list.")
                if entries: active_tables_cnt += 1; sku_single_cnt += len(entries); entry_specs.extend((False, str(theme), e) for e in entries)
            sku_multi_cnt, exp_m = len(multi_cfg), (6 if sku_id == "FREE_SAMPLE" else (3 if sku_id == "PRO_FULL" else 1))
            if sku_single_cnt != 0 or sku_multi_cnt != exp_m: raise ValueError(f"[REG-EXP-03] SKU '{sku_id}' multi-table topology mismatch (expected {exp_m}+0, got {sku_multi_cnt}+{sku_single_cnt}).")
            entry_specs.extend((True, "multi_table", e) for e in multi_cfg)
            for is_multi, theme_lbl, entry in entry_specs:
                if not isinstance(entry, Mapping) or any(k not in entry for k in ("id", "question", "business_value", "technical_qa_proof", "sql", "sector_angles", "metric_col")):
                    raise ValueError(f"[REG-EXP-03] Missing mandatory field(s) in SKU '{sku_id}' / '{theme_lbl}'.")
                qid, q_txt, bv_txt, qa_txt, sql_txt, m_col = (str(entry[k]).strip() for k in ("id", "question", "business_value", "technical_qa_proof", "sql", "metric_col"))
                if not qid or qid in seen_ids or not q_txt or not bv_txt or not qa_txt or not sql_txt or not m_col or m_col not in sql_txt:
                    raise ValueError(f"[REG-EXP-03] Invalid/duplicate entry or missing metric_col '{m_col}' in SQL '{qid}'.")
                n_sql_lines = len([ln for ln in sql_txt.splitlines() if ln.strip()])
                if not (7 <= n_sql_lines <= 14) or "r9_adm" in sql_txt.lower() or (not is_multi and "{spine_path}" in sql_txt):
                    raise ValueError(f"[REG-EXP-03] SQL '{qid}' violates line count (7..14, got {n_sql_lines}) or forbidden r9_adm/{{spine_path}}.")
                angles = entry["sector_angles"]
                if not isinstance(angles, Mapping) or not (1 <= len(angles) <= 6) or any(not isinstance(sk, str) or sk not in _CANONICAL_SECTOR_SET or not isinstance(sv, str) or not sv.strip() for sk, sv in angles.items()):
                    raise ValueError(f"[REG-EXP-03] Invalid sector_angles (expected 1..6 canonical sectors) in SQL '{qid}'.")
                if sku_id in ("FREE_SAMPLE", "PRO_FULL") and (sum(1 for sk in angles if sk != "Cross-Border") < 2 or (qid == "sample_m1" and "Cross-Border" in angles)):
                    raise ValueError(f"[REG-EXP-03] {sku_id} SQL '{qid}' must have >=2 non-Cross-Border angles (and 0 Cross-Border on sample_m1).")
                if not _PREVIEW_LIMIT_END_RE.search(sql_txt) or _HARDCODED_LIMIT_RE.search(sql_txt) or not any(tok in sql_txt for tok in SPATIAL_SQL_TOKENS):
                    raise ValueError(f"[REG-EXP-03] SQL '{qid}' must end with LIMIT {{preview_limit}}, contain 0 hardcoded LIMIT and expose spatial coordinates.")
                if is_multi:
                    req_tbls = [str(t).strip() for t in entry["required_tables"]] if "required_tables" in entry and isinstance(entry["required_tables"], list) else []
                    if len(req_tbls) < 2 or len(set(req_tbls)) != len(req_tbls) or not set(req_tbls).issubset(active_set) or "join" not in sql_txt.lower() or any(f"{{tbl_{rt}}}" not in sql_txt for rt in req_tbls) or (sku_id == "PRO_FULL" and "04_urban_poles_ref" in req_tbls):
                        raise ValueError(f"[REG-EXP-03] Multi-table SQL '{qid}' has invalid required_tables/JOIN for SKU '{sku_id}'.")
                elif "{table_path}" not in sql_txt or "read_parquet" not in sql_txt.lower():
                    raise ValueError(f"[REG-EXP-03] Single-table SQL '{qid}' must reference read_parquet('{{table_path}}').")
                if not bv_txt.startswith("This demonstrates") or _BV_QA_JARGON_RE.search(bv_txt) or (qid != "sample_m6" and _RAW_H3_FIRST_COL_RE.search(sql_txt)):
                    raise ValueError(f"[REG-EXP-03] Missing 'This demonstrates' prefix, QA jargon in business_value or raw H3 first SELECT col in SQL '{qid}'.")
                if _FORBIDDEN_SQL_SYNTAX_RE.search(sql_txt) or (sku_id != "FREE_SAMPLE" and "country_iso2" in sql_txt and not _UNKNOWN_EXCL_RE.search(sql_txt)):
                    raise ValueError(f"[REG-EXP-03] SQL '{qid}' uses forbidden syntax (ROW_NUMBER/QUALIFY/split_part/NULLIF(TRIM/COALESCE/::DOUBLE) or misses UNKNOWN country exclusion.")
                if (qid in ("pro_full_m1", "v1_hero") and not _RAIL_NOT_NULL_RE.search(sql_txt)) or _OUTER_SELECT_WRAP_RE.search(sql_txt):
                    raise ValueError(f"[REG-EXP-03] SQL '{qid}' missing rail IS NOT NULL filter or uses forbidden outer SELECT * FROM (...).")
                alt_q = str(entry["quick_alternative_question"]).strip() if ("quick_alternative_question" in entry and entry["quick_alternative_question"] is not None) else ""
                alt_sql = str(entry["quick_alternative_sql"]).strip() if ("quick_alternative_sql" in entry and entry["quick_alternative_sql"] is not None) else ""
                if (sku_id == "FREE_SAMPLE" and (not alt_q or not alt_sql)) or (bool(alt_q) != bool(alt_sql)):
                    raise ValueError(f"[REG-EXP-03] Missing or unpaired quick_alternative_question/quick_alternative_sql in SQL '{qid}'.")
                if alt_sql:
                    n_alt_l, alt_tbls = len([ln for ln in alt_sql.splitlines() if ln.strip()]), _TBL_PH_RE.findall(alt_sql)
                    if not (7 <= n_alt_l <= 14) or "r9_adm" in alt_sql.lower() or not _PREVIEW_LIMIT_END_RE.search(alt_sql) or _HARDCODED_LIMIT_RE.search(alt_sql) or not any(tok in alt_sql for tok in SPATIAL_SQL_TOKENS):
                        raise ValueError(f"[REG-EXP-03] Quick alternative SQL '{qid}' violates line count (7..14, got {n_alt_l}), LIMIT {{preview_limit}} or spatial token.")
                    if "join" not in alt_sql.lower() or len(set(alt_tbls)) < 2 or not set(alt_tbls).issubset(active_set) or (sku_id == "PRO_FULL" and "04_urban_poles_ref" in alt_tbls):
                        raise ValueError(f"[REG-EXP-03] Quick alternative SQL '{qid}' has invalid JOIN or table placeholders outside {sorted(active_set)}.")
                    if (qid != "sample_m6" and _RAW_H3_FIRST_COL_RE.search(alt_sql)) or _FORBIDDEN_SQL_SYNTAX_RE.search(alt_sql) or _OUTER_SELECT_WRAP_RE.search(alt_sql) or (sku_id != "FREE_SAMPLE" and "country_iso2" in alt_sql and not _UNKNOWN_EXCL_RE.search(alt_sql)) or any(pat.search(tok) for tok in _SQL_IDENT_RE.findall(alt_sql) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                        raise ValueError(f"[REG-EXP-03] Quick alternative SQL '{qid}' violates syntax, UNKNOWN exclusion or internal-column guard.")
                    alt_q_cnt += 1
                blob = "\n".join([q_txt, bv_txt, qa_txt, sql_txt, alt_q, alt_sql, *(str(v) for v in angles.values())])
                if (sku_id == "FREE_SAMPLE" and _SAMPLE_TERR_LEAK_RE.search(blob)) or _BANNED_CRS_RE.search(blob) or any(hx.upper() in blob.upper() for hx in BANNED_VIOLET_HEX_CODES):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Sample leak, banned CRS or violet hex in SQL '{qid}'.")
                if any(pat.search(tok) for tok in _SQL_IDENT_RE.findall(sql_txt) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                    raise ValueError(f"[REG-EXP-03] Forbidden internal column token in SQL '{qid}'.")
                seen_ids.add(qid); multi_q_cnt += 1 if is_multi else 0; table_q_cnt += 0 if is_multi else 1
        return {"skus_count": len(DATARADE_SKU_FLAT_PACKS), "active_tables_count": active_tables_cnt, "table_queries_count": table_q_cnt, "multi_table_queries_count": multi_q_cnt, "alt_queries_count": alt_q_cnt, "total_queries_count": table_q_cnt + multi_q_cnt + alt_q_cnt, "territory_contexts_count": len(tc)}

    def resolve_route_duckdb_table_paths(self: Any, route: Mapping[str, Any], deliverables: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
        """2. Resolves buyer-relative DuckDB read_parquet paths per active theme (mono-file, _part*.parquet glob, or canonical fallback)."""
        spec = self.resolve_datarade_route_flat_specs(route)
        route_id, rel_dir, pfx = str(spec["route_id"]), str(spec["rel_dir"]), str(spec["prefix"])
        expected_themes = [DATARADE_PACK_THEME_MAP[p] for p in spec["flat_packs"]] + [ROLLUP_RES9_THEME_SLUG]
        by_theme: Dict[str, List[str]] = {t: [] for t in expected_themes}
        for item in deliverables:
            if str(item["route_id"]) == route_id and str(item["ext"]) in (".parquet", ".geoparquet") and str(item["theme_slug"]) in by_theme:
                by_theme[str(item["theme_slug"])].append(str(item["rel_path"]))
        resolved: Dict[str, str] = {}
        for theme in expected_themes:
            matched = sorted(by_theme[theme])
            resolved[theme] = f"{rel_dir}/{pfx}_{theme}_part*.parquet" if len(matched) >= 2 else (matched[0] if len(matched) == 1 else f"{rel_dir}/{pfx}_{theme}{'.geoparquet' if theme == ROLLUP_RES9_THEME_SLUG else '.parquet'}")
        return resolved

    def build_route_business_sql_bundle(self: Any, route: Mapping[str, Any], deliverables: Sequence[Mapping[str, Any]], templates: Mapping[str, Any], preview_limit: int = 10, theme_hrefs: Optional[Mapping[str, str]] = None, sql_previews: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None, sql_svg_paths: Optional[Mapping[Tuple[str, str], Path]] = None, html_page_dir: Optional[Path] = None, territory_country_iso2: Optional[str] = None, territory_perimeter: Optional[Any] = None) -> Dict[str, Any]:
        """3. Renders multi-table DuckDB SQL queries and rich HTML cards (Copy SQL, clickable tables, #sql-{qid} anchors, 2-dec/5-dec floats & SVG maps)."""
        try: lim_int = -1 if isinstance(preview_limit, bool) else int(preview_limit)
        except (TypeError, ValueError) as exc: raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid preview_limit={preview_limit!r}: {exc}") from exc
        if lim_int < 1: raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid preview_limit={preview_limit!r} (expected integer >= 1).")
        spec = self.resolve_datarade_route_flat_specs(route)
        r_id, sku_id, t_slug = str(spec["route_id"]), str(spec["sku_id"]), str(spec["territory_slug"])
        if sku_id not in templates["skus"]: raise KeyError(f"[REG-EXP-03] Missing business SQL template definitions for SKU '{sku_id}'.")
        tc_map = templates["territory_context"] if "territory_context" in templates and isinstance(templates["territory_context"], Mapping) else {}
        if t_slug not in tc_map or not str(tc_map[t_slug]).strip(): raise KeyError(f"[REG-EXP-03] Missing territory_context definition for territory '{t_slug}'.")
        terr_ctx, sku_cfg, table_paths = str(tc_map[t_slug]).strip(), templates["skus"][sku_id], self.resolve_route_duckdb_table_paths(route, deliverables)
        multi_ctx: Dict[str, Any] = {**{f"tbl_{t}": p for t, p in table_paths.items()}, "preview_limit": lim_int}
        rendered_tables: Dict[str, List[Dict[str, Any]]] = {t: [] for t in table_paths}; rendered_multi: List[Dict[str, Any]] = []; cards_by_grp: Dict[str, List[str]] = {**{t: [] for t in table_paths}, "__multi__": []}
        sku_tables = sku_cfg["tables"]
        raw_items: List[Tuple[bool, str, int, Mapping[str, Any]]] = [*((False, th, qi, e) for th in table_paths if th in sku_tables for qi, e in enumerate(sku_tables[th], 1)), *((True, "__multi__", mi, e) for mi, e in enumerate(sku_cfg["multi_table"], 1))]
        for is_m, grp_k, idx_n, entry in raw_items:
            try: sql_out = str(entry["sql"]).strip().format(**(multi_ctx if is_m else {"table_path": table_paths[grp_k], "preview_limit": lim_int}))
            except (KeyError, ValueError, IndexError) as exc: raise ValueError(f"[REG-EXP-03] Failed formatting SQL '{entry['id']}' for route '{r_id}': {exc}") from exc
            if _UNRESOLVED_PH_RE.search(sql_out) or _BANNED_CRS_RE.search(sql_out):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Unresolved placeholder or banned CRS in SQL '{entry['id']}'.")
            qid, q_txt, bv_txt, qa_txt = (str(entry[k]).strip() for k in ("id", "question", "business_value", "technical_qa_proof"))
            alt_q = str(entry["quick_alternative_question"]).strip() if ("quick_alternative_question" in entry and entry["quick_alternative_question"] is not None) else ""
            alt_sql_raw = str(entry["quick_alternative_sql"]).strip() if ("quick_alternative_sql" in entry and entry["quick_alternative_sql"] is not None) else ""
            alt_sql_out = ""
            if alt_sql_raw:
                try: alt_sql_out = alt_sql_raw.format(**multi_ctx)
                except (KeyError, ValueError, IndexError) as exc: raise ValueError(f"[REG-EXP-03] Failed formatting quick_alternative_sql '{qid}' for route '{r_id}': {exc}") from exc
                if _UNRESOLVED_PH_RE.search(alt_sql_out) or _BANNED_CRS_RE.search(alt_sql_out):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Unresolved placeholder or banned CRS in quick_alternative_sql '{qid}'.")
            m_col = str(entry["metric_col"]).strip() if ("metric_col" in entry and entry["metric_col"] is not None) else ""
            m_unit = str(entry["metric_unit"]).strip() if ("metric_unit" in entry and entry["metric_unit"] is not None) else ""
            is_mono = (str(territory_country_iso2).strip() != "*") if territory_country_iso2 is not None else (t_slug in _MONO_COUNTRY_TERRITORIES)
            angles = {str(k): str(v).strip() for k, v in entry["sector_angles"].items() if not (is_mono and str(k) == "Cross-Border")}
            if not angles: raise ValueError(f"[REG-EXP-03] Filtering sector_angles left 0 angles for route '{r_id}', SQL '{qid}'.")
            if t_slug == "sample_brussels_uccle" and _BRUSSELS_FORBIDDEN_RE.search("\n".join([q_txt, bv_txt, qa_txt, alt_q, alt_sql_out, *angles.keys(), *angles.values()])):
                raise ValueError(f"[REG-EXP-03] Forbidden Luxembourg/Cross-Border mention in Brussels sample SQL '{qid}'.")
            if is_m:
                req_tbls = [str(t) for t in entry["required_tables"]]
                rendered_multi.append({"id": qid, "question": q_txt, "business_value": bv_txt, "technical_qa_proof": qa_txt, "sector_angles": angles, "metric_col": m_col, "metric_unit": m_unit, "required_tables": req_tbls, "table_paths": {t: table_paths[t] for t in req_tbls}, "sql": sql_out, "quick_alternative_question": alt_q, "quick_alternative_sql": alt_sql_out})
                joined_html = ", ".join(f'<a class="tbl-link" href="{html.escape(str(theme_hrefs[t]), quote=True)}"><code>{html.escape(t)}</code></a>' if (theme_hrefs is not None and t in theme_hrefs) else f"<code>{html.escape(t)}</code>" for t in req_tbls)
                num_lbl, meta_html = f"M{idx_n}", f"Query ID: <code>{html.escape(qid)}</code> | Joined Tables: {joined_html}"
            else:
                t_path = table_paths[grp_k]
                rendered_tables[grp_k].append({"id": qid, "question": q_txt, "business_value": bv_txt, "technical_qa_proof": qa_txt, "sector_angles": angles, "metric_col": m_col, "metric_unit": m_unit, "theme_slug": grp_k, "contract_id": THEME_TO_CONTRACT_ID[grp_k], "table_path": t_path, "sql": sql_out})
                num_lbl, meta_html = f"Q{idx_n}", f"Query ID: <code>{html.escape(qid)}</code> | Target: <code>{html.escape(t_path)}</code>"
            angle_items = "".join(f'<li><span class="angle-pill">{html.escape(ak)}</span><span class="angle-desc">{_MD_BACKTICK_RE.sub(_MD_CODE_REPL, html.escape(av)).replace("`", "")}</span></li>' for ak, av in angles.items())
            q_html, bv_html, qa_html, alt_q_html = (_MD_BACKTICK_RE.sub(_MD_CODE_REPL, html.escape(s)).replace("`", "") for s in (q_txt, bv_txt, qa_txt, alt_q))
            pm_html: Dict[str, Tuple[str, str]] = {}
            for qk in [qid, *([f"{qid}_alt"] if alt_sql_out else [])]:
                pv_h, mp_h = "", ""
                if sql_previews is not None and (r_id, qk) in sql_previews:
                    pv = sql_previews[(r_id, qk)]
                    if bool(pv["skipped_missing_files"]): pv_h = f'<p class="sql-meta">DuckDB Preview (TOP {lim_int}): skipped (partial fixture).</p>'
                    elif not pv["rows"]: pv_h = f'<p class="sql-meta">DuckDB Preview (TOP {lim_int}): 0 rows returned.</p>'
                    else:
                        pv_cols = [str(c) for c in pv["columns"]]
                        th_h = "".join(f"<th>{html.escape(c)}</th>" for c in pv_cols)
                        tr_h = "".join("<tr>" + "".join(f"<td>{'NULL' if v is None else (f'{v:.5f}' if (c in _COORD_COLS or c.endswith(('_lat', '_lon'))) else f'{v:.2f}') if isinstance(v, float) else html.escape(str(v).replace(chr(10), ' ').replace(chr(13), ' '))}</td>" for c, v in zip(pv_cols, rw)) + "</tr>" for rw in list(pv["rows"])[:lim_int])
                        pv_h = f'<div class="tbl-wrap sql-preview-wrap"><table class="sql-preview-tbl"><thead><tr>{th_h}</tr></thead><tbody>{tr_h}</tbody></table></div>'
                if sku_id in ("FREE_SAMPLE", "PRO_FULL") and sql_svg_paths is not None and html_page_dir is not None and (r_id, qk) in sql_svg_paths and Path(sql_svg_paths[(r_id, qk)]).is_file():
                    rel_svg = Path(os.path.relpath(Path(sql_svg_paths[(r_id, qk)]), html_page_dir)).as_posix()
                    pts_w = list(sql_previews[(r_id, qk)]["points"]) if (sql_previews is not None and (r_id, qk) in sql_previews and "points" in sql_previews[(r_id, qk)]) else []
                    mp_h = self.render_interactive_map_widget(r_id, qk, (alt_q if qk.endswith("_alt") else q_txt), pts_w, rel_svg, territory_slug=t_slug, perimeter_geom=territory_perimeter)
                pm_html[qk] = (pv_h, mp_h)
            pv_html, map_html = pm_html[qid]
            alt_box = (f'<div class="sql-alt"><div class="sql-card-hdr"><h4>Quick Alternative: {alt_q_html}</h4><button type="button" class="copy-sql-btn" onclick="copySql(this)">Copy SQL</button></div><pre class="sql-block"><code>{html.escape(alt_sql_out)}</code></pre>{pm_html[f"{qid}_alt"][0]}{pm_html[f"{qid}_alt"][1]}</div>' if alt_sql_out else "")
            card_id = f' id="sql-{html.escape(qid, quote=True)}"' if is_m else ""
            cards_by_grp[grp_k].append(f'<div class="sql-card"{card_id}><div class="sql-card-hdr"><h3>{num_lbl}. {q_html}</h3><button type="button" class="copy-sql-btn" onclick="copySql(this)">Copy SQL</button></div><p class="sql-meta">{meta_html}</p><p class="sql-dv"><strong>Business &amp; Commercial Value:</strong> {bv_html}</p><p class="sql-qa"><strong>Technical &amp; QA Proof:</strong> {qa_html}</p><ul class="angle-list">{angle_items}</ul><pre class="sql-block"><code>{html.escape(sql_out)}</code></pre>{pv_html}{map_html}{alt_box}</div>')
        tables_html: Dict[str, str] = {}
        for theme, t_path in table_paths.items():
            if not cards_by_grp[theme]: tables_html[theme] = ""; continue
            t_frag = f'<h2>Business Questions &amp; Executable DuckDB SQL ({len(cards_by_grp[theme])})</h2><p class="lead">Run from <code>datarade/</code> kit root via DuckDB. Target: <code>{html.escape(t_path)}</code></p>{"".join(cards_by_grp[theme])}'
            if _UNRESOLVED_PH_RE.search(t_frag) or _BANNED_CRS_RE.search(t_frag) or "`" in t_frag or any(hx.upper() in t_frag.upper() for hx in BANNED_VIOLET_HEX_CODES):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation in single-table HTML fragment '{theme}' for route '{r_id}'.")
            tables_html[theme] = t_frag
        multi_table_html = "" if not cards_by_grp["__multi__"] else f'<h2>Multi-Table Cross-Join Business Questions ({len(cards_by_grp["__multi__"])})</h2><p class="lead">Run from <code>datarade/</code> kit root via DuckDB. Joins active tables in <code>{html.escape(str(spec["rel_dir"]))}/</code>.</p>{"".join(cards_by_grp["__multi__"])}'
        if multi_table_html and (_UNRESOLVED_PH_RE.search(multi_table_html) or _BANNED_CRS_RE.search(multi_table_html) or "`" in multi_table_html or any(hx.upper() in multi_table_html.upper() for hx in BANNED_VIOLET_HEX_CODES)):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation in multi-table HTML fragment for route '{r_id}'.")
        return {"route_id": r_id, "sku_id": sku_id, "sku_label": str(sku_cfg["sku_label"]).strip(), "decision_focus": str(sku_cfg["decision_focus"]).strip(), "territory_slug": t_slug, "territory_context": terr_ctx, "preview_limit": lim_int, "generate_svg": sku_id in ("FREE_SAMPLE", "PRO_FULL"), "category": str(spec["category"]), "prefix": str(spec["prefix"]), "rel_dir": str(spec["rel_dir"]), "table_paths": table_paths, "tables": rendered_tables, "multi_table": rendered_multi, "tables_html": tables_html, "multi_table_html": multi_table_html}

    def render_datarade_business_sql_markdown(self: Any, portal_dir: Path, scope: Mapping[str, Any], catalog: Mapping[str, Any], deliverables: Sequence[Mapping[str, Any]], templates: Mapping[str, Any], catalog_version: str, release_mode: str, preview_limit: int = 10, sql_previews: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None, sql_svg_paths: Optional[Mapping[Tuple[str, str], Path]] = None) -> Dict[str, Any]:
        """4. Renders BUSINESS_USE_CASES_AND_SQL.md (13-route index + 21 showcase matrix & 33 SQL/Top-10 blocks) + 13 split per-route Markdown sheets."""
        try: lim_int = -1 if isinstance(preview_limit, bool) else int(preview_limit)
        except (TypeError, ValueError) as exc: raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid preview_limit={preview_limit!r}: {exc}") from exc
        if lim_int < 1: raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid preview_limit={preview_limit!r} (expected integer >= 1).")
        stats, routes = self.validate_business_sql_templates(templates), list(scope["routes"])
        if not routes: raise ValueError("[REG-EXP-03] Cannot render BUSINESS_USE_CASES_AND_SQL.md with zero active Datarade routes.")
        missing_tc = sorted(set(str(t) for t in scope["routed_territories"]) - set(templates["territory_context"].keys()))
        if missing_tc: raise ValueError(f"[REG-EXP-03] Missing territory_context entries for routed territories: {missing_tc}.")
        territories = catalog["territories"]
        bundles = [self.build_route_business_sql_bundle(r, deliverables, templates, preview_limit=lim_int, territory_country_iso2=str(territories[str(r["territory_slug"])]["country_iso2"])) for r in routes]
        rendered_cnt = sum(1 + (1 if ("quick_alternative_sql" in q and q["quick_alternative_sql"]) else 0) for b in bundles for q in [*b["multi_table"], *(sq for qs in b["tables"].values() for sq in qs)])
        svgs_total = len(sql_svg_paths) if sql_svg_paths is not None else sum(1 + (1 if ("quick_alternative_sql" in q and q["quick_alternative_sql"]) else 0) for b in bundles if bool(b["generate_svg"]) for q in [*b["multi_table"], *(sq for qs in b["tables"].values() for sq in qs)])
        header_txt = str(templates["markdown_header"]).format(catalog_version=catalog_version, release_mode=release_mode, routes_count=len(routes), territories_count=len(scope["routed_territories"]), skus_count=stats["skus_count"], rendered_queries_count=rendered_cnt).rstrip()
        idx_lines: List[str] = [header_txt, "", f"> **Modular Navigation**: `{len(routes)}` active Datarade routes (`{rendered_cnt}` executable DuckDB queries, `{svgs_total}` static Option A SVG preview maps on public & free-sample routes) under `{PORTAL_ROUTES_SUBDIR}/` and `{PORTAL_ASSETS_SUBDIR}/`.", "", "## Active Datarade Routes Index", "| # | Route ID | Territory | SKU | Exposure | Pricing | Tables | Queries | SVG Maps | Preview Limit |", "| ---: | :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: |"]
        docs_dir, split_dir = Path(portal_dir) / "docs", Path(portal_dir) / "docs" / PORTAL_ROUTES_SUBDIR
        split_dir.mkdir(parents=True, exist_ok=True)
        for stale_md in split_dir.glob("*.md"): stale_md.unlink()
        route_docs: Dict[str, Path] = {}; showcase_matrix: List[str] = []; showcase_blocks: List[str] = []; showcase_sql_cnt = 0
        for idx, (route, bdl) in enumerate(zip(routes, bundles), start=1):
            r_id, t_slug, exp_mode = str(bdl["route_id"]), str(route["territory_slug"]), str(route["exposure_mode"])
            t_name = str(territories[t_slug]["display_name"]) if t_slug in territories else t_slug
            all_qs = [*bdl["multi_table"], *(sq for qs in bdl["tables"].values() for sq in qs)]
            q_total = sum(1 + (1 if ("quick_alternative_sql" in q and q["quick_alternative_sql"]) else 0) for q in all_qs)
            svg_cnt = sum((1 if (sql_svg_paths is not None and (r_id, str(q["id"])) in sql_svg_paths) else 0) + (1 if (sql_svg_paths is not None and "quick_alternative_sql" in q and q["quick_alternative_sql"] and (r_id, f"{q['id']}_alt") in sql_svg_paths) else 0) for q in all_qs)
            idx_lines.append(f"| {idx} | [`{r_id}`]({PORTAL_ROUTES_SUBDIR}/{r_id}.md) | {t_name} (`{t_slug}`) | `{bdl['sku_id']}` | `{exp_mode}` | {route['portal_pricing_hint']} | {len(bdl['table_paths'])} | {q_total} | {svg_cnt} | TOP {lim_int} |")
            r_lines: List[str] = [f"# {idx}. `{r_id}` — {t_name} (`{bdl['sku_id']}`)", "", f"[Back to Business Use Cases & SQL Index](../../{BUSINESS_SQL_DOC_FILENAME})", "", f"- **Offer**: {route['portal_title_template']} | **Exposure**: `{exp_mode}` | **Pricing**: `{route['portal_pricing_hint']}` | **Preview Limit**: `TOP {lim_int}`", f"- **Data Directory**: `{bdl['rel_dir']}/` | **Decision Focus**: {bdl['decision_focus']}", f"- **Territory Context**: {bdl['territory_context']}", ""]
            if exp_mode == "PRIVATE_OFFER":
                r_lines.extend(["> **Visual Spatial Previews**: Private vertical offers ship with a focused hero DuckDB query. Explore full 12-query suites (6 primary + 6 quick alternatives) and 24 static topographic SVG minimaps in our free samples: [dr_sample_brussels_free](dr_sample_brussels_free.md) and [dr_sample_arlon_lux_border](dr_sample_arlon_lux_border.md).", ""])
            if bdl["multi_table"]: r_lines.append("## Multi-Table Cross-Join Business Questions")
            q_blocks: List[Tuple[Optional[str], str, Optional[str], Mapping[str, Any]]] = [(None, f"### M{m_i}. {mq['question']}", f"- **Query ID**: `{mq['id']}` | **Joined Tables**: {', '.join(f'`{t}`' for t in mq['required_tables'])}", mq) for m_i, mq in enumerate(bdl["multi_table"], start=1)] + [(f"### Table `{theme}` (`{bdl['table_paths'][theme]}`)" if q_i == 1 else None, f"**Q{q_i}. {sq['question']}** (`{sq['id']}`)", None, sq) for theme, q_items in bdl["tables"].items() for q_i, sq in enumerate(q_items, start=1)]
            single_hdr = False
            for sec_hdr, title_ln, meta_ln, q_obj in q_blocks:
                if sec_hdr is not None:
                    if not single_hdr: r_lines.append("## Single-Table Business Questions"); single_hdr = True
                    r_lines.append(sec_hdr)
                qid, ang_md = str(q_obj["id"]), " | ".join(f"**{k}**: {v}" for k, v in q_obj["sector_angles"].items())
                alt_q = str(q_obj["quick_alternative_question"]).strip() if ("quick_alternative_question" in q_obj and q_obj["quick_alternative_question"]) else ""
                alt_sql = str(q_obj["quick_alternative_sql"]).strip() if ("quick_alternative_sql" in q_obj and q_obj["quick_alternative_sql"]) else ""
                pv_md_map: Dict[str, List[str]] = {}
                for qk in [qid, *([f"{qid}_alt"] if alt_sql else [])]:
                    pm: List[str] = []
                    if sql_previews is not None and (r_id, qk) in sql_previews:
                        pv = sql_previews[(r_id, qk)]
                        if bool(pv["skipped_missing_files"]): pm.append(f"- **DuckDB Preview (TOP {lim_int})**: _Skipped (partial fixture missing one or more Parquet tables)._")
                        elif not pv["rows"]: pm.append(f"- **DuckDB Preview (TOP {lim_int})**: _0 rows returned for current dataset slice._")
                        else:
                            cols_p = [str(c) for c in pv["columns"]]
                            pm.extend(["| " + " | ".join(cols_p) + " |", "| " + " | ".join("---" for _ in cols_p) + " |", *("| " + " | ".join(("NULL" if v is None else (f"{v:.5f}" if (c in _COORD_COLS or c.endswith(("_lat", "_lon"))) else f"{v:.2f}") if isinstance(v, float) else str(v).replace("|", "\\|").replace("\n", " ").replace("\r", " ")) for c, v in zip(cols_p, rw)) + " |" for rw in list(pv["rows"])[:lim_int])])
                    pv_md_map[qk] = pm
                r_lines.extend(([title_ln, meta_ln] if meta_ln is not None else [title_ln]) + [f"- **Business and Commercial Value**: {q_obj['business_value']}", f"- **Technical and QA Proof**: {q_obj['technical_qa_proof']}", f"- **Sector Angles ({len(q_obj['sector_angles'])})**: {ang_md}", "```sql", q_obj["sql"], "```", *pv_md_map[qid]])
                if sql_svg_paths is not None and (r_id, qid) in sql_svg_paths: r_lines.append(f"![Visual Preview — {qid}](../assets/{r_id}_{qid}.svg)")
                if exp_mode in ("PUBLIC_LISTING", "FREE_SAMPLE"):
                    showcase_matrix.append(f"| `{r_id}` | `{qid}` | {next(iter(q_obj['sector_angles'].keys()))} | {str(q_obj['question']).replace('|', chr(92) + '|')} | {str(q_obj['business_value']).replace('|', chr(92) + '|')} |")
                    showcase_blocks.extend([f"### [{r_id}] {qid} — {q_obj['question']}", f"- **Business and Commercial Value**: {q_obj['business_value']}", "```sql", q_obj["sql"], "```", *pv_md_map[qid], ""])
                    showcase_sql_cnt += 1
                if alt_sql:
                    r_lines.extend(["", f"#### Quick Alternative — {alt_q}", "```sql", alt_sql, "```", *pv_md_map[f"{qid}_alt"]])
                    if sql_svg_paths is not None and (r_id, f"{qid}_alt") in sql_svg_paths: r_lines.append(f"![Visual Preview — {qid}_alt](../assets/{r_id}_{qid}_alt.svg)")
                    if exp_mode in ("PUBLIC_LISTING", "FREE_SAMPLE"):
                        showcase_blocks.extend([f"### [{r_id}] {qid}_alt — Quick Alternative: {alt_q}", f"- **Business and Commercial Value**: {q_obj['business_value']}", "```sql", alt_sql, "```", *pv_md_map[f"{qid}_alt"], ""])
                        showcase_sql_cnt += 1
                r_lines.append("")
            r_txt = "\n".join(r_lines).rstrip() + "\n"
            if _BANNED_CRS_RE.search(r_txt) or _UNRESOLVED_PH_RE.search(r_txt) or any(hx.upper() in r_txt.upper() for hx in BANNED_VIOLET_HEX_CODES):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation (CRS/placeholder/violet) in {PORTAL_ROUTES_SUBDIR}/{r_id}.md.")
            if t_slug == "sample_brussels_uccle" and _BRUSSELS_FORBIDDEN_RE.search(r_txt):
                raise ValueError(f"[REG-EXP-03] Forbidden Luxembourg/Cross-Border mention in Brussels sample sheet {PORTAL_ROUTES_SUBDIR}/{r_id}.md.")
            r_path = split_dir / f"{r_id}.md"; tmp_r = r_path.with_suffix(f".tmp.{os.getpid()}.md"); tmp_r.write_text(r_txt, encoding="utf-8"); os.replace(tmp_r, r_path); route_docs[r_id] = r_path
        if showcase_matrix: idx_lines.extend(["", f"## Showcase Questions & Value Matrix ({len(showcase_matrix)} Queries)", "| Route | ID | Vertical | Question | This demonstrates... |", "| :--- | :--- | :--- | :--- | :--- |", *showcase_matrix, "", f"## Showcase SQL & Top-{lim_int} Previews ({showcase_sql_cnt} Blocks)", "", *showcase_blocks])
        md_txt = "\n".join(idx_lines).rstrip() + "\n"
        if _BANNED_CRS_RE.search(md_txt) or _UNRESOLVED_PH_RE.search(md_txt) or any(hx.upper() in md_txt.upper() for hx in BANNED_VIOLET_HEX_CODES): raise ValueError("[REG-EXP-03] [GLOBAL-ARC-10] Banned CRS, violet hex or unresolved placeholder detected in BUSINESS_USE_CASES_AND_SQL.md.")
        out_path = docs_dir / BUSINESS_SQL_DOC_FILENAME; tmp_path = out_path.with_suffix(f".tmp.{os.getpid()}.md"); tmp_path.write_text(md_txt, encoding="utf-8"); os.replace(tmp_path, out_path)
        return {"path": out_path, "split_dir": split_dir, "route_docs": route_docs, "split_files_count": len(route_docs), "routes_count": len(routes), "rendered_queries_count": rendered_cnt, "template_stats": stats}
