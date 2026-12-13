# core/mixins/exp_assemble_portal_kits_and_map/mixin_lots_interactive_svg.py

import html
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import duckdb
import h3
import pyproj
from shapely.geometry import Polygon
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

_OKABE_ITO_COLORS: Tuple[str, ...] = ("#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#F0E442", "#332288", "#882255")
_COUNTRY_ORDER: Tuple[str, ...] = ("BE", "LU", "FR", "NL", "DE", "UNKNOWN")
_COUNTRY_INDEX: Dict[str, int] = {c: i for i, c in enumerate(_COUNTRY_ORDER)}
_PORTAL_LABELS: Dict[str, str] = {"datarade": "Datarade (3 Showcases)", "snowflake": "Snowflake (Pro/Ent)", "databricks": "Databricks (Delta)", "carto": "CARTO (H3 Res9)"}


class LotsInteractiveSvgMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Builds standalone interactive commercial_lots_map.svg (< 1.5 MB) with 9 lots, 4 portal presets & static fallback."""

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _extract_res6_tile_matrix_and_contours(
        self: Any,
        canonical_root: Path,
        territories_cfg: Mapping[str, Mapping[str, Any]],
        overture_divisions_dir: Optional[Path],
        simplify_tol_m: float,
    ) -> Dict[str, Any]:
        """1. Aggregates H3 res6 tiles across the 9 territories, projects hexes in metric CRS to 1180x920 SVG ints and extracts simplified contours."""
        metric_crs = str(self.config["global.metric_crs"]).strip().strip('"').strip("'")
        slug_order = [s for s, t in territories_cfg.items() if bool(t["enabled"])]
        tile_masks: Dict[str, int] = {}
        tile_stats: Dict[str, List[int]] = {}
        tile_cc: Dict[str, Dict[int, int]] = {}
        slug_r6: Dict[str, List[str]] = {s: [] for s in slug_order}

        for bit_idx, slug in enumerate(slug_order):
            s_dir = Path(canonical_root) / "pack_spine_res12" / f"territory={slug}"
            if not s_dir.is_dir() or not list(s_dir.glob("part-*.parquet")):
                continue
            glob_esc = (s_dir / "part-*.parquet").as_posix().replace("'", "''")
            rows = self.conn.execute(
                f"SELECT h3_res8::BIGINT, COALESCE(country_iso2, 'UNKNOWN'), COUNT(*)::BIGINT, COUNT(DISTINCT h3_res9)::BIGINT "
                f"FROM read_parquet('{glob_esc}') WHERE h3_res8 IS NOT NULL GROUP BY 1, 2"
            ).fetchall()
            seen_s: set[str] = set()
            r8_seen: Dict[str, set[int]] = {}
            is_ref = slug == "benelux_fr_de_corridor"
            for r8_int, c_iso, r12_c, r9_c in rows:
                h6 = h3.cell_to_parent(h3.int_to_str(int(r8_int)), 6)
                seen_s.add(h6)
                tile_masks[h6] = tile_masks.get(h6, 0) | (1 << bit_idx)
                if is_ref or h6 not in tile_stats:
                    if h6 not in tile_stats:
                        tile_stats[h6], tile_cc[h6] = [0, 0, 0], {}
                    if is_ref or tile_stats[h6][0] == 0:
                        tile_stats[h6][0] += int(r12_c)
                        tile_stats[h6][1] += int(r9_c)
                        if int(r8_int) not in r8_seen.setdefault(h6, set()):
                            r8_seen[h6].add(int(r8_int))
                            tile_stats[h6][2] += 1
                        ci = _COUNTRY_INDEX.get(str(c_iso), 5)
                        tile_cc[h6][ci] = tile_cc[h6].get(ci, 0) + int(r12_c)
            slug_r6[slug] = sorted(seen_s)

        transformer = pyproj.Transformer.from_crs("OGC:CRS84", metric_crs, always_xy=True)
        sorted_h6 = sorted(tile_masks.keys())
        raw_hex_xy: Dict[str, List[Tuple[float, float]]] = {}
        min_x, max_x, min_y, max_y = 1e18, -1e18, 1e18, -1e18
        for h6 in sorted_h6:
            pts = [transformer.transform(float(lon), float(lat)) for lat, lon in h3.cell_to_boundary(h6)]
            raw_hex_xy[h6] = [(float(px), float(py)) for px, py in pts]
            for px, py in raw_hex_xy[h6]:
                min_x, max_x, min_y, max_y = min(min_x, px), max(max_x, px), min(min_y, py), max(max_y, py)
        if not sorted_h6:
            min_x, max_x, min_y, max_y = 3700000.0, 4150000.0, 2900000.0, 3220000.0
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        scale = min(1120.0 / span_x, 860.0 / span_y)
        off_x, off_y = 30.0 + (1120.0 - span_x * scale) * 0.5, 40.0 + (860.0 - span_y * scale) * 0.5

        tile_paths: List[str] = []
        tile_tuples: List[List[int]] = []
        for idx, h6 in enumerate(sorted_h6):
            pts_i = [(int(round(off_x + (px - min_x) * scale)), int(round(off_y + (max_y - py) * scale))) for px, py in raw_hex_xy[h6]]
            x0, y0 = pts_i[0]
            segs = [f"M{x0} {y0}"] + [f"l{pts_i[i][0] - pts_i[i - 1][0]} {pts_i[i][1] - pts_i[i - 1][1]}" for i in range(1, len(pts_i))] + ["z"]
            tile_paths.append(f'<path d="{"".join(segs)}" data-i="{idx}"/>')
            cc_map = tile_cc.get(h6, {})
            dom_ci = max(cc_map.items(), key=lambda kv: (kv[1], -kv[0]))[0] if cc_map else 5
            st = tile_stats.get(h6, [0, 0, 0])
            tile_tuples.append([int(tile_masks[h6]), int(dom_ci), int(st[0]), int(st[1]), int(st[2])])

        outline_paths: Dict[str, List[str]] = {}
        for slug in slug_order:
            if not slug_r6[slug]:
                outline_paths[slug] = []
                continue
            merged = unary_union([Polygon(raw_hex_xy[h]) for h in slug_r6[slug]])
            geoms = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
            o_list: List[str] = []
            for g in geoms:
                if hasattr(g, "exterior"):
                    coords = [(int(round(off_x + (x - min_x) * scale)), int(round(off_y + (max_y - y) * scale))) for x, y in g.exterior.coords]
                    if len(coords) >= 3:
                        o_list.append(f"M{coords[0][0]} {coords[0][1]}" + "".join(f"L{x} {y}" for x, y in coords[1:]) + "Z")
            outline_paths[slug] = o_list

        contour_paths: List[str] = []
        env_pq = (Path(overture_divisions_dir) / "country_envelopes.parquet") if overture_divisions_dir is not None else None
        if env_pq is not None and env_pq.is_file():
            env_esc = env_pq.as_posix().replace("'", "''")
            c_rows = self.conn.execute(
                f"SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology("
                f"CASE WHEN ABS(ST_XMax(geometry)) <= 180 AND ABS(ST_YMax(geometry)) <= 90 "
                f"THEN ST_Transform(geometry, 'OGC:CRS84', '{metric_crs}', true) ELSE geometry END, {float(simplify_tol_m)})) "
                f"FROM read_parquet('{env_esc}') WHERE geometry IS NOT NULL"
            ).fetchall()
            for (gj_raw,) in c_rows:
                if not gj_raw:
                    continue
                gj = json.loads(str(gj_raw))
                g_type = gj.get("type", "")
                rings = [gj["coordinates"][0]] if g_type == "Polygon" else ([p[0] for p in gj.get("coordinates", [])] if g_type == "MultiPolygon" else [])
                for ring in rings:
                    pts_c = [(int(round(off_x + (float(x) - min_x) * scale)), int(round(off_y + (max_y - float(y)) * scale))) for x, y in ring]
                    if len(pts_c) >= 3:
                        contour_paths.append(f"M{pts_c[0][0]} {pts_c[0][1]}" + "".join(f"L{x} {y}" for x, y in pts_c[1:]) + "Z")
        return {"slug_order": slug_order, "tile_paths": tile_paths, "tile_tuples": tile_tuples, "outline_paths": outline_paths, "contour_paths": contour_paths}

    def _build_portal_preset_bitmasks(
        self: Any,
        catalog: Mapping[str, Any],
        slug_order: Sequence[str],
    ) -> Dict[str, Dict[str, Any]]:
        """2. Declaratively computes the 4 portal preset bitmasks from commercial_portal_routing_cfg.csv."""
        idx_map = {slug: i for i, slug in enumerate(slug_order)}
        presets: Dict[str, Dict[str, Any]] = {}
        active_routes = [r for r in catalog["routes"].values() if bool(r["enabled"])]
        for portal, label in _PORTAL_LABELS.items():
            p_routes = [r for r in active_routes if str(r["target_portal"]) == portal]
            mask, selected_slugs = 0, []
            for r in p_routes:
                mode, slug = str(r["exposure_mode"]), str(r["territory_slug"])
                if (portal == "datarade" and mode != "PUBLIC_LISTING") or (portal == "snowflake" and mode == "FREE_SAMPLE"):
                    continue
                if slug in idx_map:
                    mask |= 1 << idx_map[slug]
                    if slug not in selected_slugs:
                        selected_slugs.append(slug)
            presets[portal] = {"label": label, "bitmask": mask, "route_count": len(p_routes), "territories": selected_slugs}
        return presets

    def _build_interactive_svg_script(self: Any) -> str:
        """3. Emits autonomous zero-dependency embedded JS (< 5 ms union/overlap, 9 lots, 4 portal presets, tier selector, tooltip)."""
        return "\n".join([
            "<script><![CDATA[",
            "(function(){const raw=document.getElementById('lots-data'); if(!raw) return; const D=JSON.parse(raw.textContent);",
            "let sel=1, tier='pro'; const tiles=document.querySelectorAll('#hex-grid path');",
            "const tip=document.getElementById('svg-tooltip'), tipT=document.getElementById('tip-text');",
            "function popc(x){let c=0; while(x){x&=(x-1); c++;} return c;}",
            "function updateMap(){",
            "  let r12=0,r9=0,r8=0,r6=0,ov=0,cc=[0,0,0,0,0,0];",
            "  for(let i=0;i<D.tiles.length;i++){const t=D.tiles[i],m=t[0]&sel,el=tiles[i];",
            "    if(m!==0){r6++;r12+=t[2];r9+=t[3];r8+=t[4];cc[t[1]]+=t[2];const pc=popc(m);",
            "      if(pc>=2){ov++;el.setAttribute('fill','url(#overlap-hatch)');el.setAttribute('fill-opacity','0.9');}",
            "      else{const b=Math.round(Math.log2(m));el.setAttribute('fill',D.lots[b].color);el.setAttribute('fill-opacity','0.72');}}",
            "    else{el.setAttribute('fill','#1E293B');el.setAttribute('fill-opacity','0.35');}}",
            "  let mb=0; for(let k=0;k<D.lots.length;k++){const on=(sel&(1<<k))!==0;",
            "    const box=document.getElementById('chk-box-'+k),ol=document.getElementById('lot-outline-'+k);",
            "    if(box)box.setAttribute('fill',on?D.lots[k].color:'#0F172A'); if(ol)ol.setAttribute('opacity',on?'0.95':'0.18'); if(on)mb+=D.lots[k].mb[tier];}",
            "  document.getElementById('kpi-r12').textContent='H3 Res12: '+r12.toLocaleString();",
            "  document.getElementById('kpi-r98').textContent='Res9: '+r9.toLocaleString()+' | Res8: '+r8.toLocaleString();",
            "  document.getElementById('kpi-r6').textContent='Res6 Tiles: '+r6.toLocaleString()+' (Overlap: '+ov+')';",
            "  document.getElementById('kpi-mb').textContent='Est. ZSTD ('+tier.toUpperCase()+'): '+mb.toFixed(2)+' MB';",
            "  document.getElementById('kpi-cc').textContent=D.countries.map((c,i)=>cc[i]>0?(c+':'+cc[i].toLocaleString()):'').filter(Boolean).join(' | ')||'None';}",
            "window.toggleLot=function(k){sel^=(1<<k); updateMap();};",
            "window.applyPortalPreset=function(p){if(D.presets[p]){sel=D.presets[p].bitmask; updateMap();}};",
            "window.selectTier=function(t){tier=t; updateMap();};",
            "window.resetSelection=function(){sel=1; tier='pro'; updateMap();};",
            "tiles.forEach(function(el){el.addEventListener('mousemove',function(e){const t=D.tiles[Number(el.getAttribute('data-i'))];",
            "  tipT.textContent=D.countries[t[1]]+' | Res12:'+t[2]+' | Res9:'+t[3]+' | Lots:'+popc(t[0]);",
            "  tip.setAttribute('transform','translate('+(e.offsetX+12)+','+(e.offsetY-12)+')'); tip.setAttribute('visibility','visible');});",
            "  el.addEventListener('mouseleave',function(){tip.setAttribute('visibility','hidden');});});",
            "updateMap();})();",
            "]]></script>",
        ])

    def render_commercial_lots_map_svg(
        self: Any,
        out_svg_path: Path,
        catalog: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]],
        map_geom: Mapping[str, Any],
        svg_max_bytes: int,
        catalog_version: str,
    ) -> Dict[str, Any]:
        """4. Renders standalone commercial_lots_map.svg atomically with pre-computed static DOM and enforces size < svg_max_bytes Fail-Fast."""
        slug_order: List[str] = list(map_geom["slug_order"])
        presets = self._build_portal_preset_bitmasks(catalog, slug_order)
        lots_payload: List[Dict[str, Any]] = []
        for idx, slug in enumerate(slug_order):
            m = territory_metrics[slug]
            t_mb = float(m["total_zstd_mb"])
            lots_payload.append({
                "idx": idx, "slug": slug, "name": str(m["display_name"]), "color": _OKABE_ITO_COLORS[idx % len(_OKABE_ITO_COLORS)],
                "r12": int(m["res12_cells"]), "r9": int(m["res9_cells"]), "r8": int(m["res8_cells"]), "r6": int(m["res6_tiles"]),
                "mb": {"discovery": round(t_mb * 0.25, 2), "pro": round(t_mb, 2), "enterprise": round(t_mb * 1.15, 2), "rollup_res9": round(float(m["rollups_mb"]), 2)},
                "caveat": str(m["bounds_caveat_note"]),
            })
        corr = territory_metrics.get("benelux_fr_de_corridor", {"res12_cells": 0, "res9_cells": 0, "res8_cells": 0, "res6_tiles": 0, "total_zstd_mb": 0.0, "country_counts": {}})
        cc_static = " | ".join(f"{k}:{v:,}" for k, v in sorted(corr["country_counts"].items())) or "NONE"
        outlines_svg = [
            f'<g id="lot-outline-{idx}" fill="none" stroke="{_OKABE_ITO_COLORS[idx % len(_OKABE_ITO_COLORS)]}" stroke-width="2.2" opacity="0.85">'
            + "".join(f'<path d="{d}"/>' for d in map_geom["outline_paths"].get(slug, [])) + "</g>"
            for idx, slug in enumerate(slug_order)
        ]
        portal_btns_svg = [
            f'<g class="portal-btn" data-portal="{portal}" onclick="applyPortalPreset(\'{portal}\')" style="cursor:pointer">'
            f'<rect x="{1216 + (pi % 2) * 180}" y="{82 + (pi // 2) * 44}" width="172" height="36" rx="6" fill="#1E293B" stroke="#38BDF8" stroke-width="1.2"/>'
            f'<text x="{1302 + (pi % 2) * 180}" y="{105 + (pi // 2) * 44}" text-anchor="middle" font-size="12" font-weight="600" fill="#F8FAFC">{html.escape(str(pinfo["label"]))}</text></g>'
            for pi, (portal, pinfo) in enumerate(presets.items())
        ]
        tier_btns_svg = [
            f'<g class="tier-btn" onclick="selectTier(\'{tk}\')" style="cursor:pointer"><rect x="{1216 + ti * 89}" y="184" width="82" height="28" rx="5" fill="#0F172A" stroke="#64748B"/>'
            f'<text x="{1257 + ti * 89}" y="203" text-anchor="middle" font-size="11" fill="#E2E8F0">{tl}</text></g>'
            for ti, (tk, tl) in enumerate((("discovery", "Disc"), ("pro", "Pro"), ("enterprise", "Ent"), ("rollup_res9", "Res9")))
        ]
        lot_chks_svg = [
            f'<g class="lot-chk" data-lot="{lot["idx"]}" onclick="toggleLot({lot["idx"]})" style="cursor:pointer">'
            f'<rect id="chk-box-{lot["idx"]}" x="1216" y="{236 + lot["idx"] * 54}" width="18" height="18" rx="4" fill="{lot["color"] if lot["idx"] == 0 else "#0F172A"}" stroke="{lot["color"]}" stroke-width="2"/>'
            f'<text x="1244" y="{250 + lot["idx"] * 54}" font-size="13" font-weight="600" fill="#F8FAFC">{html.escape(str(lot["slug"]))}</text>'
            f'<text x="1244" y="{268 + lot["idx"] * 54}" font-size="11" fill="#94A3B8">Res12: {lot["r12"]:,} | Res6: {lot["r6"]:,} | {lot["mb"]["pro"]:.2f} MB</text></g>'
            for lot in lots_payload
        ]
        payload_json = json.dumps({"lots": lots_payload, "presets": presets, "countries": list(_COUNTRY_ORDER), "tiles": map_geom["tile_tuples"]}, separators=(",", ":"))
        contours_d = "".join(f'<path d="{d}"/>' for d in map_geom["contour_paths"])
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>', '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 960">',
            '<defs><pattern id="overlap-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            '<rect width="8" height="8" fill="#F59E0B" fill-opacity="0.35"/><line x1="0" y1="0" x2="0" y2="8" stroke="#FFFFFF" stroke-width="2.5"/></pattern></defs>',
            '<rect width="1600" height="960" fill="#0B1120"/><rect x="16" y="16" width="1172" height="928" rx="12" fill="#0F172A" stroke="#1E293B" stroke-width="1.5"/>',
            f'<text x="36" y="48" font-family="DejaVu Sans, Arial, sans-serif" font-size="22" font-weight="700" fill="#F8FAFC">Benelux Cross-Border Commercial Territories ({html.escape(catalog_version)} | OGC:CRS84)</text>',
            f'<g id="country-contours" fill="none" stroke="#475569" stroke-width="1.1">{contours_d}</g>',
            f'<g id="hex-grid" stroke="#0F172A" stroke-width="0.4">{"".join(map_geom["tile_paths"])}</g>', *outlines_svg,
            '<rect x="1200" y="16" width="384" height="928" rx="12" fill="#111827" stroke="#334155" stroke-width="1.5"/>',
            '<g font-family="DejaVu Sans, Arial, sans-serif">',
            '<text x="1216" y="48" font-size="16" font-weight="700" fill="#38BDF8">Portal Quick Presets (4 Portals)</text>',
            '<text x="1216" y="68" font-size="11" fill="#94A3B8">Driven declaratively by commercial_portal_routing_cfg.csv</text>', *portal_btns_svg,
            '<text x="1216" y="176" font-size="12" font-weight="600" fill="#CBD5E1">Pricing Tier &amp; 9 Canonical Lots</text>', *tier_btns_svg, *lot_chks_svg,
            '<g onclick="resetSelection()" style="cursor:pointer"><rect x="1216" y="728" width="120" height="30" rx="6" fill="#334155"/><text x="1276" y="748" text-anchor="middle" font-size="12" fill="#F8FAFC">Reset</text></g>',
            '<rect x="1216" y="772" width="352" height="156" rx="8" fill="#0F172A" stroke="#38BDF8" stroke-width="1.2"/>',
            f'<text id="kpi-r12" x="1230" y="800" font-size="14" font-weight="700" fill="#F8FAFC">H3 Res12: {int(corr["res12_cells"]):,}</text>',
            f'<text id="kpi-r98" x="1230" y="826" font-size="12" fill="#CBD5E1">Res9: {int(corr["res9_cells"]):,} | Res8: {int(corr["res8_cells"]):,}</text>',
            f'<text id="kpi-r6" x="1230" y="852" font-size="12" fill="#CBD5E1">Res6 Tiles: {int(corr["res6_tiles"]):,} (Overlap: 0)</text>',
            f'<text id="kpi-mb" x="1230" y="878" font-size="12" font-weight="600" fill="#38BDF8">Est. ZSTD (PRO): {float(corr["total_zstd_mb"]):.2f} MB</text>',
            f'<text id="kpi-cc" x="1230" y="904" font-size="11" fill="#94A3B8">{html.escape(cc_static)}</text>',
            '<g id="svg-tooltip" visibility="hidden"><rect x="0" y="-22" width="280" height="26" rx="5" fill="#020617" stroke="#38BDF8"/><text id="tip-text" x="8" y="-5" font-size="11" fill="#F8FAFC"></text></g>',
            "</g>", f'<script type="application/json" id="lots-data">{payload_json}</script>', self._build_interactive_svg_script(), "</svg>",
        ]) + "\n"
        size_bytes = len(svg_text.encode("utf-8"))
        if size_bytes >= int(svg_max_bytes):
            tagged_msg = f"[REG-EXP-03] commercial_lots_map.svg size ({size_bytes} B) exceeds svg_max_bytes={int(svg_max_bytes)} B."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        out_p = Path(out_svg_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
        tmp_p.write_text(svg_text, encoding="utf-8")
        os.replace(tmp_p, out_p)
        return {"svg_path": out_p, "size_bytes": size_bytes, "res6_tiles_count": len(map_geom["tile_tuples"]), "svg_text": svg_text}
