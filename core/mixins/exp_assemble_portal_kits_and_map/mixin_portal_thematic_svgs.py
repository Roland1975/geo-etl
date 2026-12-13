# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_thematic_svgs.py

import html
import os
from pathlib import Path
from typing import Any, List, Mapping, Optional, Sequence, Tuple
from shapely.geometry import Polygon
from shapely.ops import unary_union

THEMATIC_MAP_ASSET_FILENAMES: Tuple[str, ...] = ("05a_corridor_and_countries.svg", "05b_regional_packs_split.svg", "05c_free_samples_zoom.svg")
_FF: str = "DejaVu Sans, Arial, sans-serif"
_PANEL_COLORS: Tuple[str, ...] = ("#005A9C", "#E69F00", "#009E73", "#D55E00")


class PortalThematicSvgMapsMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Renders light-mode basemap+cities layer and 3 thematic 1600x900 map assets (05a/05b/05c) per portal."""

    def _render_light_basemap_and_cities(
        self: Any, country_rings_xy: Mapping[str, Sequence[Sequence[Tuple[float, float]]]],
        cities: Sequence[Mapping[str, Any]], viewport: Tuple[float, float, float, float],
        bounds: Tuple[float, float, float, float], clip_id: Optional[str],
        city_tiers: Tuple[str, ...] = ("major",), show_country_labels: bool = True,
    ) -> Tuple[str, str]:
        """1. Projects clipped country polygons and reference cities into a viewport, returning (land_fill_svg, borders_and_cities_svg)."""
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
                    cc_labels.append(
                        f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="{_FF}" font-size="13" '
                        f'font-weight="700" fill="#64748B" fill-opacity="0.78" stroke="#FFFFFF" stroke-width="2.5" paint-order="stroke">{html.escape(str(cc))}</text>'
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
            dx, dy, anchor = float(city["dx"]), float(city["dy"]), html.escape(str(city["anchor"]))
            city_nodes.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#0F172A" stroke="#FFFFFF" stroke-width="1.5"/>'
                f'<text x="{cx + dx:.1f}" y="{cy + dy:.1f}" text-anchor="{anchor}" font-family="{_FF}" font-size="{font_sz}" '
                f'font-weight="700" fill="#0F172A" stroke="#FFFFFF" stroke-width="3.5" paint-order="stroke">{html.escape(str(city["name"]))}</text>'
            )
        g_attr = 'id="country-contours"' if not clip_id or clip_id == "clip-05a" else 'class="country-contours"'
        sw = "1.4" if vw >= 760 else "1.1"
        borders_and_cities_svg = (
            f'<g {g_attr} fill="none" stroke="#475569" stroke-width="{sw}">{paths_joined}</g>'
            f'<g class="country-labels">{"".join(cc_labels)}</g><g class="city-markers">{"".join(city_nodes)}</g>'
        )
        return land_fill_svg, borders_and_cities_svg

    def _render_05a_corridor_and_countries(
        self: Any, portal: str, portal_label: str, scope: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        catalog_version: str, svg_max_bytes: int,
    ) -> Tuple[str, int]:
        """2. Renders 05a_corridor_and_countries.svg: unified light-mode portal coverage over clipped national borders & 8 reference cities."""
        b_raw = map_geom["bounds"]
        bounds: Tuple[float, float, float, float] = (float(b_raw[0]), float(b_raw[1]), float(b_raw[2]), float(b_raw[3]))
        vp, (min_x, max_x, min_y, max_y) = (40.0, 104.0, 1060.0, 740.0), bounds
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        scale = min(vp[2] / span_x, vp[3] / span_y)
        off_x, off_y = vp[0] + (vp[2] - span_x * scale) * 0.5, vp[1] + (vp[3] - span_y * scale) * 0.5
        raw_hex, slug_r6, sample_set = map_geom["raw_hex_xy"], map_geom["slug_r6"], set(scope["sample_territories"])
        routed = [s for s in scope["routed_territories"] if s in territory_metrics and s not in sample_set] or [s for s in scope["all_territories"] if s in territory_metrics]
        flagship = "be_national" if "be_national" in routed else ("lu_crossborder_basin" if "lu_crossborder_basin" in routed else routed[0])
        uni_d: List[str] = []
        flag_d: List[str] = []
        for h6_list, target_d in ((sorted({h for s in routed for h in slug_r6.get(s, []) if h in raw_hex}), uni_d), ([h for h in slug_r6.get(flagship, []) if h in raw_hex], flag_d)):
            if h6_list:
                merged = unary_union([Polygon(raw_hex[h]) for h in h6_list])
                for g in (list(merged.geoms) if hasattr(merged, "geoms") else [merged]):
                    if hasattr(g, "exterior"):
                        pts = [(round(off_x + (x - min_x) * scale, 1), round(off_y + (max_y - y) * scale, 1)) for x, y in g.exterior.coords]
                        if len(pts) >= 3:
                            target_d.append(f"M{pts[0][0]} {pts[0][1]}" + "".join(f"L{px} {py}" for px, py in pts[1:]) + "Z")
        land_svg, borders_cities = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], map_geom["cities"], vp, bounds, "clip-05a", ("major",), True)
        lead_m = territory_metrics[routed[0]]
        lot_rows_svg = [
            f'<rect x="1144" y="{344 + i * 54}" width="396" height="46" rx="7" fill="#F8FAFC" stroke="#E2E8F0"/>'
            f'<rect x="1144" y="{344 + i * 54}" width="5" height="46" rx="2" fill="{"#009E73" if str(territory_metrics[s]["coverage_completeness"]) == "FULL_NATIONAL" else "#005A9C"}"/>'
            f'<text x="1158" y="{363 + i * 54}" font-family="{_FF}" font-size="13" font-weight="700" fill="#0F172A">{html.escape(s)}</text>'
            f'<text x="1158" y="{381 + i * 54}" font-family="{_FF}" font-size="11.5" fill="#475569">{int(territory_metrics[s]["res12_cells"]):,} (~10 m) | {int(territory_metrics[s]["res9_cells"]):,} (~175 m) | {float(territory_metrics[s]["total_zstd_mb"]):.1f} MB</text>'
            for i, s in enumerate(routed[:5])
        ]
        uni_paths, flag_paths = "".join(f'<path d="{d}"/>' for d in uni_d), "".join(f'<path d="{d}"/>' for d in flag_d)
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
            '<defs><clipPath id="clip-05a"><rect x="40" y="104" width="1060" height="740" rx="10"/></clipPath></defs>',
            '<rect width="1600" height="900" fill="#F8FAFC"/><rect x="0" y="0" width="1600" height="10" fill="#005A9C"/>',
            f'<text x="40" y="52" font-family="{_FF}" font-size="27" font-weight="700" fill="#0F172A">{html.escape(portal_label)} — Cross-Border Coverage &amp; National Borders</text>',
            f'<text x="40" y="82" font-family="{_FF}" font-size="15" fill="#334155">Unified Footprint ({len(scope["all_territories"])} Scoped Territories) | Street Precision (~10 m) &amp; Neighborhood BI (~175 m) | OGC:CRS84</text>',
            f'<g clip-path="url(#clip-05a)"><rect x="40" y="104" width="1060" height="740" fill="#E0F2FE"/>{land_svg}',
            f'<g class="portal-coverage-fill" fill="#005A9C" fill-opacity="0.34" stroke="#005A9C" stroke-width="2.4">{uni_paths}</g>',
            f'<g class="flagship-outline" fill="none" stroke="#E69F00" stroke-width="2.6">{flag_paths}</g>{borders_cities}</g>',
            '<rect x="40" y="104" width="1060" height="740" rx="10" fill="none" stroke="#CBD5E1" stroke-width="1.5"/>',
            '<rect x="1124" y="104" width="436" height="740" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>',
            f'<text x="1144" y="138" font-family="{_FF}" font-size="17" font-weight="700" fill="#0F172A">Portal Coverage Summary</text>',
            f'<rect x="1144" y="152" width="192" height="62" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1156" y="174" font-family="{_FF}" font-size="11" font-weight="700" fill="#475569">STREET PRECISION (~10 m)</text><text x="1156" y="199" font-family="{_FF}" font-size="18" font-weight="700" fill="#005A9C">{int(lead_m["res12_cells"]):,}</text>',
            f'<rect x="1348" y="152" width="192" height="62" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1360" y="174" font-family="{_FF}" font-size="11" font-weight="700" fill="#475569">NEIGHBORHOOD (~175 m)</text><text x="1360" y="199" font-family="{_FF}" font-size="18" font-weight="700" fill="#009E73">{int(lead_m["res9_cells"]):,}</text>',
            f'<rect x="1144" y="226" width="396" height="72" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/><text x="1158" y="248" font-family="{_FF}" font-size="11.5" font-weight="700" fill="#0F172A">Colorblind-Safe Legend</text>'
            f'<rect x="1158" y="258" width="14" height="12" rx="2" fill="#005A9C" fill-opacity="0.34" stroke="#005A9C" stroke-width="1.8"/><text x="1178" y="268" font-family="{_FF}" font-size="11.5" fill="#334155">Unified Portal Scope</text>'
            f'<line x1="1330" y1="264" x2="1348" y2="264" stroke="#E69F00" stroke-width="3"/><text x="1354" y="268" font-family="{_FF}" font-size="11.5" fill="#334155">Flagship Highlight</text>'
            f'<line x1="1158" y1="284" x2="1172" y2="284" stroke="#475569" stroke-width="2"/><text x="1178" y="288" font-family="{_FF}" font-size="11.5" fill="#334155">National Borders (BE/LU/FR/NL/DE)</text>',
            f'<text x="1144" y="328" font-family="{_FF}" font-size="14" font-weight="700" fill="#0F172A">Routed Commercial Lots ({len(routed)})</text>', *lot_rows_svg,
            '<rect x="1144" y="652" width="396" height="172" rx="8" fill="#FFFBEB" stroke="#E69F00" stroke-width="1.2"/>',
            f'<text x="1158" y="676" font-family="{_FF}" font-size="13" font-weight="700" fill="#0F172A">Transparent Boundary Notice</text>',
            f'<text x="1158" y="700" font-family="{_FF}" font-size="11.5" fill="#334155">Corridor bounds: 49.30N / 6.95E / 51.80N (OGC:CRS84)</text>',
            f'<text x="1158" y="722" font-family="{_FF}" font-size="11.5" fill="#334155">100% National: Belgium &amp; Luxembourg only (0 NL/DE pack)</text>',
            f'<text x="1158" y="744" font-family="{_FF}" font-size="11.5" fill="#334155">Excludes Metz, Nancy, Saarbruecken, Bonn &amp; Rotterdam</text>',
            f'<text x="1158" y="766" font-family="{_FF}" font-size="11.5" fill="#334155">Free samples: Uccle-Ixelles &amp; Arlon-Luxembourg border</text>',
            f'<text x="1158" y="796" font-family="{_FF}" font-size="11" fill="#475569">Exact polygons in manifests/territory_boundaries.geojson</text>',
            f'<text x="40" y="876" font-family="{_FF}" font-size="13.5" fill="#475569">Overture Maps (CDLA-2.0) | OpenStreetMap (ODbL-1.0) | 13 Public GTFS Feeds | 0 PII GDPR-Native</text>',
            f'<text x="1560" y="876" text-anchor="end" font-family="{_FF}" font-size="13.5" font-weight="600" fill="#0F172A">{html.escape(portal_label)} | {html.escape(catalog_version)}</text>',
            "</svg>",
        ]) + "\n"
        size_b = self.validate_svg_xml_and_palette(svg_text, f"{portal}/assets/05a_corridor_and_countries.svg", svg_max_bytes=svg_max_bytes, require_explicit_text_font=True)
        return svg_text, size_b

    def _render_05b_regional_packs_split(
        self: Any, portal: str, portal_label: str, scope: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        catalog_version: str, svg_max_bytes: int,
    ) -> Tuple[str, int]:
        """3. Renders 05b_regional_packs_split.svg: 2x2 small multiples with 1 isolated commercial pack per panel and 0 overlap."""
        b_raw = map_geom["bounds"]
        bounds: Tuple[float, float, float, float] = (float(b_raw[0]), float(b_raw[1]), float(b_raw[2]), float(b_raw[3]))
        raw_hex, slug_r6, (min_x, max_x, min_y, max_y) = map_geom["raw_hex_xy"], map_geom["slug_r6"], bounds
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        sample_set = set(scope["sample_territories"])
        routed = [s for s in scope["routed_territories"] if s in territory_metrics and s not in sample_set]
        slots: List[Tuple[str, List[str], str, str, str]] = [
            (str(territory_metrics[s]["display_name"]), [s], str(territory_metrics[s]["coverage_completeness"]),
             f'{int(territory_metrics[s]["res12_cells"]):,} (~10 m) | {int(territory_metrics[s]["res9_cells"]):,} (~175 m) | {float(territory_metrics[s]["total_zstd_mb"]):.1f} MB',
             str(territory_metrics[s]["bounds_caveat_note"]))
            for s in routed[:4]
        ]
        if len(slots) < 4:
            s_list = [s for s in scope["sample_territories"] if s in territory_metrics]
            s_kpi = f"{sum(int(territory_metrics[s]['res12_cells']) for s in s_list):,} (~10 m) | {sum(int(territory_metrics[s]['res9_cells']) for s in s_list):,} (~175 m) | {sum(float(territory_metrics[s]['total_zstd_mb']) for s in s_list):.1f} MB"
            slots.append(("Free Evaluation Samples (Uccle & Arlon-LU)", s_list, "FREE_SAMPLE", s_kpi, "Anti-leakage evaluation slices included for offline SQL & GIS verification"))
        coords_2x2, defs_list, panels_svg = ((40, 102), (820, 102), (40, 470), (820, 470)), [], []
        for idx, (title_txt, slugs_p, badge, kpi_txt, caveat_txt) in enumerate(slots[:4]):
            px, py = coords_2x2[idx]
            clip_id, col, vp = f"clip-05b-{idx}", _PANEL_COLORS[idx % len(_PANEL_COLORS)], (float(px + 14), float(py + 66), 712.0, 244.0)
            defs_list.append(f'<clipPath id="{clip_id}"><rect x="{px + 14}" y="{py + 66}" width="712" height="244" rx="6"/></clipPath>')
            scale = min(vp[2] / span_x, vp[3] / span_y)
            off_x, off_y = vp[0] + (vp[2] - span_x * scale) * 0.5, vp[1] + (vp[3] - span_y * scale) * 0.5
            h6_list = sorted({h for s in slugs_p for h in slug_r6.get(s, []) if h in raw_hex})
            lot_d: List[str] = []
            if h6_list:
                merged = unary_union([Polygon(raw_hex[h]) for h in h6_list])
                for g in (list(merged.geoms) if hasattr(merged, "geoms") else [merged]):
                    if hasattr(g, "exterior"):
                        pts = [(round(off_x + (x - min_x) * scale, 1), round(off_y + (max_y - y) * scale, 1)) for x, y in g.exterior.coords]
                        if len(pts) >= 3:
                            lot_d.append(f"M{pts[0][0]} {pts[0][1]}" + "".join(f"L{x} {y}" for x, y in pts[1:]) + "Z")
            land_svg, borders_cities = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], map_geom["cities"], vp, bounds, clip_id, ("major",), False)
            short_title = title_txt if len(title_txt) <= 46 else (title_txt[:43] + "...")
            short_cav = caveat_txt if len(caveat_txt) <= 95 else (caveat_txt[:92] + "...")
            b_fg, lot_paths = ("#0F172A" if col == "#E69F00" else "#FFFFFF"), "".join(f'<path d="{d}"/>' for d in lot_d)
            panels_svg.extend([
                f'<rect x="{px}" y="{py}" width="740" height="346" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/><rect x="{px}" y="{py}" width="740" height="6" rx="3" fill="{col}"/>',
                f'<text x="{px + 16}" y="{py + 30}" font-family="{_FF}" font-size="16.5" font-weight="700" fill="#0F172A">{html.escape(short_title)}</text>',
                f'<rect x="{px + 586}" y="{py + 13}" width="140" height="22" rx="11" fill="{col}"/><text x="{px + 656}" y="{py + 28}" text-anchor="middle" font-family="{_FF}" font-size="10.5" font-weight="700" fill="{b_fg}">{html.escape(badge)}</text>',
                f'<text x="{px + 16}" y="{py + 52}" font-family="{_FF}" font-size="12.5" font-weight="600" fill="#334155">{html.escape(kpi_txt)}</text>',
                f'<g clip-path="url(#{clip_id})"><rect x="{px + 14}" y="{py + 66}" width="712" height="244" fill="#E0F2FE"/>{land_svg}<g fill="{col}" fill-opacity="0.50" stroke="{col}" stroke-width="2.0">{lot_paths}</g>{borders_cities}</g>',
                f'<rect x="{px + 14}" y="{py + 66}" width="712" height="244" rx="6" fill="none" stroke="#CBD5E1" stroke-width="1"/>',
                f'<text x="{px + 16}" y="{py + 332}" font-family="{_FF}" font-size="11" fill="#475569">{html.escape(short_cav)}</text>',
            ])
        svg_text = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
            f'<defs>{"".join(defs_list)}</defs><rect width="1600" height="900" fill="#F8FAFC"/><rect x="0" y="0" width="1600" height="10" fill="#E69F00"/>',
            f'<text x="40" y="52" font-family="{_FF}" font-size="27" font-weight="700" fill="#0F172A">{html.escape(portal_label)} — Commercial Territory Packs Split (Zero Overlap)</text>',
            f'<text x="40" y="80" font-family="{_FF}" font-size="15" fill="#334155">2x2 Independent Small Multiples | Colorblind-Safe Palette | Clipped National Borders | OGC:CRS84</text>',
            *panels_svg,
            f'<text x="40" y="876" font-family="{_FF}" font-size="13.5" fill="#475569">One pack per panel: zero overlap, zero visual mixing | Exact GeoJSON in manifests/territory_boundaries.geojson</text>',
            f'<text x="1560" y="876" text-anchor="end" font-family="{_FF}" font-size="13.5" font-weight="600" fill="#0F172A">{html.escape(portal_label)} | {html.escape(catalog_version)}</text>',
            "</svg>",
        ]) + "\n"
        size_b = self.validate_svg_xml_and_palette(svg_text, f"{portal}/assets/05b_regional_packs_split.svg", svg_max_bytes=svg_max_bytes, require_explicit_text_font=True)
        return svg_text, size_b

    def render_portal_thematic_map_svgs(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]],
        territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        templates: Mapping[str, Any], svg_max_bytes: int, catalog_version: str,
    ) -> List[Path]:
        """4. Writes 05a, 05b and 05c_free_samples_zoom.svg (tight zoom on Uccle & Arlon-LU) atomically across all 4 portals (12 SVGs)."""
        raw_hex, slug_r6, cities, b_raw = map_geom["raw_hex_xy"], map_geom["slug_r6"], map_geom["cities"], map_geom["bounds"]
        def_bounds: Tuple[float, float, float, float] = (float(b_raw[0]), float(b_raw[1]), float(b_raw[2]), float(b_raw[3]))
        sample_specs = (
            ("sample_brussels_uccle", "Brussels Uccle & Ixelles (Urban Sample)", "#005A9C", 40, ("Brussels", "Uccle"), "Anti-leakage preview capped at 25,000 cells (~10 m)"),
            ("sample_arlon_lux_border", "Arlon & Luxembourg Cross-Border Sample", "#E69F00", 820, ("Arlon", "Luxembourg"), "Cross-border BE/LU preview capped at 48,000 cells (~10 m)"),
        )
        written: List[Path] = []
        for portal, scope in portal_scopes.items():
            portal_label, assets_dir = str(templates["playbooks"][portal]["portal_label"]), Path(release_dir) / portal / "assets"
            assets_dir.mkdir(parents=True, exist_ok=True)
            svg_05a, _ = self._render_05a_corridor_and_countries(portal, portal_label, scope, territory_metrics, map_geom, catalog_version, svg_max_bytes)
            svg_05b, _ = self._render_05b_regional_packs_split(portal, portal_label, scope, territory_metrics, map_geom, catalog_version, svg_max_bytes)
            defs_05c, panels_05c = [], []
            for s_idx, (s_slug, s_title, s_col, px, focus_cities, s_note) in enumerate(sample_specs):
                clip_id, vp = f"clip-05c-{s_idx}", (float(px + 18), 184.0, 704.0, 560.0)
                defs_05c.append(f'<clipPath id="{clip_id}"><rect x="{px + 18}" y="184" width="704" height="560" rx="8"/></clipPath>')
                tiles_h6 = [h for h in slug_r6.get(s_slug, []) if h in raw_hex]
                xs = [pt[0] for h in tiles_h6 for pt in raw_hex[h]] + [float(c["mx"]) for c in cities if str(c["name"]) in focus_cities]
                ys = [pt[1] for h in tiles_h6 for pt in raw_hex[h]] + [float(c["my"]) for c in cities if str(c["name"]) in focus_cities]
                if xs and ys:
                    pad_x, pad_y = max(max(4000.0, max(xs) - min(xs)) * 0.35, 3500.0), max(max(4000.0, max(ys) - min(ys)) * 0.35, 3500.0)
                    z_bounds: Tuple[float, float, float, float] = (min(xs) - pad_x, max(xs) + pad_x, min(ys) - pad_y, max(ys) + pad_y)
                else:
                    z_bounds = def_bounds
                z_sx, z_sy = max(1.0, z_bounds[1] - z_bounds[0]), max(1.0, z_bounds[3] - z_bounds[2])
                z_sc = min(vp[2] / z_sx, vp[3] / z_sy)
                z_ox, z_oy = vp[0] + (vp[2] - z_sx * z_sc) * 0.5, vp[1] + (vp[3] - z_sy * z_sc) * 0.5
                hex_paths_z = [
                    f'<path d="M{pts[0][0]} {pts[0][1]}' + "".join(f"L{x} {y}" for x, y in pts[1:]) + 'Z"/>'
                    for h6 in tiles_h6
                    for pts in ([(round(z_ox + (x - z_bounds[0]) * z_sc, 1), round(z_oy + (z_bounds[3] - y) * z_sc, 1)) for x, y in raw_hex[h6]],)
                ]
                land_z, borders_cities_z = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], cities, vp, z_bounds, clip_id, ("major", "sample"), True)
                m = territory_metrics[s_slug] if s_slug in territory_metrics else {"res12_cells": 0, "res9_cells": 0, "res6_tiles": 0, "total_zstd_mb": 0.0}
                b_fg = "#0F172A" if s_col == "#E69F00" else "#FFFFFF"
                panels_05c.extend([
                    f'<rect x="{px}" y="104" width="740" height="736" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/><rect x="{px}" y="104" width="740" height="8" rx="4" fill="{s_col}"/>',
                    f'<text x="{px + 18}" y="140" font-family="{_FF}" font-size="19" font-weight="700" fill="#0F172A">{html.escape(s_title)}</text>',
                    f'<rect x="{px + 598}" y="122" width="124" height="24" rx="12" fill="{s_col}"/><text x="{px + 660}" y="138" text-anchor="middle" font-family="{_FF}" font-size="11" font-weight="700" fill="{b_fg}">FREE_SAMPLE</text>',
                    f'<text x="{px + 18}" y="168" font-family="{_FF}" font-size="13" fill="#334155">Partition: territory={s_slug} | Individual H3 Res 6 Tiles ({int(m["res6_tiles"])})</text>',
                    f'<g clip-path="url(#{clip_id})"><rect x="{px + 18}" y="184" width="704" height="560" fill="#E0F2FE"/>{land_z}<g class="sample-hex-tiles" fill="{s_col}" fill-opacity="0.45" stroke="{s_col}" stroke-width="1.8">{"".join(hex_paths_z)}</g>{borders_cities_z}</g>',
                    f'<rect x="{px + 18}" y="184" width="704" height="560" rx="8" fill="none" stroke="#CBD5E1" stroke-width="1.2"/><rect x="{px + 18}" y="756" width="704" height="68" rx="8" fill="#F8FAFC" stroke="#E2E8F0"/>',
                    f'<text x="{px + 32}" y="782" font-family="{_FF}" font-size="14" font-weight="700" fill="#0F172A">~10 m Cells: {int(m["res12_cells"]):,} | ~175 m Hexes: {int(m["res9_cells"]):,} | ZSTD: {float(m["total_zstd_mb"]):.2f} MB</text>',
                    f'<text x="{px + 32}" y="808" font-family="{_FF}" font-size="12" fill="#475569">{html.escape(s_note)}</text>',
                ])
            svg_05c = "\n".join([
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
                f'<defs>{"".join(defs_05c)}</defs><rect width="1600" height="900" fill="#F8FAFC"/><rect x="0" y="0" width="1600" height="10" fill="#009E73"/>',
                f'<text x="40" y="52" font-family="{_FF}" font-size="27" font-weight="700" fill="#0F172A">{html.escape(portal_label)} — Free Evaluation Samples Zoom (Uccle &amp; Arlon-Luxembourg)</text>',
                f'<text x="40" y="82" font-family="{_FF}" font-size="15" fill="#334155">Side-by-Side Tight-Zoom Previews | Urban Micro-Granularity (~10 m) vs Cross-Border BE/LU Continuity | OGC:CRS84</text>',
                *panels_05c,
                f'<text x="40" y="876" font-family="{_FF}" font-size="13.5" fill="#475569">Zero-cost evaluation slices ready for instant SQL, Python &amp; GIS verification | 0 PII GDPR-Native</text>',
                f'<text x="1560" y="876" text-anchor="end" font-family="{_FF}" font-size="13.5" font-weight="600" fill="#0F172A">{html.escape(portal_label)} | {html.escape(catalog_version)}</text>',
                "</svg>",
            ]) + "\n"
            self.validate_svg_xml_and_palette(svg_05c, f"{portal}/assets/05c_free_samples_zoom.svg", svg_max_bytes=svg_max_bytes, require_explicit_text_font=True)
            for fname, body in (("05a_corridor_and_countries.svg", svg_05a), ("05b_regional_packs_split.svg", svg_05b), ("05c_free_samples_zoom.svg", svg_05c)):
                out_p = assets_dir / fname
                tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
                tmp_p.write_text(body, encoding="utf-8")
                os.replace(tmp_p, out_p)
                written.append(out_p)
        return written
