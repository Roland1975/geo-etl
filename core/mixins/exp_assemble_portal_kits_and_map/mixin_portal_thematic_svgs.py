# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_thematic_svgs.py

import html
import os
from pathlib import Path
import textwrap
from typing import Any, List, Mapping, Optional, Sequence, Tuple
from shapely.geometry import Polygon
from shapely.ops import unary_union

THEMATIC_MAP_ASSET_FILENAMES: Tuple[str, ...] = ("05_map_samples.svg",)
_FF: str = "DejaVu Sans, Arial, sans-serif"
_SAPPHIRE_DARK: str = "#1E40AF"
_SAPPHIRE_MID: str = "#2563EB"
_EMERALD: str = "#009E73"
_AMBER: str = "#E69F00"


class PortalThematicSvgMapsMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Renders light-mode basemap+cities (double-text halo, 0 paint-order), per-territory 05_map_{slug}.svg and 05_map_samples.svg."""

    def _render_light_basemap_and_cities(
        self: Any, country_rings_xy: Mapping[str, Sequence[Sequence[Tuple[float, float]]]],
        cities: Sequence[Mapping[str, Any]], viewport: Tuple[float, float, float, float],
        bounds: Tuple[float, float, float, float], clip_id: Optional[str],
        city_tiers: Tuple[str, ...] = ("major",), show_country_labels: bool = True,
    ) -> Tuple[str, str]:
        """1. Projects clipped country polygons and reference cities into a viewport using stacked halo+foreground <text> nodes (0 paint-order)."""
        vx, vy, vw, vh = viewport
        min_x, max_x, min_y, max_y = bounds
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        scale = min(vw / span_x, vh / span_y)
        off_x, off_y = vx + (vw - span_x * scale) * 0.5, vy + (vh - span_y * scale) * 0.5
        all_paths: List[str] = []
        cc_labels: List[str] = []
        for cc, rings in sorted(country_rings_xy.items()):
            best_area, best_xy = -1.0, None
            for ring in rings:
                pts = [(round(off_x + (x - min_x) * scale, 1), round(off_y + (max_y - y) * scale, 1)) for x, y in ring]
                if len(pts) < 3:
                    continue
                all_paths.append(f"M{pts[0][0]} {pts[0][1]}" + "".join(f"L{px} {py}" for px, py in pts[1:]) + "Z")
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                area = (max(xs) - min(xs)) * (max(ys) - min(ys))
                if area > best_area:
                    best_area, best_xy = area, ((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5)
            if show_country_labels and cc != "UNKNOWN" and best_xy is not None:
                lx, ly = best_xy
                if vx + 16 <= lx <= vx + vw - 16 and vy + 18 <= ly <= vy + vh - 12:
                    cc_esc = html.escape(str(cc))
                    cc_labels.append(
                        f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="{_FF}" font-size="13" '
                        f'font-weight="700" fill="none" stroke="#FFFFFF" stroke-width="3.5" stroke-linejoin="round">{cc_esc}</text>'
                        f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="{_FF}" font-size="13" '
                        f'font-weight="700" fill="#64748B" fill-opacity="0.85" stroke="none">{cc_esc}</text>'
                    )
        paths_joined = "".join(f'<path d="{d}"/>' for d in all_paths)
        land_fill_svg = f'<g class="land-fill" fill="#F1F5F9" stroke="none">{paths_joined}</g>'
        tier_set, font_sz = set(city_tiers), ("11.5" if vw < 760 else "12.5")
        city_nodes: List[str] = []
        for city in cities:
            if str(city["tier"]) not in tier_set:
                continue
            cx, cy = off_x + (float(city["mx"]) - min_x) * scale, off_y + (max_y - float(city["my"])) * scale
            if not (vx + 8 <= cx <= vx + vw - 8 and vy + 10 <= cy <= vy + vh - 10):
                continue
            dx, dy, anchor, name_esc = float(city["dx"]), float(city["dy"]), html.escape(str(city["anchor"])), html.escape(str(city["name"]))
            city_nodes.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#0F172A" stroke="#FFFFFF" stroke-width="1.5"/>'
                f'<text x="{cx + dx:.1f}" y="{cy + dy:.1f}" text-anchor="{anchor}" font-family="{_FF}" font-size="{font_sz}" '
                f'font-weight="700" fill="none" stroke="#FFFFFF" stroke-width="4" stroke-linejoin="round">{name_esc}</text>'
                f'<text x="{cx + dx:.1f}" y="{cy + dy:.1f}" text-anchor="{anchor}" font-family="{_FF}" font-size="{font_sz}" '
                f'font-weight="700" fill="#0F172A" stroke="none">{name_esc}</text>'
            )
        g_attr = 'id="country-contours"' if not clip_id or str(clip_id).startswith("clip-map-") else 'class="country-contours"'
        sw = "1.4" if vw >= 760 else "1.1"
        borders_and_cities_svg = (
            f'<g {g_attr} fill="none" stroke="#475569" stroke-width="{sw}">{paths_joined}</g>'
            f'<g class="country-labels">{"".join(cc_labels)}</g><g class="city-markers">{"".join(city_nodes)}</g>'
        )
        return land_fill_svg, borders_and_cities_svg

    def _render_single_territory_map_svg(
        self: Any, portal: str, portal_label: str, slug: str,
        t_metrics: Mapping[str, Any], map_geom: Mapping[str, Any],
        templates: Mapping[str, Any], catalog_version: str, svg_max_bytes: int,
    ) -> Tuple[str, int]:
        """2. Renders dedicated full-page 1600x900 map 05_map_{slug}.svg with tight viewport-matched zoom (0 overlap, 0 right gap)."""
        raw_hex, slug_r6, b_raw = map_geom["raw_hex_xy"], map_geom["slug_r6"], map_geom["bounds"]
        hull_map = map_geom["territory_hull_xy"] if "territory_hull_xy" in map_geom else {}
        hull_ent = hull_map[slug] if (slug in hull_map and hull_map[slug]["rings"]) else None
        vp: Tuple[float, float, float, float] = (40.0, 104.0, 1060.0, 740.0)
        ar = vp[2] / vp[3]
        tiles_h6 = [] if hull_ent is not None else [h for h in (slug_r6[slug] if slug in slug_r6 else []) if h in raw_hex]
        if hull_ent is not None:
            hb = hull_ent["bounds"]
            min_x, max_x, min_y, max_y = float(hb[0]), float(hb[1]), float(hb[2]), float(hb[3])
            px_pad, py_pad = max((max_x - min_x) * 0.14, 6000.0), max((max_y - min_y) * 0.14, 6000.0)
            min_x, max_x, min_y, max_y = min_x - px_pad, max_x + px_pad, min_y - py_pad, max_y + py_pad
        else:
            xs = [pt[0] for h in tiles_h6 for pt in raw_hex[h]]
            ys = [pt[1] for h in tiles_h6 for pt in raw_hex[h]]
            if xs and ys:
                min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
                px_pad, py_pad = max((max_x - min_x) * 0.14, 6000.0), max((max_y - min_y) * 0.14, 6000.0)
                min_x, max_x, min_y, max_y = min_x - px_pad, max_x + px_pad, min_y - py_pad, max_y + py_pad
            else:
                min_x, max_x, min_y, max_y = float(b_raw[0]), float(b_raw[1]), float(b_raw[2]), float(b_raw[3])
        sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        if sx / sy < ar:
            cx, half_x = (min_x + max_x) * 0.5, sy * ar * 0.5
            min_x, max_x = cx - half_x, cx + half_x
        else:
            cy, half_y = (min_y + max_y) * 0.5, (sx / ar) * 0.5
            min_y, max_y = cy - half_y, cy + half_y
        bounds: Tuple[float, float, float, float] = (min_x, max_x, min_y, max_y)
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        scale = min(vp[2] / span_x, vp[3] / span_y)
        off_x, off_y = vp[0] + (vp[2] - span_x * scale) * 0.5, vp[1] + (vp[3] - span_y * scale) * 0.5
        lot_d: List[str] = []
        if hull_ent is not None:
            for rg in hull_ent["rings"]:
                pts = [(round(off_x + (x - min_x) * scale, 1), round(off_y + (max_y - y) * scale, 1)) for x, y in rg]
                if len(pts) >= 3:
                    lot_d.append(f"M{pts[0][0]} {pts[0][1]}" + "".join(f"L{px} {py}" for px, py in pts[1:]) + "Z")
        elif tiles_h6:
            merged = unary_union([Polygon(raw_hex[h]) for h in tiles_h6])
            for g in (list(merged.geoms) if hasattr(merged, "geoms") else [merged]):
                if hasattr(g, "exterior"):
                    pts = [(round(off_x + (x - min_x) * scale, 1), round(off_y + (max_y - y) * scale, 1)) for x, y in g.exterior.coords]
                    if len(pts) >= 3:
                        lot_d.append(f"M{pts[0][0]} {pts[0][1]}" + "".join(f"L{px} {py}" for px, py in pts[1:]) + "Z")
        clip_id = f"clip-map-{slug}"
        land_svg, borders_cities = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], map_geom["cities"], vp, bounds, clip_id, ("major",), True)
        d_name, cov = str(t_metrics["display_name"]), str(t_metrics["coverage_completeness"])
        badge_col = _EMERALD if cov == "FULL_NATIONAL" else _SAPPHIRE_DARK
        cc_map = t_metrics["country_counts"] if "country_counts" in t_metrics else {}
        cc_str = ", ".join(f"{k}: {int(v):,}" for k, v in sorted(cc_map.items()) if int(v) > 0) or "N/A"
        ui_lbl = templates["svg_ui_labels"]
        footer_tag = html.escape(str(ui_lbl["map_footer_tagline"]))
        notice_lines = textwrap.wrap(str(t_metrics["bounds_caveat_note"]), width=54)[:3] + [str(ln) for ln in ui_lbl["boundary_notice_lines"]][:2]
        notice_svg = [
            f'<text x="1158" y="{678 + i * 21}" font-family="{_FF}" font-size="11.5" fill="#334155">{html.escape(ln)}</text>'
            for i, ln in enumerate(notice_lines)
        ]
        lot_paths = "".join(f'<path d="{d}"/>' for d in lot_d)
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
            f'<defs><clipPath id="{clip_id}"><rect x="40" y="104" width="1060" height="740" rx="10"/></clipPath></defs>',
            f'<rect width="1600" height="900" fill="#F8FAFC"/><rect x="0" y="0" width="1600" height="10" fill="{_SAPPHIRE_DARK}"/>',
            f'<text x="40" y="52" font-family="{_FF}" font-size="27" font-weight="700" fill="#0F172A">{html.escape(d_name)} — Coverage Map</text>',
            f'<text x="40" y="82" font-family="{_FF}" font-size="15" fill="#334155">{html.escape(portal_label)} | Partition: territory={html.escape(slug)} | OGC:CRS84 (0 Overlap)</text>',
            f'<g clip-path="url(#{clip_id})"><rect x="40" y="104" width="1060" height="740" fill="#E0F2FE"/>{land_svg}',
            f'<g class="territory-coverage-fill" fill="{_SAPPHIRE_MID}" fill-opacity="0.34" stroke="{_SAPPHIRE_DARK}" stroke-width="2.6">{lot_paths}</g>{borders_cities}</g>',
            '<rect x="40" y="104" width="1060" height="740" rx="10" fill="none" stroke="#CBD5E1" stroke-width="1.5"/>',
            '<rect x="1124" y="104" width="436" height="740" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>',
            f'<text x="1144" y="138" font-family="{_FF}" font-size="17" font-weight="700" fill="#0F172A">{html.escape(d_name if len(d_name) <= 34 else d_name[:31] + "...")}</text>',
            f'<text x="1144" y="160" font-family="{_FF}" font-size="12" fill="#475569">territory={html.escape(slug)}</text>',
            f'<rect x="1144" y="172" width="180" height="24" rx="12" fill="{badge_col}"/><text x="1234" y="188" text-anchor="middle" font-family="{_FF}" font-size="11" font-weight="700" fill="#FFFFFF">{html.escape(cov)}</text>',
            f'<rect x="1144" y="210" width="192" height="62" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1156" y="232" font-family="{_FF}" font-size="11" font-weight="700" fill="#475569">H3 RES 12 (~10 m)</text><text x="1156" y="257" font-family="{_FF}" font-size="18" font-weight="700" fill="{_SAPPHIRE_DARK}">{int(t_metrics["res12_cells"]):,}</text>',
            f'<rect x="1348" y="210" width="192" height="62" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1360" y="232" font-family="{_FF}" font-size="11" font-weight="700" fill="#475569">H3 RES 9 (~175 m)</text><text x="1360" y="257" font-family="{_FF}" font-size="18" font-weight="700" fill="{_EMERALD}">{int(t_metrics["res9_cells"]):,}</text>',
            f'<rect x="1144" y="284" width="126" height="58" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1154" y="305" font-family="{_FF}" font-size="10.5" font-weight="700" fill="#475569">H3 RES 8</text><text x="1154" y="328" font-family="{_FF}" font-size="16" font-weight="700" fill="#0F172A">{int(t_metrics["res8_cells"]):,}</text>',
            f'<rect x="1279" y="284" width="126" height="58" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1289" y="305" font-family="{_FF}" font-size="10.5" font-weight="700" fill="#475569">H3 RES 6 TILES</text><text x="1289" y="328" font-family="{_FF}" font-size="16" font-weight="700" fill="#0F172A">{int(t_metrics["res6_tiles"]):,}</text>',
            f'<rect x="1414" y="284" width="126" height="58" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1424" y="305" font-family="{_FF}" font-size="10.5" font-weight="700" fill="#475569">EST. ZSTD MB</text><text x="1424" y="328" font-family="{_FF}" font-size="16" font-weight="700" fill="#0F172A">{float(t_metrics["total_zstd_mb"]):.2f}</text>',
            f'<rect x="1144" y="356" width="396" height="68" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1158" y="378" font-family="{_FF}" font-size="11.5" font-weight="700" fill="#0F172A">Country Cell Distribution (H3 Res 12)</text><text x="1158" y="404" font-family="{_FF}" font-size="12" fill="#334155">{html.escape(cc_str if len(cc_str) <= 56 else cc_str[:53] + "...")}</text>',
            f'<rect x="1144" y="438" width="396" height="82" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1158" y="460" font-family="{_FF}" font-size="12" font-weight="700" fill="#0F172A">Colorblind-Safe Sapphire Legend</text>'
            f'<rect x="1158" y="472" width="16" height="12" rx="2" fill="{_SAPPHIRE_MID}" fill-opacity="0.34" stroke="{_SAPPHIRE_DARK}" stroke-width="2"/><text x="1182" y="482" font-family="{_FF}" font-size="12" fill="#334155">Routed Territory Footprint (Tight Concave Hull)</text>'
            f'<line x1="1158" y1="502" x2="1174" y2="502" stroke="#475569" stroke-width="2"/><text x="1182" y="506" font-family="{_FF}" font-size="12" fill="#334155">National Borders (BE / LU / FR / NL / DE)</text>',
            f'<rect x="1144" y="630" width="396" height="196" rx="8" fill="#FFFBEB" stroke="{_AMBER}" stroke-width="1.2"/>',
            f'<text x="1158" y="654" font-family="{_FF}" font-size="13" font-weight="700" fill="#0F172A">Transparent Boundary Notice</text>', *notice_svg,
            f'<text x="40" y="876" font-family="{_FF}" font-size="13" fill="#475569">{footer_tag}</text>',
            f'<text x="1560" y="876" text-anchor="end" font-family="{_FF}" font-size="13.5" font-weight="600" fill="#0F172A">{html.escape(portal_label)} | {html.escape(catalog_version)}</text>',
            "</svg>",
        ]) + "\n"
        size_b = self.validate_svg_xml_and_palette(svg_text, f"{portal}/assets/05_map_{slug}.svg", svg_max_bytes=svg_max_bytes, require_explicit_text_font=True)
        return svg_text, size_b

    def _render_samples_map_svg(
        self: Any, portal: str, portal_label: str,
        territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        templates: Mapping[str, Any], catalog_version: str, svg_max_bytes: int,
    ) -> Tuple[str, int]:
        """3. Renders 05_map_samples.svg (side-by-side tight-zoom Uccle & Arlon-LU samples with viewport-matched aspect ratio)."""
        raw_hex, slug_r6, cities, b_raw = map_geom["raw_hex_xy"], map_geom["slug_r6"], map_geom["cities"], map_geom["bounds"]
        hull_map = map_geom["territory_hull_xy"] if "territory_hull_xy" in map_geom else {}
        def_bounds: Tuple[float, float, float, float] = (float(b_raw[0]), float(b_raw[1]), float(b_raw[2]), float(b_raw[3]))
        sample_specs = (
            ("sample_brussels_uccle", "Brussels Uccle & Ixelles (Urban Sample)", _SAPPHIRE_DARK, _SAPPHIRE_MID, 40, ("Brussels", "Uccle"), "Anti-leakage preview capped at 25,000 cells (~10 m)"),
            ("sample_arlon_lux_border", "Arlon & Luxembourg Cross-Border Sample", _EMERALD, _SAPPHIRE_MID, 820, ("Arlon", "Luxembourg"), "Cross-border BE/LU preview capped at 48,000 cells (~10 m)"),
        )
        ar = 704.0 / 560.0
        defs_s, panels_s = [], []
        for s_idx, (s_slug, s_title, s_col, fill_col, px, focus_cities, s_note) in enumerate(sample_specs):
            clip_id, vp = f"clip-sample-{s_idx}", (float(px + 18), 184.0, 704.0, 560.0)
            defs_s.append(f'<clipPath id="{clip_id}"><rect x="{px + 18}" y="184" width="704" height="560" rx="8"/></clipPath>')
            hull_ent = hull_map[s_slug] if (s_slug in hull_map and hull_map[s_slug]["rings"]) else None
            tiles_h6 = [] if hull_ent is not None else [h for h in (slug_r6[s_slug] if s_slug in slug_r6 else []) if h in raw_hex]
            src_rgs = hull_ent["rings"] if hull_ent is not None else [raw_hex[h] for h in tiles_h6]
            xs = [pt[0] for rg in src_rgs for pt in rg] + [float(c["mx"]) for c in cities if str(c["name"]) in focus_cities]
            ys = [pt[1] for rg in src_rgs for pt in rg] + [float(c["my"]) for c in cities if str(c["name"]) in focus_cities]
            if xs and ys:
                pad_x, pad_y = max(max(4000.0, max(xs) - min(xs)) * 0.35, 3500.0), max(max(4000.0, max(ys) - min(ys)) * 0.35, 3500.0)
                min_x, max_x, min_y, max_y = min(xs) - pad_x, max(xs) + pad_x, min(ys) - pad_y, max(ys) + pad_y
            else:
                min_x, max_x, min_y, max_y = def_bounds
            sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
            if sx / sy < ar:
                cx, half_x = (min_x + max_x) * 0.5, sy * ar * 0.5
                min_x, max_x = cx - half_x, cx + half_x
            else:
                cy, half_y = (min_y + max_y) * 0.5, (sx / ar) * 0.5
                min_y, max_y = cy - half_y, cy + half_y
            z_bounds: Tuple[float, float, float, float] = (min_x, max_x, min_y, max_y)
            z_sx, z_sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
            z_sc = min(vp[2] / z_sx, vp[3] / z_sy)
            z_ox, z_oy = vp[0] + (vp[2] - z_sx * z_sc) * 0.5, vp[1] + (vp[3] - z_sy * z_sc) * 0.5
            hex_paths_z = [
                f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{x} {y}" for x, y in pts[1:]) + 'Z"/>'
                for rg in src_rgs
                for pts in ([(round(z_ox + (x - min_x) * z_sc, 1), round(z_oy + (max_y - y) * z_sc, 1)) for x, y in rg],)
                if len(pts) >= 3
            ]
            land_z, borders_cities_z = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], cities, vp, z_bounds, clip_id, ("major", "sample"), True)
            m = territory_metrics[s_slug] if s_slug in territory_metrics else {"res12_cells": 0, "res9_cells": 0, "res6_tiles": 0, "total_zstd_mb": 0.0}
            panels_s.extend([
                f'<rect x="{px}" y="104" width="740" height="736" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/><rect x="{px}" y="104" width="740" height="8" rx="4" fill="{s_col}"/>',
                f'<text x="{px + 18}" y="140" font-family="{_FF}" font-size="19" font-weight="700" fill="#0F172A">{html.escape(s_title)}</text>',
                f'<rect x="{px + 598}" y="122" width="124" height="24" rx="12" fill="{s_col}"/><text x="{px + 660}" y="138" text-anchor="middle" font-family="{_FF}" font-size="11" font-weight="700" fill="#FFFFFF">FREE_SAMPLE</text>',
                f'<text x="{px + 18}" y="168" font-family="{_FF}" font-size="13" fill="#334155">Partition: territory={s_slug} | Tight Concave Hull Footprint | {int(m["res6_tiles"])} H3 Res 6 Tiles</text>',
                f'<g clip-path="url(#{clip_id})"><rect x="{px + 18}" y="184" width="704" height="560" fill="#E0F2FE"/>{land_z}<g class="sample-hex-tiles" fill="{fill_col}" fill-opacity="0.42" stroke="{s_col}" stroke-width="1.8">{"".join(hex_paths_z)}</g>{borders_cities_z}</g>',
                f'<rect x="{px + 18}" y="184" width="704" height="560" rx="8" fill="none" stroke="#CBD5E1" stroke-width="1.2"/><rect x="{px + 18}" y="756" width="704" height="68" rx="8" fill="#F8FAFC" stroke="#E2E8F0"/>',
                f'<text x="{px + 32}" y="782" font-family="{_FF}" font-size="14" font-weight="700" fill="#0F172A">~10 m Cells: {int(m["res12_cells"]):,} | ~175 m Hexes: {int(m["res9_cells"]):,} | ZSTD: {float(m["total_zstd_mb"]):.2f} MB</text>',
                f'<text x="{px + 32}" y="808" font-family="{_FF}" font-size="12" fill="#475569">{html.escape(s_note)}</text>',
            ])
        footer_tag = html.escape(str(templates["svg_ui_labels"]["map_footer_tagline"]))
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
            f'<defs>{"".join(defs_s)}</defs><rect width="1600" height="900" fill="#F8FAFC"/><rect x="0" y="0" width="1600" height="10" fill="{_EMERALD}"/>',
            f'<text x="40" y="52" font-family="{_FF}" font-size="27" font-weight="700" fill="#0F172A">{html.escape(portal_label)} — Free Evaluation Samples Zoom (Uccle &amp; Arlon-Luxembourg)</text>',
            f'<text x="40" y="82" font-family="{_FF}" font-size="15" fill="#334155">Side-by-Side Tight-Zoom Previews | Urban Micro-Granularity (~10 m) vs Cross-Border BE/LU Continuity | OGC:CRS84</text>',
            *panels_s,
            f'<text x="40" y="876" font-family="{_FF}" font-size="13" fill="#475569">{footer_tag}</text>',
            f'<text x="1560" y="876" text-anchor="end" font-family="{_FF}" font-size="13.5" font-weight="600" fill="#0F172A">{html.escape(portal_label)} | {html.escape(catalog_version)}</text>',
            "</svg>",
        ]) + "\n"
        size_b = self.validate_svg_xml_and_palette(svg_text, f"{portal}/assets/05_map_samples.svg", svg_max_bytes=svg_max_bytes, require_explicit_text_font=True)
        return svg_text, size_b

    def render_portal_thematic_map_svgs(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]],
        territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        templates: Mapping[str, Any], svg_max_bytes: int, catalog_version: str,
    ) -> List[Path]:
        """4. Atomically writes 1 dedicated 05_map_{slug}.svg per non-sample routed territory + 05_map_samples.svg across all 4 portals (19 SVGs)."""
        written: List[Path] = []
        for portal, scope in portal_scopes.items():
            portal_label, assets_dir = str(templates["playbooks"][portal]["portal_label"]), Path(release_dir) / portal / "assets"
            assets_dir.mkdir(parents=True, exist_ok=True)
            sample_set = set(scope["sample_territories"])
            routed_non_sample = [s for s in scope["routed_territories"] if s in territory_metrics and s not in sample_set]
            svg_items: List[Tuple[str, str]] = []
            for slug in routed_non_sample:
                body, _ = self._render_single_territory_map_svg(portal, portal_label, slug, territory_metrics[slug], map_geom, templates, catalog_version, svg_max_bytes)
                svg_items.append((f"05_map_{slug}.svg", body))
            samples_body, _ = self._render_samples_map_svg(portal, portal_label, territory_metrics, map_geom, templates, catalog_version, svg_max_bytes)
            svg_items.append(("05_map_samples.svg", samples_body))
            for fname, body in svg_items:
                out_p = assets_dir / fname
                tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
                tmp_p.write_text(body, encoding="utf-8")
                os.replace(tmp_p, out_p)
                written.append(out_p)
        return written
