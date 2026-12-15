# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_svg_maps.py

import html
import logging
import math
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple
import xml.etree.ElementTree as ET
import h3
import pyproj
from shapely.geometry import Polygon
from shapely.ops import unary_union

from core.engine import get_duckdb_connection
from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import BANNED_VIOLET_HEX_CODES

logger = logging.getLogger(__name__)

BUSINESS_SQL_DIRNAME: str = "business_sql"
BUSINESS_SQL_ASSETS_SUBDIR: str = "assets"
MINIMAP_SVG_MAX_BYTES: int = 150_000

_FF: str = "DejaVu Sans, Arial, sans-serif"
_SAPPHIRE_DARK, _SAPPHIRE_MID, _CYAN_ACCENT, _TEAL_CORE = "#1E40AF", "#2563EB", "#22D3EE", "#0F766E"
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_READ_PARQUET_PATH_RE = re.compile(r"read_parquet\s*\(\s*'([^']+)'\s*\)", re.IGNORECASE)
_MEM_LIMIT_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\s*(?:MB|GB|M|G)$", re.IGNORECASE)
_LABEL_COLS: Tuple[str, ...] = ("municipality_name", "street_name", "pole_id", "road_class", "region_scope", "country_iso2", "qa_status_code", "h3_res9_hex", "h3_res12")


class DataradeSqlSvgMapsMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Executes deduplicated DuckDB SQL previews and renders 174 Option A 800x450 SVG minimaps."""

    def execute_business_sql_previews(
        self: Any, portal_dir: Path, bundles: Sequence[Mapping[str, Any]], memory_limit: str = "4GB", threads: int = 4,
    ) -> Dict[Tuple[str, str], Dict[str, Any]]:
        """1. Executes deduplicated business SQL previews in a single offline DuckDB session (load_spatial=False) and projects Top-N markers."""
        p_dir = Path(portal_dir).resolve()
        if not p_dir.is_dir():
            logger.error("[REG-EXP-03] Missing Datarade portal directory for SQL previews: %s", p_dir.as_posix())
            raise FileNotFoundError(f"[REG-EXP-03] Missing Datarade portal directory for SQL previews: {p_dir.as_posix()}")
        mem_clean = str(memory_limit).strip()
        if not _MEM_LIMIT_RE.fullmatch(mem_clean) or isinstance(threads, bool) or int(threads) < 1:
            logger.error("[REG-EXP-03] [GLOBAL-ARC-25] Invalid DuckDB preview limits: memory_limit=%r, threads=%r", memory_limit, threads)
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid DuckDB preview limits: memory_limit={memory_limit!r}, threads={threads!r}.")
        transformer = pyproj.Transformer.from_crs("OGC:CRS84", str(self.config["global.metric_crs"]).strip().strip('"').strip("'"), always_xy=True)

        plan_items: List[Tuple[str, str, str, bool]] = []
        for bdl in bundles:
            r_id = str(bdl["route_id"])
            for q_item in [*bdl["multi_table"], *(sq for qs in bdl["tables"].values() for sq in qs)]:
                qid, sql_q = str(q_item["id"]), str(q_item["sql"]).strip()
                paths = _READ_PARQUET_PATH_RE.findall(sql_q)
                if not paths:
                    logger.error("[REG-EXP-03] Missing read_parquet() target in SQL '%s' for route '%s'.", qid, r_id)
                    raise ValueError(f"[REG-EXP-03] Missing read_parquet() target in SQL '{qid}' for route '{r_id}'.")
                for rp in paths:
                    if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"):
                        logger.error("[REG-EXP-03] Unconfined read_parquet path '%s' in SQL '%s' for route '%s'.", rp, qid, r_id)
                        raise ValueError(f"[REG-EXP-03] Unconfined read_parquet path '{rp}' in SQL '{qid}' for route '{r_id}'.")
                plan_items.append((r_id, qid, sql_q, all((bool(list(p_dir.glob(rp))) if "*" in rp else (p_dir / rp).is_file()) for rp in paths)))

        results: Dict[Tuple[str, str], Dict[str, Any]] = {}
        sql_cache: Dict[str, Dict[str, Any]] = {}
        escaped_root = p_dir.as_posix().replace("'", "''")
        with get_duckdb_connection({"engine.mode": "memory"}, context_id="exp_stage30_business_sql_previews", load_spatial=False) as conn:
            conn.execute(f"SET memory_limit='{mem_clean}'; SET threads={int(threads)}; SET file_search_path='{escaped_root}';")
            for r_id, qid, sql_q, all_exist in plan_items:
                if not all_exist:
                    results[(r_id, qid)] = {"columns": [], "rows": [], "points": [], "spatial_mode": "footprint", "skipped_missing_files": True}
                    continue
                if sql_q not in sql_cache:
                    try:
                        cur = conn.execute(sql_q)
                        cols, rows = [str(d[0]) for d in (cur.description or [])], [tuple(r) for r in cur.fetchall()]
                    except Exception as exc:
                        logger.error("[REG-EXP-03] [GLOBAL-ARC-27] DuckDB preview failed for '%s': %s", qid, exc)
                        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-27] DuckDB preview failed for '{qid}': {exc}") from exc
                    pts, smode = self._extract_preview_spatial_points(cols, rows, transformer)
                    sql_cache[sql_q] = {"columns": cols, "rows": rows, "points": pts, "spatial_mode": smode, "skipped_missing_files": False}
                results[(r_id, qid)] = sql_cache[sql_q]
        return results

    def _extract_preview_spatial_points(
        self: Any, columns: Sequence[str], rows: Sequence[Sequence[Any]], transformer: Any,
    ) -> Tuple[List[Dict[str, Any]], str]:
        """2. Extracts and projects (lat, lon, kind) markers by strict priority (direct entity vs representative centroid)."""
        points: List[Dict[str, Any]] = []
        col_names = [str(c) for c in columns]
        for row in rows:
            rec = dict(zip(col_names, row))
            lat_v: Any = None
            lon_v: Any = None
            kind = ""
            for mode_tag, ka, kb, mk in (
                ("h3", "h3_res12", "", "direct"), ("h3", "h3_res9_hex", "", "direct"), ("ll", "pole_lat", "pole_lon", "direct"),
                ("ll", "centroid_lat", "centroid_lon", "centroid"), ("h3", "rep_h3_res12", "", "centroid"),
                ("h3", "h3_res9", "", "direct"), ("ll", "lat", "lon", "direct"),
            ):
                if mode_tag == "h3":
                    raw_h = rec[ka] if ka in rec else None
                    if raw_h is None or isinstance(raw_h, bool):
                        continue
                    cell_s = h3.int_to_str(raw_h) if isinstance(raw_h, int) and raw_h > 0 else (
                        h3.int_to_str(int(raw_h.strip())) if isinstance(raw_h, str) and raw_h.strip().isdigit() and int(raw_h.strip()) > 0
                        else (raw_h.strip() if isinstance(raw_h, str) else "")
                    )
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
            lbl = next((str(rec[c]).strip() for c in _LABEL_COLS if c in rec and rec[c] is not None and str(rec[c]).strip()), f"Row #{rk}")
            points.append({"rank": rk, "lat": f_lat, "lon": f_lon, "mx": float(mx), "my": float(my), "kind": kind, "label": lbl})
        kinds = {str(p["kind"]) for p in points}
        return points, ("footprint" if not kinds else ("mixed" if len(kinds) > 1 else next(iter(kinds))))

    def _render_single_sql_minimap_svg(
        self: Any, bundle: Mapping[str, Any], query_item: Mapping[str, Any],
        preview: Mapping[str, Any], map_geom: Mapping[str, Any], catalog_version: str,
    ) -> Tuple[str, int]:
        """3. Renders a static 800x450 light-mode B2B SQL preview minimap SVG (0% violet, 0 paint-order, strict XML/font/size guard)."""
        r_id, sku_id, t_slug = str(bundle["route_id"]), str(bundle["sku_id"]), str(bundle["territory_slug"])
        qid, q_txt = str(query_item["id"]), str(query_item["question"]).strip()
        points = list(preview["points"]) if "points" in preview else []
        smode = str(preview["spatial_mode"]) if "spatial_mode" in preview else "footprint"
        vp: Tuple[float, float, float, float] = (20.0, 62.0, 520.0, 344.0)
        ar = vp[2] / vp[3]

        cache = map_geom["_terr_union_cache"] if "_terr_union_cache" in map_geom else {}
        if t_slug in cache:
            terr_rings, terr_bounds = cache[t_slug]["rings"], cache[t_slug]["bounds"]
        else:
            raw_hex, slug_r6 = map_geom["raw_hex_xy"], map_geom["slug_r6"]
            t_h6 = [h for h in (slug_r6[t_slug] if t_slug in slug_r6 else []) if h in raw_hex]
            terr_rings = []
            if t_h6:
                merged = unary_union([Polygon(raw_hex[h]) for h in t_h6])
                terr_rings = [[(float(x), float(y)) for x, y in g.exterior.coords] for g in (list(merged.geoms) if hasattr(merged, "geoms") else [merged]) if hasattr(g, "exterior") and len(g.exterior.coords) >= 3]
            rxs, rys = [pt[0] for rg in terr_rings for pt in rg], [pt[1] for rg in terr_rings for pt in rg]
            terr_bounds = (min(rxs), max(rxs), min(rys), max(rys)) if (rxs and rys) else None

        xs = ([terr_bounds[0], terr_bounds[1]] if terr_bounds is not None else []) + [float(p["mx"]) for p in points]
        ys = ([terr_bounds[2], terr_bounds[3]] if terr_bounds is not None else []) + [float(p["my"]) for p in points]
        if xs and ys:
            min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
            px_p, py_p = max((max_x - min_x) * 0.14, 4000.0), max((max_y - min_y) * 0.14, 4000.0)
            min_x, max_x, min_y, max_y = min_x - px_p, max_x + px_p, min_y - py_p, max_y + py_p
        else:
            min_x, max_x, min_y, max_y = (float(v) for v in map_geom["bounds"][:4])
        sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        if sx / sy < ar:
            cx, hx = (min_x + max_x) * 0.5, sy * ar * 0.5
            min_x, max_x = cx - hx, cx + hx
        else:
            cy, hy = (min_y + max_y) * 0.5, (sx / ar) * 0.5
            min_y, max_y = cy - hy, cy + hy
        bounds: Tuple[float, float, float, float] = (min_x, max_x, min_y, max_y)
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        scale, off_x, off_y = min(vp[2] / span_x, vp[3] / span_y), vp[0] + (vp[2] - span_x * min(vp[2] / span_x, vp[3] / span_y)) * 0.5, vp[1] + (vp[3] - span_y * min(vp[2] / span_x, vp[3] / span_y)) * 0.5
        lot_paths = "".join(f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{px} {py}" for px, py in pts[1:]) + 'Z"/>' for rg in terr_rings for pts in ([(round(off_x + (x - min_x) * scale, 1), round(off_y + (max_y - y) * scale, 1)) for x, y in rg],) if len(pts) >= 3)
        clip_id = f"clip-mm-{r_id}-{qid}"
        land_svg, borders_cities = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], map_geom["cities"], vp, bounds, clip_id, ("major", "sample") if t_slug.startswith("sample_") else ("major",), True)

        markers: List[str] = []
        for p in points:
            px_s, py_s, rk = round(off_x + (float(p["mx"]) - min_x) * scale, 1), round(off_y + (max_y - float(p["my"])) * scale, 1), int(p["rank"])
            glyph = (
                f'<circle cx="{px_s}" cy="{py_s}" r="6.5" fill="{_CYAN_ACCENT}" fill-opacity="0.88" stroke="{_SAPPHIRE_DARK}" stroke-width="1.8"/><circle cx="{px_s}" cy="{py_s}" r="2.2" fill="{_SAPPHIRE_MID}" stroke="none"/>'
                if p["kind"] == "direct"
                else f'<circle cx="{px_s}" cy="{py_s}" r="9.0" fill="{_SAPPHIRE_MID}" fill-opacity="0.14" stroke="{_SAPPHIRE_DARK}" stroke-width="1.5" stroke-dasharray="3,2"/><circle cx="{px_s}" cy="{py_s}" r="4.0" fill="{_TEAL_CORE}" stroke="#FFFFFF" stroke-width="1.2"/>'
            )
            markers.append(
                f'<g data-marker-kind="{html.escape(str(p["kind"]))}">{glyph}'
                f'<text x="{px_s + 9.0:.1f}" y="{py_s - 4.0:.1f}" font-family="{_FF}" font-size="10" font-weight="700" fill="none" stroke="#FFFFFF" stroke-width="3" stroke-linejoin="round">{rk}</text>'
                f'<text x="{px_s + 9.0:.1f}" y="{py_s - 4.0:.1f}" font-family="{_FF}" font-size="10" font-weight="700" fill="#0F172A" stroke="none">{rk}</text></g>'
            )

        top5 = [f'<text x="566" y="{218 + i * 17}" font-family="{_FF}" font-size="10" fill="#334155">{i + 1}. {html.escape(str(p["label"])[:26])}</text>' for i, p in enumerate(points[:5])] or [f'<text x="566" y="218" font-family="{_FF}" font-size="10" fill="#64748B">Footprint-only preview (0 pts)</text>']
        q_short = q_txt if len(q_txt) <= 84 else (q_txt[:81] + "...")
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450" width="800" height="450">',
            f'<defs><clipPath id="{html.escape(clip_id)}"><rect x="20" y="62" width="520" height="344" rx="8"/></clipPath></defs>',
            f'<rect width="800" height="450" fill="#F8FAFC"/><rect x="0" y="0" width="800" height="8" fill="{_SAPPHIRE_DARK}"/>',
            f'<text x="20" y="30" font-family="{_FF}" font-size="14" font-weight="700" fill="#0F172A">{html.escape(r_id)} | {html.escape(qid)}</text>',
            f'<text x="20" y="49" font-family="{_FF}" font-size="11" fill="#334155">{html.escape(q_short)}</text>',
            f'<g clip-path="url(#{html.escape(clip_id)})"><rect x="20" y="62" width="520" height="344" fill="#E0F2FE"/>{land_svg}<g class="territory-footprint" fill="{_SAPPHIRE_MID}" fill-opacity="0.18" stroke="{_SAPPHIRE_DARK}" stroke-width="1.6">{lot_paths}</g>{borders_cities}<g class="sql-preview-markers">{"".join(markers)}</g></g>',
            '<rect x="20" y="62" width="520" height="344" rx="8" fill="none" stroke="#CBD5E1" stroke-width="1.2"/><rect x="554" y="62" width="226" height="344" rx="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.2"/>',
            f'<text x="566" y="84" font-family="{_FF}" font-size="11.5" font-weight="700" fill="#0F172A">SQL Spatial Preview</text>',
            f'<text x="566" y="102" font-family="{_FF}" font-size="10" fill="#475569">SKU: {html.escape(sku_id)}</text><text x="566" y="117" font-family="{_FF}" font-size="10" fill="#475569">Territory: {html.escape(t_slug[:24])}</text><text x="566" y="132" font-family="{_FF}" font-size="10" fill="#475569">Query ID: {html.escape(qid)}</text>',
            f'<rect x="566" y="142" width="202" height="44" rx="6" fill="#F8FAFC" stroke="#CBD5E1"/><text x="574" y="159" font-family="{_FF}" font-size="10" font-weight="700" fill="{_SAPPHIRE_DARK}">Mapped Points: {len(points)}</text><text x="574" y="176" font-family="{_FF}" font-size="10" fill="#334155">Mode: {html.escape(smode)}</text>',
            f'<text x="566" y="202" font-family="{_FF}" font-size="10.5" font-weight="700" fill="#0F172A">Top Preview Locations</text>', *top5,
            f'<rect x="566" y="310" width="202" height="84" rx="6" fill="#F8FAFC" stroke="#E2E8F0"/><text x="574" y="327" font-family="{_FF}" font-size="10" font-weight="700" fill="#0F172A">Marker Legend</text>',
            f'<circle cx="582" cy="345" r="5" fill="{_CYAN_ACCENT}" stroke="{_SAPPHIRE_DARK}" stroke-width="1.5"/><text x="594" y="348" font-family="{_FF}" font-size="9.5" fill="#334155">Direct Entity / H3 Cell</text>',
            f'<circle cx="582" cy="364" r="6" fill="{_SAPPHIRE_MID}" fill-opacity="0.14" stroke="{_SAPPHIRE_DARK}" stroke-width="1.2" stroke-dasharray="3,2"/><circle cx="582" cy="364" r="2.8" fill="{_TEAL_CORE}"/><text x="594" y="367" font-family="{_FF}" font-size="9.5" fill="#334155">Representative Centroid</text>',
            f'<rect x="576" y="376" width="12" height="9" rx="2" fill="{_SAPPHIRE_MID}" fill-opacity="0.18" stroke="{_SAPPHIRE_DARK}" stroke-width="1.2"/><text x="594" y="384" font-family="{_FF}" font-size="9.5" fill="#334155">Routed Territory Footprint</text>',
            f'<text x="20" y="432" font-family="{_FF}" font-size="10" fill="#475569">OGC:CRS84 | Static Option A SQL Preview Map (0 Overlap)</text><text x="780" y="432" text-anchor="end" font-family="{_FF}" font-size="10" font-weight="600" fill="#0F172A">Datarade | {html.escape(catalog_version)}</text>',
            "</svg>",
        ]) + "\n"

        try:
            root = ET.fromstring(svg_text)
        except ET.ParseError as exc:
            logger.error("[REG-EXP-03] Invalid XML in SQL minimap SVG '%s_%s.svg': %s", r_id, qid, exc)
            raise ValueError(f"[REG-EXP-03] Invalid XML in SQL minimap SVG '{r_id}_{qid}.svg': {exc}") from exc
        if (root.attrib["viewBox"] if "viewBox" in root.attrib else None) != "0 0 800 450" or (root.attrib["width"] if "width" in root.attrib else None) != "800" or (root.attrib["height"] if "height" in root.attrib else None) != "450":
            raise ValueError(f"[REG-EXP-03] SQL minimap SVG '{r_id}_{qid}.svg' must declare 800x450 canvas.")
        if "paint-order" in svg_text.lower() or _BANNED_CRS_RE.search(svg_text) or any(hx.upper() in svg_text.upper() for hx in BANNED_VIOLET_HEX_CODES):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Hygiene violation (paint-order/CRS/violet) in SQL minimap '{r_id}_{qid}.svg'.")
        texts = [el for el in root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip()]
        if len(texts) < 4 or any(not (str(el.attrib["font-family"]).strip() if "font-family" in el.attrib else "") for el in texts):
            raise ValueError(f"[REG-EXP-03] SQL minimap SVG '{r_id}_{qid}.svg' missing >=4 <text> or explicit font-family.")
        size_bytes = len(svg_text.encode("utf-8"))
        if size_bytes >= MINIMAP_SVG_MAX_BYTES:
            raise ValueError(f"[REG-EXP-03] SQL minimap SVG '{r_id}_{qid}.svg' exceeds {MINIMAP_SVG_MAX_BYTES} B ({size_bytes} B).")
        return svg_text, size_bytes

    def render_datarade_sql_minimap_svgs(
        self: Any, portal_dir: Path, bundles: Sequence[Mapping[str, Any]],
        previews: Mapping[Tuple[str, str], Mapping[str, Any]], map_geom: Mapping[str, Any], catalog_version: str,
    ) -> Dict[str, Any]:
        """4. Precomputes per-territory H3 unions once and atomically writes all 174 Option A SVG minimaps under docs/business_sql/assets/."""
        raw_hex, slug_r6 = map_geom["raw_hex_xy"], map_geom["slug_r6"]
        terr_union_cache: Dict[str, Dict[str, Any]] = {}
        for t_slug in dict.fromkeys(str(b["territory_slug"]) for b in bundles):
            t_h6 = [h for h in (slug_r6[t_slug] if t_slug in slug_r6 else []) if h in raw_hex]
            rings: List[List[Tuple[float, float]]] = []
            if t_h6:
                merged = unary_union([Polygon(raw_hex[h]) for h in t_h6])
                rings = [[(float(x), float(y)) for x, y in g.exterior.coords] for g in (list(merged.geoms) if hasattr(merged, "geoms") else [merged]) if hasattr(g, "exterior") and len(g.exterior.coords) >= 3]
            rxs, rys = [pt[0] for rg in rings for pt in rg], [pt[1] for rg in rings for pt in rg]
            terr_union_cache[t_slug] = {"rings": rings, "bounds": (min(rxs), max(rxs), min(rys), max(rys)) if (rxs and rys) else None}

        enriched_geom = {**map_geom, "_terr_union_cache": terr_union_cache}
        assets_dir = Path(portal_dir) / "docs" / BUSINESS_SQL_DIRNAME / BUSINESS_SQL_ASSETS_SUBDIR
        assets_dir.mkdir(parents=True, exist_ok=True)
        for stale_svg in assets_dir.glob("*.svg"):
            stale_svg.unlink()

        svg_paths: Dict[Tuple[str, str], Path] = {}
        total_bytes = 0
        for bdl in bundles:
            r_id = str(bdl["route_id"])
            for q_item in [*bdl["multi_table"], *(sq for qs in bdl["tables"].values() for sq in qs)]:
                qid = str(q_item["id"])
                prev = previews[(r_id, qid)] if (r_id, qid) in previews else {"columns": [], "rows": [], "points": [], "spatial_mode": "footprint", "skipped_missing_files": True}
                svg_txt, size_b = self._render_single_sql_minimap_svg(bdl, q_item, prev, enriched_geom, catalog_version)
                out_p = assets_dir / f"{r_id}_{qid}.svg"
                tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
                tmp_p.write_text(svg_txt, encoding="utf-8")
                os.replace(tmp_p, out_p)
                svg_paths[(r_id, qid)] = out_p
                total_bytes += size_b
        return {"assets_dir": assets_dir, "svg_paths": svg_paths, "svgs_count": len(svg_paths), "total_bytes": total_bytes}
