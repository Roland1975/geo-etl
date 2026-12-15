# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py

import html
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Sequence, Set

from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_flat_catalog import DATARADE_PACK_THEME_MAP, DATARADE_SKU_FLAT_PACKS
from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import BANNED_VIOLET_HEX_CODES
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS

BUSINESS_SQL_DOC_FILENAME: str = "BUSINESS_USE_CASES_AND_SQL.md"
ROLLUP_RES9_THEME_SLUG: str = "06_neighborhood_res9"

THEME_TO_CONTRACT_ID: Dict[str, str] = {
    "01_address_grid_res12": "pack_spine_res12",
    "02_buildings_street_res12": "pack_local_res12",
    "03_commerce_poi_res12": "pack_magnets_res12_pro",
    "04_urban_poles_res12": "pack_poles_hierarchy_res12",
    "04_urban_poles_ref": "poles_hierarchy_ref",
    "05_transit_travel_times_res12": "pack_gtfs_tt_res12_full",
    "05_transit_mobility_res12": "pack_gtfs_tt_res12_mob",
    "06_neighborhood_res9": "rollup_geo_res9",
}

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_SQL_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


class DataradeBusinessSqlMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Validates SSOT B2B SQL templates and renders Datarade BUSINESS_USE_CASES_AND_SQL.md."""

    def validate_business_sql_templates(self: Any, templates: Mapping[str, Any]) -> Dict[str, int]:
        """1. Fail-Fast validates the 8-SKU / 45-table / 106-query business SQL YAML against DATARADE_SKU_FLAT_PACKS and hygiene guards."""
        if not isinstance(templates, Mapping) or "markdown_header" not in templates or not str(templates["markdown_header"]).strip():
            raise ValueError("[REG-EXP-03] Invalid business SQL templates payload: missing non-empty 'markdown_header'.")
        hdr_txt = str(templates["markdown_header"])
        if _BANNED_CRS_RE.search(hdr_txt) or any(hx.upper() in hdr_txt.upper() for hx in BANNED_VIOLET_HEX_CODES):
            raise ValueError("[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS or palette hex detected in business SQL markdown_header.")
        skus = templates["skus"] if "skus" in templates and isinstance(templates["skus"], Mapping) else None
        if skus is None or set(skus.keys()) != set(DATARADE_SKU_FLAT_PACKS.keys()):
            raise ValueError(f"[REG-EXP-03] Business SQL YAML 'skus' mismatch: got {sorted(skus.keys()) if skus else []}, expected {sorted(DATARADE_SKU_FLAT_PACKS.keys())}.")
        seen_ids: Set[str] = set()
        table_pairs_cnt, table_q_cnt, multi_q_cnt = 0, 0, 0
        for sku_id, flat_packs in DATARADE_SKU_FLAT_PACKS.items():
            sku_cfg = skus[sku_id]
            if not isinstance(sku_cfg, Mapping) or not str(sku_cfg["sku_label"]).strip() or not str(sku_cfg["decision_focus"]).strip():
                raise ValueError(f"[REG-EXP-03] Missing 'sku_label' or 'decision_focus' for SKU '{sku_id}'.")
            active_themes = [DATARADE_PACK_THEME_MAP[p] for p in flat_packs] + [ROLLUP_RES9_THEME_SLUG]
            tables_cfg = sku_cfg["tables"] if "tables" in sku_cfg and isinstance(sku_cfg["tables"], Mapping) else None
            if tables_cfg is None or set(tables_cfg.keys()) != set(active_themes):
                raise ValueError(f"[REG-EXP-03] SKU '{sku_id}' tables mismatch: got {sorted(tables_cfg.keys()) if tables_cfg else []}, expected {sorted(active_themes)}.")
            for theme in active_themes:
                entries = tables_cfg[theme]
                if not isinstance(entries, list) or len(entries) != 2:
                    raise ValueError(f"[REG-EXP-03] SKU '{sku_id}' table '{theme}' must define exactly 2 business SQL entries.")
                for entry in entries:
                    qid, q_txt, dv_txt, sql_txt = (str(entry[k]).strip() for k in ("id", "question", "decision_value", "sql"))
                    if not qid or qid in seen_ids or not q_txt or not dv_txt or not sql_txt:
                        raise ValueError(f"[REG-EXP-03] Invalid or duplicate single-table entry '{qid}' in SKU '{sku_id}' / '{theme}'.")
                    if "{table_path}" not in sql_txt or "read_parquet" not in sql_txt.lower():
                        raise ValueError(f"[REG-EXP-03] Single-table SQL '{qid}' must reference read_parquet('{{table_path}}').")
                    blob = f"{q_txt}\n{dv_txt}\n{sql_txt}"
                    if _BANNED_CRS_RE.search(blob) or any(hx.upper() in blob.upper() for hx in BANNED_VIOLET_HEX_CODES):
                        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned CRS or violet hex in single-table SQL '{qid}'.")
                    if any(pat.search(tok) for tok in _SQL_IDENT_RE.findall(sql_txt) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                        raise ValueError(f"[REG-EXP-03] Forbidden internal column token in single-table SQL '{qid}'.")
                    seen_ids.add(qid)
                    table_q_cnt += 1
            table_pairs_cnt += len(active_themes)
            multi_cfg = sku_cfg["multi_table"] if "multi_table" in sku_cfg and isinstance(sku_cfg["multi_table"], list) else None
            if multi_cfg is None or len(multi_cfg) != 2:
                raise ValueError(f"[REG-EXP-03] SKU '{sku_id}' must define exactly 2 multi_table business SQL entries.")
            active_set = set(active_themes)
            for entry in multi_cfg:
                qid, q_txt, dv_txt, sql_txt = (str(entry[k]).strip() for k in ("id", "question", "decision_value", "sql"))
                req_tbls = [str(t).strip() for t in entry["required_tables"]] if "required_tables" in entry and isinstance(entry["required_tables"], list) else []
                if not qid or qid in seen_ids or not q_txt or not dv_txt or not sql_txt:
                    raise ValueError(f"[REG-EXP-03] Invalid or duplicate multi-table entry '{qid}' in SKU '{sku_id}'.")
                if len(req_tbls) < 2 or len(set(req_tbls)) != len(req_tbls) or not set(req_tbls).issubset(active_set):
                    raise ValueError(f"[REG-EXP-03] Multi-table SQL '{qid}' has invalid required_tables={req_tbls} for SKU '{sku_id}'.")
                if "join" not in sql_txt.lower() or any(f"{{tbl_{rt}}}" not in sql_txt for rt in req_tbls):
                    raise ValueError(f"[REG-EXP-03] Multi-table SQL '{qid}' must contain JOIN and every '{{tbl_<theme>}}' placeholder.")
                blob = f"{q_txt}\n{dv_txt}\n{sql_txt}"
                if _BANNED_CRS_RE.search(blob) or any(hx.upper() in blob.upper() for hx in BANNED_VIOLET_HEX_CODES):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned CRS or violet hex in multi-table SQL '{qid}'.")
                if any(pat.search(tok) for tok in _SQL_IDENT_RE.findall(sql_txt) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                    raise ValueError(f"[REG-EXP-03] Forbidden internal column token in multi-table SQL '{qid}'.")
                seen_ids.add(qid)
                multi_q_cnt += 1
        return {
            "skus_count": len(DATARADE_SKU_FLAT_PACKS), "table_pairs_count": table_pairs_cnt,
            "table_queries_count": table_q_cnt, "multi_table_queries_count": multi_q_cnt,
            "total_queries_count": table_q_cnt + multi_q_cnt,
        }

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
            if len(matched) >= 2:
                resolved[theme] = f"{rel_dir}/{pfx}_{theme}_part*.parquet"
            elif len(matched) == 1:
                resolved[theme] = matched[0]
            else:
                resolved[theme] = f"{rel_dir}/{pfx}_{theme}{'.geoparquet' if theme == ROLLUP_RES9_THEME_SLUG else '.parquet'}"
        return resolved

    def build_route_business_sql_bundle(
        self: Any, route: Mapping[str, Any], deliverables: Sequence[Mapping[str, Any]], templates: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """3. Renders all single-table and multi-table DuckDB SQL queries for a Datarade route with zero unresolved placeholders."""
        spec = self.resolve_datarade_route_flat_specs(route)
        sku_id = str(spec["sku_id"])
        if sku_id not in templates["skus"]:
            raise KeyError(f"[REG-EXP-03] Missing business SQL template definitions for SKU '{sku_id}'.")
        sku_cfg = templates["skus"][sku_id]
        table_paths = self.resolve_route_duckdb_table_paths(route, deliverables)
        multi_ctx = {f"tbl_{t}": p for t, p in table_paths.items()}
        rendered_tables: Dict[str, List[Dict[str, Any]]] = {}
        tables_html: Dict[str, str] = {}
        for theme, t_path in table_paths.items():
            q_list: List[Dict[str, Any]] = []
            t_cards: List[str] = []
            for q_idx, entry in enumerate(sku_cfg["tables"][theme], start=1):
                try:
                    sql_out = str(entry["sql"]).strip().format(table_path=t_path)
                except (KeyError, ValueError, IndexError) as exc:
                    raise ValueError(f"[REG-EXP-03] Failed formatting SQL '{entry['id']}' for route '{spec['route_id']}': {exc}") from exc
                if _UNRESOLVED_PH_RE.search(sql_out) or _BANNED_CRS_RE.search(sql_out):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Unresolved placeholder or banned CRS in SQL '{entry['id']}'.")
                qid, q_txt, dv_txt = str(entry["id"]), str(entry["question"]).strip(), str(entry["decision_value"]).strip()
                q_list.append({
                    "id": qid, "question": q_txt, "decision_value": dv_txt, "theme_slug": theme,
                    "contract_id": THEME_TO_CONTRACT_ID[theme], "table_path": t_path, "sql": sql_out,
                })
                t_cards.append(
                    f'<div class="sql-card"><h3>Q{q_idx}. {html.escape(q_txt)}</h3>'
                    f'<p class="sql-meta">Query ID: <code>{html.escape(qid)}</code> | Target: <code>{html.escape(t_path)}</code></p>'
                    f'<p class="sql-dv"><strong>Decision Value:</strong> {html.escape(dv_txt)}</p>'
                    f'<pre class="sql-block"><code>{html.escape(sql_out)}</code></pre></div>'
                )
            t_frag = (
                f"<h2>Business Questions &amp; Executable DuckDB SQL ({len(t_cards)})</h2>"
                f'<p class="lead">Run from <code>datarade/</code> kit root via DuckDB. Target: <code>{html.escape(t_path)}</code></p>'
                + "".join(t_cards)
            )
            if _UNRESOLVED_PH_RE.search(t_frag) or _BANNED_CRS_RE.search(t_frag) or any(hx.upper() in t_frag.upper() for hx in BANNED_VIOLET_HEX_CODES):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation in single-table HTML fragment '{theme}' for route '{spec['route_id']}'.")
            rendered_tables[theme] = q_list
            tables_html[theme] = t_frag
        rendered_multi: List[Dict[str, Any]] = []
        m_cards: List[str] = []
        for m_idx, entry in enumerate(sku_cfg["multi_table"], start=1):
            try:
                sql_out = str(entry["sql"]).strip().format(**multi_ctx)
            except (KeyError, ValueError, IndexError) as exc:
                raise ValueError(f"[REG-EXP-03] Failed formatting multi-table SQL '{entry['id']}' for route '{spec['route_id']}': {exc}") from exc
            if _UNRESOLVED_PH_RE.search(sql_out) or _BANNED_CRS_RE.search(sql_out):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Unresolved placeholder or banned CRS in multi-table SQL '{entry['id']}'.")
            qid, q_txt, dv_txt = str(entry["id"]), str(entry["question"]).strip(), str(entry["decision_value"]).strip()
            req_tbls = [str(t) for t in entry["required_tables"]]
            rendered_multi.append({
                "id": qid, "question": q_txt, "decision_value": dv_txt, "required_tables": req_tbls,
                "table_paths": {t: table_paths[t] for t in req_tbls}, "sql": sql_out,
            })
            joined_html = ", ".join(f"<code>{html.escape(t)}</code>" for t in req_tbls)
            m_cards.append(
                f'<div class="sql-card"><h3>M{m_idx}. {html.escape(q_txt)}</h3>'
                f'<p class="sql-meta">Query ID: <code>{html.escape(qid)}</code> | Joined Tables: {joined_html}</p>'
                f'<p class="sql-dv"><strong>Decision Value:</strong> {html.escape(dv_txt)}</p>'
                f'<pre class="sql-block"><code>{html.escape(sql_out)}</code></pre></div>'
            )
        multi_table_html = (
            f"<h2>Multi-Table Cross-Join Business Questions ({len(m_cards)})</h2>"
            f'<p class="lead">Run from <code>datarade/</code> kit root via DuckDB. Joins active tables in <code>{html.escape(str(spec["rel_dir"]))}/</code>.</p>'
            + "".join(m_cards)
        )
        if _UNRESOLVED_PH_RE.search(multi_table_html) or _BANNED_CRS_RE.search(multi_table_html) or any(hx.upper() in multi_table_html.upper() for hx in BANNED_VIOLET_HEX_CODES):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation in multi-table HTML fragment for route '{spec['route_id']}'.")
        return {
            "route_id": str(spec["route_id"]), "sku_id": sku_id, "sku_label": str(sku_cfg["sku_label"]).strip(),
            "decision_focus": str(sku_cfg["decision_focus"]).strip(), "territory_slug": str(spec["territory_slug"]),
            "category": str(spec["category"]), "prefix": str(spec["prefix"]), "rel_dir": str(spec["rel_dir"]),
            "table_paths": table_paths, "tables": rendered_tables, "multi_table": rendered_multi,
            "tables_html": tables_html, "multi_table_html": multi_table_html,
        }

    def render_datarade_business_sql_markdown(
        self: Any, portal_dir: Path, scope: Mapping[str, Any], catalog: Mapping[str, Any],
        deliverables: Sequence[Mapping[str, Any]], templates: Mapping[str, Any], catalog_version: str, release_mode: str,
    ) -> Dict[str, Any]:
        """4. Renders and atomically writes datarade/docs/BUSINESS_USE_CASES_AND_SQL.md covering all active Datarade routes."""
        stats = self.validate_business_sql_templates(templates)
        routes = list(scope["routes"])
        if not routes:
            raise ValueError("[REG-EXP-03] Cannot render BUSINESS_USE_CASES_AND_SQL.md with zero active Datarade routes.")
        bundles = [self.build_route_business_sql_bundle(r, deliverables, templates) for r in routes]
        rendered_cnt = sum(len(b["multi_table"]) + sum(len(qs) for qs in b["tables"].values()) for b in bundles)
        territories = catalog["territories"]
        header_txt = str(templates["markdown_header"]).format(
            catalog_version=catalog_version, release_mode=release_mode, routes_count=len(routes),
            territories_count=len(scope["routed_territories"]), skus_count=stats["skus_count"], rendered_queries_count=rendered_cnt,
        ).rstrip()
        lines: List[str] = [
            header_txt, "", "## Active Datarade Routes Index",
            "| # | Route ID | Territory | SKU | Exposure | Pricing | Tables | Queries |",
            "| ---: | :--- | :--- | :--- | :--- | :--- | ---: | ---: |",
        ]
        for idx, (route, bdl) in enumerate(zip(routes, bundles), start=1):
            t_slug = str(route["territory_slug"])
            t_name = str(territories[t_slug]["display_name"]) if t_slug in territories else t_slug
            q_total = len(bdl["multi_table"]) + sum(len(qs) for qs in bdl["tables"].values())
            lines.append(f"| {idx} | `{bdl['route_id']}` | {t_name} (`{t_slug}`) | `{bdl['sku_id']}` | `{route['exposure_mode']}` | {route['portal_pricing_hint']} | {len(bdl['table_paths'])} | {q_total} |")
        for idx, (route, bdl) in enumerate(zip(routes, bundles), start=1):
            t_slug = str(route["territory_slug"])
            t_name = str(territories[t_slug]["display_name"]) if t_slug in territories else t_slug
            lines.extend([
                "", f"## {idx}. `{bdl['route_id']}` — {t_name} (`{bdl['sku_id']}`)",
                f"- **Offer**: {route['portal_title_template']} | **Exposure**: `{route['exposure_mode']}` | **Pricing**: `{route['portal_pricing_hint']}`",
                f"- **Data Directory**: `{bdl['rel_dir']}/` | **Decision Focus**: {bdl['decision_focus']}",
                "", "### Multi-Table Cross-Join Business Questions",
            ])
            for m_idx, mq in enumerate(bdl["multi_table"], start=1):
                joined_lbl = ", ".join(f"`{t}`" for t in mq["required_tables"])
                lines.extend([f"#### M{m_idx}. {mq['question']}", f"- **Query ID**: `{mq['id']}` | **Joined Tables**: {joined_lbl}", f"- **Decision Value**: {mq['decision_value']}", "```sql", mq["sql"], "```", ""])
            lines.append("### Single-Table Business Questions")
            for theme, q_items in bdl["tables"].items():
                lines.append(f"#### Table `{theme}` (`{bdl['table_paths'][theme]}`)")
                for q_idx, sq in enumerate(q_items, start=1):
                    lines.extend([f"**Q{q_idx}. {sq['question']}** (`{sq['id']}`)", f"- **Decision Value**: {sq['decision_value']}", "```sql", sq["sql"], "```", ""])
        md_txt = "\n".join(lines).rstrip() + "\n"
        if _BANNED_CRS_RE.search(md_txt) or _UNRESOLVED_PH_RE.search(md_txt):
            raise ValueError("[REG-EXP-03] [GLOBAL-ARC-10] Banned CRS or unresolved placeholder detected in BUSINESS_USE_CASES_AND_SQL.md.")
        if any(hx.upper() in md_txt.upper() for hx in BANNED_VIOLET_HEX_CODES):
            raise ValueError("[REG-EXP-03] Banned violet palette hex code detected in BUSINESS_USE_CASES_AND_SQL.md.")
        docs_dir = Path(portal_dir) / "docs"
        docs_dir.mkdir(parents=True, exist_ok=True)
        out_path = docs_dir / BUSINESS_SQL_DOC_FILENAME
        tmp_path = out_path.with_suffix(f".tmp.{os.getpid()}.md")
        tmp_path.write_text(md_txt, encoding="utf-8")
        os.replace(tmp_path, out_path)
        return {"path": out_path, "routes_count": len(routes), "rendered_queries_count": rendered_cnt, "template_stats": stats}
