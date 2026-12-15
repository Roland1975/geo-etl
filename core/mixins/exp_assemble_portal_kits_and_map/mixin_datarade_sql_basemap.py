# core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_basemap.py

import html
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyproj
from shapely import wkb
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box

logger = logging.getLogger(__name__)

MINIMAP_VIEWPORT: Tuple[float, float, float, float] = (16.0, 62.0, 496.0, 344.0)
MINIMAP_MIN_REPULSION_PX: float = 22.0
MINIMAP_CITY_REPULSION_PX: float = 28.0
MINIMAP_MAX_RADIUS_PX: float = 13.0
MINIMAP_MIN_RADIUS_PX: float = 7.0
MINIMAP_MIN_HALF_SPAN_M: float = 1500.0

_FF: str = "DejaVu Sans, Arial, sans-serif"
_PARK_CLASSES_SQL: str = "('park','recreation','nature_reserve','protected','forest','wood','national_park','state_park')"
_ROAD_PRIO_SQL: str = "CASE class WHEN 'motorway' THEN 1 WHEN 'trunk' THEN 2 WHEN 'primary' THEN 3 WHEN 'secondary' THEN 4 ELSE 5 END"
_LARGE_EXTENT_M: float = 120_000.0


class DataradeSqlBasemapMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Overture v3 topographic basemap extraction, tight viewport zoom, deterministic marker repulsion & clipped SVG rendering."""

    def extract_territory_sql_basemaps(
        self: Any, overture_divisions_dir: Optional[Path],
        terr_union_cache: Mapping[str, Mapping[str, Any]], metric_crs: str,
    ) -> Dict[str, Dict[str, Any]]:
        """1. Extracts bounded Overture v3 communes (L4), parks/forests and road network once per routed territory via self.conn."""
        res_map: Dict[str, Dict[str, Any]] = {ts: {"communes": [], "parks": [], "roads": []} for ts in terr_union_cache}
        if overture_divisions_dir is None or not Path(overture_divisions_dir).is_dir():
            return res_map
        div_dir = Path(overture_divisions_dir)
        ov_root = div_dir.parent.parent
        l4_src = (div_dir / "division_L4_locality.parquet") if (div_dir / "division_L4_locality.parquet").is_file() else None
        lu_m, rd_m = sorted(ov_root.glob("raw_base_land_use*.parquet")), sorted(ov_root.glob("raw_transportation_segment*.parquet"))
        lu_src, rd_src = (lu_m[0] if lu_m else None), (rd_m[0] if rd_m else None)
        if l4_src is None and lu_src is None and rd_src is None:
            return res_map

        src_meta: Dict[str, Tuple[str, str, bool]] = {}
        for key, fp in (("l4", l4_src), ("lu", lu_src), ("rd", rd_src)):
            if fp is None:
                continue
            esc = fp.as_posix().replace("'", "''")
            try:
                desc_raw, _, _, _ = self.describe_raw_geom_expr(f"read_parquet('{esc}')")
                desc = {str(k): str(v).upper() for k, v in desc_raw.items()}
            except Exception as exc:
                logger.error("[REG-EXP-03] [GLOBAL-ARC-27] Failed schema introspection on Overture basemap layer '%s': %s", fp.name, exc)
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-27] Failed schema introspection on Overture basemap layer '{fp.name}': {exc}") from exc
            if "geometry" not in desc:
                continue
            gb = "ST_GeomFromWKB(geometry)" if "BLOB" in desc["geometry"] else "geometry::GEOMETRY"
            gm = f"CASE WHEN ABS(ST_XMax({gb})) <= 180 AND ABS(ST_YMax({gb})) <= 90 THEN ST_Transform({gb}, 'OGC:CRS84', '{metric_crs}', true) ELSE {gb} END"
            src_meta[key] = (esc, gm, "bbox" in desc and "STRUCT" in desc["bbox"])

        inv_tf = pyproj.Transformer.from_crs(metric_crs, "OGC:CRS84", always_xy=True)
        for t_slug, info in terr_union_cache.items():
            b = info["basemap_bounds"] if ("basemap_bounds" in info and info["basemap_bounds"] is not None) else (info["bounds"] if "bounds" in info else None)
            if b is None:
                continue
            bx0, bx1, by0, by1 = (float(v) for v in b[:4])
            sx, sy = max(1.0, bx1 - bx0), max(1.0, by1 - by0)
            is_local = max(sx, sy) < 25_000.0
            px, py = max(sx * 0.22, 1500.0 if is_local else 3000.0), max(sy * 0.22, 1500.0 if is_local else 3000.0)
            x0, x1, y0, y1, tol = bx0 - px, bx1 + px, by0 - py, by1 + py, max(10.0 if is_local else 20.0, min(800.0, max(sx, sy) / 350.0))
            corners = [inv_tf.transform(cx, cy) for cx in (x0, x1) for cy in (y0, y1)]
            lon0, lon1 = min(c[0] for c in corners), max(c[0] for c in corners)
            lat0, lat1 = min(c[1] for c in corners), max(c[1] for c in corners)
            env_sql = f"ST_MakeEnvelope({x0:.2f}, {y0:.2f}, {x1:.2f}, {y1:.2f})"
            communes: List[Any] = []
            parks: List[Any] = []
            roads: List[Tuple[str, Any]] = []
            try:
                if "l4" in src_meta:
                    esc, gm, _ = src_meta["l4"]
                    q_l4 = f"WITH s AS (SELECT {gm} AS gm FROM read_parquet('{esc}') WHERE geometry IS NOT NULL) SELECT ST_AsWKB(ST_SimplifyPreserveTopology(ST_Intersection(gm, {env_sql}), {tol:.1f})) FROM s WHERE ST_Intersects(gm, {env_sql}) ORDER BY ST_Area(gm) DESC LIMIT 120"
                    communes = [g for (rb,) in self.conn.execute(q_l4).fetchall() if rb is not None for g in (wkb.loads(bytes(rb)),) if not g.is_empty]
                if "lu" in src_meta:
                    esc, gm, has_bb = src_meta["lu"]
                    bb_f = f"bbox.xmax >= {lon0:.6f} AND bbox.xmin <= {lon1:.6f} AND bbox.ymax >= {lat0:.6f} AND bbox.ymin <= {lat1:.6f} AND " if has_bb else ""
                    min_a = max(10000.0 if is_local else 15000.0, sx * sy * 0.00025)
                    q_lu = f"WITH g AS (SELECT {gm} AS gm FROM read_parquet('{esc}') WHERE {bb_f}(subtype IN {_PARK_CLASSES_SQL} OR class IN {_PARK_CLASSES_SQL}) AND geometry IS NOT NULL) SELECT ST_AsWKB(ST_SimplifyPreserveTopology(gm, {tol:.1f})) FROM g WHERE ST_Intersects(gm, {env_sql}) AND ST_Area(gm) >= {min_a:.1f} ORDER BY ST_Area(gm) DESC LIMIT 90"
                    parks = [g for (rb,) in self.conn.execute(q_lu).fetchall() if rb is not None for g in (wkb.loads(bytes(rb)),) if not g.is_empty]
                if "rd" in src_meta:
                    esc, gm, has_bb = src_meta["rd"]
                    bb_f = f"bbox.xmax >= {lon0:.6f} AND bbox.xmin <= {lon1:.6f} AND bbox.ymax >= {lat0:.6f} AND bbox.ymin <= {lat1:.6f} AND " if has_bb else ""
                    cls_in = "('motorway','trunk','primary')" if max(sx, sy) > _LARGE_EXTENT_M else ("('motorway','trunk','primary','secondary','tertiary')" if is_local else "('motorway','trunk','primary','secondary')")
                    q_rd = f"WITH g AS (SELECT class, {gm} AS gm FROM read_parquet('{esc}') WHERE {bb_f}subtype = 'road' AND class IN {cls_in} AND geometry IS NOT NULL) SELECT class, ST_AsWKB(ST_SimplifyPreserveTopology(gm, {tol:.1f})) FROM g WHERE ST_Intersects(gm, {env_sql}) ORDER BY {_ROAD_PRIO_SQL}, ST_Length(gm) DESC LIMIT 160"
                    roads = [(("major" if str(cn) in ("motorway", "trunk") else ("primary" if str(cn) == "primary" else "secondary")), g) for cn, rb in self.conn.execute(q_rd).fetchall() if rb is not None for g in (wkb.loads(bytes(rb)),) if not g.is_empty]
            except Exception as exc:
                logger.error("[REG-EXP-03] [GLOBAL-ARC-27] Overture basemap extraction failed for territory '%s': %s", t_slug, exc)
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-27] Overture basemap extraction failed for territory '{t_slug}': {exc}") from exc
            res_map[t_slug] = {"communes": communes, "parks": parks, "roads": roads}
        return res_map

    def compute_sql_minimap_viewport_bounds(
        self: Any, points: Sequence[Mapping[str, Any]],
        terr_bounds: Optional[Tuple[float, float, float, float]],
        fallback_bounds: Tuple[float, float, float, float],
        viewport: Tuple[float, float, float, float] = MINIMAP_VIEWPORT,
    ) -> Tuple[float, float, float, float]:
        """2. Computes tight viewport bounds around returned SQL points (+20% margin, >=1500m half-span, bounded to territory) matching viewport ratio."""
        ar = float(viewport[2]) / max(1.0, float(viewport[3]))
        if points:
            pxs, pys = [float(p["mx"]) for p in points], [float(p["my"]) for p in points]
            x0, x1, y0, y1 = min(pxs), max(pxs), min(pys), max(pys)
            cx, cy, hx, hy = (x0 + x1) * 0.5, (y0 + y1) * 0.5, max((x1 - x0) * 0.70, MINIMAP_MIN_HALF_SPAN_M), max((y1 - y0) * 0.70, MINIMAP_MIN_HALF_SPAN_M)
            min_x, max_x, min_y, max_y = cx - hx, cx + hx, cy - hy, cy + hy
            if terr_bounds is not None:
                tx0, tx1, ty0, ty1 = (float(v) for v in terr_bounds[:4])
                tpx, tpy = max((tx1 - tx0) * 0.10, MINIMAP_MIN_HALF_SPAN_M), max((ty1 - ty0) * 0.10, MINIMAP_MIN_HALF_SPAN_M)
                hpx, hpy = max((x1 - x0) * 0.12, MINIMAP_MIN_HALF_SPAN_M), max((y1 - y0) * 0.12, MINIMAP_MIN_HALF_SPAN_M)
                min_x, max_x = max(min_x, min(tx0 - tpx, x0 - hpx)), min(max_x, max(tx1 + tpx, x1 + hpx))
                min_y, max_y = max(min_y, min(ty0 - tpy, y0 - hpy)), min(max_y, max(ty1 + tpy, y1 + hpy))
        elif terr_bounds is not None:
            tx0, tx1, ty0, ty1 = (float(v) for v in terr_bounds[:4])
            px_p, py_p = max((tx1 - tx0) * 0.12, 2000.0), max((ty1 - ty0) * 0.12, 2000.0)
            min_x, max_x, min_y, max_y = tx0 - px_p, tx1 + px_p, ty0 - py_p, ty1 + py_p
        else:
            min_x, max_x, min_y, max_y = (float(v) for v in fallback_bounds[:4])
        sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        if sx / sy < ar:
            mx_c, hx_c = (min_x + max_x) * 0.5, sy * ar * 0.5
            min_x, max_x = mx_c - hx_c, mx_c + hx_c
        else:
            my_c, hy_c = (min_y + max_y) * 0.5, (sx / ar) * 0.5
            min_y, max_y = my_c - hy_c, my_c + hy_c
        return (min_x, max_x, min_y, max_y)

    def repel_sql_minimap_markers(
        self: Any, raw_markers: Sequence[Mapping[str, Any]],
        viewport: Tuple[float, float, float, float] = MINIMAP_VIEWPORT,
        min_dist_px: float = MINIMAP_MIN_REPULSION_PX,
    ) -> List[Dict[str, Any]]:
        """3. Assigns rank-proportional radii (13px -> 7px) and applies deterministic iterative repulsion (>= min_dist_px) strictly inside viewport."""
        vx, vy, vw, vh = (float(v) for v in viewport)
        n = len(raw_markers)
        if n == 0:
            return []
        items: List[Dict[str, Any]] = []
        r_span = MINIMAP_MAX_RADIUS_PX - MINIMAP_MIN_RADIUS_PX
        for mk in raw_markers:
            rk = int(mk["rank"])
            rad = round(max(MINIMAP_MIN_RADIUS_PX, MINIMAP_MAX_RADIUS_PX - (rk - 1) * (r_span / 9.0)), 1)
            ox, oy = float(mk["px"]), float(mk["py"])
            items.append({**mk, "rank": rk, "r": rad, "orig_px": round(ox, 1), "orig_py": round(oy, 1), "x": min(max(ox, vx + rad + 3.0), vx + vw - rad - 3.0), "y": min(max(oy, vy + rad + 3.0), vy + vh - rad - 3.0)})
        for idx in range(n):
            if any(math.hypot(items[idx]["x"] - items[j]["x"], items[idx]["y"] - items[j]["y"]) < 1e-3 for j in range(idx)):
                ang = (2.0 * math.pi * idx) / float(n)
                items[idx]["x"] += 0.5 * math.cos(ang)
                items[idx]["y"] += 0.5 * math.sin(ang)
        min_d = float(min_dist_px)
        for _ in range(120):
            moved = False
            for i in range(n):
                for j in range(i + 1, n):
                    dx, dy = items[j]["x"] - items[i]["x"], items[j]["y"] - items[i]["y"]
                    dist, req = math.hypot(dx, dy), max(min_d, float(items[i]["r"]) + float(items[j]["r"]) + 2.0) + 0.35
                    if dist < req:
                        moved = True
                        ang = (2.0 * math.pi * (i + j + 1)) / float(max(2, n + 1))
                        ux, uy = (math.cos(ang), math.sin(ang)) if dist < 1e-6 else (dx / dist, dy / dist)
                        step = (req - dist) * 0.55
                        items[i]["x"], items[i]["y"] = items[i]["x"] - ux * step, items[i]["y"] - uy * step
                        items[j]["x"], items[j]["y"] = items[j]["x"] + ux * step, items[j]["y"] + uy * step
            for it in items:
                pad = float(it["r"]) + 3.0
                it["x"], it["y"] = min(max(float(it["x"]), vx + pad), vx + vw - pad), min(max(float(it["y"]), vy + pad), vy + vh - pad)
            if not moved:
                break
        return [{**{k: v for k, v in it.items() if k not in ("x", "y")}, "px": round(float(it["x"]), 1), "py": round(float(it["y"]), 1)} for it in items]

    def render_clipped_topographic_basemap(
        self: Any, terr_basemap: Mapping[str, Any],
        country_rings_xy: Mapping[str, Sequence[Sequence[Tuple[float, float]]]],
        cities: Sequence[Mapping[str, Any]], viewport: Tuple[float, float, float, float],
        bounds: Tuple[float, float, float, float], marker_coords: Sequence[Tuple[float, ...]],
        t_slug: str,
    ) -> Tuple[str, str]:
        """4. Clips country, park, commune & road geometries to viewport before projection and places collision-free city & country labels."""
        vx, vy, vw, vh = (float(v) for v in viewport)
        min_x, max_x, min_y, max_y = (float(v) for v in bounds)
        sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        sc = min(vw / sx, vh / sy)
        ox, oy, px_tol = vx + (vw - sx * sc) * 0.5, vy + (vh - sy * sc) * 0.5, max(10.0, 1.8 / max(sc, 1e-9))
        cbox = box(min_x - sx * 0.015, min_y - sy * 0.015, max_x + sx * 0.015, max_y + sy * 0.015)
        vp_box = box(min_x, min_y, max_x, max_y)

        land_paths: List[str] = []
        cc_labels: List[str] = []
        for cc, rings in sorted(country_rings_xy.items()):
            best_a, best_xy = -1.0, None
            for ring in rings:
                if len(ring) < 3:
                    continue
                poly = Polygon(ring)
                poly = poly if poly.is_valid else poly.buffer(0)
                if poly.is_empty or not poly.intersects(cbox):
                    continue
                cg = poly.intersection(cbox)
                for part in (list(cg.geoms) if hasattr(cg, "geoms") else [cg]):
                    if not isinstance(part, Polygon) or part.is_empty:
                        continue
                    sp = part.simplify(px_tol, preserve_topology=True)
                    raw_p = [(round(ox + (x - min_x) * sc), round(oy + (max_y - y) * sc)) for x, y in (sp.exterior.coords if isinstance(sp, Polygon) and not sp.is_empty else ())]
                    pts = [pt for i, pt in enumerate(raw_p[:-1] if len(raw_p) > 1 and raw_p[-1] == raw_p[0] else raw_p) if i == 0 or pt != raw_p[i - 1]]
                    if len(pts) >= 3: land_paths.append(f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{px} {py}" for px, py in pts[1:]) + 'Z"/>')
                    vis = part.intersection(vp_box)
                    if not vis.is_empty and vis.area > best_a:
                        rp = vis.representative_point()
                        best_a, best_xy = float(vis.area), (ox + (float(rp.x) - min_x) * sc, oy + (max_y - float(rp.y)) * sc)
            if cc != "UNKNOWN" and best_xy is not None:
                lx, ly = best_xy
                if vx + 16.0 <= lx <= vx + vw - 16.0 and vy + 18.0 <= ly <= vy + vh - 12.0:
                    ce = html.escape(str(cc))
                    cc_labels.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="{_FF}" font-size="12" font-weight="700" fill="none" stroke="#FFFFFF" stroke-width="3.5" stroke-linejoin="round">{ce}</text><text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="{_FF}" font-size="12" font-weight="700" fill="#64748B" fill-opacity="0.85" stroke="none">{ce}</text>')

        poly_layers: Dict[str, List[str]] = {"parks": [], "communes": []}
        for lk in ("parks", "communes"):
            for raw_g in (terr_basemap[lk] if lk in terr_basemap else ()):
                gv = raw_g if raw_g.is_valid else raw_g.buffer(0)
                if gv.is_empty or not gv.intersects(cbox):
                    continue
                cg = gv.intersection(cbox)
                for part in (list(cg.geoms) if isinstance(cg, MultiPolygon) or hasattr(cg, "geoms") else [cg]):
                    if isinstance(part, Polygon) and not part.is_empty:
                        sp = part.simplify(px_tol, preserve_topology=True)
                        raw_p = [(round(ox + (x - min_x) * sc), round(oy + (max_y - y) * sc)) for x, y in (sp.exterior.coords if isinstance(sp, Polygon) and not sp.is_empty else ())]
                        pts = [pt for i, pt in enumerate(raw_p[:-1] if len(raw_p) > 1 and raw_p[-1] == raw_p[0] else raw_p) if i == 0 or pt != raw_p[i - 1]]
                        if len(pts) >= 3: poly_layers[lk].append(f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{px} {py}" for px, py in pts[1:]) + 'Z"/>')

        rd_buckets: Dict[str, List[str]] = {"secondary": [], "primary": [], "major": []}
        for grp, rg_raw in (terr_basemap["roads"] if "roads" in terr_basemap else ()):
            if not rg_raw.intersects(cbox):
                continue
            cg = rg_raw.intersection(cbox)
            for part in (list(cg.geoms) if isinstance(cg, MultiLineString) or hasattr(cg, "geoms") else [cg]):
                if isinstance(part, LineString) and len(part.coords) >= 2:
                    sp = part.simplify(px_tol, preserve_topology=False)
                    raw_p = [(round(ox + (x - min_x) * sc), round(oy + (max_y - y) * sc)) for x, y in (sp.coords if isinstance(sp, LineString) and len(sp.coords) >= 2 else ())]
                    pts = [pt for i, pt in enumerate(raw_p) if i == 0 or pt != raw_p[i - 1]]
                    if len(pts) >= 2: rd_buckets[grp if grp in rd_buckets else "secondary"].append(f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{px} {py}" for px, py in pts[1:]) + '"/>')
        road_svg = "".join(f'<g class="topo-roads-{k}" stroke-width="{sw}">{"".join(rd_buckets[k])}</g>' for k, sw in (("secondary", "0.8"), ("primary", "1.1"), ("major", "1.5")) if rd_buckets[k])

        tier_set = {"major", "sample"} if (t_slug.startswith("sample_") or max(sx, sy) < 80_000.0) else {"major"}
        city_nodes: List[str] = []
        placed_boxes: List[Tuple[float, float, float, float]] = []
        for city in cities:
            if str(city["tier"]) not in tier_set:
                continue
            cx, cy = ox + (float(city["mx"]) - min_x) * sc, oy + (max_y - float(city["my"])) * sc
            if not (vx + 8.0 <= cx <= vx + vw - 8.0 and vy + 10.0 <= cy <= vy + vh - 10.0):
                continue
            nm, ew = str(city["name"]), max(24.0, len(str(city["name"])) * 6.8)
            cands: List[Tuple[float, float, str, float, float, float, float]] = [(cx + 6.0, cy + 4.0, "start", cx + 6.0, cx + 6.0 + ew, cy - 8.0, cy + 4.0), (cx - 6.0, cy + 4.0, "end", cx - 6.0 - ew, cx - 6.0, cy - 8.0, cy + 4.0), (cx, cy - 7.0, "middle", cx - ew * 0.5, cx + ew * 0.5, cy - 19.0, cy - 7.0), (cx, cy + 15.0, "middle", cx - ew * 0.5, cx + ew * 0.5, cy + 3.0, cy + 15.0)]
            for rad in (24.0, 36.0, 48.0, 62.0):
                dg = rad * 0.7071
                cands.extend([
                    (cx + rad, cy + 4.0, "start", cx + rad, cx + rad + ew, cy - 8.0, cy + 4.0), (cx - rad, cy + 4.0, "end", cx - rad - ew, cx - rad, cy - 8.0, cy + 4.0),
                    (cx, cy - rad, "middle", cx - ew * 0.5, cx + ew * 0.5, cy - rad - 12.0, cy - rad), (cx, cy + rad + 12.0, "middle", cx - ew * 0.5, cx + ew * 0.5, cy + rad, cy + rad + 12.0),
                    (cx + dg, cy - dg, "start", cx + dg, cx + dg + ew, cy - dg - 12.0, cy - dg), (cx - dg, cy - dg, "end", cx - dg - ew, cx - dg, cy - dg - 12.0, cy - dg),
                    (cx + dg, cy + dg + 12.0, "start", cx + dg, cx + dg + ew, cy + dg, cy + dg + 12.0), (cx - dg, cy + dg + 12.0, "end", cx - dg - ew, cx - dg, cy + dg, cy + dg + 12.0),
                ])
            val_c = [c for c in cands if c[3] >= vx + 6.0 and c[4] <= vx + vw - 6.0 and c[5] >= vy + 4.0 and c[6] <= vy + vh - 6.0]
            scored = [(c, min((math.hypot(max(c[3] - float(mc[0]), 0.0, float(mc[0]) - c[4]), max(c[5] - float(mc[1]), 0.0, float(mc[1]) - c[6])) - (float(mc[2]) if len(mc) >= 3 else 0.0) for mc in marker_coords), default=999.0), any(not (c[4] + 2.0 < pb[0] or c[3] - 2.0 > pb[1] or c[6] + 2.0 < pb[2] or c[5] - 2.0 > pb[3]) for pb in placed_boxes), math.hypot((c[3] + c[4]) * 0.5 - cx, (c[5] + c[6]) * 0.5 - cy)) for c in (val_c if val_c else cands)]
            clear_c = [s for s in scored if s[1] >= MINIMAP_CITY_REPULSION_PX and not s[2]]
            best_c = min(clear_c, key=lambda s: s[3])[0] if clear_c else max(scored, key=lambda s: (s[1], 0 if s[2] else 1, -s[3]))[0]
            placed_boxes.append((best_c[3], best_c[4], best_c[5], best_c[6]))
            lx, ly, anc = (best_c[0], best_c[1], best_c[2]) if val_c else (min(max(vx + 6.0, cx + 6.0), max(vx + 6.0, vx + vw - 6.0 - ew)), min(max(vy + 14.0, cy + 4.0), vy + vh - 6.0), "start")
            ne = html.escape(nm)
            city_nodes.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.0" fill="#0F172A" stroke="#FFFFFF" stroke-width="1.3"/><text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anc}" font-family="{_FF}" font-size="11" font-weight="700" fill="none" stroke="#FFFFFF" stroke-width="3.5" stroke-linejoin="round">{ne}</text><text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anc}" font-family="{_FF}" font-size="11" font-weight="700" fill="#0F172A" stroke="none">{ne}</text>')

        land_joined = "".join(land_paths)
        underlay_svg = f'<g class="land-fill" fill="#F1F5F9" stroke="none">{land_joined}</g><g class="topo-parks" fill="#DCFCE7" stroke="#86EFAC" stroke-width="0.6">{"".join(poly_layers["parks"])}</g><g class="topo-communes" fill="none" stroke="#CBD5E1" stroke-width="0.7" stroke-opacity="0.85">{"".join(poly_layers["communes"])}</g><g class="topo-roads" fill="none" stroke="#CBD5E1" stroke-linecap="round">{road_svg}</g>'
        overlay_svg = f'<g class="country-borders" fill="none" stroke="#475569" stroke-width="1.6" stroke-dasharray="6,3">{land_joined}</g><g class="country-labels">{"".join(cc_labels)}</g><g class="city-markers">{"".join(city_nodes)}</g>'
        return underlay_svg, overlay_svg
