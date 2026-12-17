# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_html_portal.py

import html
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow.parquet as pq

from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_business_sql import BUSINESS_SQL_DOC_FILENAME
from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_flat_catalog import DATARADE_EXPOSURE_CATEGORY_MAP
from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_interactive_map import INTERACTIVE_MAP_JS_FILENAME
from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import BANNED_VIOLET_HEX_CODES
from core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_playbooks_and_docs import COVERAGE_DISPLAY_LABELS
from core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_sql_and_notebooks import ASSET_SVG_FILENAMES
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_QA_MISSING_ADMIN_RE = re.compile(r";\s*[^;]*QA_MISSING_ADMIN[^;]*")
_CAT_LABELS: Dict[str, str] = {"public": "Public Listings", "private": "Private Offers", "free_sample": "Free Samples"}
_CAT_ORDER: Tuple[str, ...] = ("public", "private", "free_sample")
_ARROW_SQL_MAP: Dict[str, str] = {"int64": "BIGINT", "int32": "INTEGER", "float": "FLOAT", "halffloat": "FLOAT", "double": "DOUBLE", "bool": "BOOLEAN", "string": "VARCHAR", "large_string": "VARCHAR"}
_QA_FLT = "FILTER (WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER'))"

ROLLUP_RES9_AGG_SPEC: Tuple[Tuple[str, str, str, str], ...] = (
    ("h3_res9", "BIGINT", "GROUP BY h3_res9 (H3 Res 9 parent key)", "CDLA_2_0"),
    ("h3_res9_hex", "VARCHAR", "LOWER(printf('%x', h3_res9))", "CDLA_2_0"),
    ("lat", "FLOAT", "H3 cell centroid latitude (OGC:CRS84, h3_res9)", "CDLA_2_0"),
    ("lon", "FLOAT", "H3 cell centroid longitude (OGC:CRS84, h3_res9)", "CDLA_2_0"),
    ("country_iso2_dominant", "VARCHAR", "MODE(country_iso2) OVER active cells (tiebreak ASC)", "CDLA_2_0"),
    ("is_border_hex", "BOOLEAN", "COALESCE(corridor_countries_cnt, 1) >= 2", "CDLA_2_0"),
    ("active_cells_res12_cnt", "INTEGER", f"COUNT(*) {_QA_FLT}", "CDLA_2_0"),
    ("excluded_orphan_cells_cnt", "INTEGER", "COUNT(*) FILTER (WHERE qa_status_code LIKE 'QA_ROUTING_ORPHAN_%' OR qa_status_code = 'QA_MISSING_ADMIN')", "CDLA_2_0"),
    ("enclave_barrier_cells_cnt", "INTEGER", "COUNT(*) FILTER (WHERE qa_status_code = 'ENCLAVE_BARRIER')", "ODBL_1_0"),
    ("cell_coverage_ratio", "FLOAT", "LEAST(1.0, GREATEST(0.0, active_cells_res12_cnt / GREATEST(corridor_cells_cnt, 1)))", "CDLA_2_0"),
    ("is_partial_border_hex", "BOOLEAN", "cell_coverage_ratio < 1.0 AND (is_border_hex OR cell_coverage_ratio < threshold)", "CDLA_2_0"),
    ("n_buildings_sum", "INTEGER", f"COALESCE(SUM(n_buildings) {_QA_FLT}, 0)", "CDLA_2_0"),
    ("n_addresses_sum", "INTEGER", f"COALESCE(SUM(n_addresses) {_QA_FLT}, 0)", "CDLA_2_0"),
    ("n_bosa_units_sum", "INTEGER", f"COALESCE(SUM(n_bosa_units) {_QA_FLT}, 0)", "CDLA_2_0"),
    ("local_poi_cnt_sum", "INTEGER", f"COALESCE(SUM(local_poi_cnt) {_QA_FLT}, 0)", "CDLA_2_0"),
    ("local_transit_stop_cnt_sum", "INTEGER", f"COALESCE(SUM(local_transit_stop_cnt) {_QA_FLT}, 0)", "GTFS"),
    ("data_confidence_score_avg", "FLOAT", f"AVG(data_confidence_score) {_QA_FLT}", "CDLA_2_0"),
    ("built_coverage_2d_avg", "FLOAT", f"AVG(built_coverage_2d) {_QA_FLT}", "CDLA_2_0"),
    ("floor_area_ratio_3d_avg", "FLOAT", f"AVG(floor_area_ratio_3d) {_QA_FLT}", "CDLA_2_0"),
    ("calm_street_ratio_avg", "FLOAT", f"AVG(calm_street_ratio) {_QA_FLT}", "CDLA_2_0"),
    ("true_canopy_ratio_avg", "FLOAT", f"AVG(true_canopy_ratio) {_QA_FLT}", "CDLA_2_0"),
    ("brand_affluence_score_avg", "FLOAT", f"AVG(brand_affluence_score) {_QA_FLT}", "CDLA_2_0"),
    ("gravity_n3_urban_core_score_avg", "FLOAT", f"AVG(gravity_n3_urban_core_score) {_QA_FLT}", "CDLA_2_0"),
    ("tt1_rail_station_walk_s_med", "INTEGER", f"ROUND(MEDIAN(tt1_rail_station_walk_s) {_QA_FLT})", "ODBL_1_0"),
    ("tt1_rail_station_transit_s_med", "INTEGER", f"ROUND(MEDIAN(tt1_rail_station_transit_s) {_QA_FLT})", "GTFS"),
    ("tt1_n3_urban_core_transit_s_med", "INTEGER", f"ROUND(MEDIAN(tt1_n3_urban_core_transit_s) {_QA_FLT})", "GTFS"),
    ("tt1_n3_urban_core_auto_s_med", "INTEGER", f"ROUND(MEDIAN(tt1_n3_urban_core_auto_s) {_QA_FLT})", "ODBL_1_0"),
    ("dist_park_perim_m_med", "INTEGER", f"ROUND(MEDIAN(dist_park_perim_m) {_QA_FLT})", "CDLA_2_0"),
    ("xborder_local_share_pct", "FLOAT", f"100.0 * AVG(CASE WHEN COALESCE(is_xborder_local, FALSE) THEN 1.0 ELSE 0.0 END) {_QA_FLT}", "GTFS"),
    ("xborder_rail_hub_share_pct", "FLOAT", f"100.0 * AVG(CASE WHEN COALESCE(is_xborder_rail_hub, FALSE) THEN 1.0 ELSE 0.0 END) {_QA_FLT}", "GTFS"),
    ("geometry", "GEOMETRY(OGC:CRS84)", "H3 Resolution 9 hexagon polygon (GeoParquet 1.1 / GPKG)", "CDLA_2_0"),
)

_PORTAL_DARK_CSS = (
    ":root{--bg:#0B1120;--panel:#0F172A;--border:#1E293B;--border-hi:#334155;--txt:#F8FAFC;--txt-2:#E2E8F0;--muted:#94A3B8;--cyan:#22D3EE;--amber:#F59E0B;--magenta:#EC4899;}\n"
    "*{box-sizing:border-box;margin:0;padding:0;}body{background:var(--bg);color:var(--txt);font-family:Inter,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.55;min-height:100vh;}\n"
    "a{color:var(--cyan);text-decoration:none;}a:hover{text-decoration:underline;}.wrap{max-width:1280px;margin:0 auto;padding:24px 28px 48px;}\n"
    ".topbar{background:var(--panel);border-bottom:1px solid var(--border);padding:14px 28px;}.breadcrumb{max-width:1280px;margin:0 auto;display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:14px;color:var(--muted);}\n"
    ".crumb-sep{color:var(--border-hi);}.crumb-current{color:var(--txt);font-weight:600;}h1{font-size:26px;font-weight:700;margin:12px 0 8px;color:var(--txt);}\n"
    "h2{font-size:18px;font-weight:600;margin:24px 0 12px;color:var(--txt-2);border-bottom:1px solid var(--border);padding-bottom:6px;}p.lead{color:var(--muted);margin-bottom:16px;font-size:14px;}\n"
    ".kpi-grid,.card-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px;margin:14px 0 20px;}\n"
    ".card,.kpi{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;}.card:hover{border-color:var(--border-hi);}\n"
    ".kpi-val{font-size:22px;font-weight:700;color:var(--cyan);}.kpi-lbl{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;}\n"
    ".badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid var(--border-hi);}\n"
    ".badge-public{color:var(--cyan);border-color:var(--cyan);}.badge-private{color:var(--amber);border-color:var(--amber);}.badge-free_sample{color:var(--magenta);border-color:var(--magenta);}\n"
    ".caveat{background:var(--panel);border:1px solid var(--border);border-left:3px solid var(--amber);padding:12px 14px;border-radius:6px;color:var(--txt-2);font-size:13px;margin:12px 0;}\n"
    ".link-row{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 16px;}.pill{background:var(--panel);border:1px solid var(--border-hi);border-radius:6px;padding:6px 12px;font-size:13px;}\n"
    "table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--border);border-radius:8px;overflow:hidden;margin:12px 0 22px;font-size:13px;}\n"
    "th{background:var(--panel);color:var(--muted);text-align:left;padding:10px 12px;border-bottom:1px solid var(--border-hi);font-weight:600;}\n"
    "td{background:var(--panel);color:var(--txt-2);padding:9px 12px;border-bottom:1px solid var(--border);vertical-align:top;}tbody tr:hover td{background:#1E293B;}\n"
    "code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;color:var(--cyan);}code.agg{color:var(--amber);}\n"
    ".sql-card{background:var(--panel);border:1px solid var(--border);border-left:3px solid var(--cyan);border-radius:8px;padding:14px 16px;margin:12px 0;}\n"
    ".sql-card-hdr{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:6px;}.sql-card h3{font-size:15px;font-weight:600;color:var(--txt);margin:0;}\n"
    ".copy-sql-btn{background:var(--bg);color:var(--cyan);border:1px solid var(--cyan);border-radius:6px;padding:4px 10px;font-size:12px;font-weight:600;cursor:pointer;white-space:nowrap;flex-shrink:0;}.copy-sql-btn:hover{background:#164E63;color:var(--txt);}\n"
    ".tbl-link{color:var(--cyan);text-decoration:underline;text-underline-offset:2px;}.tbl-link:hover,.tbl-link:hover code{color:var(--amber);}\n"
    ".sql-meta{font-size:12px;color:var(--muted);margin-bottom:6px;}.sql-dv{font-size:13px;color:var(--txt-2);margin-bottom:6px;}.sql-dv strong{color:var(--amber);}\n"
    ".sql-qa{font-size:12px;color:var(--muted);margin-bottom:8px;}.sql-qa strong{color:var(--cyan);}\n"
    ".angle-list{list-style:none;display:flex;flex-direction:column;gap:6px;margin:0 0 10px;padding:0;}\n"
    ".angle-list li{display:flex;align-items:baseline;gap:8px;font-size:12.5px;line-height:1.45;}\n"
    ".angle-pill{background:var(--bg);border:1px solid var(--cyan);border-radius:999px;padding:1px 9px;font-size:11px;font-weight:600;color:var(--cyan);white-space:nowrap;flex-shrink:0;}\n"
    ".angle-desc{color:var(--txt-2);}\n"
    ".rel-sql-list{list-style:none;display:flex;flex-direction:column;gap:8px;margin:10px 0 20px;padding:0;}.rel-sql-list li{background:var(--panel);border:1px solid var(--border);border-left:3px solid var(--cyan);border-radius:6px;padding:8px 12px;font-size:13px;color:var(--txt-2);}\n"
    "pre.sql-block{background:var(--bg);border:1px solid var(--border-hi);border-radius:6px;padding:12px 14px;overflow-x:auto;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;line-height:1.5;color:var(--txt-2);}pre.sql-block code{color:var(--txt-2);font-size:12px;}\n"
    ".tbl-wrap,.sql-preview-wrap{overflow-x:auto;width:100%;margin:10px 0;}.sql-preview-tbl{width:100%;margin:0;font-size:11px;overflow:visible;}.sql-preview-tbl th,.sql-preview-tbl td{padding:4px 6px;white-space:nowrap;}\n"
    ".sql-map{margin:12px 0 4px;background:var(--bg);border:1px solid var(--border-hi);border-radius:8px;padding:8px;}.sql-map img{display:block;width:100%;max-width:1200px;height:auto;border-radius:4px;margin:0 auto;}.sql-map figcaption{font-size:11px;color:var(--muted);text-align:center;margin-top:6px;}\n"
    ".sql-alt{margin-top:14px;padding-top:12px;border-top:1px dashed var(--border-hi);}.sql-alt h4{font-size:14px;font-weight:600;color:var(--amber);margin:0;}\n"
    "footer{margin-top:34px;padding-top:14px;border-top:1px solid var(--border);font-size:12px;color:var(--muted);}\n"
)
_COPY_SQL_JS = (
    "function copySql(b){var c=b.closest('.sql-alt,.sql-card');var el=c&&c.querySelector('pre.sql-block code');if(!el){return;}"
    "var t=el.textContent||'';var ok=function(){b.textContent='Copied!';setTimeout(function(){b.textContent='Copy SQL';},1400);};"
    "var fb=function(){var a=document.createElement('textarea');a.value=t;a.style.position='fixed';a.style.opacity='0';"
    "document.body.appendChild(a);a.select();try{document.execCommand('copy');}catch(_e){}document.body.removeChild(a);ok();};"
    "if(navigator.clipboard&&navigator.clipboard.writeText){try{navigator.clipboard.writeText(t).then(ok,fb);}catch(_e){fb();}}else{fb();}}"
)


class DataradeHtmlPortalMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Renders the 5-level dark-theme Datarade HTML catalog portal with 1-N breadcrumbs."""

    def _write_portal_file(self: Any, out_path: Path, content: str) -> Path:
        """1. Validates zero banned CRS and zero banned hex codes Fail-Fast and writes a portal file atomically."""
        if _BANNED_CRS_RE.search(content):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS detected in HTML portal output: {out_path.as_posix()}")
        up = content.upper()
        for hx in BANNED_VIOLET_HEX_CODES:
            if hx.upper() in up:
                raise ValueError(f"[REG-EXP-03] Banned palette hex code '{hx}' detected in HTML portal output: {out_path.as_posix()}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(f".tmp.{os.getpid()}{out_path.suffix}")
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, out_path)
        return out_path

    def _render_html_shell(
        self: Any, page_path: Path, portal_root: Path, title: str,
        breadcrumbs: Sequence[Tuple[str, Optional[Path]]], body_html: str, catalog_version: str,
    ) -> str:
        """2. Wraps page content in a dark-theme HTML5 shell with relative CSS and 1-N breadcrumb navigation."""
        css_href = Path(os.path.relpath(portal_root / "style.css", page_path.parent)).as_posix()
        js_href = Path(os.path.relpath(portal_root / INTERACTIVE_MAP_JS_FILENAME, page_path.parent)).as_posix()
        crumbs: List[str] = []
        for idx, (label, target) in enumerate(breadcrumbs):
            if idx > 0:
                crumbs.append('<span class="crumb-sep">/</span>')
            esc_lbl = html.escape(label)
            crumbs.append(f'<a href="{html.escape(Path(os.path.relpath(target, page_path.parent)).as_posix(), quote=True)}">{esc_lbl}</a>' if target is not None else f'<span class="crumb-current">{esc_lbl}</span>')
        return (
            f'<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)} — Datarade Catalog ({html.escape(catalog_version)})</title>'
            f'<link rel="stylesheet" href="{html.escape(css_href, quote=True)}"></head>\n<body>\n'
            f'<header class="topbar"><nav class="breadcrumb" aria-label="Breadcrumb">{"".join(crumbs)}</nav></header>\n'
            f'<main class="wrap">{body_html}<footer>Datarade Commercial Catalog {html.escape(catalog_version)} | OGC:CRS84 | INT32/INT64 | 0 PII (GDPR-safe)</footer></main>\n'
            f'<script>{_COPY_SQL_JS}</script><script src="{html.escape(js_href, quote=True)}" defer></script>\n</body>\n</html>\n'
        )

    def _build_deliverable_schema_rows(
        self: Any, fpath: Path, is_res9: bool, columns_cfg: Mapping[str, Mapping[str, Any]],
        inode_cache: Dict[Tuple[int, int], List[Tuple[str, ...]]],
    ) -> List[Tuple[str, ...]]:
        """3. Builds strict 4-column (Res 12) or 5-column (Res 9) schema table rows with inode caching and forbidden-column Fail-Fast."""
        if is_res9:
            return [(str(i), col, sql_t, agg_rule, lic) for i, (col, sql_t, agg_rule, lic) in enumerate(ROLLUP_RES9_AGG_SPEC, start=1)]
        st = fpath.stat()
        ik = (int(st.st_dev), int(st.st_ino))
        if ik in inode_cache:
            return inode_cache[ik]
        rows: List[Tuple[str, ...]] = []
        for idx, field in enumerate(pq.read_schema(fpath.as_posix()), start=1):
            col_name = str(field.name)
            if any(pat.search(col_name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                raise ValueError(f"[REG-EXP-03] Forbidden internal column '{col_name}' detected in Res 12 deliverable '{fpath.name}'.")
            if col_name in columns_cfg:
                sql_t, lic = str(columns_cfg[col_name]["public_dtype"]), str(columns_cfg[col_name]["license_tag"])
            else:
                a_key = str(field.type).lower()
                sql_t, lic = (_ARROW_SQL_MAP[a_key] if a_key in _ARROW_SQL_MAP else str(field.type).upper()), "CDLA_2_0"
            rows.append((str(idx), col_name, sql_t, lic))
        inode_cache[ik] = rows
        return rows

    def render_datarade_html_portal(
        self: Any, portal_dir: Path, scope: Mapping[str, Any], catalog: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]], deliverables: Sequence[Mapping[str, Any]],
        companions: Sequence[Mapping[str, Any]], catalog_version: str, release_mode: str,
        business_sql_templates: Optional[Mapping[str, Any]] = None, preview_limit: int = 10,
        sql_previews: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None,
        sql_svg_paths: Optional[Mapping[Tuple[str, str], Path]] = None,
        territory_features: Optional[Mapping[str, Mapping[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """4. Renders the 5-level multi-page HTML portal under release_v1.0/datarade/docs/portal/ with 100% relative links."""
        try:
            lim_int = -1 if isinstance(preview_limit, bool) else int(preview_limit)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid preview_limit={preview_limit!r}: {exc}") from exc
        if lim_int < 1:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid preview_limit={preview_limit!r} (expected integer >= 1).")
        if not deliverables:
            raise ValueError("[REG-EXP-03] Cannot render Datarade HTML portal with empty deliverables list.")
        if business_sql_templates is None:
            raise ValueError("[REG-EXP-03] Missing business_sql_templates for Datarade HTML portal rendering.")
        p_dir, portal_root, legacy_bs = Path(portal_dir), Path(portal_dir) / "docs" / "portal", Path(portal_dir) / "docs" / "business_sql"
        if legacy_bs.is_symlink() or legacy_bs.is_file(): legacy_bs.unlink()
        elif legacy_bs.is_dir(): shutil.rmtree(legacy_bs)
        if portal_root.exists():
            for ent in list(portal_root.iterdir()):
                if ent.name == "assets": continue
                if ent.is_dir() and not ent.is_symlink(): shutil.rmtree(ent)
                else: ent.unlink()
        css_path = self._write_portal_file(portal_root / "style.css", _PORTAL_DARK_CSS + self.build_interactive_map_css())
        js_path = self._write_portal_file(portal_root / INTERACTIVE_MAP_JS_FILENAME, self.build_interactive_map_js())
        territories, columns_cfg = catalog["territories"], catalog["columns"]
        comp_by_target: Dict[str, Path] = {str(c["target_deliverable_path"]): Path(c["path"]) for c in companions}
        routes_by_terr: Dict[str, List[Mapping[str, Any]]] = {}
        routes_by_tc: Dict[Tuple[str, str], List[Mapping[str, Any]]] = {}
        for r in scope["routes"]:
            t_slug, cat = str(r["territory_slug"]), DATARADE_EXPOSURE_CATEGORY_MAP[str(r["exposure_mode"])]
            routes_by_terr.setdefault(t_slug, []).append(r)
            routes_by_tc.setdefault((t_slug, cat), []).append(r)
        delivs_by_tcs: Dict[Tuple[str, str, str], Dict[str, List[Mapping[str, Any]]]] = {}
        for d in deliverables:
            delivs_by_tcs.setdefault((str(d["territory_slug"]), str(d["category"]), str(d["sku_id"])), {}).setdefault(Path(str(d["path"])).name.split(".", 1)[0], []).append(d)

        pages: List[Path] = []
        inode_cache: Dict[Tuple[int, int], List[Tuple[str, ...]]] = {}
        idx_path, routed_terrs = portal_root / "index.html", list(routes_by_terr.keys())
        fs_skus = business_sql_templates["skus"] if ("skus" in business_sql_templates and isinstance(business_sql_templates["skus"], Mapping)) else {}
        fs_multi = fs_skus["FREE_SAMPLE"]["multi_table"] if ("FREE_SAMPLE" in fs_skus and isinstance(fs_skus["FREE_SAMPLE"], Mapping) and "multi_table" in fs_skus["FREE_SAMPLE"]) else ()
        m6_q = next((str(q["question"]).strip() for q in fs_multi if isinstance(q, Mapping) and str(q["id"]) == "sample_m6"), "Assemble a unified 5-table ML feature matrix on h3_res12 with sample_weight.")

        # Level 1: portal/index.html
        l1_targets = [("Data Dictionary (CSV)", p_dir / "docs/DATA_DICTIONARY.csv"), ("Offers & Pricing Matrix", p_dir / "docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md"), ("Publish Playbook", p_dir / "docs/PUBLISH_PLAYBOOK_DATARADE.md"), ("Business Use Cases and SQL", p_dir / "docs" / BUSINESS_SQL_DOC_FILENAME), ("Business SQL Templates (YAML)", p_dir / "docs/datarade_business_sql_templates.yaml"), ("Coverage Map (SVG)", p_dir / "reports/coverage_map_datarade.svg"), *[(sn, p_dir / "assets" / sn) for sn in ASSET_SVG_FILENAMES]]
        l1_links = [f'<a class="pill" href="{html.escape(Path(os.path.relpath(tp, idx_path.parent)).as_posix(), quote=True)}">{html.escape(lbl)}</a>' for lbl, tp in l1_targets if tp.is_file()]
        t_cards = [f'<div class="card"><h3><a href="{html.escape(ts, quote=True)}/index.html">{html.escape(str(territories[ts]["display_name"]))}</a></h3><p class="lead"><code>{html.escape(ts)}</code> &middot; {html.escape(COVERAGE_DISPLAY_LABELS[str(territories[ts]["coverage_completeness"])] if str(territories[ts]["coverage_completeness"]) in COVERAGE_DISPLAY_LABELS else str(territories[ts]["coverage_completeness"]))}</p><p>Routes: <strong>{len(routes_by_terr[ts])}</strong> | Res 12: <strong>{int(territory_metrics[ts]["res12_cells"]):,}</strong> | Res 9: <strong>{int(territory_metrics[ts]["res9_cells"]):,}</strong> | ZSTD: <strong>{float(territory_metrics[ts]["total_zstd_mb"]):.2f} MB</strong></p></div>' for ts in routed_terrs]
        l1_body = f'<h1>Datarade Commercial Data Catalog ({html.escape(catalog_version)})</h1><p class="lead">Release Mode: <strong>{html.escape(release_mode)}</strong> | CRS: <code>OGC:CRS84</code> | Strict INT32/INT64 | 0 PII</p><div class="kpi-grid"><div class="kpi"><div class="kpi-val">{len(scope["routes"])}</div><div class="kpi-lbl">Active Routes</div></div><div class="kpi"><div class="kpi-val">{len(routed_terrs)}</div><div class="kpi-lbl">Scoped Territories</div></div><div class="kpi"><div class="kpi-val">{len(deliverables)}</div><div class="kpi-lbl">Flat Deliverables</div></div><div class="kpi"><div class="kpi-val">OGC:CRS84</div><div class="kpi-lbl">0 PII Compliant</div></div></div><h2>Catalog Documentation & Visual Assets</h2><div class="link-row">{"".join(l1_links)}</div><h2>Territories ({len(routed_terrs)})</h2><div class="card-grid">{"".join(t_cards)}</div>'
        pages.append(self._write_portal_file(idx_path, self._render_html_shell(idx_path, portal_root, "Catalog", [("Catalog", None)], l1_body, catalog_version)))

        # Levels 2..5: Territory -> Category -> SKU -> Deliverable
        for t_slug in routed_terrs:
            t_info, m_info = territories[t_slug], territory_metrics[t_slug]
            t_name, t_page = str(t_info["display_name"]), portal_root / t_slug / "index.html"
            map_svg = p_dir / "assets" / ("05_map_samples.svg" if str(t_info["category"]) == "FREE_SAMPLE" else f"05_map_{t_slug}.svg")
            map_link = f'<div class="link-row"><a class="pill" href="{html.escape(Path(os.path.relpath(map_svg, t_page.parent)).as_posix(), quote=True)}">Territory Coverage Map ({html.escape(map_svg.name)})</a></div>' if map_svg.is_file() else ""
            active_cats = [c for c in _CAT_ORDER if (t_slug, c) in routes_by_tc]
            cat_cards = [f'<div class="card"><span class="badge badge-{c}">{html.escape(_CAT_LABELS[c])}</span><h3><a href="{c}/index.html">{html.escape(_CAT_LABELS[c])}</a></h3><p>Offers: <strong>{len(routes_by_tc[(t_slug, c)])}</strong></p></div>' for c in active_cats]
            t_body = f'<h1>{html.escape(t_name)}</h1><p class="lead">Slug: <code>{html.escape(t_slug)}</code> | Completeness: <strong>{html.escape(COVERAGE_DISPLAY_LABELS[str(t_info["coverage_completeness"])] if str(t_info["coverage_completeness"]) in COVERAGE_DISPLAY_LABELS else str(t_info["coverage_completeness"]))}</strong></p><div class="kpi-grid"><div class="kpi"><div class="kpi-val">{int(m_info["res12_cells"]):,}</div><div class="kpi-lbl">H3 Res 12 Cells</div></div><div class="kpi"><div class="kpi-val">{int(m_info["res9_cells"]):,}</div><div class="kpi-lbl">H3 Res 9 Hexes</div></div><div class="kpi"><div class="kpi-val">{int(m_info["res6_tiles"]):,}</div><div class="kpi-lbl">H3 Res 6 Tiles</div></div><div class="kpi"><div class="kpi-val">{float(m_info["total_zstd_mb"]):.2f} MB</div><div class="kpi-lbl">ZSTD Volume</div></div></div><div class="caveat"><strong>Boundary Caveat:</strong> {html.escape(_QA_MISSING_ADMIN_RE.sub("", str(t_info["bounds_caveat_note"])).strip())}</div>{map_link}<h2>Offer Categories</h2><div class="card-grid">{"".join(cat_cards)}</div>'
            pages.append(self._write_portal_file(t_page, self._render_html_shell(t_page, portal_root, t_name, [("Catalog", idx_path), (t_name, None)], t_body, catalog_version)))

            for cat in active_cats:
                cat_lbl, c_page, c_routes = _CAT_LABELS[cat], portal_root / t_slug / cat / "index.html", routes_by_tc[(t_slug, cat)]
                sku_rows = [f'<tr><td><a href="{html.escape(str(r["sku_id"]), quote=True)}/index.html"><code>{html.escape(str(r["sku_id"]))}</code></a></td><td>{html.escape(str(r["portal_title_template"]))}</td><td><strong>{html.escape(str(r["portal_pricing_hint"]))}</strong></td><td><code>{html.escape(" | ".join(r["required_formats"]))}</code></td></tr>' for r in c_routes]
                c_body = f'<h1>{html.escape(t_name)} — <span class="badge badge-{cat}">{html.escape(cat_lbl)}</span></h1><table><thead><tr><th>SKU</th><th>Commercial Title</th><th>Annual Pricing</th><th>Formats</th></tr></thead><tbody>{"".join(sku_rows)}</tbody></table>'
                pages.append(self._write_portal_file(c_page, self._render_html_shell(c_page, portal_root, f"{t_name} - {cat_lbl}", [("Catalog", idx_path), (t_name, t_page), (cat_lbl, None)], c_body, catalog_version)))

                for r in c_routes:
                    sku_id, s_page = str(r["sku_id"]), portal_root / t_slug / cat / str(r["sku_id"]) / "index.html"
                    stem_groups = delivs_by_tcs[(t_slug, cat, sku_id)] if (t_slug, cat, sku_id) in delivs_by_tcs else {}
                    theme_hrefs: Dict[str, str] = {}
                    for st_k, st_grp in sorted(stem_groups.items()):
                        pq_it = next((x for x in st_grp if str(x["ext"]) in (".parquet", ".geoparquet")), st_grp[0])
                        theme_hrefs.setdefault(str(pq_it["theme_slug"]), f"{st_k}.html")
                    tf_geom = territory_features[t_slug]["geometry"] if (territory_features is not None and t_slug in territory_features and "geometry" in territory_features[t_slug]) else None
                    terr_perim = tf_geom if cat in ("free_sample", "public") else None
                    route_sql = self.build_route_business_sql_bundle(r, deliverables, business_sql_templates, preview_limit=lim_int, theme_hrefs=theme_hrefs, sql_previews=sql_previews, sql_svg_paths=sql_svg_paths, html_page_dir=s_page.parent, territory_country_iso2=str(t_info["country_iso2"]), territory_perimeter=terr_perim)
                    eula_p = p_dir / "legal" / str(r["eula_template"])
                    eula_html = f' | EULA: <a href="{html.escape(Path(os.path.relpath(eula_p, s_page.parent)).as_posix(), quote=True)}">{html.escape(eula_p.name)}</a>' if eula_p.is_file() else ""
                    deliv_rows: List[str] = []
                    for stem, grp in sorted(stem_groups.items()):
                        exts = ", ".join(sorted(str(x["ext"]) for x in grp))
                        pq_item = next((x for x in grp if str(x["ext"]) in (".parquet", ".geoparquet")), grp[0])
                        comp_p = comp_by_target[str(pq_item["rel_path"])] if str(pq_item["rel_path"]) in comp_by_target else None
                        comp_cell = f'<a href="{html.escape(Path(os.path.relpath(comp_p, s_page.parent)).as_posix(), quote=True)}">{html.escape(comp_p.name)}</a>' if (comp_p is not None and comp_p.is_file()) else "N/A"
                        deliv_rows.append(f'<tr><td><a href="{html.escape(stem, quote=True)}.html"><code>{html.escape(stem)}</code></a></td><td><code>{html.escape(exts)}</code></td><td>{comp_cell}</td></tr>')
                        theme_slug = str(pq_item["theme_slug"])
                        d_page, is_r9 = portal_root / t_slug / cat / sku_id / f"{stem}.html", theme_slug == "06_neighborhood_res9"
                        schema_rows = self._build_deliverable_schema_rows(Path(pq_item["path"]), is_r9, columns_cfg, inode_cache)
                        d_comp = f'<div class="link-row"><a class="pill" href="{html.escape(Path(os.path.relpath(comp_p, d_page.parent)).as_posix(), quote=True)}">QA Companion Audit ({html.escape(comp_p.name)})</a></div>' if (comp_p is not None and comp_p.is_file()) else ""
                        if is_r9:
                            thead = "<tr><th>#</th><th>Feature</th><th>SQL Type</th><th>Neighborhood Aggregation (from Res 12)</th><th>License</th></tr>"
                            tbody = "".join(f'<tr><td>{i}</td><td><code>{html.escape(c)}</code></td><td><code>{html.escape(st)}</code></td><td><code class="agg">{html.escape(ag)}</code></td><td>{html.escape(lc)}</td></tr>' for i, c, st, ag, lc in schema_rows)
                        else:
                            thead = "<tr><th>#</th><th>Feature</th><th>SQL Type</th><th>License</th></tr>"
                            tbody = "".join(f"<tr><td>{i}</td><td><code>{html.escape(c)}</code></td><td><code>{html.escape(st)}</code></td><td>{html.escape(lc)}</td></tr>" for i, c, st, lc in schema_rows)
                        res_lbl = "H3 Res 9 (Neighborhood Rollup)" if is_r9 else ("H3 Res 9 / 10 / 11 (Elected Urban Poles Reference)" if theme_slug == "04_urban_poles_ref" else "H3 Res 12 (Tabular Parquet)")
                        indexed_mq = [(mi, mq) for mi, mq in enumerate(route_sql["multi_table"], start=1)]
                        direct_rel_qs = [(mi, mq) for mi, mq in indexed_mq if theme_slug in mq["required_tables"]]
                        sample_t = str(r["sample_territory_slug"]).strip()
                        m6_href = ("index.html#sql-sample_m6" if cat == "free_sample" else (Path(os.path.relpath(portal_root / sample_t / "free_sample" / "FREE_SAMPLE" / "index.html", d_page.parent)).as_posix() + "#sql-sample_m6" if sample_t in routes_by_terr else ""))
                        if not direct_rel_qs and theme_slug == "04_urban_poles_ref" and m6_href:
                            rel_sql_html = f'<h2>Related Multi-Table Business SQL (1)</h2><ul class="rel-sql-list"><li><a class="tbl-link" href="{html.escape(m6_href, quote=True)}"><code>M6. sample_m6</code></a> — {html.escape(m6_q.replace("`", ""))}</li></ul>'
                        else:
                            rel_qs = direct_rel_qs or indexed_mq
                            rel_items = "".join(f'<li><a class="tbl-link" href="index.html#sql-{html.escape(str(mq["id"]), quote=True)}"><code>M{mi}. {html.escape(str(mq["id"]))}</code></a> — {html.escape(str(mq["question"]).replace("`", ""))}</li>' for mi, mq in rel_qs)
                            rel_sql_html = f'<h2>Related Multi-Table Business SQL ({len(rel_qs)})</h2><ul class="rel-sql-list">{rel_items}</ul>' if rel_qs else ""
                        d_body = f'<h1><code>{html.escape(stem)}</code></h1><p class="lead">SKU: <strong>{html.escape(sku_id)}</strong> | Formats: <code>{html.escape(exts)}</code> | Resolution: <strong>{res_lbl}</strong></p>{d_comp}<h2>Schema &amp; Feature Lineage ({len(schema_rows)} Columns)</h2><table><thead>{thead}</thead><tbody>{tbody}</tbody></table>{rel_sql_html}{route_sql["tables_html"][theme_slug]}'
                        pages.append(self._write_portal_file(d_page, self._render_html_shell(d_page, portal_root, stem, [("Catalog", idx_path), (t_name, t_page), (cat_lbl, c_page), (sku_id, s_page), (stem, None)], d_body, catalog_version)))
                    priv_extra = ""
                    if cat == "private":
                        if not route_sql["multi_table_html"]:
                            hero_links = [f'<a class="tbl-link" href="{html.escape(theme_hrefs[th], quote=True)}"><code>{html.escape(th)}</code></a>' for th, qs in route_sql["tables"].items() if qs and th in theme_hrefs]
                            if hero_links:
                                priv_extra += f'<div class="caveat"><strong>Hero Single-Table Business SQL:</strong> View the executable DuckDB query and Top-{lim_int} preview on {", ".join(hero_links)}.</div>'
                        s_links = [f'<a class="pill" href="{html.escape(Path(os.path.relpath(portal_root / st_s / "free_sample" / "FREE_SAMPLE" / "index.html", s_page.parent)).as_posix(), quote=True)}">{html.escape(s_lbl)}</a>' for st_s, s_lbl in (("sample_brussels_uccle", "Free Sample: Brussels Uccle (12 SVGs)"), ("sample_arlon_lux_border", "Free Sample: Arlon-Luxembourg Border (12 SVGs)")) if st_s in routes_by_terr]
                        if s_links:
                            priv_extra += f'<div class="caveat"><strong>Explore 24 Spatial Preview SVG Minimaps:</strong> Full 12-query topographic map suites (6 primary + 6 quick alternatives) are published on our free sample offers.</div><div class="link-row">{"".join(s_links)}</div>'
                    s_body = f'<h1>{html.escape(str(r["portal_title_template"]))}</h1><p class="lead">Route: <code>{html.escape(str(r["route_id"]))}</code> | Mode: <span class="badge badge-{cat}">{html.escape(str(r["exposure_mode"]))}</span> | Pricing: <strong>{html.escape(str(r["portal_pricing_hint"]))}</strong> | Formats: <code>{html.escape(" | ".join(r["required_formats"]))}</code>{eula_html}</p><h2>Deliverables ({len(stem_groups)})</h2><table><thead><tr><th>Deliverable</th><th>Formats</th><th>QA Companion (.txt)</th></tr></thead><tbody>{"".join(deliv_rows)}</tbody></table>{route_sql["multi_table_html"]}{priv_extra}'
                    pages.append(self._write_portal_file(s_page, self._render_html_shell(s_page, portal_root, f"{sku_id} - {t_name}", [("Catalog", idx_path), (t_name, t_page), (cat_lbl, c_page), (sku_id, None)], s_body, catalog_version)))
        return {"portal_root": portal_root, "index_path": idx_path, "css_path": css_path, "js_path": js_path, "pages": pages, "pages_count": len(pages)}
