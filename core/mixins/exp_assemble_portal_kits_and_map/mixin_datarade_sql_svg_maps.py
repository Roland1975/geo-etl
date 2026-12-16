# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_svg_maps.py

import html, logging, math, os, re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET
import h3, pyproj
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from core.engine import get_duckdb_connection
from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_sql_basemap import MINIMAP_VIEWPORT
from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import BANNED_VIOLET_HEX_CODES

logger = logging.getLogger(__name__)

BUSINESS_SQL_DIRNAME: str = "business_sql"
BUSINESS_SQL_ASSETS_SUBDIR: str = "assets"
MINIMAP_SVG_MAX_BYTES: int = 150_000

_FF: str = "DejaVu Sans, Arial, sans-serif"
_SAPPHIRE_DARK, _SAPPHIRE_MID, _TEAL_CORE = "#1E40AF", "#2563EB", "#0F766E"
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_READ_PARQUET_PATH_RE = re.compile(r"read_parquet\s*\(\s*'([^']+)'\s*\)", re.IGNORECASE)
_MEM_LIMIT_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\s*(?:MB|GB|M|G)$", re.IGNORECASE)
_RAW_H3_TOKEN_RE = re.compile(r"\b\d{10,}\b|\b8[0-9a-f]{14}\b", re.IGNORECASE)
_BAD_LABEL_VALS = frozenset({"", "UNSPECIFIED", "UNNAMED_STREET", "UNKNOWN", "NULL", "NONE"})
_FALLBACK_CAT_COLS: Tuple[str, ...] = ("region_scope", "region_name", "admin_province_name", "province_name", "road_class", "pole_stratum_slug", "pole_level_id", "qa_status_code", "language_zone")
_NON_METRIC_COLS = frozenset({"h3_res12", "h3_res12_hex", "h3_res9", "h3_res9_hex", "h3_res8", "rep_h3_res12", "lat", "lon", "pole_lat", "pole_lon", "centroid_lat", "centroid_lon", "pole_id", "pole_elected_h3", "pole_elected_h3_res", "pole_target_res11", "pole_target_res9", "pole_target_res8", "country_iso2", "country_iso2_dominant", "municipality_name", "street_name", "postcode", "region_scope", "region_name", "admin_province_name", "province_name", "language_zone", "qa_status_code", "road_class", "pole_level_id", "pole_stratum_slug"})


class DataradeSqlSvgMapsMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Executes deduplicated DuckDB SQL previews and renders 33 Option A 800x450 SVG minimaps."""

    def execute_business_sql_previews(
        self: Any, portal_dir: Path, bundles: Sequence[Mapping[str, Any]], memory_limit: str = "4GB", threads: int = 4,
    ) -> Dict[Tuple[str, str], Dict[str, Any]]:
        """1. Executes deduplicated business SQL previews in a single offline DuckDB session (load_spatial=False) and projects Top-N markers."""
        p_dir, mem_clean = Path(portal_dir).resolve(), str(memory_limit).strip()
        if not p_dir.is_dir():
            raise FileNotFoundError(f"[REG-EXP-03] Missing Datarade portal directory for SQL previews: {p_dir.as_posix()}")
        if not _MEM_LIMIT_RE.fullmatch(mem_clean) or isinstance(threads, bool) or int(threads) < 1:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid DuckDB preview limits: memory_limit={memory_limit!r}, threads={threads!r}.")
        transformer = pyproj.Transformer.from_crs("OGC:CRS84", str(self.config["global.metric_crs"]).strip().strip('"').strip("'"), always_xy=True)

        plan_items: List[Tuple[str, str, str, str, str, bool]] = []
        for bdl in bundles:
            r_id = str(bdl["route_id"])
            for q_item in [*bdl["multi_table"], *(sq for qs in bdl["tables"].values() for sq in qs)]:
                base_id, m_col = str(q_item["id"]), (str(q_item["metric_col"]).strip() if ("metric_col" in q_item and q_item["metric_col"] is not None) else "")
                m_unit = str(q_item["metric_unit"]).strip() if ("metric_unit" in q_item and q_item["metric_unit"] is not None) else ""
                alt_sql = str(q_item["quick_alternative_sql"]).strip() if ("quick_alternative_sql" in q_item and q_item["quick_alternative_sql"]) else ""
                for qid, sql_q, mc in [(base_id, str(q_item["sql"]).strip(), m_col), *([(f"{base_id}_alt", alt_sql, "")] if alt_sql else [])]:
                    paths = _READ_PARQUET_PATH_RE.findall(sql_q)
                    if not paths: raise ValueError(f"[REG-EXP-03] Missing read_parquet() target in SQL '{qid}' for route '{r_id}'.")
                    if any(rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/") for rp in paths):
                        raise ValueError(f"[REG-EXP-03] Unconfined read_parquet path in SQL '{qid}' for route '{r_id}'.")
                    plan_items.append((r_id, qid, sql_q, mc, m_unit, all((bool(list(p_dir.glob(rp))) if "*" in rp else (p_dir / rp).is_file()) for rp in paths)))

        results: Dict[Tuple[str, str], Dict[str, Any]] = {}
        sql_cache: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        escaped_root = p_dir.as_posix().replace("'", "''")
        with get_duckdb_connection({"engine.mode": "memory"}, context_id="exp_stage30_business_sql_previews", load_spatial=False) as conn:
            conn.execute(f"SET memory_limit='{mem_clean}'; SET threads={int(threads)}; SET file_search_path='{escaped_root}';")
            for r_id, qid, sql_q, m_col, m_unit, all_exist in plan_items:
                if not all_exist:
                    results[(r_id, qid)] = {"columns": [], "rows": [], "points": [], "spatial_mode": "footprint", "skipped_missing_files": True}
                    continue
                cache_k = (sql_q, m_col, m_unit)
                if cache_k not in sql_cache:
                    try:
                        cur = conn.execute(sql_q)
                        cols, rows = [str(d[0]) for d in (cur.description or [])], [tuple(round(v, 5) if isinstance(v, float) and math.isfinite(v) else v for v in r) for r in cur.fetchall()]
                    except Exception as exc:
                        logger.error("[REG-EXP-03] [GLOBAL-ARC-27] DuckDB preview failed for '%s': %s", qid, exc)
                        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-27] DuckDB preview failed for '{qid}': {exc}") from exc
                    pts, smode = self._extract_preview_spatial_points(cols, rows, transformer, metric_col=(m_col or None), metric_unit=m_unit)
                    sql_cache[cache_k] = {"columns": cols, "rows": rows, "points": pts, "spatial_mode": smode, "skipped_missing_files": False}
                results[(r_id, qid)] = sql_cache[cache_k]
        return results

    def _extract_preview_spatial_points(
        self: Any, columns: Sequence[str], rows: Sequence[Sequence[Any]], transformer: Any,
        metric_col: Optional[str] = None, metric_unit: str = "",
    ) -> Tuple[List[Dict[str, Any]], str]:
        """2. Extracts and projects (lat, lon, kind) markers and builds human-readable labels (Street — Municipality (CC) · Metric, 0 raw H3)."""
        points: List[Dict[str, Any]] = []
        col_names = [str(c) for c in columns]
        cat_cols = (*_FALLBACK_CAT_COLS, *(c for c in col_names if c not in _FALLBACK_CAT_COLS and c.endswith(("tier", "band", "segment"))))
        for row in rows:
            rec, lat_v, lon_v, kind = dict(zip(col_names, row)), None, None, ""
            for mode_tag, ka, kb, mk in (
                ("h3", "h3_res12", "", "direct"), ("h3", "h3_res9_hex", "", "direct"), ("ll", "pole_lat", "pole_lon", "direct"),
                ("ll", "centroid_lat", "centroid_lon", "centroid"), ("h3", "rep_h3_res12", "", "centroid"),
                ("h3", "h3_res9", "", "direct"), ("ll", "lat", "lon", "direct"),
            ):
                if mode_tag == "h3":
                    raw_h = rec[ka] if ka in rec else None
                    if raw_h is None or isinstance(raw_h, bool):
                        continue
                    cell_s = h3.int_to_str(raw_h) if isinstance(raw_h, int) and raw_h > 0 else (h3.int_to_str(int(raw_h.strip())) if isinstance(raw_h, str) and raw_h.strip().isdigit() and int(raw_h.strip()) > 0 else (raw_h.strip() if isinstance(raw_h, str) else ""))
                    if cell_s and h3.is_valid_cell(cell_s):
                        lat_v, lon_v = h3.cell_to_latlng(cell_s)
                        kind = mk
                        break
                elif ka in rec and kb in rec and rec[ka] is not None and rec[kb] is not None and not isinstance(rec[ka], bool) and not isinstance(rec[kb], bool):
                    lat_v, lon_v, kind = float(rec[ka]), float(rec[kb]), mk
                    break
            if lat_v is None or lon_v is None:
                continue
            f_lat, f_lon = float(lat_v), float(lon_v)
            if not (math.isfinite(f_lat) and math.isfinite(f_lon)) or not (-90.0 <= f_lat <= 90.0 and -180.0 <= f_lon <= 180.0) or (f_lat == 0.0 and f_lon == 0.0):
                continue
            mx, my = transformer.transform(f_lon, f_lat)
            rk = len(points) + 1
            st_r = str(rec["street_name"]).strip() if ("street_name" in rec and rec["street_name"] is not None) else ""
            mu_r = str(rec["municipality_name"]).strip() if ("municipality_name" in rec and rec["municipality_name"] is not None) else ""
            cc_k = "country_iso2" if ("country_iso2" in rec and rec["country_iso2"] is not None) else ("country_iso2_dominant" if ("country_iso2_dominant" in rec and rec["country_iso2_dominant"] is not None) else "")
            cc_r = str(rec[cc_k]).strip() if cc_k else ""
            st = "" if (st_r.upper() in _BAD_LABEL_VALS or _RAW_H3_TOKEN_RE.search(st_r)) else st_r
            mu = "" if (mu_r.upper() in _BAD_LABEL_VALS or _RAW_H3_TOKEN_RE.search(mu_r)) else (mu_r.split(" - ", 1)[0].strip() if " - " in mu_r else mu_r)
            cc = "" if (cc_r.upper() in _BAD_LABEL_VALS or _RAW_H3_TOKEN_RE.search(cc_r)) else cc_r
            base_loc = f"{st} — {mu}" if (st and mu) else (st or mu or next((str(rec[c]).strip() for c in cat_cols if c in rec and rec[c] is not None and str(rec[c]).strip().upper() not in _BAD_LABEL_VALS and not _RAW_H3_TOKEN_RE.search(str(rec[c]).strip())), ""))
            cc_sfx, base_loc = (f" ({cc})" if (base_loc and cc and base_loc.upper() != cc.upper()) else ""), (base_loc or cc or f"Location #{rk}")
            m_str = ""
            m_cands = ([metric_col] if (metric_col and metric_col in rec) else []) + [c for c in col_names if c != metric_col and c not in _NON_METRIC_COLS and not c.startswith(("h3_", "rep_h3_")) and not c.endswith(("_lat", "_lon", "_hex"))]
            for c in m_cands:
                val = rec[c]
                if val is not None and not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val)) and abs(float(val)) < 1e9:
                    fv = float(val)
                    m_fmt = f"{int(round(fv)):,}" if (isinstance(val, int) or abs(fv - round(fv)) < 1e-6) else f"{fv:.2f}"
                    m_str = f"{m_fmt} {metric_unit.strip()}" if metric_unit and metric_unit.strip() else m_fmt
                    break
            tail = f"{cc_sfx}{' · ' + m_str if m_str else ''}"
            lbl = (f"{base_loc[:max(4, 40 - len(tail) - 1)].rstrip(' —-')}…{tail}" if len(base_loc) + len(tail) > 40 else f"{base_loc}{tail}")
            points.append({"rank": rk, "lat": f_lat, "lon": f_lon, "mx": float(mx), "my": float(my), "kind": kind, "label": (f"Location #{rk}" if _RAW_H3_TOKEN_RE.search(lbl) else lbl)})
        kinds = {str(p["kind"]) for p in points}
        return points, ("footprint" if not kinds else ("mixed" if len(kinds) > 1 else next(iter(kinds))))

    def _render_single_sql_minimap_svg(
        self: Any, bundle: Mapping[str, Any], query_item: Mapping[str, Any],
        preview: Mapping[str, Any], map_geom: Mapping[str, Any], catalog_version: str,
    ) -> Tuple[str, int]:
        """3. Renders a static 800x450 light-mode topographic B2B SQL preview minimap SVG (strict clipPath x=16..512, repulsion >=22px, 0 raw H3)."""
        r_id, sku_id, t_slug = str(bundle["route_id"]), str(bundle["sku_id"]), str(bundle["territory_slug"])
        qid, q_txt = str(query_item["id"]), str(query_item["question"]).strip()
        points, smode, vp = (list(preview["points"]) if "points" in preview else []), (str(preview["spatial_mode"]) if "spatial_mode" in preview else "footprint"), MINIMAP_VIEWPORT

        cache = map_geom["_terr_union_cache"] if "_terr_union_cache" in map_geom else {}
        if t_slug in cache:
            terr_rings, terr_bounds = cache[t_slug]["rings"], cache[t_slug]["bounds"]
        else:
            raw_hex, slug_r6 = map_geom["raw_hex_xy"], map_geom["slug_r6"]
            t_h6 = [h for h in (slug_r6[t_slug] if t_slug in slug_r6 else []) if h in raw_hex]
            merged = unary_union([Polygon(raw_hex[h]) for h in t_h6]) if t_h6 else None
            m_geoms = list(merged.geoms) if (merged is not None and hasattr(merged, "geoms")) else ([merged] if merged is not None else [])
            terr_rings = [[(float(x), float(y)) for x, y in g.exterior.coords] for g in m_geoms if hasattr(g, "exterior") and len(g.exterior.coords) >= 3]
            rxs, rys = [pt[0] for rg in terr_rings for pt in rg], [pt[1] for rg in terr_rings for pt in rg]
            terr_bounds = (min(rxs), max(rxs), min(rys), max(rys)) if (rxs and rys) else None

        fb_raw = map_geom["bounds"]
        bounds = self.compute_sql_minimap_viewport_bounds(points, terr_bounds, (float(fb_raw[0]), float(fb_raw[1]), float(fb_raw[2]), float(fb_raw[3])), vp)
        min_x, max_x, min_y, max_y = bounds
        sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        sc = min(vp[2] / sx, vp[3] / sy)
        ox, oy = vp[0] + (vp[2] - sx * sc) * 0.5, vp[1] + (vp[3] - sy * sc) * 0.5
        cbox = box(min_x - sx * 0.015, min_y - sy * 0.015, max_x + sx * 0.015, max_y + sy * 0.015)

        lot_paths_l: List[str] = []
        for rg in terr_rings:
            pg = Polygon(rg) if len(rg) >= 3 else Polygon()
            pg = pg if pg.is_valid else pg.buffer(0)
            if not pg.is_empty and pg.intersects(cbox):
                cg = pg.intersection(cbox)
                for part in (list(cg.geoms) if hasattr(cg, "geoms") else [cg]):
                    if isinstance(part, Polygon) and not part.is_empty:
                        sp = part.simplify(max(10.0, 1.8 / max(sc, 1e-9)), preserve_topology=True)
                        raw_p = [(round(ox + (x - min_x) * sc), round(oy + (max_y - y) * sc)) for x, y in (sp.exterior.coords if isinstance(sp, Polygon) and not sp.is_empty else ())]
                        pts = [pt for i, pt in enumerate(raw_p[:-1] if len(raw_p) > 1 and raw_p[-1] == raw_p[0] else raw_p) if i == 0 or pt != raw_p[i - 1]]
                        if len(pts) >= 3: lot_paths_l.append(f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{px} {py}" for px, py in pts[1:]) + 'Z"/>')

        repelled = self.repel_sql_minimap_markers([{**p, "px": ox + (float(p["mx"]) - min_x) * sc, "py": oy + (max_y - float(p["my"])) * sc} for p in points], vp)
        bm_cache = map_geom["_terr_basemap_cache"] if "_terr_basemap_cache" in map_geom else {}
        bm_key = f"__local__{r_id}__{qid}" if f"__local__{r_id}__{qid}" in bm_cache else t_slug
        underlay_svg, overlay_svg = self.render_clipped_topographic_basemap(bm_cache[bm_key] if bm_key in bm_cache else {}, map_geom["country_rings_xy"], map_geom["cities"], vp, bounds, [(float(m["px"]), float(m["py"]), float(m["r"])) for m in repelled], t_slug)

        markers: List[str] = []
        for m in repelled:
            px_s, py_s, ox_s, oy_s, r_px, rk = float(m["px"]), float(m["py"]), float(m["orig_px"]), float(m["orig_py"]), float(m["r"]), int(m["rank"])
            dot = f'<circle cx="{ox_s:.1f}" cy="{oy_s:.1f}" r="2.2" fill="#0F172A"/>' if all(math.hypot(ox_s - float(o["px"]), oy_s - float(o["py"])) >= float(o["r"]) + 6.0 for o in repelled) else ""
            ldr = (f'<line x1="{ox_s:.1f}" y1="{oy_s:.1f}" x2="{px_s:.1f}" y2="{py_s:.1f}" stroke="#475569" stroke-width="1" stroke-dasharray="2,2"/>{dot}' if math.hypot(px_s - ox_s, py_s - oy_s) > r_px + 6.0 else "")
            glyph = (f'<circle cx="{px_s:.1f}" cy="{py_s:.1f}" r="{r_px:.1f}" fill="{_SAPPHIRE_DARK}" fill-opacity="0.92" stroke="#FFFFFF" stroke-width="1.8"/>' if m["kind"] == "direct" else f'<circle cx="{px_s:.1f}" cy="{py_s:.1f}" r="{r_px + 2.4:.1f}" fill="{_TEAL_CORE}" fill-opacity="0.16" stroke="{_TEAL_CORE}" stroke-width="1.3" stroke-dasharray="3,2"/><circle cx="{px_s:.1f}" cy="{py_s:.1f}" r="{r_px:.1f}" fill="{_TEAL_CORE}" fill-opacity="0.92" stroke="#FFFFFF" stroke-width="1.6"/>')
            markers.append(f'<g data-marker-kind="{html.escape(str(m["kind"]))}" data-rank="{rk}">{ldr}{glyph}<text x="{px_s:.1f}" y="{py_s:.1f}" text-anchor="middle" dominant-baseline="central" font-family="{_FF}" font-size="{"9.5" if r_px >= 10.0 else "8.5"}" font-weight="700" fill="#FFFFFF" stroke="none">{rk}</text></g>')

        clip_id, q_short = f"clip-mm-{r_id}-{qid}", (q_txt if len(q_txt) <= 84 else (q_txt[:81] + "..."))
        top_loc = [f'<text x="538" y="{214 + i * 15}" font-family="{_FF}" font-size="9" fill="#334155">{i + 1}. {html.escape(str(p["label"]))}</text>' for i, p in enumerate(points[:6])] or [f'<text x="538" y="214" font-family="{_FF}" font-size="9" fill="#64748B">Footprint-only preview (0 pts)</text>']
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450" width="800" height="450">',
            f'<defs><clipPath id="{html.escape(clip_id)}"><rect x="16" y="62" width="496" height="344" rx="8"/></clipPath></defs>',
            f'<rect width="800" height="450" fill="#F8FAFC"/><rect x="0" y="0" width="800" height="8" fill="{_SAPPHIRE_DARK}"/>',
            f'<text x="16" y="30" font-family="{_FF}" font-size="14" font-weight="700" fill="#0F172A">{html.escape(r_id)} | {html.escape(qid)}</text>',
            f'<text x="16" y="49" font-family="{_FF}" font-size="11" fill="#334155">{html.escape(q_short)}</text>',
            f'<g clip-path="url(#{html.escape(clip_id)})"><rect x="16" y="62" width="496" height="344" fill="#E0F2FE"/>{underlay_svg}<g class="territory-footprint" fill="{_SAPPHIRE_MID}" fill-opacity="0.16" stroke="{_SAPPHIRE_DARK}" stroke-width="1.5">{"".join(lot_paths_l)}</g>{overlay_svg}<g class="sql-preview-markers">{"".join(markers)}</g></g>',
            '<rect x="16" y="62" width="496" height="344" rx="8" fill="none" stroke="#CBD5E1" stroke-width="1.2"/><rect x="526" y="62" width="258" height="344" rx="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.2"/>',
            f'<text x="538" y="84" font-family="{_FF}" font-size="11.5" font-weight="700" fill="#0F172A">SQL Spatial Preview</text><text x="538" y="102" font-family="{_FF}" font-size="10" fill="#475569">SKU: {html.escape(sku_id)}</text><text x="538" y="117" font-family="{_FF}" font-size="10" fill="#475569">Territory: {html.escape(t_slug[:28])}</text><text x="538" y="132" font-family="{_FF}" font-size="10" fill="#475569">Query ID: {html.escape(qid)}</text>',
            f'<rect x="538" y="142" width="234" height="42" rx="6" fill="#F8FAFC" stroke="#CBD5E1"/><text x="546" y="158" font-family="{_FF}" font-size="10" font-weight="700" fill="{_SAPPHIRE_DARK}">Mapped Points: {len(points)}</text><text x="546" y="174" font-family="{_FF}" font-size="10" fill="#334155">Mode: {html.escape(smode)}</text>',
            f'<text x="538" y="199" font-family="{_FF}" font-size="10.5" font-weight="700" fill="#0F172A">Top Preview Locations</text>', *top_loc,
            f'<rect x="538" y="308" width="234" height="88" rx="6" fill="#F8FAFC" stroke="#E2E8F0"/><text x="546" y="324" font-family="{_FF}" font-size="10" font-weight="700" fill="#0F172A">Topographic Legend</text>',
            (f'<circle cx="554" cy="346" r="5.5" fill="{_SAPPHIRE_DARK}" stroke="#FFFFFF" stroke-width="1.2"/><text x="566" y="349" font-family="{_FF}" font-size="9.5" fill="#334155">Direct Ranked Location (1..10)</text>' if smode == "direct" else (f'<circle cx="554" cy="346" r="7.0" fill="{_TEAL_CORE}" fill-opacity="0.16" stroke="{_TEAL_CORE}" stroke-width="1.2" stroke-dasharray="3,2"/><circle cx="554" cy="346" r="5.0" fill="{_TEAL_CORE}" stroke="#FFFFFF" stroke-width="1.2"/><text x="566" y="349" font-family="{_FF}" font-size="9.5" fill="#334155">Representative Centroid (1..10)</text>' if smode == "centroid" else (f'<circle cx="554" cy="340" r="5.5" fill="{_SAPPHIRE_DARK}" stroke="#FFFFFF" stroke-width="1.2"/><text x="566" y="343" font-family="{_FF}" font-size="9.5" fill="#334155">Direct Ranked Location (1..10)</text><circle cx="554" cy="357" r="6.5" fill="{_TEAL_CORE}" fill-opacity="0.16" stroke="{_TEAL_CORE}" stroke-width="1.1" stroke-dasharray="3,2"/><circle cx="554" cy="357" r="4.8" fill="{_TEAL_CORE}" stroke="#FFFFFF" stroke-width="1.1"/><text x="566" y="360" font-family="{_FF}" font-size="9.5" fill="#334155">Representative Centroid (1..10)</text>' if smode == "mixed" else f'<text x="548" y="349" font-family="{_FF}" font-size="9.5" fill="#64748B">Footprint Preview (0 points)</text>'))),
            f'<rect x="548" y="369" width="12" height="8" rx="2" fill="#DCFCE7" stroke="#86EFAC" stroke-width="0.8"/><text x="566" y="376" font-family="{_FF}" font-size="9.5" fill="#334155">Parks/Forests</text><line x1="646" y1="373" x2="660" y2="373" stroke="#475569" stroke-width="1.6" stroke-dasharray="4,2"/><text x="666" y="376" font-family="{_FF}" font-size="9.5" fill="#334155">Borders</text>',
            f'<rect x="548" y="382" width="12" height="8" rx="2" fill="{_SAPPHIRE_MID}" fill-opacity="0.18" stroke="{_SAPPHIRE_DARK}" stroke-width="1.1"/><text x="566" y="389" font-family="{_FF}" font-size="9.5" fill="#334155">Territory</text><line x1="646" y1="386" x2="660" y2="386" stroke="#CBD5E1" stroke-width="1.5"/><text x="666" y="389" font-family="{_FF}" font-size="9.5" fill="#334155">Roads</text>',
            f'<text x="16" y="432" font-family="{_FF}" font-size="10" fill="#475569">OGC:CRS84 | Static Option A SQL Topographic Map (0 Overlap)</text><text x="784" y="432" text-anchor="end" font-family="{_FF}" font-size="10" font-weight="600" fill="#0F172A">Datarade | {html.escape(catalog_version)}</text>',
            "</svg>",
        ]) + "\n"

        try:
            root = ET.fromstring(svg_text)
        except ET.ParseError as exc:
            raise ValueError(f"[REG-EXP-03] Invalid XML in SQL minimap SVG '{r_id}_{qid}.svg': {exc}") from exc
        if (root.attrib["viewBox"] if "viewBox" in root.attrib else None) != "0 0 800 450" or (root.attrib["width"] if "width" in root.attrib else None) != "800" or (root.attrib["height"] if "height" in root.attrib else None) != "450":
            raise ValueError(f"[REG-EXP-03] SQL minimap SVG '{r_id}_{qid}.svg' must declare 800x450 canvas.")
        if "paint-order" in svg_text.lower() or _BANNED_CRS_RE.search(svg_text) or any(hx.upper() in svg_text.upper() for hx in BANNED_VIOLET_HEX_CODES):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation (paint-order/CRS/violet) in SQL minimap '{r_id}_{qid}.svg'.")
        texts = [el for el in root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip()]
        if len(texts) < 4 or any(not (str(el.attrib["font-family"]).strip() if "font-family" in el.attrib else "") for el in texts):
            raise ValueError(f"[REG-EXP-03] SQL minimap SVG '{r_id}_{qid}.svg' missing >=4 <text> or explicit font-family.")
        if any(_RAW_H3_TOKEN_RE.search("".join(el.itertext())) for el in texts):
            raise ValueError(f"[REG-EXP-03] Raw H3 integer/hex leaked into SVG text of '{r_id}_{qid}.svg'.")
        size_bytes = len(svg_text.encode("utf-8"))
        if size_bytes >= MINIMAP_SVG_MAX_BYTES:
            raise ValueError(f"[REG-EXP-03] SQL minimap SVG '{r_id}_{qid}.svg' exceeds {MINIMAP_SVG_MAX_BYTES} B ({size_bytes} B).")
        return svg_text, size_bytes

    def render_datarade_sql_minimap_svgs(
        self: Any, portal_dir: Path, bundles: Sequence[Mapping[str, Any]],
        previews: Mapping[Tuple[str, str], Mapping[str, Any]], map_geom: Mapping[str, Any], catalog_version: str,
        overture_divisions_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """4. Precomputes per-territory H3 unions & viewport-union Overture v3 topographic basemaps once and writes 33 Option A SVG minimaps (FREE_SAMPLE + PRO_FULL)."""
        svg_bundles = [b for b in bundles if (bool(b["generate_svg"]) if "generate_svg" in b else str(b["sku_id"]) in ("FREE_SAMPLE", "PRO_FULL"))]
        svg_q_specs: List[Tuple[Mapping[str, Any], Dict[str, Any]]] = []
        for bdl in svg_bundles:
            for q in [*bdl["multi_table"], *(sq for qs in bdl["tables"].values() for sq in qs)]:
                svg_q_specs.append((bdl, dict(q)))
                if "quick_alternative_sql" in q and str(q["quick_alternative_sql"]).strip():
                    svg_q_specs.append((bdl, {"id": f"{q['id']}_alt", "question": str(q["quick_alternative_question"]).strip()}))
        raw_hex, slug_r6 = map_geom["raw_hex_xy"], map_geom["slug_r6"]
        terr_union_cache: Dict[str, Dict[str, Any]] = {}
        for t_slug in dict.fromkeys(str(b["territory_slug"]) for b in svg_bundles):
            t_h6 = [h for h in (slug_r6[t_slug] if t_slug in slug_r6 else []) if h in raw_hex]
            merged = unary_union([Polygon(raw_hex[h]) for h in t_h6]) if t_h6 else None
            m_geoms = list(merged.geoms) if (merged is not None and hasattr(merged, "geoms")) else ([merged] if merged is not None else [])
            rings = [[(float(x), float(y)) for x, y in g.exterior.coords] for g in m_geoms if hasattr(g, "exterior") and len(g.exterior.coords) >= 3]
            rxs, rys = [pt[0] for rg in rings for pt in rg], [pt[1] for rg in rings for pt in rg]
            t_b = (min(rxs), max(rxs), min(rys), max(rys)) if (rxs and rys) else None
            pxs = [float(p["mx"]) for b, q in svg_q_specs if str(b["territory_slug"]) == t_slug for p in (previews[(str(b["route_id"]), str(q["id"]))]["points"] if (str(b["route_id"]), str(q["id"])) in previews else ())]
            pys = [float(p["my"]) for b, q in svg_q_specs if str(b["territory_slug"]) == t_slug for p in (previews[(str(b["route_id"]), str(q["id"]))]["points"] if (str(b["route_id"]), str(q["id"])) in previews else ())]
            all_x, all_y = ([t_b[0], t_b[1]] if t_b else []) + pxs, ([t_b[2], t_b[3]] if t_b else []) + pys
            bm_b = (min(all_x), max(all_x), min(all_y), max(all_y)) if (all_x and all_y) else t_b
            terr_union_cache[t_slug] = {"rings": rings, "bounds": t_b, "basemap_bounds": bm_b}

        fb_b = (float(map_geom["bounds"][0]), float(map_geom["bounds"][1]), float(map_geom["bounds"][2]), float(map_geom["bounds"][3]))
        local_bm_reqs: Dict[str, Dict[str, Any]] = {}
        for bdl, q_item in svg_q_specs:
            r_id, t_slug, qid = str(bdl["route_id"]), str(bdl["territory_slug"]), str(q_item["id"])
            t_b = terr_union_cache[t_slug]["bounds"] if t_slug in terr_union_cache else None
            t_span = max(float(t_b[1]) - float(t_b[0]), float(t_b[3]) - float(t_b[2])) if t_b is not None else max(fb_b[1] - fb_b[0], fb_b[3] - fb_b[2])
            pts = list(previews[(r_id, qid)]["points"]) if (r_id, qid) in previews else []
            vp_b = self.compute_sql_minimap_viewport_bounds(pts, t_b, fb_b, MINIMAP_VIEWPORT)
            if t_slug in terr_union_cache:
                bm_cur = terr_union_cache[t_slug]["basemap_bounds"]
                terr_union_cache[t_slug]["basemap_bounds"] = vp_b if bm_cur is None else (min(bm_cur[0], vp_b[0]), max(bm_cur[1], vp_b[1]), min(bm_cur[2], vp_b[2]), max(bm_cur[3], vp_b[3]))
            if pts and max(vp_b[1] - vp_b[0], vp_b[3] - vp_b[2]) < max(25_000.0, 0.45 * t_span):
                local_bm_reqs[f"__local__{r_id}__{qid}"] = {"bounds": vp_b, "basemap_bounds": vp_b}
        metric_crs = str(self.config["global.metric_crs"]).strip().strip('"').strip("'")
        terr_basemap_cache = self.extract_territory_sql_basemaps(overture_divisions_dir, {**terr_union_cache, **local_bm_reqs}, metric_crs)
        enriched_geom = {**map_geom, "_terr_union_cache": terr_union_cache, "_terr_basemap_cache": terr_basemap_cache}
        assets_dir = Path(portal_dir) / "docs" / BUSINESS_SQL_DIRNAME / BUSINESS_SQL_ASSETS_SUBDIR
        assets_dir.mkdir(parents=True, exist_ok=True)
        for stale_svg in assets_dir.glob("*.svg"): stale_svg.unlink()

        svg_paths: Dict[Tuple[str, str], Path] = {}
        total_bytes = 0
        for bdl, q_item in svg_q_specs:
            r_id, qid = str(bdl["route_id"]), str(q_item["id"])
            prev = previews[(r_id, qid)] if (r_id, qid) in previews else {"columns": [], "rows": [], "points": [], "spatial_mode": "footprint", "skipped_missing_files": True}
            svg_txt, size_b = self._render_single_sql_minimap_svg(bdl, q_item, prev, enriched_geom, catalog_version)
            out_p = assets_dir / f"{r_id}_{qid}.svg"
            tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg"); tmp_p.write_text(svg_txt, encoding="utf-8"); os.replace(tmp_p, out_p)
            svg_paths[(r_id, qid)], total_bytes = out_p, total_bytes + size_b
        return {"assets_dir": assets_dir, "svg_paths": svg_paths, "svgs_count": len(svg_paths), "total_bytes": total_bytes}
