# tools/mixins/datalake_cockpit/mixin_cockpit_e2e_vertical_svg.py

import html
from typing import Any, Dict, List, Mapping

_VSVG_DAG_COLOR: Dict[str, str] = {"overture": "var(--ok)", "infra": "var(--accent)", "iso": "var(--iso)"}
_VSVG_DAG_TAG: Dict[str, str] = {"overture": "OV", "infra": "INF", "iso": "ISO"}
_VSVG_DAG_KIND: Dict[str, str] = {"overture": "ov_run", "infra": "infra_run", "iso": "iso"}
_CACHE_BADGE_MAP: Dict[str, str] = {"COLD": "badge-ok", "DELTA": "badge-drifted", "WARM": "badge-warm", "COMPUTE": "badge-arch", "FORECAST": "badge-forecast", "PURGED (FORECAST)": "badge-forecast"}


class CockpitE2eVerticalSvgMixin:
    """[TOOL-DEVEX-12] Offline inline vertical SVG (100% E2E stage flow), baseline banner & sortable stage breakdown table renderer."""

    @classmethod
    def render_drop_ingestion_vertical_svg(cls: Any, drop: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
        e, idx_runs = html.escape, ctx["idx_runs"]
        ing: Mapping[str, Any] = drop.get("e2e_ingestion") or {}
        stages: List[Mapping[str, Any]] = list(ing.get("stages") or [])
        by_dag: Mapping[str, Any] = ing.get("by_dag") or {}
        total_s, st_status, dk = float(ing.get("total_duration_s") or 0.0), str(ing.get("status") or "EMPTY"), str(drop.get("drop_key") or "Drop")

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
        obs_c, fc_c = int(ing.get("observed_stages_count") or len(stages)), int(ing.get("forecast_stages_count") or 0)
        hdr_right = f"{obs_c}/{len(stages)} obs + {fc_c} forecast &middot; {total_s:,.1f}s ({total_s / 3600.0:.2f}h)" if fc_c > 0 else f"{len(stages)} stages &middot; {total_s:,.1f}s ({total_s / 3600.0:.2f}h)"
        parts: List[str] = [
            f'<svg class="e2e-vsvg" viewBox="0 0 960 {total_h}" role="img" aria-label="E2E 100% Stage Ingestion {e(dk, quote=True)}">',
            f'<rect x="0" y="0" width="960" height="{total_h}" rx="6" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/>',
            '<text x="16" y="24" fill="var(--text)" font-size="12" font-weight="700">E2E Stage Ingestion Flow (OVERTURE &rarr; INFRA &rarr; ISO = 100%)</text>',
            f'<text x="944" y="24" text-anchor="end" fill="var(--muted)" font-size="11" font-weight="600">{hdr_right}</text>',
            '<line x1="12" y1="34" x2="948" y2="34" stroke="var(--border)" stroke-width="1"/>',
        ]
        if len(stages) > 1:
            parts.append(f'<line x1="24" y1="{y_start + 14.0:.1f}" x2="24" y2="{y_start + float(len(stages) - 1) * row_h + 14.0:.1f}" stroke="var(--border)" stroke-width="2"/>')

        for i, st in enumerate(stages):
            ry, cy = y_start + float(i) * row_h, y_start + float(i) * row_h + 14.0
            dn = str(st.get("dag_name") or "iso").lower()
            col, d_tag = _VSVG_DAG_COLOR.get(dn, "var(--accent)"), _VSVG_DAG_TAG.get(dn, dn.upper()[:3])
            full_lbl = f"{int(st.get('stage_idx') or 0):02d}_{str(st.get('stage_id') or '')}"
            disp_lbl = (full_lbl[:33] + "..") if len(full_lbl) > 35 else full_lbl
            rid = str(st.get("source_run_id") or "")
            on_d = bool(st.get("on_disk")) and rid in idx_runs
            dur_s, pct = float(st.get("wall_duration_s") or 0.0), max(0.0, float(st.get("duration_pct") or 0.0))
            rss_v, vrss_v, spill_v, rows_v, tpm_v = st.get("max_rss_mb"), st.get("valhalla_max_rss_mb"), st.get("temp_spill_mb"), st.get("output_rows"), st.get("tiles_per_min")
            ddb_v, app_v = st.get("duckdb_spill_mb"), st.get("app_chunks_mb")
            cache_st, is_fc, fc_r = str(st.get("cache_status") or "COMPUTE"), bool(st.get("is_forecast")), str(st.get("forecast_reason") or "")
            obs_s_v, obs_cs_v = st.get("observed_duration_s"), st.get("observed_cache_status")
            tip_parts = [
                f"{full_lbl} ({dn.upper()})", f"run={rid} ({'ON_DISK' if on_d else 'METRICS_ONLY'})", f"dur={dur_s:.2f}s ({pct:.2f}%)",
                f"RAM={float(rss_v):.0f} MB" if rss_v is not None else "RAM=-", f"Valhalla RAM={float(vrss_v):.0f} MB" if vrss_v is not None else "Valhalla RAM=-",
                f"spill={float(spill_v):.1f} MB" if spill_v is not None else "spill=-",
                f"duckdb_spill={float(ddb_v):.1f} MB" if ddb_v is not None else "duckdb_spill=-",
                f"app_chunks={float(app_v):.1f} MB" if app_v is not None else "app_chunks=-",
                f"rows={int(rows_v):,}" if rows_v is not None else "rows=-",
                f"tiles/min={float(tpm_v):.2f}" if tpm_v is not None else "tiles/min=-", f"cache={cache_st}",
            ]
            if is_fc:
                tip_parts.append(f"forecast_reason={fc_r or 'COLD'}")
                if obs_s_v is not None:
                    tip_parts.append(f"obs={float(obs_s_v):.1f}s ({obs_cs_v or '-'})")
            tip = e(" | ".join(tip_parts), quote=True)
            if i % 2 == 1:
                parts.append(f'<rect x="12" y="{ry:.1f}" width="936" height="{row_h:.1f}" fill="var(--surface)" fill-opacity="0.45"/>')
            c_style = f'fill="{col}" fill-opacity="0.32" stroke="{col}" stroke-width="1.5" stroke-dasharray="3 2"' if is_fc else f'fill="{col}" stroke="var(--bg)" stroke-width="1.5"'
            parts.append(f'<circle cx="24" cy="{cy:.1f}" r="5" {c_style}><title>{tip}</title></circle>')
            parts.append(
                f'<rect x="38" y="{cy - 8.0:.1f}" width="32" height="16" rx="3" fill="{col}" fill-opacity="0.18" stroke="{col}" stroke-width="1"/>'
                f'<text x="54" y="{cy + 3.5:.1f}" text-anchor="middle" fill="{col}" font-size="9" font-weight="700">{e(d_tag, quote=True)}</text>'
            )
            lbl_node = f'<text x="78" y="{cy + 4.0:.1f}" fill="{"var(--accent)" if on_d else "var(--text)"}" font-size="11" font-family="ui-monospace,monospace">{e(disp_lbl, quote=True)}<title>{tip}</title></text>'
            parts.append(f'<a href="{e(cls.detail_page_relpath(_VSVG_DAG_KIND.get(dn, "iso"), rid), quote=True)}">{lbl_node}</a>' if on_d else lbl_node)
            bar_w = min(bar_max_w, max(4.0, (pct / 100.0) * bar_max_w))
            b_style = f'fill="{col}" fill-opacity="0.32" stroke="{col}" stroke-width="1.2" stroke-dasharray="4 3"' if is_fc else f'fill="{col}"'
            parts.append(
                f'<rect x="{bar_x:.1f}" y="{cy - 6.0:.1f}" width="{bar_max_w:.1f}" height="12" rx="3" fill="var(--chip)"/>'
                f'<rect x="{bar_x:.1f}" y="{cy - 6.0:.1f}" width="{bar_w:.1f}" height="12" rx="3" {b_style}><title>{tip}</title></rect>'
                f'<text x="{bar_x + bar_max_w + 8.0:.1f}" y="{cy + 4.0:.1f}" fill="var(--text)" font-size="10" font-weight="700">{pct:.2f}%</text>'
            )
            ram_s = f"{float(rss_v) / 1024.0:.1f}G" if rss_v is not None else "-"
            sp_s = f"{float(spill_v) / 1024.0:.1f}G" if (spill_v is not None and float(spill_v) > 0.0) else "0"
            c_col = "var(--warn)" if (is_fc or cache_st == "WARM") else ("var(--ok)" if cache_st == "COLD" else ("var(--accent)" if cache_st == "DELTA" else "var(--muted)"))
            parts.append(
                f'<text x="778" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--text)" font-size="10">{dur_s:,.1f}s</text>'
                f'<text x="832" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--muted)" font-size="10">{e(ram_s, quote=True)}</text>'
                f'<text x="884" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--muted)" font-size="10">{e(sp_s, quote=True)}</text>'
                f'<text x="944" y="{cy + 4.0:.1f}" text-anchor="end" fill="{c_col}" font-size="9" font-weight="700">{e(cache_st, quote=True)}</text>'
            )

        stack_x, stack_w = 24.0, 912.0
        parts.append(f'<rect x="{stack_x:.1f}" y="{y_foot:.1f}" width="{stack_w:.1f}" height="16" rx="4" fill="var(--chip)"/>')
        cur_x, leg_items = stack_x, []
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
        parts.append(f'<text x="480" y="{y_foot + 32.0:.1f}" text-anchor="middle" fill="var(--muted)" font-size="10" font-weight="600">{e(" · ".join(leg_items), quote=True)} = {sum_pct:.1f}%</text></svg>')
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
        obs_c, canon_t = int(ing.get("observed_stages_count") or len(stages)), int(ing.get("canonical_stages_total") or len(stages) or 25)
        fc_c, purged_c, delta_c = int(ing.get("forecast_stages_count") or 0), int(ing.get("purged_stages_count") or 0), int(ing.get("delta_backfilled_count") or 0)
        obs_s, fc_add_s = float(ing.get("observed_duration_s") or total_s), float(ing.get("forecast_added_duration_s") or 0.0)
        right_kpi = (
            f"Observed: {obs_c}/{canon_t}st ({obs_s:,.1f}s / {obs_s / 3600.0:.2f}h) &middot; "
            f"Reconstructed Cold: {total_s:,.1f}s ({total_s / 3600.0:.2f}h, +{fc_add_s:,.1f}s via {fc_c} forecast: {purged_c} purged, {delta_c} delta/warm)"
            if fc_c > 0 else f"Total: {total_s:,.1f}s ({total_s / 3600.0:.2f}h) &middot; {len(stages)} stages"
        )
        strip = (
            '<div class="e2e-dag-strip">'
            f'<span><strong>E2E Stage Ingestion:</strong> OVERTURE <strong>{ov_p:.1f}%</strong> ({int(ov_d.get("stages_count") or 0)}st) &middot; '
            f'INFRA <strong>{inf_p:.1f}%</strong> ({int(inf_d.get("stages_count") or 0)}st) &middot; ISO <strong>{iso_p:.1f}%</strong> ({int(iso_d.get("stages_count") or 0)}st) = <strong>{sum_p:.1f}%</strong></span>'
            f'<span class="kpi-sub">{right_kpi}</span></div>'
        )
        svg_wrap = f'<div class="vsvg-wrap">{cls.render_drop_ingestion_vertical_svg(drop, ctx)}</div>'
        if not stages:
            return f'<div class="e2e-ingestion-block">{strip}{svg_wrap}</div>'

        rows_html: List[str] = []
        for st in stages:
            dn, rid = str(st.get("dag_name") or "iso").lower(), str(st.get("source_run_id") or "")
            on_d = bool(st.get("on_disk")) and rid in idx_runs
            rid_h = f'<a href="{e(cls.detail_page_relpath(_VSVG_DAG_KIND.get(dn, "iso"), rid), quote=True)}"><code>{e(rid, quote=True)}</code></a>' if on_d else f"<code>{e(rid, quote=True)}</code>"
            st_lbl = f"{int(st.get('stage_idx') or 0):02d}_{str(st.get('stage_id') or '')}"
            rss_h = f"{float(st['max_rss_mb']):.0f} MB" if st.get("max_rss_mb") is not None else "-"
            sp_h = f"{float(st['temp_spill_mb']):.1f}" if st.get("temp_spill_mb") is not None else "-"
            ddb_h = f"{float(st['duckdb_spill_mb']):.1f}" if st.get("duckdb_spill_mb") is not None else "-"
            app_h = f"{float(st['app_chunks_mb']):.1f}" if st.get("app_chunks_mb") is not None else "-"
            out_h = f"{int(st['output_rows']):,}" if st.get("output_rows") is not None else "-"
            tpm_h = f"{float(st['tiles_per_min']):.2f}" if st.get("tiles_per_min") is not None else "-"
            cst = str(st.get("cache_status") or "COMPUTE")
            rows_html.append(
                f'<tr><td><code>{e(st_lbl, quote=True)}</code></td><td><span class="chip">{e(dn.upper(), quote=True)}</span></td><td>{rid_h}</td>'
                f'<td>{float(st.get("wall_duration_s") or 0.0):.2f}</td><td>{float(st.get("duration_pct") or 0.0):.2f}%</td>'
                f'<td>{e(rss_h, quote=True)}</td><td>{e(sp_h, quote=True)}</td><td>{e(ddb_h, quote=True)}</td><td>{e(app_h, quote=True)}</td><td>{e(out_h, quote=True)}</td><td>{e(tpm_h, quote=True)}</td>'
                f'<td><span class="badge {_CACHE_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></td></tr>'
            )
        tbl = (
            '<div class="table-wrap"><table><thead><tr><th data-sort>Stage</th><th data-sort>DAG</th><th data-sort>Run ID</th><th data-sort>Dur (s)</th><th data-sort>Share (%)</th>'
            '<th data-sort>RAM Max</th><th data-sort>Spill MB</th><th data-sort>DuckDB Spill MB</th><th data-sort>App Chunks MB</th><th data-sort>Rows</th><th data-sort>Tiles/min</th><th data-sort>Cache</th></tr></thead><tbody>' + "".join(rows_html) + "</tbody></table></div>"
        )
        return f'<div class="e2e-ingestion-block">{strip}{svg_wrap}{tbl}</div>'

    @classmethod
    def render_drop_baseline_banner(cls: Any, drop: Mapping[str, Any]) -> str:
        e = html.escape
        bl: Mapping[str, Any] = drop.get("e2e_baseline") or {}
        cur_s = float(bl.get("current_reconstructed_s") or (drop.get("e2e_ingestion") or {}).get("total_duration_s") or 0.0)
        if bool(bl.get("is_true_e2e")):
            base_s = float(bl.get("baseline_duration_s") or 0.0)
            d_s, d_pct = bl.get("delta_vs_baseline_s"), bl.get("delta_vs_baseline_pct")
            delta_h = f" &middot; Delta vs Baseline: <strong>{float(d_s):+,.1f}s ({float(d_pct):+.1f}%)</strong>" if (d_s is not None and d_pct is not None) else ""
            p_dt, i_s, i_pct = str(bl.get("prev_baseline_date") or ""), bl.get("inter_e2e_delta_s"), bl.get("inter_e2e_delta_pct")
            inter_h = f"vs prev True E2E {e(p_dt, quote=True)}: {float(i_s):+,.1f}s ({float(i_pct):+.1f}%)" if (p_dt and i_s is not None and i_pct is not None) else "First True E2E Baseline"
            return (
                '<div class="e2e-baseline-strip">'
                f'<span><span class="badge badge-baseline">TRUE E2E BASELINE</span> Baseline: <strong>{base_s:,.1f}s</strong> ({base_s / 3600.0:.2f}h) &middot; '
                f'Current Cold: <strong>{cur_s:,.1f}s</strong> ({cur_s / 3600.0:.2f}h){delta_h}</span><span class="kpi-sub">{inter_h}</span></div>'
            )
        missing = [str(p) for p in (bl.get("missing_pillars") or [])]
        return (
            '<div class="e2e-baseline-strip">'
            f'<span><span class="badge badge-milestone">INCREMENTAL MILESTONE</span> Missing full cold pillars: <strong>{e(", ".join(missing) or "NONE", quote=True)}</strong></span>'
            f'<span class="kpi-sub">Current Cold: {cur_s:,.1f}s ({cur_s / 3600.0:.2f}h)</span></div>'
        )
