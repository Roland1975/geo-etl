# tools/mixins/datalake_cockpit/mixin_cockpit_e2e_vertical_svg.py

import html
from typing import Any, Dict, List, Mapping

_VSVG_DAG_COLOR: Dict[str, str] = {"overture": "var(--ok)", "infra": "var(--accent)", "iso": "var(--iso)"}
_VSVG_DAG_TAG: Dict[str, str] = {"overture": "OV", "infra": "INF", "iso": "ISO"}
_VSVG_DAG_KIND: Dict[str, str] = {"overture": "ov_run", "infra": "infra_run", "iso": "iso"}
_CACHE_BADGE_MAP: Dict[str, str] = {"COLD": "badge-ok", "DELTA": "badge-drifted", "WARM": "badge-warm", "COMPUTE": "badge-arch"}


class CockpitE2eVerticalSvgMixin:
    """[TOOL-DEVEX-12] Offline inline vertical SVG (100% E2E stage flow) and sortable stage breakdown table renderer."""

    @classmethod
    def render_drop_ingestion_vertical_svg(cls: Any, drop: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
        e, idx_runs = html.escape, ctx["idx_runs"]
        ing: Mapping[str, Any] = drop.get("e2e_ingestion") or {}
        stages: List[Mapping[str, Any]] = list(ing.get("stages") or [])
        by_dag: Mapping[str, Any] = ing.get("by_dag") or {}
        total_s = float(ing.get("total_duration_s") or 0.0)
        st_status = str(ing.get("status") or "EMPTY")
        dk = str(drop.get("drop_key") or "Drop")

        if not stages:
            return (
                f'<svg class="e2e-vsvg" viewBox="0 0 960 90" role="img" aria-label="E2E Vertical Stage Ingestion Empty {e(dk, quote=True)}">'
                '<rect x="0" y="0" width="960" height="90" rx="6" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/>'
                f'<text x="480" y="42" text-anchor="middle" fill="var(--text)" font-size="13" font-weight="700">No stage_metrics.parquet rows for this drop (status={e(st_status, quote=True)})</text>'
                '<text x="480" y="62" text-anchor="middle" fill="var(--muted)" font-size="11">Run OVERTURE, INFRA or ISO stages to populate the 100% vertical E2E ingestion breakdown.</text></svg>'
            )

        row_h, y_start, bar_x, bar_max_w = 28.0, 44.0, 345.0, 310.0
        y_foot = y_start + float(len(stages)) * row_h + 14.0
        total_h = int(y_foot + 48.0)
        parts: List[str] = [
            f'<svg class="e2e-vsvg" viewBox="0 0 960 {total_h}" role="img" aria-label="E2E 100% Stage Ingestion {e(dk, quote=True)}">',
            f'<rect x="0" y="0" width="960" height="{total_h}" rx="6" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/>',
            '<text x="16" y="24" fill="var(--text)" font-size="12" font-weight="700">E2E Stage Ingestion Flow (OVERTURE &rarr; INFRA &rarr; ISO = 100%)</text>',
            f'<text x="944" y="24" text-anchor="end" fill="var(--muted)" font-size="11" font-weight="600">{len(stages)} stages &middot; {total_s:,.1f}s ({total_s / 3600.0:.2f}h)</text>',
            '<line x1="12" y1="34" x2="948" y2="34" stroke="var(--border)" stroke-width="1"/>',
        ]
        if len(stages) > 1:
            y_first = y_start + 14.0
            y_last = y_start + float(len(stages) - 1) * row_h + 14.0
            parts.append(f'<line x1="24" y1="{y_first:.1f}" x2="24" y2="{y_last:.1f}" stroke="var(--border)" stroke-width="2"/>')

        for i, st in enumerate(stages):
            ry = y_start + float(i) * row_h
            cy = ry + 14.0
            dn = str(st.get("dag_name") or "iso").lower()
            col = _VSVG_DAG_COLOR.get(dn, "var(--accent)")
            d_tag = _VSVG_DAG_TAG.get(dn, dn.upper()[:3])
            s_idx, sid = int(st.get("stage_idx") or 0), str(st.get("stage_id") or "")
            full_lbl = f"{s_idx:02d}_{sid}"
            disp_lbl = (full_lbl[:33] + "..") if len(full_lbl) > 35 else full_lbl
            rid = str(st.get("source_run_id") or "")
            on_d = bool(st.get("on_disk")) and rid in idx_runs
            dur_s = float(st.get("wall_duration_s") or 0.0)
            pct = max(0.0, float(st.get("duration_pct") or 0.0))
            rss_v, vrss_v, spill_v = st.get("max_rss_mb"), st.get("valhalla_max_rss_mb"), st.get("temp_spill_mb")
            rows_v, tpm_v = st.get("output_rows"), st.get("tiles_per_min")
            cache_st = str(st.get("cache_status") or "COMPUTE")
            tip_parts = [
                f"{full_lbl} ({dn.upper()})",
                f"run={rid} ({'ON_DISK' if on_d else 'METRICS_ONLY'})",
                f"dur={dur_s:.2f}s ({pct:.2f}%)",
                f"RAM={float(rss_v):.0f} MB" if rss_v is not None else "RAM=-",
                f"Valhalla RAM={float(vrss_v):.0f} MB" if vrss_v is not None else "Valhalla RAM=-",
                f"spill={float(spill_v):.1f} MB" if spill_v is not None else "spill=-",
                f"rows={int(rows_v):,}" if rows_v is not None else "rows=-",
                f"tiles/min={float(tpm_v):.2f}" if tpm_v is not None else "tiles/min=-",
                f"cache={cache_st}",
            ]
            tip = e(" | ".join(tip_parts), quote=True)
            if i % 2 == 1:
                parts.append(f'<rect x="12" y="{ry:.1f}" width="936" height="{row_h:.1f}" fill="var(--surface)" fill-opacity="0.45"/>')
            parts.append(f'<circle cx="24" cy="{cy:.1f}" r="5" fill="{col}" stroke="var(--bg)" stroke-width="1.5"><title>{tip}</title></circle>')
            parts.append(
                f'<rect x="38" y="{cy - 8.0:.1f}" width="32" height="16" rx="3" fill="{col}" fill-opacity="0.18" stroke="{col}" stroke-width="1"/>'
                f'<text x="54" y="{cy + 3.5:.1f}" text-anchor="middle" fill="{col}" font-size="9" font-weight="700">{e(d_tag, quote=True)}</text>'
            )
            lbl_node = f'<text x="78" y="{cy + 4.0:.1f}" fill="{"var(--accent)" if on_d else "var(--text)"}" font-size="11" font-family="ui-monospace,monospace">{e(disp_lbl, quote=True)}<title>{tip}</title></text>'
            if on_d:
                href = e(cls.detail_page_relpath(_VSVG_DAG_KIND.get(dn, "iso"), rid), quote=True)
                parts.append(f'<a href="{href}">{lbl_node}</a>')
            else:
                parts.append(lbl_node)
            bar_w = min(bar_max_w, max(4.0, (pct / 100.0) * bar_max_w))
            parts.append(
                f'<rect x="{bar_x:.1f}" y="{cy - 6.0:.1f}" width="{bar_max_w:.1f}" height="12" rx="3" fill="var(--chip)"/>'
                f'<rect x="{bar_x:.1f}" y="{cy - 6.0:.1f}" width="{bar_w:.1f}" height="12" rx="3" fill="{col}"><title>{tip}</title></rect>'
                f'<text x="{bar_x + bar_max_w + 8.0:.1f}" y="{cy + 4.0:.1f}" fill="var(--text)" font-size="10" font-weight="700">{pct:.2f}%</text>'
            )
            ram_s = f"{float(rss_v) / 1024.0:.1f}G" if rss_v is not None else "-"
            sp_s = f"{float(spill_v) / 1024.0:.1f}G" if (spill_v is not None and float(spill_v) > 0.0) else "0"
            c_col = "var(--warn)" if cache_st == "WARM" else ("var(--ok)" if cache_st == "COLD" else ("var(--accent)" if cache_st == "DELTA" else "var(--muted)"))
            parts.append(
                f'<text x="778" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--text)" font-size="10">{dur_s:,.1f}s</text>'
                f'<text x="832" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--muted)" font-size="10">{e(ram_s, quote=True)}</text>'
                f'<text x="884" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--muted)" font-size="10">{e(sp_s, quote=True)}</text>'
                f'<text x="944" y="{cy + 4.0:.1f}" text-anchor="end" fill="{c_col}" font-size="9" font-weight="700">{e(cache_st, quote=True)}</text>'
            )

        # Footer 100% stacked bar (OVERTURE / INFRA / ISO)
        stack_x, stack_w = 24.0, 912.0
        parts.append(f'<rect x="{stack_x:.1f}" y="{y_foot:.1f}" width="{stack_w:.1f}" height="16" rx="4" fill="var(--chip)"/>')
        cur_x = stack_x
        leg_items: List[str] = []
        for dn in ("overture", "infra", "iso"):
            dm: Mapping[str, Any] = by_dag.get(dn) or {}
            dpct, ds_v = max(0.0, float(dm.get("duration_pct") or 0.0)), float(dm.get("duration_s") or 0.0)
            seg_w = (dpct / 100.0) * stack_w
            if seg_w > 0.0:
                seg_tip = e(f"{dn.upper()}: {dpct:.1f}% ({ds_v:,.1f}s, {int(dm.get('stages_count') or 0)} stages)", quote=True)
                parts.append(f'<rect x="{cur_x:.1f}" y="{y_foot:.1f}" width="{seg_w:.1f}" height="16" fill="{_VSVG_DAG_COLOR[dn]}"><title>{seg_tip}</title></rect>')
                cur_x += seg_w
            leg_items.append(f"{dn.upper()} {dpct:.1f}% ({ds_v:,.1f}s)")
        sum_pct = sum(float((by_dag.get(dn) or {}).get("duration_pct") or 0.0) for dn in ("overture", "infra", "iso"))
        parts.append(
            f'<text x="480" y="{y_foot + 32.0:.1f}" text-anchor="middle" fill="var(--muted)" font-size="10" font-weight="600">'
            f'{e(" · ".join(leg_items), quote=True)} = {sum_pct:.1f}%</text></svg>'
        )
        return "".join(parts)

    @classmethod
    def render_drop_ingestion_section(cls: Any, drop: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
        e, idx_runs = html.escape, ctx["idx_runs"]
        ing: Mapping[str, Any] = drop.get("e2e_ingestion") or {}
        by_dag: Mapping[str, Any] = ing.get("by_dag") or {}
        stages: List[Mapping[str, Any]] = list(ing.get("stages") or [])
        total_s = float(ing.get("total_duration_s") or 0.0)
        ov_d, inf_d, iso_d = (by_dag.get("overture") or {}), (by_dag.get("infra") or {}), (by_dag.get("iso") or {})
        ov_p, inf_p, iso_p = float(ov_d.get("duration_pct") or 0.0), float(inf_d.get("duration_pct") or 0.0), float(iso_d.get("duration_pct") or 0.0)
        sum_p = round(ov_p + inf_p + iso_p, 1)

        strip = (
            '<div class="e2e-dag-strip">'
            f'<span><strong>E2E Stage Ingestion:</strong> '
            f'OVERTURE <strong>{ov_p:.1f}%</strong> ({int(ov_d.get("stages_count") or 0)}st) &middot; '
            f'INFRA <strong>{inf_p:.1f}%</strong> ({int(inf_d.get("stages_count") or 0)}st) &middot; '
            f'ISO <strong>{iso_p:.1f}%</strong> ({int(iso_d.get("stages_count") or 0)}st) = <strong>{sum_p:.1f}%</strong></span>'
            f'<span class="kpi-sub">Total: {total_s:,.1f}s ({total_s / 3600.0:.2f}h) &middot; {len(stages)} stages</span></div>'
        )
        svg_wrap = f'<div class="vsvg-wrap">{cls.render_drop_ingestion_vertical_svg(drop, ctx)}</div>'
        if not stages:
            return f'<div class="e2e-ingestion-block">{strip}{svg_wrap}</div>'

        rows_html: List[str] = []
        for st in stages:
            dn = str(st.get("dag_name") or "iso").lower()
            rid = str(st.get("source_run_id") or "")
            on_d = bool(st.get("on_disk")) and rid in idx_runs
            rid_h = f'<a href="{e(cls.detail_page_relpath(_VSVG_DAG_KIND.get(dn, "iso"), rid), quote=True)}"><code>{e(rid, quote=True)}</code></a>' if on_d else f"<code>{e(rid, quote=True)}</code>"
            st_lbl = f"{int(st.get('stage_idx') or 0):02d}_{str(st.get('stage_id') or '')}"
            rss_h = f"{float(st['max_rss_mb']):.0f} MB" if st.get("max_rss_mb") is not None else "-"
            sp_h = f"{float(st['temp_spill_mb']):.1f}" if st.get("temp_spill_mb") is not None else "-"
            out_h = f"{int(st['output_rows']):,}" if st.get("output_rows") is not None else "-"
            tpm_h = f"{float(st['tiles_per_min']):.2f}" if st.get("tiles_per_min") is not None else "-"
            cst = str(st.get("cache_status") or "COMPUTE")
            rows_html.append(
                f'<tr><td><code>{e(st_lbl, quote=True)}</code></td><td><span class="chip">{e(dn.upper(), quote=True)}</span></td><td>{rid_h}</td>'
                f'<td>{float(st.get("wall_duration_s") or 0.0):.2f}</td><td>{float(st.get("duration_pct") or 0.0):.2f}%</td>'
                f'<td>{e(rss_h, quote=True)}</td><td>{e(sp_h, quote=True)}</td><td>{e(out_h, quote=True)}</td><td>{e(tpm_h, quote=True)}</td>'
                f'<td><span class="badge {_CACHE_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></td></tr>'
            )
        tbl = (
            '<div class="table-wrap"><table><thead><tr>'
            '<th data-sort>Stage</th><th data-sort>DAG</th><th data-sort>Run ID</th><th data-sort>Dur (s)</th><th data-sort>Share (%)</th>'
            '<th data-sort>RAM Max</th><th data-sort>Spill MB</th><th data-sort>Rows</th><th data-sort>Tiles/min</th><th data-sort>Cache</th>'
            '</tr></thead><tbody>' + "".join(rows_html) + "</tbody></table></div>"
        )
        return f'<div class="e2e-ingestion-block">{strip}{svg_wrap}{tbl}</div>'
