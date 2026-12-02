# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_svg_report.py

import html
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


class WideRes12SvgReportMixin:
    """
    [REG-WIDE-02], [GLOBAL-ARC-10], [GLOBAL-ARC-27], [GLOBAL-ARC-31] & [TOOL-AUDIT-00]
    Renders standalone dark-mode HTML5/SVG blind-spot diagnostic reports for Stage 52
    with zero external URLs and atomic os.replace persistence.
    """

    @staticmethod
    def _render_probe_summary_svg(summary_rows: Sequence[Mapping[str, Any]]) -> str:
        """1. Renders Panel #1: horizontal status bars for the 5 blind-spot probes."""
        elems: List[str] = ['<rect x="0" y="0" width="640" height="240" rx="8" fill="#161b22"/>']
        if not summary_rows:
            elems.append('<text x="320" y="124" text-anchor="middle" fill="#8b949e" font-size="13">No probe results</text>')
            return f'<section class="card"><h2>1. Five Blind-Spot Probes Overview</h2><svg id="svg-probe-summary" viewBox="0 0 640 240" role="img" aria-label="Five Blind-Spot Probes Overview">{"".join(elems)}</svg></section>'
        max_v = max([float(r["metric_value"]) for r in summary_rows] + [1.0])
        x_bar, max_w = 248.0, 290.0
        for idx, row in enumerate(summary_rows[:5]):
            y = 24.0 + idx * 42.0
            pid = str(row["probe_id"])
            status = str(row["status"]).upper()
            val = float(row["metric_value"])
            clr = "#3fb950" if status == "OK" else "#d29922"
            bw = 10.0 if val <= 0.0 else max(14.0, (val / max_v) * max_w)
            tip = html.escape(f"{pid} [{status}]: {row['metric_key']}={val:g} ({row['detail']})")
            short_pid = html.escape(pid.replace("PROBE_", ""))
            elems.append(
                f'<text x="14" y="{y + 17:.1f}" fill="#e6edf3" font-size="11" font-family="monospace">{short_pid}</text>'
                f'<rect x="{x_bar:.1f}" y="{y + 2:.1f}" width="{max_w:.1f}" height="22" rx="4" fill="#21262d"/>'
                f'<rect x="{x_bar:.1f}" y="{y + 2:.1f}" width="{bw:.1f}" height="22" rx="4" fill="{clr}"><title>{tip}</title></rect>'
                f'<text x="{x_bar + max_w + 10:.1f}" y="{y + 17:.1f}" fill="{clr}" font-size="11" font-weight="600">{html.escape(status)} ({val:g})</text>'
            )
        return f'<section class="card"><h2>1. Five Blind-Spot Probes Overview</h2><svg id="svg-probe-summary" viewBox="0 0 640 240" role="img" aria-label="Five Blind-Spot Probes Overview">{"".join(elems)}</svg></section>'

    @staticmethod
    def _render_language_heatmap_svg(heatmap_rows: Sequence[Mapping[str, Any]]) -> str:
        """2. Renders Panel #2: (country_iso2 / language_zone x macro_feature_group) % TRUE heatmap."""
        if not heatmap_rows:
            elems: List[str] = [
                '<rect x="0" y="0" width="640" height="280" rx="8" fill="#161b22"/>',
                '<text x="320" y="144" text-anchor="middle" fill="#8b949e" font-size="13">No territory coverage rows available</text>',
            ]
            return f'<section class="card"><h2>2. Territory x Macro-Group Coverage Heatmap (% TRUE)</h2><svg id="svg-language-heatmap" viewBox="0 0 640 280" role="img" aria-label="Territory Coverage Heatmap">{"".join(elems)}</svg></section>'
        zones = sorted({f"{r['country_iso2']}/{r['language_zone']}" for r in heatmap_rows})[:16]
        svg_w = max(640, int(152 + len(zones) * 62 + 16))
        elems = [f'<rect x="0" y="0" width="{svg_w}" height="280" rx="8" fill="#161b22"/>']
        zone_low_n = {f"{r['country_iso2']}/{r['language_zone']}": bool("is_low_n" in r and r["is_low_n"]) for r in heatmap_rows}
        fams = sorted({str(r["family"]) for r in heatmap_rows})[:12]
        lookup: Dict[Tuple[str, str], Mapping[str, Any]] = {
            (f"{r['country_iso2']}/{r['language_zone']}", str(r["family"])): r for r in heatmap_rows
        }
        x0, y0, cw, ch = 152.0, 42.0, (float(svg_w) - 16.0 - 152.0) / float(max(1, len(zones))), min(22.0, (264.0 - 42.0) / float(max(1, len(fams))))
        for j, z_lbl in enumerate(zones):
            is_ln = zone_low_n[z_lbl] if z_lbl in zone_low_n else False
            hdr_lbl = f"{z_lbl[:11]}*" if is_ln else z_lbl[:14]
            hdr_clr = "#6e7681" if is_ln else "#8b949e"
            hdr_tip = f"<title>{html.escape(z_lbl)} [LOW_N]</title>" if is_ln else ""
            elems.append(f'<text x="{x0 + (j + 0.5) * cw:.1f}" y="26" text-anchor="middle" fill="{hdr_clr}" font-size="10">{hdr_tip}{html.escape(hdr_lbl)}</text>')
        for i, fam in enumerate(fams):
            ry = y0 + i * ch
            elems.append(f'<text x="144" y="{ry + ch * 0.68:.1f}" text-anchor="end" fill="#e6edf3" font-size="10" font-family="monospace">{html.escape(fam.replace("macro_cat_", "")[:18])}</text>')
            for j, z_lbl in enumerate(zones):
                rec = lookup[(z_lbl, fam)] if (z_lbl, fam) in lookup else None
                pct = float(rec["avg_true_pct"]) if rec is not None else 0.0
                ratio = max(0.0, min(1.0, pct / 100.0))
                r_ch = int(33 + (63 - 33) * ratio)
                g_ch = int(38 + (185 - 38) * ratio)
                b_ch = int(45 + (80 - 45) * ratio)
                fill = f"#{r_ch:02x}{g_ch:02x}{b_ch:02x}"
                ln_sfx = " [LOW_N]" if (rec is not None and "is_low_n" in rec and rec["is_low_n"]) else ""
                tip = html.escape(f"{z_lbl} | {fam}: {pct:.2f}% ({rec['col_count'] if rec else 0} cols){ln_sfx}")
                rx = x0 + j * cw
                elems.append(
                    f'<rect x="{rx + 1:.1f}" y="{ry + 1:.1f}" width="{max(4.0, cw - 2):.1f}" height="{max(4.0, ch - 2):.1f}" rx="3" fill="{fill}" stroke="#0d1117"><title>{tip}</title></rect>'
                    f'<text x="{rx + cw * 0.5:.1f}" y="{ry + ch * 0.68:.1f}" text-anchor="middle" fill="#e6edf3" font-size="9">{pct:.0f}%</text>'
                )
        return f'<section class="card"><h2>2. Territory x Macro-Group Coverage Heatmap (% TRUE)</h2><svg id="svg-language-heatmap" viewBox="0 0 {svg_w} 280" role="img" aria-label="Territory Coverage Heatmap">{"".join(elems)}</svg></section>'

    @staticmethod
    def _render_spatial_map_svg(
        contours_geojson: Sequence[Mapping[str, Any]],
        orphan_pts: Sequence[Mapping[str, Any]],
        dead_target_pts: Sequence[Mapping[str, Any]],
        bbox_3035: Optional[Tuple[float, float, float, float]],
    ) -> str:
        """3. Renders Panel #3: EPSG:3035 administrative contours + Spatial Orphans & Dead Targets markers."""
        elems: List[str] = ['<rect x="0" y="0" width="640" height="320" rx="8" fill="#161b22"/>']
        xs: List[float] = []
        ys: List[float] = []
        if bbox_3035 is not None:
            xs.extend([float(bbox_3035[0]), float(bbox_3035[2])])
            ys.extend([float(bbox_3035[1]), float(bbox_3035[3])])
        for pt in list(orphan_pts) + list(dead_target_pts):
            xs.append(float(pt["x_3035"]))
            ys.append(float(pt["y_3035"]))
        rings_list: List[List[Tuple[float, float]]] = []
        for gj in contours_geojson:
            gtype = str(gj["type"]) if "type" in gj else ""
            coords = gj["coordinates"] if "coordinates" in gj else []
            polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
            for poly in polys:
                if poly and poly[0]:
                    ring = [(float(p[0]), float(p[1])) for p in poly[0] if len(p) >= 2]
                    if len(ring) >= 3:
                        rings_list.append(ring)
                        if bbox_3035 is None:
                            xs.extend(p[0] for p in ring)
                            ys.extend(p[1] for p in ring)
        if not xs or not ys:
            elems.append('<text x="320" y="162" text-anchor="middle" fill="#8b949e" font-size="13">No EPSG:3035 spatial coordinates available</text>')
            return f'<section class="card card-wide"><h2>3. Spatial Blind-Spots Map (EPSG:3035)</h2><svg id="svg-spatial-map" viewBox="0 0 640 320" role="img" aria-label="Spatial Blind-Spots Map">{"".join(elems)}</svg></section>'

        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
        dx, dy = max(xmax - xmin, 250.0), max(ymax - ymin, 250.0)
        pad_x, pad_y, draw_w, draw_h = 26.0, 22.0, 588.0, 252.0
        scale = min(draw_w / dx, draw_h / dy)
        ox = pad_x + (draw_w - dx * scale) * 0.5
        oy = pad_y + (draw_h - dy * scale) * 0.5
        if rings_list:
            for ring in rings_list:
                step = max(1, len(ring) // 160)
                sampled = ring[::step]
                d_str = "M " + " L ".join(
                    f"{ox + (px - xmin) * scale:.1f},{oy + (ymax - py) * scale:.1f}" for px, py in sampled
                ) + " Z"
                elems.append(f'<path d="{d_str}" fill="#1f2937" stroke="#30363d" stroke-width="1"/>')
        else:
            elems.append(
                f'<rect x="{ox:.1f}" y="{oy:.1f}" width="{dx * scale:.1f}" height="{dy * scale:.1f}" '
                f'fill="#1f2937" stroke="#58a6ff" stroke-dasharray="5,4" stroke-width="1.2"/>'
            )
        for pt in dead_target_pts[:80]:
            cx = ox + (float(pt["x_3035"]) - xmin) * scale
            cy = oy + (ymax - float(pt["y_3035"])) * scale
            tip = html.escape(f"Dead Target: {pt['tuple_slug']} (res12={pt['target_res12']})")
            elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#d29922" opacity="0.88"><title>{tip}</title></circle>')
        for pt in orphan_pts[:80]:
            cx = ox + (float(pt["x_3035"]) - xmin) * scale
            cy = oy + (ymax - float(pt["y_3035"])) * scale
            tip = html.escape(f"Orphan ({pt['kind']}): res12={pt['h3_res12']} | bld={pt['n_buildings']}, bosa={pt['n_bosa_units']} | nearest={pt['nearest_slug']} ({pt['min_target_dist_m']}m)")
            elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="#f85149" opacity="0.92"><title>{tip}</title></circle>')
        elems.append(
            f'<text x="26" y="304" fill="#f85149" font-size="11">● Spatial Orphans ({len(orphan_pts)} shown)</text>'
            f'<text x="235" y="304" fill="#d29922" font-size="11">● Dead Targets ({len(dead_target_pts)} shown)</text>'
            f'<text x="614" y="304" text-anchor="end" fill="#8b949e" font-size="10">EPSG:3035 [{xmin:.0f},{ymin:.0f} .. {xmax:.0f},{ymax:.0f}]</text>'
        )
        return f'<section class="card card-wide"><h2>3. Spatial Blind-Spots Map (EPSG:3035)</h2><svg id="svg-spatial-map" viewBox="0 0 640 320" role="img" aria-label="Spatial Blind-Spots Map">{"".join(elems)}</svg></section>'

    def render_blind_spots_html_report(
        self: Any,
        out_html: Path,
        payload: Mapping[str, Any],
    ) -> Path:
        """4. Assembles the standalone HTML5/CSS/SVG report and persists atomically via os.replace."""
        probes = payload["probes"]
        p1, p2, p3, p4, p5 = (
            probes["spatial_orphans"], probes["territory_starvation"],
            probes["monotonicity_and_parity"], probes["dead_horizon_plateaus"], probes["dead_targets"],
        )
        summary_rows = list(payload["summary_rows"])
        warn_cnt = sum(1 for r in summary_rows if str(r["status"]).upper() != "OK")
        svg1 = self._render_probe_summary_svg(summary_rows)
        svg2 = self._render_language_heatmap_svg(p2["heatmap_rows"])
        svg3 = self._render_spatial_map_svg(
            payload["contours_geojson"], p1["samples"], p5["samples"], payload["bbox_3035"]
        )
        t_sum = "".join(
            f"<tr><td><code>{html.escape(str(r['probe_id']))}</code></td>"
            f"<td><span class='badge badge-{str(r['status']).lower()}'>{html.escape(str(r['status']))}</span></td>"
            f"<td>{html.escape(str(r['metric_key']))}</td><td>{float(r['metric_value']):g}</td>"
            f"<td>{html.escape(str(r['detail']))}</td><td>{html.escape(str(r['recommended_action']))}</td></tr>"
            for r in summary_rows
        )
        t_orph = "".join(
            f"<tr><td><code>{int(r['h3_res12'])}</code></td><td>{html.escape(str(r['kind']))}</td>"
            f"<td>{int(r['n_buildings'])}</td><td>{int(r['n_bosa_units'])}</td>"
            f"<td>{float(r['min_target_dist_m']):.1f} m</td><td><code>{html.escape(str(r['nearest_slug']))}</code></td></tr>"
            for r in p1["samples"][:20]
        ) or '<tr><td colspan="6" class="muted">Zero populated spatial orphans detected within 1 km.</td></tr>'
        t_plat = "".join(
            f"<tr><td><code>{html.escape(str(r['tuple_slug']))}</code></td><td>{html.escape(str(r['mode']))}</td>"
            f"<td>{html.escape(str(r['pair']))}</td><td>{int(r['active_rows']):,}</td><td>{float(r['plateau_pct']):.2f}%</td></tr>"
            for r in p4["alerts"][:25]
        ) or '<tr><td colspan="5" class="muted">Zero contour plateaus >= 98% detected.</td></tr>'
        t_dead = "".join(
            f"<tr><td><code>{html.escape(str(r['tuple_slug']))}</code></td><td>{int(r['dead_count']):,}</td>"
            f"<td>{int(r['total_targets']):,}</td><td>{float(r['dead_pct']):.2f}%</td></tr>"
            for r in p5["by_slug"][:25]
        ) or '<tr><td colspan="4" class="muted">Zero dead targets detected (100% routed).</td></tr>'
        ln_badge = "<span class='badge badge-lown'>LOW_N</span>"
        t_terr = "".join(
            f"<tr><td>{html.escape(str(r['country_iso2']))}</td><td>{html.escape(str(r['language_zone']))}</td>"
            f"<td><code>{html.escape(str(r['family']))}</code></td><td>{int(r['zone_cells']):,}"
            f"{ln_badge if ('is_low_n' in r and r['is_low_n']) else ''}</td>"
            f"<td>{int(r['col_count'])}</td><td>{float(r['avg_true_pct']):.2f}%</td></tr>"
            for r in p2["heatmap_rows"][:200]
        ) or '<tr><td colspan="6" class="muted">No territory coverage rows available.</td></tr>'
        t_interp = "".join(
            f"<div class='diag-item'><h3><span class='badge badge-{str(d['severity']).lower()}'>{html.escape(str(d['severity']))}</span> "
            f"<code>{html.escape(str(d['probe_id']))}</code> — {html.escape(str(d['title']))}</h3>"
            f"<p>{html.escape(str(d['explanation']))}</p>"
            f"<p class='muted'><strong>SSOT CSVs:</strong> <code>{html.escape(str(d['csv_ssot']))}</code> | "
            f"<strong>Upstream Stages:</strong> {html.escape(str(d['upstream_stages']))}</p></div>"
            for d in payload["interpretations"]
        )
        run_lbl = html.escape(str(payload["run_label"]))
        doc = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Stage 52 Wide Feature Blind-Spots Audit — {run_lbl}</title><style>"
            "body{margin:0;padding:24px;background:#0d1117;color:#e6edf3;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}"
            "header{margin-bottom:20px;border-bottom:1px solid #30363d;padding-bottom:12px;}h1{margin:0 0 8px;font-size:20px;}"
            ".kpis{display:flex;flex-wrap:wrap;gap:10px;font-size:13px;color:#8b949e;}"
            ".kpi{background:#161b22;border:1px solid #30363d;border-radius:6px;padding:6px 10px;}"
            ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(520px,1fr));gap:16px;margin-bottom:18px;}"
            ".card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:14px;}.card-wide{grid-column:1/-1;}"
            ".card h2{margin:0 0 10px;font-size:14px;color:#58a6ff;}svg{width:100%;height:auto;display:block;}"
            "table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:16px;}"
            "th,td{border:1px solid #30363d;padding:6px 8px;text-align:left;}th{background:#21262d;color:#8b949e;}"
            ".badge{padding:2px 7px;border-radius:4px;font-weight:600;font-size:11px;}.badge-ok{background:#238636;color:#fff;}"
            ".badge-warn{background:#9e6a03;color:#fff;}.badge-lown{background:#30363d;color:#8b949e;margin-left:4px;}.muted{color:#8b949e;}.diag-item{border-left:3px solid #58a6ff;padding:6px 12px;margin-bottom:10px;background:#0d1117;}"
            ".diag-item h3{margin:0 0 4px;font-size:13px;}.diag-item p{margin:3px 0;font-size:12px;}</style></head><body>"
            f"<header><h1>Stage 52 — Wide Feature Blind-Spots Audit ({run_lbl})</h1><div class='kpis'>"
            f"<span class='kpi'>Res 12 Rows: {int(payload['total_rows']):,}</span>"
            f"<span class='kpi'>Probes WARN: {warn_cnt} / {len(summary_rows)}</span>"
            f"<span class='kpi'>Spatial Orphans: {int(p1['transit_orphans']) + int(p1['pedestrian_orphans']):,}</span>"
            f"<span class='kpi'>Mono/Parity Viol: {int(p3['count_mono_viol']) + int(p3['bool_mono_viol']) + int(p3['bool_count_mismatch']):,}</span>"
            f"<span class='kpi'>Plateau Alerts: {int(p4['alerts_count']):,}</span>"
            f"<span class='kpi'>Dead Targets: {int(p5['dead_total']):,} / {int(p5['total_targets']):,}</span>"
            f"</div></header><main class='grid'>{svg1}{svg2}{svg3}</main>"
            f"<section class='card'><h2>Five Blind-Spot Probes Synthesis</h2><table><thead><tr><th>Probe</th><th>Status</th><th>Metric</th><th>Value</th><th>Detail</th><th>Recommended Action</th></tr></thead><tbody>{t_sum}</tbody></table></section>"
            f"<section class='card'><h2>Top Spatial Orphans (&lt; 1 km from Targets)</h2><table><thead><tr><th>h3_res12</th><th>Mode</th><th>Buildings</th><th>BOSA Units</th><th>Nearest Target Dist</th><th>Nearest Tuple</th></tr></thead><tbody>{t_orph}</tbody></table></section>"
            f"<section class='card'><h2>Top Dead Horizon Plateaus (&gt;= 98% Identical)</h2><table><thead><tr><th>Tuple Slug</th><th>Mode</th><th>Contour Pair</th><th>Active Rows</th><th>Plateau %</th></tr></thead><tbody>{t_plat}</tbody></table></section>"
            f"<section class='card'><h2>Top Dead Targets by Tuple Slug</h2><table><thead><tr><th>Tuple Slug</th><th>Dead Targets</th><th>Total Targets</th><th>Dead %</th></tr></thead><tbody>{t_dead}</tbody></table></section>"
            f"<section class='card'><h2>Territory Coverage Matrix (country_iso2 x language_zone)</h2><table><thead><tr><th>Country</th><th>Language Zone</th><th>Family</th><th>Cells</th><th>Cols</th><th>Avg % TRUE</th></tr></thead><tbody>{t_terr}</tbody></table></section>"
            f"<section class='card'><h2>Automatic Diagnostics &amp; SSOT CSV Mapping</h2>{t_interp}</section></body></html>\n"
        )
        out_p = Path(out_html)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.parent / f".{out_p.name}.tmp.{os.getpid()}"
        try:
            tmp_p.write_text(doc, encoding="utf-8")
            os.replace(tmp_p, out_p)
        except OSError as exc:
            tmp_p.unlink(missing_ok=True)
            raise RuntimeError(f"[REG-WIDE-02] [GLOBAL-ARC-27] Failed writing blind spots HTML {out_p}: {exc}") from exc
        return out_p
