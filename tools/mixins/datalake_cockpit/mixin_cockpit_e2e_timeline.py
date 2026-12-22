# tools/mixins/datalake_cockpit/mixin_cockpit_e2e_timeline.py

import html
from pathlib import Path
from typing import Any, Dict, List, Mapping, Set, Tuple

from tools.mixins.datalake_cockpit import CORRIDOR_DATASET, CORRIDOR_FULL_TILES, GAP_MIN_DELTA_PCT

_DAG_KIND_MAP: Dict[str, str] = {"iso": "iso", "infra": "infra_run", "overture": "ov_run", "exports": "exp_run"}
_STATUS_BADGE: Dict[str, str] = {"SUCCESS": "badge-ok", "FAILED": "badge-triangle", "RUNNING": "badge-warn"}


class CockpitE2eTimelineMixin:
    """[TOOL-DEVEX-12] Offline inline SVG (0%-100%) E2E Crescendo timeline renderer & index card for benelux_border_corridor."""

    @classmethod
    def _render_drop_timeline_svg(cls: Any, drop: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
        e, idx_runs = html.escape, ctx["idx_runs"]
        x0, x1, w, y_ov, y_inf, y_iso = 155.0, 925.0, 770.0, 44.0, 104.0, 164.0
        parts: List[str] = [
            f'<svg class="e2e-svg" viewBox="0 0 960 220" role="img" aria-label="E2E Timeline {e(str(drop.get("drop_key") or "Drop"), quote=True)}">',
            '<rect x="0" y="0" width="960" height="220" rx="6" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/>',
        ]
        for t_pct, t_lbl in ((0, "0t"), (25, "670t"), (50, "1,341t"), (75, "2,012t"), (100, "2,682t")):
            gx = x0 + (t_pct / 100.0) * w
            parts.append(f'<line x1="{gx:.1f}" y1="22" x2="{gx:.1f}" y2="184" stroke="var(--border)" stroke-width="1" stroke-opacity="0.55"/><text x="{gx:.1f}" y="15" text-anchor="middle" fill="var(--muted)" font-size="10">{t_pct}% ({t_lbl})</text>')
        ov_sub = "(shared rel)" if drop.get("overture_attached_by_release") else f"{len(drop.get('overture_runs') or [])} runs"
        inf_sub = f"h3_res6_v3 ({int(drop.get('infra_high_water_tiles') or 0):,}t)"
        iso_sub = f"{int(drop.get('iso_max_tiles') or 0):,}t / {CORRIDOR_FULL_TILES:,}t"
        for ty, t_title, t_sub in ((y_ov, "OVERTURE v3", ov_sub), (y_inf, "INFRA Cache", inf_sub), (y_iso, "ISO Runs", iso_sub)):
            parts.append(f'<line x1="{x0:.1f}" y1="{ty:.1f}" x2="{x1:.1f}" y2="{ty:.1f}" stroke="var(--border)" stroke-width="2"/><text x="12" y="{ty - 2:.1f}" fill="var(--text)" font-size="11" font-weight="700">{e(t_title, quote=True)}</text><text x="12" y="{ty + 12:.1f}" fill="var(--muted)" font-size="10">{e(t_sub, quote=True)}</text>')

        # Track 1: OVERTURE v3
        for i, r in enumerate(drop.get("overture_runs") or []):
            rid, st = str(r.get("run_id") or ""), str(r.get("status") or "UNKNOWN").upper()
            ov_pct = 100.0 if st == "SUCCESS" else 0.0
            cx = max(x0, min(x1, x0 + (ov_pct / 100.0) * w - (i % 5) * 3.0))
            col = "var(--ok)" if st == "SUCCESS" else ("var(--err)" if st == "FAILED" else "var(--warn)")
            on_d = bool(r.get("on_disk")) and rid in idx_runs
            tip = e(f"{rid} | {st} | {r.get('storage_mode', '')} | {r.get('ts_utc', '')}", quote=True)
            node = f'<circle cx="{cx:.1f}" cy="{y_ov:.1f}" r="6" fill="{col if on_d else "var(--surface)"}" stroke="{col}" stroke-width="2.5"><title>{tip}</title></circle>'
            parts.append(f'<a href="{e(cls.detail_page_relpath("ov_run", rid), quote=True)}">{node}</a>' if on_d else node)

        # Track 2: INFRA Cache (h3_res6_v3)
        for g in (drop.get("infra_gaps") or []):
            gx1 = x0 + (max(0.0, min(100.0, float(g.get("from_pct") or 0.0))) / 100.0) * w
            gx2 = x0 + (max(0.0, min(100.0, float(g.get("to_pct") or 0.0))) / 100.0) * w
            parts.append(f'<line x1="{gx1:.1f}" y1="{y_inf:.1f}" x2="{gx2:.1f}" y2="{y_inf:.1f}" stroke="var(--warn)" stroke-width="3" stroke-dasharray="4 4"/>')
        inf_traj = list(drop.get("infra_trajectory") or [])
        inf_ok = [p for p in inf_traj if str(p.get("status") or "").upper() == "SUCCESS"]
        if inf_ok:
            pts = [f"{x0:.1f},{y_inf:.1f}"] + [f"{x0 + (max(0.0, min(100.0, float(p.get('cumulative_pct') or 0.0))) / 100.0) * w:.1f},{y_inf:.1f}" for p in inf_ok]
            parts.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="var(--accent)" stroke-width="3"/>')
        y_warm, y_fail = y_inf - 15.0, y_inf + 16.0
        warm_slots: Dict[float, int] = {}; fail_slots: Dict[float, int] = {}; inf_nodes: List[Tuple[bool, str]] = []; warm_lbl_cx: List[float] = []
        for p in inf_traj:
            rid, st, is_warm = str(p.get("run_id") or ""), str(p.get("status") or "UNKNOWN").upper(), bool(p.get("is_warm_cache"))
            base_cx = x0 + (max(0.0, min(100.0, float(p.get("cumulative_pct") or 0.0))) / 100.0) * w; b_key = round(base_cx, 1)
            if st == "FAILED": slot = fail_slots.get(b_key, 0); fail_slots[b_key] = slot + 1; cx, cy = max(x0, min(x1, base_cx - slot * 13.0)), y_fail
            elif is_warm:
                slot = warm_slots.get(b_key, 0); warm_slots[b_key] = slot + 1; cx, cy = max(x0, min(x1, base_cx - slot * 13.0)), y_warm
                if not warm_lbl_cx: warm_lbl_cx.append(cx)
            else: cx, cy = base_cx, y_inf
            col, on_d = ("var(--err)" if st == "FAILED" else ("var(--warn)" if is_warm else "var(--accent)")), (bool(p.get("on_disk")) and rid in idx_runs)
            fill = col if on_d else "var(--surface)"
            tip = e(f"{rid} | toi={p.get('active_toi', '')} | tiles={p.get('res6_tiles_count', 0)} | computed={p.get('res6_tiles_computed')} | cum={p.get('cumulative_tiles', 0)} | warm={is_warm} | {p.get('storage_mode', '')}", quote=True)
            node = f'<polygon class="e2e-warm" points="{cx:.1f},{cy - 6.0:.1f} {cx + 6.0:.1f},{cy:.1f} {cx:.1f},{cy + 6.0:.1f} {cx - 6.0:.1f},{cy:.1f}" fill="{fill}" stroke="{col}" stroke-width="2.5"><title>{tip}</title></polygon>' if (is_warm and st != "FAILED") else f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="{fill}" stroke="{col}" stroke-width="2.5"><title>{tip}</title></circle>'
            inf_nodes.append((on_d, f'<a href="{e(cls.detail_page_relpath("infra_run", rid), quote=True)}">{node}</a>' if on_d else node))
        if warm_lbl_cx:
            lbl_cx = warm_lbl_cx[0]; anchor = "end" if lbl_cx > x1 - 40.0 else "middle"
            parts.append(f'<text x="{min(x1, lbl_cx):.1f}" y="{y_warm - 9.0:.1f}" text-anchor="{anchor}" fill="var(--warn)" font-size="9" font-weight="700">+0t WARM</text>')
        parts.extend(markup for _on_d, markup in sorted(inf_nodes, key=lambda item: 1 if item[0] else 0))
        # Track 3: ISO Runs
        for g in (drop.get("gaps") or []):
            gx1, gx2 = x0 + (max(0.0, min(100.0, float(g.get("from_pct") or 0.0))) / 100.0) * w, x0 + (max(0.0, min(100.0, float(g.get("to_pct") or 0.0))) / 100.0) * w
            parts.append(f'<line x1="{gx1:.1f}" y1="{y_iso:.1f}" x2="{gx2:.1f}" y2="{y_iso:.1f}" stroke="var(--warn)" stroke-width="3" stroke-dasharray="4 4"/><text x="{(gx1 + gx2) / 2.0:.1f}" y="{y_iso - 9:.1f}" text-anchor="middle" fill="var(--warn)" font-size="9" font-weight="700">+{float(g.get("delta_pct") or 0.0):.1f}%</text>')
        for m in (drop.get("iso_milestones") or []):
            rid, lat_od, st = str(m.get("run_id") or ""), str(m.get("latest_on_disk_run_id") or ""), str(m.get("status") or "UNKNOWN").upper()
            cx, col = x0 + (max(0.0, min(100.0, float(m.get("coverage_pct") or 0.0))) / 100.0) * w, ("var(--err)" if st == "FAILED" else "var(--ok)")
            target_rid = rid if (bool(m.get("on_disk")) and rid in idx_runs) else (lat_od if (lat_od and lat_od in idx_runs) else "")
            rc, cells = int(m.get("repeat_count") or 1), list(m.get("crescendo_cells") or [])
            tip = e(f"{rid} | toi={m.get('active_toi', '')} | {m.get('res6_tiles_count', 0)}t ({m.get('coverage_pct', 0)}%) | x{rc} (disk={m.get('on_disk_count', 0)}, metrics={m.get('metrics_only_count', 0)}) | cells={','.join(cells) or '-'} | {st}", quote=True)
            node = f'<circle cx="{cx:.1f}" cy="{y_iso:.1f}" r="6" fill="{col if target_rid else "var(--surface)"}" stroke="{col}" stroke-width="2.5"><title>{tip}</title></circle>'
            parts.append(f'<a href="{e(cls.detail_page_relpath("iso", target_rid), quote=True)}">{node}</a>' if target_rid else node)
            if rc > 1: parts.append(f'<text x="{cx:.1f}" y="{y_iso - 10:.1f}" text-anchor="middle" fill="var(--text)" font-size="9" font-weight="700">x{rc}</text>')
            if cells: parts.append(f'<text x="{cx:.1f}" y="{y_iso + 17:.1f}" text-anchor="middle" fill="var(--accent)" font-size="9" font-weight="700">{e(",".join(cells), quote=True)}</text>')
        # Legend footer (y=205)
        parts.append(
            '<circle cx="160" cy="205" r="4.5" fill="var(--ok)" stroke="var(--ok)" stroke-width="2"/><text x="170" y="208" fill="var(--muted)" font-size="10">On Disk (clickable)</text>'
            '<circle cx="305" cy="205" r="4.5" fill="var(--surface)" stroke="var(--ok)" stroke-width="2"/><text x="315" y="208" fill="var(--muted)" font-size="10">Metrics Only</text>'
            '<line x1="415" y1="205" x2="445" y2="205" stroke="var(--warn)" stroke-width="2.5" stroke-dasharray="4 4"/><text x="452" y="208" fill="var(--muted)" font-size="10">Gap &gt;= 5%</text>'
            '<polygon class="e2e-warm" points="540,200 545,205 540,210 535,205" fill="var(--warn)" stroke="var(--warn)" stroke-width="2"/><text x="552" y="208" fill="var(--muted)" font-size="10">INFRA Warm (+0t)</text></svg>'
        )
        return "".join(parts)

    @classmethod
    def render_index_e2e_card(cls: Any, index: Mapping[str, Any]) -> str:
        e, e2e = html.escape, (index.get("e2e_timeline") or {})
        es: Mapping[str, Any] = e2e.get("summary") or {}
        ds_name, full_t, act_key = str(e2e.get("dataset") or CORRIDOR_DATASET), int(e2e.get("full_tiles") or CORRIDOR_FULL_TILES), str(es.get("active_drop_key") or "None")
        drops_c, tot_r, od_r, mo_r = int(es.get("drops_count") or 0), int(es.get("corridor_runs_total") or 0), int(es.get("corridor_runs_on_disk") or 0), int(es.get("corridor_runs_metrics_only") or 0)
        inf_hw, iso_mx, gaps_c, c_done, c_todo = int(es.get("active_infra_high_water_tiles") or 0), int(es.get("active_iso_max_tiles") or 0), int(es.get("active_gaps_count") or 0), int(es.get("crescendo_done_corridor") or 0), int(es.get("crescendo_todo") or 0)
        p_rel_c, p_beta_c, lat_id = int(es.get("pinned_releases_count") or 0), int(es.get("pinned_betas_count") or 0), str(es.get("latest_release_id") or "")
        lat_lbl = f'<code>{e(lat_id, quote=True)}</code>' if lat_id else "None"
        return (
            f'<section class="card"><h2>E2E Corridor Timeline (<code>{e(ds_name, quote=True)}</code>) &middot; <a href="e2e.html">Open E2E Timeline &rarr;</a></h2>'
            f'<div class="meta-grid"><div class="meta-item"><strong>Pinned Releases</strong>{lat_lbl} &middot; {p_rel_c} official &middot; {p_beta_c} betas</div>'
            f'<div class="meta-item"><strong>Active Drop</strong><code>{e(act_key, quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Drops &amp; Runs</strong>{drops_c} drops &middot; {tot_r} runs (<span class="badge badge-ok">{od_r} On Disk</span> / <span class="badge badge-metrics">{mo_r} Metrics Only</span>)</div>'
            f'<div class="meta-item"><strong>Active Coverage</strong>INFRA {inf_hw:,} / {full_t:,}t &middot; ISO {iso_mx:,} / {full_t:,}t &middot; {gaps_c} gaps &gt;= {GAP_MIN_DELTA_PCT:.0f}%</div>'
            f'<div class="meta-item"><strong>Crescendo Matrix</strong>{c_done} DONE / {c_todo} TODO</div></div></section>'
        )

    @classmethod
    def render_e2e_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e, page_p, ctx = html.escape, out_dir / "e2e.html", cls.build_link_context(index, root_dir)
        s, e2e = index["summary"], (index.get("e2e_timeline") or {})
        es, srcs, drops = (e2e.get("summary") or {}), (e2e.get("sources") or {}), list(e2e.get("drops") or [])
        ds_name, full_t = str(e2e.get("dataset") or CORRIDOR_DATASET), int(e2e.get("full_tiles") or CORRIDOR_FULL_TILES)
        inf_hw, iso_mx = int(es.get("active_infra_high_water_tiles") or 0), int(es.get("active_iso_max_tiles") or 0)
        inf_pct, iso_pct = (round(min(100.0, (inf_hw / full_t) * 100.0), 1) if full_t > 0 else 0.0), (round(min(100.0, (iso_mx / full_t) * 100.0), 1) if full_t > 0 else 0.0)
        drop_cards: List[str] = []; table_rows: List[str] = []; drop_opts: List[str] = []; status_set: Set[str] = set()
        for d in drops:
            dk, cnts, dd = str(d.get("drop_key") or "-"), (d.get("counts") or {}), str(d.get("drop_date") or "").strip()
            ov_dd = sorted({str(r.get("drop_date") or "").strip() for r in (d.get("overture_runs") or []) if str(r.get("drop_date") or "").strip() not in ("", dd)})
            drop_opts.append(dk)
            badges = ('<span class="badge badge-ok">ACTIVE</span>' if d.get("is_active") else '<span class="badge badge-arch">HISTORICAL</span>') + (' <span class="badge badge-baseline">TRUE E2E BASELINE</span>' if (d.get("e2e_baseline") or {}).get("is_true_e2e") else ' <span class="badge badge-milestone">INCREMENTAL MILESTONE</span>') + (' <span class="badge badge-warn">Shared OVERTURE</span>' if d.get("overture_attached_by_release") else "")
            gap_parts = [f'{ft} &rarr; {tt} (+{float(g["delta_pct"]):.1f}%, {e(str(g.get("kind") or ""), quote=True)})' for g in (d.get("gaps") or []) for ft in [e(str(g["from_toi"]), quote=True) if g.get("from_toi") else f'{int(g.get("from_tiles") or 0):,}t'] for tt in [e(str(g["to_toi"]), quote=True) if g.get("to_toi") else f'{int(g.get("to_tiles") or 0):,}t']]
            gap_txt = " &middot; ".join(gap_parts) if gap_parts else f"No ISO coverage gaps &gt;= {GAP_MIN_DELTA_PCT:.1f}%."
            exp_c = int(cnts.get("exports") or 0)
            exp_kpi = f" &middot; EXPORTS={exp_c}" if exp_c > 0 else ""
            drop_cards.append(
                f'<section class="card"><h2><code>{e(dk, quote=True)}</code> {badges}</h2>'
                f'<div class="kpi-sub">OVERTURE={int(cnts.get("overture") or 0)}{" (OVERTURE drop: " + e(", ".join(ov_dd), quote=True) + ")" if ov_dd else ""} &middot; INFRA={int(cnts.get("infra") or 0)} ({int(d.get("infra_high_water_tiles") or 0):,}t / {float(d.get("infra_coverage_pct") or 0.0):.1f}%) &middot; ISO={int(cnts.get("iso") or 0)} ({int(cnts.get("iso_milestones") or 0)} milestones, {int(d.get("iso_max_tiles") or 0):,}t / {float(d.get("iso_coverage_pct") or 0.0):.1f}%){exp_kpi} &middot; On Disk={int(cnts.get("on_disk") or 0)} / Metrics Only={int(cnts.get("metrics_only") or 0)}</div>'
                f'<div class="svg-wrap">{cls._render_drop_timeline_svg(d, ctx)}</div>'
                f'<div class="kpi-sub"><strong>Coverage Gaps (&gt;= {GAP_MIN_DELTA_PCT:.0f}%):</strong> {gap_txt}</div>'
                f'{cls.render_drop_baseline_banner(d)}{cls.render_drop_ingestion_section(d, ctx)}</section>'
            )
            warm_ids = {str(p.get("run_id") or "") for p in (d.get("infra_trajectory") or []) if p.get("is_warm_cache")}
            iso_rc: Dict[Tuple[str, int, str], int] = {(str(m.get("active_toi") or ""), int(m.get("res6_tiles_count") or 0), str(m.get("status") or "")): int(m.get("repeat_count") or 1) for m in (d.get("iso_milestones") or [])}
            for r in (d.get("runs") or []):
                rid, dn = str(r.get("run_id") or ""), str(r.get("dag_name") or "").lower()
                st, stg = str(r.get("status") or "UNKNOWN").upper(), str(r.get("storage_mode") or "METRICS_ONLY"); status_set.add(st)
                dag_kind = _DAG_KIND_MAP.get(dn, "")
                on_d = bool(r.get("on_disk")) and bool(dag_kind) and rid in ctx["idx_runs"]
                rid_h = f'<a href="{e(cls.detail_page_relpath(dag_kind, rid), quote=True)}"><code>{e(rid, quote=True)}</code></a>' if on_d else f"<code>{e(rid, quote=True)}</code>"
                stg_b = '<span class="badge badge-ok">On Disk</span>' if r.get("on_disk") else '<span class="badge badge-metrics">Metrics Only</span>'
                r_role, m_lbl = str(r.get("run_classification") or "INCREMENTAL_MILESTONE"), str(r.get("milestone_label") or "")
                notes: List[str] = [f'<span class="badge {"badge-baseline" if r_role == "TRUE_E2E_BASELINE" else "badge-milestone"}">{e(m_lbl or r_role, quote=True)}</span>']
                if dn == "infra" and rid in warm_ids: notes.append('<span class="badge badge-warm">WARM +0t</span>')
                if dn == "iso" and (rc_v := iso_rc.get((str(r.get("active_toi") or ""), int(r.get("res6_tiles_count") or 0), st), 1)) > 1: notes.append(f'<span class="chip">x{rc_v}</span>')
                if dn == "overture" and d.get("overture_attached_by_release"): notes.append('<span class="badge badge-warn">Shared</span>')
                notes.extend(f'<span class="chip">{e(str(cc), quote=True)}</span>' for cc in (r.get("crescendo_cells") or []))
                dur, rss = (f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-"), (f"{float(r['max_rss_mb']):.0f} MB" if r.get("max_rss_mb") is not None else "-")
                table_rows.append(
                    f'<tr data-archived="{"true" if r.get("is_archived") else "false"}" data-drop="{e(dk, quote=True)}" data-dag="{e(dn, quote=True)}" data-storage="{e(stg, quote=True)}" data-status="{e(st, quote=True)}" data-role="{e(r_role, quote=True)}">'
                    f'<td><code>{e(dk, quote=True)}</code></td><td><span class="chip">{e(dn.upper(), quote=True)}</span></td><td>{rid_h}</td><td>{stg_b}</td>'
                    f'<td><span class="badge {_STATUS_BADGE.get(st, "badge-arch")}">{e(st, quote=True)}</span></td><td>{e(str(r.get("active_toi") or "-"), quote=True)}</td>'
                    f'<td>{int(r.get("res6_tiles_count") or 0):,}t ({float(r.get("coverage_pct") or 0.0):.1f}%)</td><td>{" ".join(notes) or "-"}</td>'
                    f'<td>{e(str(r.get("ts_utc") or "-"), quote=True)}</td><td>{e(dur, quote=True)}</td><td>{e(rss, quote=True)}</td></tr>'
                )
        if not drop_cards: drop_cards.append(f'<section class="card"><h2>No Corridor Drops Indexed</h2><p class="kpi-sub">No <code>{e(ds_name, quote=True)}</code> runs found in disk capsules or <code>run_metrics.parquet</code>.</p></section>')
        opt_drop, opt_dag, opt_st = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in drop_opts), "".join(f'<option value="{v}">{v.upper()}</option>' for v in ("overture", "infra", "iso", "exports")), "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted(status_set))
        body = "\n".join([
            f'<div class="banner banner-ok e2e-scope-banner"><div><strong>E2E Corridor Scope:</strong> <code>{e(ds_name, quote=True)}</code> ({full_t:,} tiles) &middot; run_metrics=<code>{e(str(srcs.get("run_metrics_status") or "MISSING"), quote=True)}</code> &middot; crescendo=<code>{e(str(srcs.get("crescendo_status") or "MISSING"), quote=True)}</code> &middot; stage_metrics=<code>{e(str(srcs.get("stage_metrics_status") or "MISSING"), quote=True)}</code></div><div class="kpi-sub">Excluded non-corridor runs: {int(es.get("excluded_non_corridor_runs") or 0)}</div></div>',
            '<section class="kpi-grid">'
            f'<div class="card"><h3>Pinned Releases</h3><div class="kpi-val">{e(str(es.get("latest_release_id") or "None"), quote=True)}</div><div class="kpi-sub">{int(es.get("pinned_releases_count") or 0)} official &middot; {int(es.get("pinned_betas_count") or 0)} betas</div></div>'
            f'<div class="card"><h3>Drops &amp; Runs</h3><div class="kpi-val">{len(drops)} drops &middot; {int(es.get("corridor_runs_total") or 0)} runs</div><div class="kpi-sub">On Disk={int(es.get("corridor_runs_on_disk") or 0)} &middot; Metrics Only={int(es.get("corridor_runs_metrics_only") or 0)}</div></div>'
            f'<div class="card"><h3>Active INFRA High-Water</h3><div class="kpi-val">{inf_hw:,} / {full_t:,}t</div><div class="kpi-sub">{inf_pct:.1f}% corridor cache coverage</div></div>'
            f'<div class="card"><h3>Active ISO Coverage</h3><div class="kpi-val">{iso_mx:,} / {full_t:,}t</div><div class="kpi-sub">{iso_pct:.1f}% &middot; {int(es.get("active_gaps_count") or 0)} gaps &gt;= {GAP_MIN_DELTA_PCT:.0f}%</div></div>'
            f'<div class="card"><h3>Crescendo Matrix</h3><div class="kpi-val">{int(es.get("crescendo_done_corridor") or 0)} DONE / {int(es.get("crescendo_todo") or 0)} TODO</div><div class="kpi-sub">Excluded non-corridor cells: {int(es.get("crescendo_excluded_non_corridor") or 0)}</div></div></section>',
            cls.render_pinned_releases_section(index, page_p, root_dir, ctx),
            *drop_cards,
            '<section class="card filter-section"><h2>Chronological Corridor Runs</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter run_id, drop, TOI, Crescendo...">'
            f'<select data-filter-col="drop"><option value="">All Drops</option>{opt_drop}</select><select data-filter-col="dag"><option value="">All DAGs</option>{opt_dag}</select>'
            '<select data-filter-col="storage"><option value="">All Storage</option><option value="ON_DISK">On Disk</option><option value="METRICS_ONLY">Metrics Only</option></select>'
            f'<select data-filter-col="status"><option value="">All Status</option>{opt_st}</select><select data-filter-col="role"><option value="">All Roles</option><option value="TRUE_E2E_BASELINE">True E2E Baseline</option><option value="INCREMENTAL_MILESTONE">Incremental Milestone</option></select><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Drop</th><th data-sort>DAG</th><th data-sort>Run ID</th><th data-sort>Storage</th><th data-sort>Status</th><th data-sort>TOI</th><th data-sort>Res6 / %</th><th data-sort>Notes</th><th data-sort>Timestamp UTC</th><th data-sort>Duration</th><th data-sort>Max RSS</th></tr></thead><tbody>' + "".join(table_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell("GEO-ETL Cockpit — E2E Timeline", "e2e", body, depth=0, meta=s))
