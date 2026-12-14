# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_svg_maps.py

import html
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

from core.mixins.exp_assemble_portal_kits_and_map.mixin_lots_interactive_svg import (
    BANNED_VIOLET_HEX_CODES,
    VIOLET_FREE_PALETTE,
    _COUNTRY_ORDER,
)

logger = logging.getLogger(__name__)

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)


class PortalSvgMapsMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Fail-Fast SVG XML/palette validation, static hex coloring & portal-sealed 1600x900 coverage maps."""

    def validate_svg_xml_and_palette(
        self: Any,
        svg_text: str,
        svg_label: str,
        svg_max_bytes: Optional[int] = None,
        require_explicit_text_font: bool = False,
    ) -> int:
        """1. Enforces strict XML parsing, 1600x900 canvas, 0 violet hexes, 0 legacy CRS, >=4 non-empty <text>, explicit editorial font & max bytes."""
        try:
            root = ET.fromstring(svg_text)
        except ET.ParseError as exc:
            tagged_msg = f"[REG-EXP-03] Invalid XML in SVG '{svg_label}': {exc}"
            logger.error(tagged_msg)
            raise ValueError(tagged_msg) from exc

        vb = root.attrib["viewBox"] if "viewBox" in root.attrib else None
        w = root.attrib["width"] if "width" in root.attrib else None
        h = root.attrib["height"] if "height" in root.attrib else None
        if vb != "0 0 1600 900" or w != "1600" or h != "900":
            tagged_msg = f"[REG-EXP-03] SVG '{svg_label}' must declare native 1600x900 canvas (got viewBox={vb!r}, width={w!r}, height={h!r})."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        upper_svg = svg_text.upper()
        found_violet = [code for code in BANNED_VIOLET_HEX_CODES if code.upper() in upper_svg]
        if found_violet:
            tagged_msg = f"[REG-EXP-03] Banned violet hex color(s) {found_violet} found in SVG '{svg_label}'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        if _BANNED_CRS_RE.search(svg_text):
            tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in SVG '{svg_label}'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        non_empty_texts = [
            el for el in root.iter()
            if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip()
        ]
        if len(non_empty_texts) < 4:
            tagged_msg = f"[REG-EXP-03] SVG '{svg_label}' must contain at least 4 non-empty <text> elements (got {len(non_empty_texts)})."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        check_font = bool(require_explicit_text_font) or ("/assets/" in str(svg_label))
        if check_font:
            missing_cnt = sum(
                1 for el in non_empty_texts
                if not (el.attrib["font-family"].strip() if "font-family" in el.attrib else "")
            )
            if missing_cnt > 0:
                tagged_msg = f"[REG-EXP-03] SVG '{svg_label}' has {missing_cnt} rendered <text> element(s) missing explicit font-family."
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)

        size_bytes = len(svg_text.encode("utf-8"))
        if svg_max_bytes is not None and size_bytes >= int(svg_max_bytes):
            tagged_msg = f"[REG-EXP-03] SVG '{svg_label}' size ({size_bytes} B) exceeds svg_max_bytes={int(svg_max_bytes)} B."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        return size_bytes

    def _build_static_hex_grid_and_kpis(
        self: Any, tile_d_paths: Sequence[str], tile_tuples: Sequence[Sequence[int]],
        lots_payload: Sequence[Mapping[str, Any]], initial_bitmask: int,
    ) -> Tuple[str, Dict[str, Any]]:
        """2. Pre-colors 100% of H3 res6 hex paths with explicit fill/fill-opacity and computes matching static KPI totals."""
        r12, r9, r8, r6, ov, cc = 0, 0, 0, 0, 0, [0, 0, 0, 0, 0, 0]
        paths: List[str] = []
        init_mask = int(initial_bitmask)
        for idx, (d_str, tup) in enumerate(zip(tile_d_paths, tile_tuples)):
            m = int(tup[0]) & init_mask
            if m != 0:
                r6, r12, r9, r8 = r6 + 1, r12 + int(tup[2]), r9 + int(tup[3]), r8 + int(tup[4])
                cc[int(tup[1])] += int(tup[2])
                if m.bit_count() >= 2:
                    ov, fill, op = ov + 1, "url(#overlap-hatch)", "0.85"
                else:
                    fill, op = str(lots_payload[m.bit_length() - 1]["color"]), "0.62"
            else:
                fill, op = "#E2E8F0", "0.45"
            paths.append(f'<path d="{d_str}" data-i="{idx}" fill="{fill}" fill-opacity="{op}"/>')
        mb_pro = sum(float(lot["mb"]["pro"]) for lot in lots_payload if (init_mask & (1 << int(lot["idx"]))) != 0)
        cc_items = [f"{_COUNTRY_ORDER[i]}:{cc[i]:,}" for i in range(len(_COUNTRY_ORDER)) if cc[i] > 0]
        cc_static = " | ".join(cc_items) or "None"
        cc_line1, cc_line2 = " | ".join(cc_items[:3]) or "None", " | ".join(cc_items[3:])
        return "".join(paths), {"r12": r12, "r9": r9, "r8": r8, "r6": r6, "ov": ov, "mb_pro": mb_pro, "cc_static": cc_static, "cc_line1": cc_line1, "cc_line2": cc_line2}

    def _render_single_portal_coverage_svg(
        self: Any, portal: str, scope: Mapping[str, Any], portal_label: str,
        territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        templates: Mapping[str, Any], svg_max_bytes: int, catalog_version: str,
    ) -> Dict[str, Any]:
        """3. Renders a strictly portal-sealed interactive 1600x900 coverage map and its script-free static hero SVG mirror."""
        ui_svg = templates["svg_ui_labels"]
        mui, b_lines = ui_svg["map_ui_labels"], ui_svg["boundary_notice_lines"]
        t_lbls = mui["tier_labels"]
        global_idx_map = {slug: i for i, slug in enumerate(map_geom["slug_order"])}
        portal_slugs = [s for s in scope["all_territories"] if s in territory_metrics and s in global_idx_map]
        bit_pairs = [(1 << global_idx_map[slug], 1 << loc_i) for loc_i, slug in enumerate(portal_slugs)]

        local_tuples: List[List[int]] = []
        for tup in map_geom["tile_tuples"]:
            g_mask, l_mask = int(tup[0]), 0
            for g_bit, l_bit in bit_pairs:
                if g_mask & g_bit:
                    l_mask |= l_bit
            local_tuples.append([l_mask, int(tup[1]), int(tup[2]), int(tup[3]), int(tup[4])])

        lots_payload: List[Dict[str, Any]] = []
        for loc_i, slug in enumerate(portal_slugs):
            m, t_mb = territory_metrics[slug], float(territory_metrics[slug]["total_zstd_mb"])
            lots_payload.append({
                "idx": loc_i, "slug": slug, "name": str(m["display_name"]),
                "color": VIOLET_FREE_PALETTE[global_idx_map[slug] % len(VIOLET_FREE_PALETTE)],
                "r12": int(m["res12_cells"]), "r9": int(m["res9_cells"]), "r8": int(m["res8_cells"]), "r6": int(m["res6_tiles"]),
                "mb": {"discovery": round(t_mb * 0.25, 2), "pro": round(t_mb, 2), "enterprise": round(t_mb * 1.15, 2), "rollup_res9": round(float(m["rollups_mb"]), 2)},
                "caveat": str(m["bounds_caveat_note"]),
            })

        sample_set = set(scope["sample_territories"])
        routed_non_sample = [s for s in scope["routed_territories"] if s in portal_slugs and s not in sample_set]
        routed_slugs = routed_non_sample if routed_non_sample else list(portal_slugs)
        sample_slugs = [s for s in scope["sample_territories"] if s in portal_slugs]
        routed_mask = sum(1 << portal_slugs.index(s) for s in routed_slugs)
        samples_mask = sum(1 << portal_slugs.index(s) for s in sample_slugs)
        presets: Dict[str, Dict[str, Any]] = {
            "routed": {"label": str(mui["portal_preset_routed"]).format(routed_count=len(routed_slugs)), "bitmask": routed_mask, "territories": routed_slugs},
            "samples": {"label": str(mui["portal_preset_samples"]).format(samples_count=len(sample_slugs)), "bitmask": samples_mask, "territories": sample_slugs},
        }
        primary_idx = (
            portal_slugs.index("benelux_fr_de_corridor") if "benelux_fr_de_corridor" in portal_slugs
            else (portal_slugs.index(routed_slugs[0]) if routed_slugs else 0)
        )
        initial_bitmask = (1 << primary_idx) if lots_payload else 0
        hex_paths_svg, static_kpis = self._build_static_hex_grid_and_kpis(map_geom["tile_d_paths"], local_tuples, lots_payload, initial_bitmask)
        outlines_svg = [
            f'<g id="lot-outline-{lot["idx"]}" fill="none" stroke="{lot["color"]}" stroke-width="2.2" '
            f'opacity="{"0.95" if (initial_bitmask & (1 << int(lot["idx"]))) != 0 else "0.18"}">'
            + "".join(f'<path d="{d}"/>' for d in map_geom["outline_paths"].get(str(lot["slug"]), [])) + "</g>"
            for lot in lots_payload
        ]
        preset_btns_svg = [
            f'<g class="portal-btn" data-portal="{pkey}" onclick="applyPortalPreset(\'{pkey}\')" style="cursor:pointer">'
            f'<rect x="{1216 + pi * 180}" y="68" width="172" height="30" rx="6" fill="#F1F5F9" stroke="#1E40AF" stroke-width="1.2"/>'
            f'<text x="{1302 + pi * 180}" y="87" text-anchor="middle" font-size="11.5" font-weight="600" fill="#0F172A">{html.escape(str(pinfo["label"]))}</text></g>'
            for pi, (pkey, pinfo) in enumerate(presets.items())
        ]
        tier_btns_svg = [
            f'<g class="tier-btn" onclick="selectTier(\'{tk}\')" style="cursor:pointer"><rect x="{1216 + ti * 89}" y="128" width="82" height="24" rx="5" fill="#F8FAFC" stroke="#94A3B8"/>'
            f'<text x="{1257 + ti * 89}" y="144" text-anchor="middle" font-size="11" fill="#334155">{html.escape(str(t_lbls[tk]))}</text></g>'
            for ti, tk in enumerate(("discovery", "pro", "enterprise", "rollup_res9"))
        ]
        lot_chks_svg = [
            f'<g class="lot-chk" data-lot="{lot["idx"]}" onclick="toggleLot({lot["idx"]},event)" style="cursor:pointer">'
            f'<rect id="chk-box-{lot["idx"]}" x="1216" y="{174 + lot["idx"] * 52}" width="16" height="16" rx="4" '
            f'fill="{lot["color"] if (initial_bitmask & (1 << int(lot["idx"]))) != 0 else "#FFFFFF"}" stroke="{lot["color"]}" stroke-width="2"/>'
            f'<text x="1240" y="{186 + lot["idx"] * 52}" font-size="12" font-weight="600" fill="#0F172A">{html.escape(str(lot["slug"]))}</text>'
            f'<text x="1240" y="{202 + lot["idx"] * 52}" font-size="10.5" fill="#475569">Res12: {lot["r12"]:,} | Res6: {lot["r6"]:,} | {lot["mb"]["pro"]:.2f} MB</text></g>'
            for lot in lots_payload
        ]
        safe_payload_json = json.dumps(
            {"initial_sel": initial_bitmask, "lots": lots_payload, "presets": presets, "countries": list(_COUNTRY_ORDER), "tiles": local_tuples},
            separators=(",", ":"),
        ).replace("]]>", r"]]\u003e")
        land_svg, borders_cities_svg = self._render_light_basemap_and_cities(map_geom["country_rings_xy"], map_geom["cities"], (24.0, 70.0, 1156.0, 806.0), map_geom["bounds"], None, ("major",), True)
        p_title = html.escape(str(mui["portal_title"]).format(portal_label=portal_label, catalog_version=catalog_version))
        p_sub = html.escape(str(mui["portal_subtitle"]).format(portal_territories_count=len(lots_payload)))
        p_lots_hdr = html.escape(str(mui["portal_lots_heading"]).format(portal_territories_count=len(lots_payload)))
        interactive_svg = "\n".join([
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
            '<defs><clipPath id="map-clip"><rect x="24" y="70" width="1156" height="806" rx="8"/></clipPath>'
            '<pattern id="overlap-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            '<rect width="8" height="8" fill="#E69F00" fill-opacity="0.45"/><line x1="0" y1="0" x2="0" y2="8" stroke="#1E40AF" stroke-width="2.2"/></pattern></defs>',
            '<rect width="1600" height="900" fill="#F8FAFC"/><rect x="16" y="16" width="1172" height="868" rx="12" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>',
            f'<text x="34" y="44" font-family="DejaVu Sans, Arial, sans-serif" font-size="21" font-weight="700" fill="#0F172A">{p_title}</text>',
            f'<text x="34" y="62" font-family="DejaVu Sans, Arial, sans-serif" font-size="12" fill="#475569">{p_sub}</text>',
            '<g clip-path="url(#map-clip)"><rect x="24" y="70" width="1156" height="806" fill="#E0F2FE"/>',
            land_svg, f'<g id="hex-grid" stroke="#FFFFFF" stroke-width="0.35">{hex_paths_svg}</g>', *outlines_svg, borders_cities_svg, '</g>',
            '<rect x="24" y="70" width="1156" height="806" rx="8" fill="none" stroke="#CBD5E1" stroke-width="1"/>',
            '<rect x="1200" y="16" width="384" height="868" rx="12" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>',
            '<g font-family="DejaVu Sans, Arial, sans-serif">',
            f'<text x="1216" y="42" font-size="15" font-weight="700" fill="#1E40AF">{html.escape(portal_label)}</text>',
            f'<text x="1216" y="58" font-size="10.5" fill="#475569">{html.escape(str(mui["portal_presets_caption"]))}</text>', *preset_btns_svg,
            f'<text x="1216" y="118" font-size="11.5" font-weight="600" fill="#334155">{p_lots_hdr}</text>', *tier_btns_svg, *lot_chks_svg,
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
        interactive_bytes = self.validate_svg_xml_and_palette(interactive_svg, f"{portal}/reports/coverage_map_{portal}.svg", svg_max_bytes=svg_max_bytes)
        return {"interactive_svg": interactive_svg, "interactive_bytes": interactive_bytes}

    def render_portal_and_root_coverage_maps(
        self: Any, release_dir: Path, run_reports_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]],
        catalog: Mapping[str, Any], territory_metrics: Mapping[str, Mapping[str, Any]], map_geom: Mapping[str, Any],
        templates: Mapping[str, Any], svg_max_bytes: int, catalog_version: str,
    ) -> Dict[str, Any]:
        """4. Atomically writes root + mirrored commercial_lots_map.svg and the 4 portal-sealed coverage_map_{portal}.svg files."""
        rel_root = Path(release_dir)
        root_svg_path = rel_root / "reports" / "commercial_lots_map.svg"
        root_res = self.render_commercial_lots_map_svg(
            out_svg_path=root_svg_path, catalog=catalog, territory_metrics=territory_metrics,
            map_geom=map_geom, svg_max_bytes=svg_max_bytes, catalog_version=catalog_version, templates=templates,
        )
        mirror_svg_path = Path(run_reports_dir) / "commercial_lots_map.svg"
        if mirror_svg_path.resolve() != root_svg_path.resolve():
            mirror_svg_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_m = mirror_svg_path.with_suffix(f".tmp.{os.getpid()}.svg")
            tmp_m.write_text(str(root_res["svg_text"]), encoding="utf-8")
            os.replace(tmp_m, mirror_svg_path)

        portal_maps, portal_map_sizes = {}, {}
        for portal, scope in portal_scopes.items():
            portal_label = str(templates["playbooks"][portal]["portal_label"])
            p_res = self._render_single_portal_coverage_svg(portal, scope, portal_label, territory_metrics, map_geom, templates, svg_max_bytes, catalog_version)
            cov_p = rel_root / portal / "reports" / f"coverage_map_{portal}.svg"
            cov_p.parent.mkdir(parents=True, exist_ok=True)
            tmp_c = cov_p.with_suffix(f".tmp.{os.getpid()}.svg")
            tmp_c.write_text(str(p_res["interactive_svg"]), encoding="utf-8")
            os.replace(tmp_c, cov_p)
            portal_maps[portal], portal_map_sizes[portal] = cov_p, int(p_res["interactive_bytes"])

        return {
            "root_svg_path": root_svg_path, "mirror_svg_path": mirror_svg_path,
            "root_size_bytes": int(root_res["size_bytes"]), "res6_tiles_count": int(root_res["res6_tiles_count"]),
            "portal_maps": portal_maps, "portal_map_sizes": portal_map_sizes,
        }
