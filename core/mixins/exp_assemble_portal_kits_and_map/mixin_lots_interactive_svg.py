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

VIOLET_FREE_PALETTE: Tuple[str, ...] = ("#1E40AF", "#2563EB", "#009E73", "#D55E00", "#0284C7", "#0F766E", "#B45309", "#E69F00", "#65A30D", "#0E7490")
BANNED_VIOLET_HEX_CODES: Tuple[str, ...] = ("#CC79A7", "#332288", "#882255")
_COUNTRY_ORDER: Tuple[str, ...] = ("BE", "LU", "FR", "NL", "DE", "UNKNOWN")
_COUNTRY_INDEX: Dict[str, int] = {c: i for i, c in enumerate(_COUNTRY_ORDER)}


class LotsInteractiveSvgMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Builds native 1600x900 light-mode violet-free interactive commercial_lots_map.svg (< 1.5 MB) with CDATA JSON & CTM."""

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _extract_res6_tile_matrix_and_contours(
        self: Any, canonical_root: Path, territories_cfg: Mapping[str, Mapping[str, Any]],
        overture_divisions_dir: Optional[Path], simplify_tol_m: float,
        reference_cities: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """1. Aggregates H3 res6 tiles across enabled territories, clips country envelopes in metric CRS and projects hexes, contours & cities."""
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

        transformer, sorted_h6 = pyproj.Transformer.from_crs("OGC:CRS84", metric_crs, always_xy=True), sorted(tile_masks.keys())
        raw_hex_xy: Dict[str, List[Tuple[float, float]]] = {}
        min_x, max_x, min_y, max_y = 1e18, -1e18, 1e18, -1e18
        for h6 in sorted_h6:
            raw_hex_xy[h6] = [(float(px), float(py)) for lat, lon in h3.cell_to_boundary(h6) for px, py in (transformer.transform(float(lon), float(lat)),)]
            for px, py in raw_hex_xy[h6]:
                min_x, max_x, min_y, max_y = min(min_x, px), max(max_x, px), min(min_y, py), max(max_y, py)
        if not sorted_h6:
            min_x, max_x, min_y, max_y = 3700000.0, 4150000.0, 2900000.0, 3220000.0
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        scale = min(1156.0 / span_x, 806.0 / span_y)
        off_x, off_y = 24.0 + (1156.0 - span_x * scale) * 0.5, 70.0 + (806.0 - span_y * scale) * 0.5
        tile_d_paths, tile_tuples = [], []
        for h6 in sorted_h6:
            pts_i = [(int(round(off_x + (px - min_x) * scale)), int(round(off_y + (max_y - py) * scale))) for px, py in raw_hex_xy[h6]]
            tile_d_paths.append(f"M{pts_i[0][0]} {pts_i[0][1]}" + "".join(f"l{pts_i[i][0] - pts_i[i - 1][0]} {pts_i[i][1] - pts_i[i - 1][1]}" for i in range(1, len(pts_i))) + "z")
            cc_map, st = tile_cc.get(h6, {}), tile_stats.get(h6, [0, 0, 0])
            dom_ci = max(cc_map.items(), key=lambda kv: (kv[1], -kv[0]))[0] if cc_map else 5
            tile_tuples.append([int(tile_masks[h6]), int(dom_ci), int(st[0]), int(st[1]), int(st[2])])
        outline_paths: Dict[str, List[str]] = {}
        for slug in slug_order:
            if not slug_r6[slug]:
                outline_paths[slug] = []
                continue
            merged = unary_union([Polygon(raw_hex_xy[h]) for h in slug_r6[slug]])
            outline_paths[slug] = [
                f"M{coords[0][0]} {coords[0][1]}" + "".join(f"L{x} {y}" for x, y in coords[1:]) + "Z"
                for g in (list(merged.geoms) if hasattr(merged, "geoms") else [merged]) if hasattr(g, "exterior")
                for coords in ([(int(round(off_x + (x - min_x) * scale)), int(round(off_y + (max_y - y) * scale))) for x, y in g.exterior.coords],) if len(coords) >= 3
            ]
        contour_paths: List[str] = []
        country_rings_xy: Dict[str, List[List[Tuple[float, float]]]] = {}
        env_pq = (Path(overture_divisions_dir) / "country_envelopes.parquet") if overture_divisions_dir is not None else None
        if env_pq is not None and env_pq.is_file():
            env_esc, pad = env_pq.as_posix().replace("'", "''"), 0.35 * max(span_x, span_y)
            c_rows = self.conn.execute(
                f"SELECT COALESCE(country_iso2, 'UNKNOWN'), ST_AsGeoJSON(ST_SimplifyPreserveTopology(ST_Intersection("
                f"CASE WHEN ABS(ST_XMax(geometry)) <= 180 AND ABS(ST_YMax(geometry)) <= 90 "
                f"THEN ST_Transform(geometry, 'OGC:CRS84', '{metric_crs}', true) ELSE geometry END, "
                f"ST_MakeEnvelope({min_x - pad}, {min_y - pad}, {max_x + pad}, {max_y + pad})), {float(simplify_tol_m)})) "
                f"FROM read_parquet('{env_esc}') WHERE geometry IS NOT NULL"
            ).fetchall()
            for c_iso, gj_raw in c_rows:
                if not gj_raw:
                    continue
                gj = json.loads(str(gj_raw))
                sub_geoms = gj["geometries"] if gj.get("type") == "GeometryCollection" and "geometries" in gj else [gj]
                rings = [sg["coordinates"][0] for sg in sub_geoms if sg.get("type") == "Polygon"] + [p[0] for sg in sub_geoms if sg.get("type") == "MultiPolygon" for p in sg.get("coordinates", [])]
                for ring in rings:
                    xy_ring = [(float(x), float(y)) for x, y in ring]
                    if len(xy_ring) >= 3:
                        country_rings_xy.setdefault(str(c_iso), []).append(xy_ring)
                        pts_c = [(int(round(off_x + (x - min_x) * scale)), int(round(off_y + (max_y - y) * scale))) for x, y in xy_ring]
                        contour_paths.append(f"M{pts_c[0][0]} {pts_c[0][1]}" + "".join(f"L{x} {y}" for x, y in pts_c[1:]) + "Z")
        cities_proj = [
            {"name": str(c["name"]), "mx": float(mx), "my": float(my), "sx": round(off_x + (float(mx) - min_x) * scale, 1),
             "sy": round(off_y + (max_y - float(my)) * scale, 1), "dx": float(c["dx"]), "dy": float(c["dy"]), "anchor": str(c["anchor"]), "tier": str(c["tier"])}
            for c in (reference_cities or ()) for mx, my in (transformer.transform(float(c["lon"]), float(c["lat"])),)
        ]
        return {
            "slug_order": slug_order, "tile_d_paths": tile_d_paths, "tile_tuples": tile_tuples,
            "outline_paths": outline_paths, "contour_paths": contour_paths, "country_rings_xy": country_rings_xy,
            "raw_hex_xy": raw_hex_xy, "slug_r6": slug_r6, "cities": cities_proj, "bounds": (min_x, max_x, min_y, max_y),
        }

    def _build_portal_preset_bitmasks(
        self: Any, catalog: Mapping[str, Any], slug_order: Sequence[str], portal_preset_labels: Mapping[str, str],
    ) -> Dict[str, Dict[str, Any]]:
        """2. Declaratively computes the 4 portal preset bitmasks from commercial_portal_routing_cfg.csv."""
        idx_map = {slug: i for i, slug in enumerate(slug_order)}
        presets: Dict[str, Dict[str, Any]] = {}
        active_routes = [r for r in catalog["routes"].values() if bool(r["enabled"])]
        for portal, label in portal_preset_labels.items():
            p_routes = [r for r in active_routes if str(r["target_portal"]) == portal]
            if not p_routes:
                continue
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
        """3. Emits autonomous embedded JS with CTM tooltip projection, clamping, preset switching, tier selector & initial_sel reset."""
        return "\n".join([
            "<script><![CDATA[",
            "(function(){const raw=document.getElementById('lots-data'); if(!raw) return; const D=JSON.parse(raw.textContent);",
            "let sel=(typeof D.initial_sel==='number'?D.initial_sel:1), tier='pro'; const tiles=document.querySelectorAll('#hex-grid path');",
            "const svg=document.documentElement, tip=document.getElementById('svg-tooltip'), tipT=document.getElementById('tip-text');",
            "function popc(x){let c=0; while(x){x&=(x-1); c++;} return c;}",
            "function toSvgXY(e){if(svg&&svg.createSVGPoint&&svg.getScreenCTM){const ctm=svg.getScreenCTM();",
            "  if(ctm){const pt=svg.createSVGPoint(); pt.x=e.clientX; pt.y=e.clientY; const p=pt.matrixTransform(ctm.inverse()); return [p.x,p.y];}}",
            "  const r=svg.getBoundingClientRect(); return [(e.clientX-r.left)*(1600/(r.width||1600)),(e.clientY-r.top)*(900/(r.height||900))];}",
            "function updateMap(){",
            "  let r12=0,r9=0,r8=0,r6=0,ov=0,cc=[0,0,0,0,0,0];",
            "  for(let i=0;i<D.tiles.length;i++){const t=D.tiles[i],m=t[0]&sel,el=tiles[i];",
            "    if(m!==0){r6++;r12+=t[2];r9+=t[3];r8+=t[4];cc[t[1]]+=t[2];const pc=popc(m);",
            "      if(pc>=2){ov++;el.setAttribute('fill','url(#overlap-hatch)');el.setAttribute('fill-opacity','0.85');}",
            "      else{const b=Math.round(Math.log2(m));el.setAttribute('fill',D.lots[b].color);el.setAttribute('fill-opacity','0.62');}}",
            "    else{el.setAttribute('fill','#E2E8F0');el.setAttribute('fill-opacity','0.45');}}",
            "  let mb=0; for(let k=0;k<D.lots.length;k++){const on=(sel&(1<<k))!==0;",
            "    const box=document.getElementById('chk-box-'+k),ol=document.getElementById('lot-outline-'+k);",
            "    if(box)box.setAttribute('fill',on?D.lots[k].color:'#FFFFFF'); if(ol)ol.setAttribute('opacity',on?'0.95':'0.18'); if(on)mb+=D.lots[k].mb[tier];}",
            "  document.getElementById('kpi-r12').textContent='H3 Res12: '+r12.toLocaleString();",
            "  document.getElementById('kpi-r98').textContent='Res9: '+r9.toLocaleString()+' | Res8: '+r8.toLocaleString();",
            "  document.getElementById('kpi-r6').textContent='Res6 Tiles: '+r6.toLocaleString()+' (Overlap: '+ov+')';",
            "  document.getElementById('kpi-mb').textContent='Est. ZSTD ('+tier.toUpperCase()+'): '+mb.toFixed(2)+' MB';",
            "  const cIt=D.countries.map((c,i)=>cc[i]>0?(c+':'+cc[i].toLocaleString()):'').filter(Boolean);",
            "  document.getElementById('kpi-cc-1').textContent=cIt.slice(0,3).join(' | ')||'None';",
            "  document.getElementById('kpi-cc-2').textContent=cIt.slice(3).join(' | ');}",
            "window.toggleLot=function(k,e){const ev=e||window.event; if(ev&&(ev.shiftKey||ev.ctrlKey||ev.metaKey)){sel^=(1<<k);}else{sel=(1<<k);} updateMap();};",
            "window.applyPortalPreset=function(p){if(D.presets[p]){sel=D.presets[p].bitmask; updateMap();}};",
            "window.selectTier=function(t){tier=t; updateMap();};",
            "window.resetSelection=function(){sel=(typeof D.initial_sel==='number'?D.initial_sel:1); tier='pro'; updateMap();};",
            "tiles.forEach(function(el){el.addEventListener('mousemove',function(e){const t=D.tiles[Number(el.getAttribute('data-i'))];",
            "  tipT.textContent=D.countries[t[1]]+' | Res12:'+t[2]+' | Res9:'+t[3]+' | Lots:'+popc(t[0]);",
            "  const xy=toSvgXY(e); const tx=Math.max(16,Math.min(1300,Math.round(xy[0]+14))); const ty=Math.max(32,Math.min(876,Math.round(xy[1]-12)));",
            "  tip.setAttribute('transform','translate('+tx+','+ty+')'); tip.setAttribute('visibility','visible');});",
            "  el.addEventListener('mouseleave',function(){tip.setAttribute('visibility','hidden');});});",
            "updateMap();})();",
            "]]></script>",
        ])

    def render_commercial_lots_map_svg(
        self: Any, out_svg_path: Path, catalog: Mapping[str, Any], territory_metrics: Mapping[str, Mapping[str, Any]],
        map_geom: Mapping[str, Any], svg_max_bytes: int, catalog_version: str, templates: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """4. Renders native 1600x900 commercial_lots_map.svg with pre-colored static hexes, CDATA JSON & Fail-Fast XML/palette/size validation."""
        tpl = templates if templates is not None else self._load_yaml_template(
            self._resolve_cfg_path(str(self.config["exp_assemble_portal_kits_and_map.playbooks_and_legal_templates_yaml"]), Path("."))
        )
        ui_svg = tpl["svg_ui_labels"]
        mui, b_lines, t_lbls = ui_svg["map_ui_labels"], ui_svg["boundary_notice_lines"], ui_svg["map_ui_labels"]["tier_labels"]
        slug_order: List[str] = list(map_geom["slug_order"])
        presets = self._build_portal_preset_bitmasks(catalog, slug_order, mui["portal_preset_labels"])
        lots_payload: List[Dict[str, Any]] = []
        for idx, slug in enumerate(slug_order):
            m, t_mb = territory_metrics[slug], float(territory_metrics[slug]["total_zstd_mb"])
            lots_payload.append({
                "idx": idx, "slug": slug, "name": str(m["display_name"]), "color": VIOLET_FREE_PALETTE[idx % len(VIOLET_FREE_PALETTE)],
                "r12": int(m["res12_cells"]), "r9": int(m["res9_cells"]), "r8": int(m["res8_cells"]), "r6": int(m["res6_tiles"]),
                "mb": {"discovery": round(t_mb * 0.25, 2), "pro": round(t_mb, 2), "enterprise": round(t_mb * 1.15, 2), "rollup_res9": round(float(m["rollups_mb"]), 2)},
                "caveat": str(m["bounds_caveat_note"]),
            })
        initial_bitmask = 1 if lots_payload else 0
        hex_paths_svg, static_kpis = self._build_static_hex_grid_and_kpis(map_geom["tile_d_paths"], map_geom["tile_tuples"], lots_payload, initial_bitmask=initial_bitmask)
        outlines_svg = [
            f'<g id="lot-outline-{idx}" fill="none" stroke="{VIOLET_FREE_PALETTE[idx % len(VIOLET_FREE_PALETTE)]}" stroke-width="2.2" opacity="{"0.95" if idx == 0 else "0.18"}">'
            + "".join(f'<path d="{d}"/>' for d in map_geom["outline_paths"].get(slug, [])) + "</g>"
            for idx, slug in enumerate(slug_order)
        ]
        portal_btns_svg = [
            f'<g class="portal-btn" data-portal="{portal}" onclick="applyPortalPreset(\'{portal}\')" style="cursor:pointer">'
            f'<rect x="{1216 + (pi % 2) * 180}" y="{68 + (pi // 2) * 36}" width="172" height="30" rx="6" fill="#F1F5F9" stroke="#1E40AF" stroke-width="1.2"/>'
            f'<text x="{1302 + (pi % 2) * 180}" y="{87 + (pi // 2) * 36}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#0F172A">{html.escape(str(pinfo["label"]))}</text></g>'
            for pi, (portal, pinfo) in enumerate(presets.items())
        ]
        tier_btns_svg = [
            f'<g class="tier-btn" onclick="selectTier(\'{tk}\')" style="cursor:pointer"><rect x="{1216 + ti * 89}" y="160" width="82" height="24" rx="5" fill="#F8FAFC" stroke="#94A3B8"/>'
            f'<text x="{1257 + ti * 89}" y="176" text-anchor="middle" font-size="11" fill="#334155">{html.escape(str(t_lbls[tk]))}</text></g>'
            for ti, tk in enumerate(("discovery", "pro", "enterprise", "rollup_res9"))
        ]
        lot_chks_svg = [
            f'<g class="lot-chk" data-lot="{lot["idx"]}" onclick="toggleLot({lot["idx"]},event)" style="cursor:pointer">'
            f'<rect id="chk-box-{lot["idx"]}" x="1216" y="{194 + lot["idx"] * 42}" width="16" height="16" rx="4" fill="{lot["color"] if lot["idx"] == 0 else "#FFFFFF"}" stroke="{lot["color"]}" stroke-width="2"/>'
            f'<text x="1240" y="{205 + lot["idx"] * 42}" font-size="12" font-weight="600" fill="#0F172A">{html.escape(str(lot["slug"]))}</text>'
            f'<text x="1240" y="{220 + lot["idx"] * 42}" font-size="10.5" fill="#475569">Res12: {lot["r12"]:,} | Res6: {lot["r6"]:,} | {lot["mb"]["pro"]:.2f} MB</text></g>'
            for lot in lots_payload
        ]
        safe_payload_json = json.dumps({"initial_sel": initial_bitmask, "lots": lots_payload, "presets": presets, "countries": list(_COUNTRY_ORDER), "tiles": map_geom["tile_tuples"]}, separators=(",", ":")).replace("]]>", r"]]\u003e")
        land_svg, borders_cities_svg = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], map_geom["cities"], (24.0, 70.0, 1156.0, 806.0), map_geom["bounds"], None, ("major",), True)
        r_title = html.escape(str(mui["root_title"]).format(catalog_version=catalog_version))
        r_sub = html.escape(str(mui["root_subtitle"]).format(territories_count=len(lots_payload), active_portals_count=len(presets)))
        r_lots_hdr = html.escape(str(mui["root_lots_heading"]).format(territories_count=len(lots_payload)))
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
            '<defs><clipPath id="map-clip"><rect x="24" y="70" width="1156" height="806" rx="8"/></clipPath>'
            '<pattern id="overlap-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            '<rect width="8" height="8" fill="#E69F00" fill-opacity="0.45"/><line x1="0" y1="0" x2="0" y2="8" stroke="#1E40AF" stroke-width="2.2"/></pattern></defs>',
            '<rect width="1600" height="900" fill="#F8FAFC"/><rect x="16" y="16" width="1172" height="868" rx="12" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>',
            f'<text x="34" y="44" font-family="DejaVu Sans, Arial, sans-serif" font-size="21" font-weight="700" fill="#0F172A">{r_title}</text>',
            f'<text x="34" y="62" font-family="DejaVu Sans, Arial, sans-serif" font-size="12" fill="#475569">{r_sub}</text>',
            '<g clip-path="url(#map-clip)"><rect x="24" y="70" width="1156" height="806" fill="#E0F2FE"/>',
            land_svg, f'<g id="hex-grid" stroke="#FFFFFF" stroke-width="0.35">{hex_paths_svg}</g>', *outlines_svg, borders_cities_svg, '</g>',
            '<rect x="24" y="70" width="1156" height="806" rx="8" fill="none" stroke="#CBD5E1" stroke-width="1"/>',
            '<rect x="1200" y="16" width="384" height="868" rx="12" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>',
            '<g font-family="DejaVu Sans, Arial, sans-serif">',
            f'<text x="1216" y="42" font-size="15" font-weight="700" fill="#1E40AF">{html.escape(str(mui["root_presets_heading"]).format(active_portals_count=len(presets)))}</text>',
            f'<text x="1216" y="58" font-size="10.5" fill="#475569">{html.escape(str(mui["root_presets_caption"]))}</text>', *portal_btns_svg,
            f'<text x="1216" y="152" font-size="11.5" font-weight="600" fill="#334155">{r_lots_hdr}</text>', *tier_btns_svg, *lot_chks_svg,
            f'<g onclick="resetSelection()" style="cursor:pointer"><rect x="1216" y="624" width="120" height="26" rx="6" fill="#E2E8F0" stroke="#94A3B8"/><text x="1276" y="641" text-anchor="middle" font-size="11.5" font-weight="600" fill="#0F172A">{html.escape(str(mui["reset_label"]))}</text></g>',
            f'<g><rect x="1352" y="624" width="216" height="26" rx="6" fill="#F8FAFC" stroke="#CBD5E1"/><rect x="1362" y="630" width="14" height="14" rx="2" fill="url(#overlap-hatch)" stroke="#1E40AF"/><text x="1384" y="641" font-size="11" fill="#334155">{html.escape(str(mui["overlap_legend"]))}</text></g>',
            '<rect x="1216" y="662" width="352" height="206" rx="8" fill="#F8FAFC" stroke="#1E40AF" stroke-width="1.2"/>',
            f'<text id="kpi-r12" x="1230" y="688" font-size="14" font-weight="700" fill="#0F172A">H3 Res12: {int(static_kpis["r12"]):,}</text>',
            f'<text id="kpi-r98" x="1230" y="712" font-size="12" fill="#334155">Res9: {int(static_kpis["r9"]):,} | Res8: {int(static_kpis["r8"]):,}</text>',
            f'<text id="kpi-r6" x="1230" y="736" font-size="12" fill="#334155">Res6 Tiles: {int(static_kpis["r6"]):,} (Overlap: {int(static_kpis["ov"])})</text>',
            f'<text id="kpi-mb" x="1230" y="760" font-size="12" font-weight="600" fill="#1E40AF">Est. ZSTD (PRO): {float(static_kpis["mb_pro"]):.2f} MB</text>',
            f'<text id="kpi-cc-1" x="1230" y="784" font-size="11" fill="#475569">{html.escape(str(static_kpis["cc_line1"]))}</text>',
            f'<text id="kpi-cc-2" x="1230" y="802" font-size="11" fill="#475569">{html.escape(str(static_kpis["cc_line2"]))}</text>',
            f'<text x="1230" y="830" font-size="10.5" fill="#64748B">{html.escape(str(b_lines[0]))}</text>',
            f'<text x="1230" y="848" font-size="10.5" fill="#64748B">{html.escape(str(b_lines[1]))}</text>',
            '<g id="svg-tooltip" visibility="hidden"><rect x="0" y="-22" width="280" height="26" rx="5" fill="#FFFFFF" stroke="#1E40AF" stroke-width="1.2"/><text id="tip-text" x="8" y="-5" font-size="11" fill="#0F172A"></text></g>',
            "</g>", f'<script type="application/json" id="lots-data"><![CDATA[{safe_payload_json}]]></script>', self._build_interactive_svg_script(), "</svg>",
        ]) + "\n"
        size_bytes = self.validate_svg_xml_and_palette(svg_text, "commercial_lots_map.svg", svg_max_bytes=svg_max_bytes)
        out_p = Path(out_svg_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
        tmp_p.write_text(svg_text, encoding="utf-8")
        os.replace(tmp_p, out_p)
        return {"svg_path": out_p, "size_bytes": size_bytes, "res6_tiles_count": len(map_geom["tile_tuples"]), "svg_text": svg_text}
