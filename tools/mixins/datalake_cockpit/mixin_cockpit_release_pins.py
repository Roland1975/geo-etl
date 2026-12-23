# tools/mixins/datalake_cockpit/mixin_cockpit_release_pins.py

import html, json, logging, os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq
from core.utils.dag.pin_resolver import BETA_ID_RE, LATEST_LINK_NAME, PIN_DAG_KEYS, RELEASE_ID_RE, RELEASE_MANIFEST_FILENAME

logger = logging.getLogger(__name__)
_PIN_DAG_KIND: Dict[str, str] = {"overture": "ov_run", "infra": "infra_run", "iso": "iso", "exports": "exp_run"}
_PIN_SVG_COLOR: Dict[str, str] = {"overture": "var(--ok)", "infra": "var(--accent)", "iso": "var(--iso)", "exports": "var(--warn)"}
_PIN_SVG_TAG: Dict[str, str] = {"overture": "OV", "infra": "INF", "iso": "ISO", "exports": "EXP"}
_STAGE_ORDERS: Dict[str, Tuple[Tuple[int, str], ...]] = {
    "overture": ((0, "overture_fetch_raw"), (10, "overture_validate_contracts"), (20, "overture_diff_and_audit"), (30, "overture_build_division_store"), (40, "overture_profile_territory_rules"), (48, "overture_build_road_network"), (50, "overture_build_morphology_store"), (58, "overture_build_habitable_origins"), (60, "overture_build_routing_targets")),
    "infra": ((0, "infra_audit_drop"), (5, "infra_prep_gtfs"), (10, "infra_build_transit_baseline"), (20, "infra_build_valhalla_graph"), (30, "infra_swap_and_healthcheck"), (40, "infra_build_isochrones_res9"), (45, "infra_build_transit_isochrones"), (50, "infra_build_routing_pillars"), (55, "infra_build_transit_probes")),
    "iso": ((15, "enrich_gtfs_layer_res12"), (21, "build_daas_index_res12"), (25, "build_pyramid_poles_nms"), (31, "prep_targets_0d_point"), (37, "backprop_tt_edges_res12"), (38, "compute_tt_matrix_res12"), (52, "build_wide_feature_table_res12")),
    "exports": ((10, "exp_build_canonical_packs"), (20, "exp_build_rollups_and_gis"), (30, "exp_assemble_portal_kits_and_map"), (40, "exp_validate_sandbox_and_publish")),
}
_ING_DAGS: Tuple[str, ...] = ("overture", "infra", "iso", "exports")


class CockpitReleasePinsMixin:
    """[TOOL-DEVEX-12] [TOOL-DEVEX-14] O(1) data/pins/v*/release.json scanner, vertical SVG & beta branch renderer."""

    @classmethod
    def scan_pinned_releases(cls: Any, root_dir: Path, config: Mapping[str, Any], runs_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None, run_metrics_by_id: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Dict[str, Any]:
        if "global.data_dir" in config and str(config["global.data_dir"]).strip():
            raw_d = Path(str(config["global.data_dir"]).strip().strip('"').strip("'"))
            data_dir = raw_d if raw_d.is_absolute() else (root_dir / raw_d)
        else:
            raw_out = Path(str(config["global.output_base_dir"]).strip().strip('"').strip("'"))
            data_dir = (raw_out if raw_out.is_absolute() else (root_dir / raw_out)).parent
        pins_root, data_root_res, root_res = data_dir / "pins", data_dir.resolve(), root_dir.resolve()
        pins_rel = pins_root.relative_to(root_dir).as_posix() if pins_root.is_relative_to(root_dir) else pins_root.as_posix()
        latest_id = ""
        if pins_root.is_dir() and (lat_link := pins_root / LATEST_LINK_NAME).is_symlink() and not Path(os.readlink(lat_link)).is_absolute():
            lat_res = lat_link.resolve()
            if lat_res.is_relative_to(pins_root.resolve()) and lat_res.is_dir() and RELEASE_ID_RE.match(lat_res.name): latest_id = lat_res.name
        cands = [p for p in (sorted(pins_root.iterdir(), key=lambda x: x.name) if pins_root.is_dir() else []) if not p.is_symlink() and p.is_dir() and (RELEASE_ID_RE.match(p.name) or BETA_ID_RE.match(p.name))]
        sm_by_run: Dict[str, Dict[str, Dict[str, Any]]] = {}
        if cands and "global.metrics_dir" in config and str(config["global.metrics_dir"]).strip():
            met_p = Path(str(config["global.metrics_dir"]).strip().strip('"').strip("'"))
            if (sm_f := (met_p if met_p.is_absolute() else (root_dir / met_p)) / "stage_metrics.parquet").is_file():
                try:
                    for row in pq.read_table(sm_f.as_posix()).to_pylist():
                        if (rid := str(row.get("run_id") or "").strip()) and (sid := str(row.get("stage_id") or "").strip()): sm_by_run.setdefault(rid, {})[sid] = row
                except (OSError, pa.ArrowException, ValueError) as exc: logger.warning("[TOOL-DEVEX-12] Ignoring unreadable stage_metrics.parquet %s: %s", sm_f.as_posix(), exc)

        runs_map, rm_map, officials, betas = runs_by_id or {}, run_metrics_by_id or {}, [], []  # type: Tuple[Mapping[str, Mapping[str, Any]], Mapping[str, Mapping[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]
        for entry in cands:
            if not (mp := entry / RELEASE_MANIFEST_FILENAME).is_file(): continue
            try:
                loaded = json.loads(mp.read_text(encoding="utf-8"))
                doc: Dict[str, Any] = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError) as exc:
                logger.warning("[TOOL-DEVEX-12] Ignoring unreadable release.json %s: %s", mp.as_posix(), exc); continue
            if not doc: continue
            status = str(doc.get("status") or ("BETA" if BETA_ID_RE.match(entry.name) else "RELEASE")).strip().upper()
            own_list = [str(x) for x in (doc.get("own") or [])] if isinstance(doc.get("own"), list) else []
            own_set, inh_map = set(own_list), ({str(k): str(v) for k, v in doc["inherited"].items()} if isinstance(doc.get("inherited"), dict) else {})
            pointers: Dict[str, Dict[str, Any]] = {}
            for dk in PIN_DAG_KEYS:
                pdoc: Dict[str, Any] = doc[dk] if isinstance(doc.get(dk), dict) else {}
                lk, sym_ok, disk_rel = entry / dk, False, ""
                if lk.is_symlink() and not Path(os.readlink(lk)).is_absolute():
                    res_t = lk.resolve()
                    if res_t.is_relative_to(data_root_res) and res_t != data_root_res and res_t.exists():
                        sym_ok, disk_rel = True, (res_t.relative_to(root_res).as_posix() if res_t.is_relative_to(root_res) else "")
                src_id = str(pdoc.get("source_run_id") or "").strip()
                dr, mr = runs_map.get(src_id), rm_map.get(src_id)
                wd = mr.get("wall_duration_s") if (mr and mr.get("wall_duration_s") is not None) else (dr.get("wall_duration_s") if dr else None)
                rss = mr.get("max_rss_mb") if (mr and mr.get("max_rss_mb") is not None) else (dr.get("max_rss_mb") if dr else None)
                pointers[dk] = {
                    "dag": dk, "status": "OK" if sym_ok else ("BROKEN" if (lk.is_symlink() or bool(pdoc)) else "ABSENT"),
                    "ownership": "OWN" if dk in own_set else ("INH" if dk in inh_map else ""), "inherited_from": inh_map.get(dk, ""),
                    "source_run_id": src_id, "revision_id": str(pdoc.get("revision_id") or "").strip(), "target_rel": str(pdoc.get("target_rel") or "").strip(),
                    "disk_rel": disk_rel, "build_id": str(pdoc.get("build_id") or "").strip(), "git_commit": str(pdoc.get("git_commit") or "").strip(),
                    "on_disk": bool(src_id and src_id in runs_map), "wall_duration_s": float(wd) if wd is not None else None,
                    "max_rss_mb": float(rss) if rss is not None else None, "run_status": str((mr.get("status") if mr else "") or (dr.get("status") if dr else "") or "").strip().upper(),
                }
            stages: List[Dict[str, Any]] = []; st_durs: List[float] = []
            dag_durs: Dict[str, float] = {d: 0.0 for d in _ING_DAGS}; dag_cnts: Dict[str, int] = {d: 0 for d in _ING_DAGS}
            for dk in _ING_DAGS:
                if not (rid := pointers[dk]["source_run_id"]) or rid not in sm_by_run: continue
                rm_st, canon_ids = sm_by_run[rid], {sid for _, sid in _STAGE_ORDERS[dk]}
                for s_idx, sid in [(ix, sid) for ix, sid in _STAGE_ORDERS[dk] if sid in rm_st] + [(999, sid) for sid in sorted(rm_st) if sid not in canon_ids]:
                    sr = rm_st[sid]; dur = max(0.0, float(sr["wall_duration_s"])) if sr.get("wall_duration_s") is not None else 0.0
                    stages.append({"dag_name": dk, "stage_idx": s_idx, "stage_id": sid, "source_run_id": rid, "on_disk": rid in runs_map, "wall_duration_s": round(dur, 2), "duration_pct": 0.0, "max_rss_mb": float(sr["max_rss_mb"]) if sr.get("max_rss_mb") is not None else None, "temp_spill_mb": float(sr["temp_spill_mb"]) if sr.get("temp_spill_mb") is not None else None, "duckdb_spill_mb": float(sr["duckdb_spill_mb"]) if sr.get("duckdb_spill_mb") is not None else None, "app_chunks_mb": float(sr["app_chunks_mb"]) if sr.get("app_chunks_mb") is not None else None, "output_rows": int(sr["output_rows"]) if sr.get("output_rows") is not None else None})
                    st_durs.append(dur); dag_durs[dk] += dur; dag_cnts[dk] += 1
            tot_raw, by_dag = sum(st_durs), {d: {"stages_count": dag_cnts[d], "duration_s": round(dag_durs[d], 2), "duration_pct": 0.0} for d in _ING_DAGS}
            if tot_raw > 0.0 and stages:
                spcts = [round((d / tot_raw) * 100.0, 2) for d in st_durs]
                dom_s = max(range(len(st_durs)), key=lambda i: st_durs[i]); spcts[dom_s] = round(spcts[dom_s] + round(100.0 - sum(spcts), 2), 2)
                for idx_s, pv in enumerate(spcts): stages[idx_s]["duration_pct"] = pv
                dpcts = {d: round((dag_durs[d] / tot_raw) * 100.0, 1) for d in _ING_DAGS}
                dom_d = max(_ING_DAGS, key=lambda d: dag_durs[d]); dpcts[dom_d] = round(dpcts[dom_d] + round(100.0 - sum(dpcts.values()), 1), 1)
                for d in _ING_DAGS: by_dag[d]["duration_pct"] = dpcts[d]
            run_durs = [float(pointers[d]["wall_duration_s"]) for d in _ING_DAGS if pointers[d]["wall_duration_s"] is not None]
            rss_vals = [float(v) for v in (*[pointers[d]["max_rss_mb"] for d in _ING_DAGS], *[st["max_rss_mb"] for st in stages]) if v is not None]
            rec: Dict[str, Any] = {
                "release_id": entry.name, "status": status, "is_latest": (status == "RELEASE" and entry.name == latest_id),
                "parent": str(doc.get("parent") or "").strip(), "promotion_mode": str(doc.get("promotion_mode") or "").strip(),
                "origin_dag": str(doc.get("origin_dag") or "").strip(), "change_reason": str(doc.get("change_reason") or "").strip(),
                "created_at": str(doc.get("created_at") or "").strip(), "build_id": str(doc.get("build_id") or "").strip(),
                "git_commit": str(doc.get("git_commit") or "").strip(), "lot_id": str(doc.get("lot_id") or "").strip(),
                "batch_id": str(doc.get("batch_id") or "").strip(), "go_verdict_report": str(doc.get("go_verdict_report") or "").strip(),
                "own": own_list, "inherited": inh_map, "pointers": pointers,
                "total_duration_s": round(tot_raw, 2) if stages else (round(sum(run_durs), 2) if run_durs else None),
                "peak_rss_mb": round(max(rss_vals), 1) if rss_vals else None,
                "release_ingestion": {"status": "OK" if stages else "EMPTY", "total_duration_s": round(tot_raw, 2), "stages_count": len(stages), "by_dag": by_dag, "stages": stages},
            }
            if status == "RELEASE" and RELEASE_ID_RE.match(entry.name): officials.append(rec)
            elif status == "BETA": betas.append(rec)

        officials.sort(key=lambda r: tuple(int(x) for x in (r["release_id"][1:].split(".") + ["0"])[:3]), reverse=True)
        betas.sort(key=lambda r: str(r["release_id"]))
        off_ids, beta_parents, betas_by_parent = {r["release_id"] for r in officials}, {b["release_id"]: b["parent"] for b in betas}, {}  # type: Tuple[Any, Dict[str, str], Dict[str, List[Dict[str, Any]]]]
        for b in betas:
            cur, seen, grp = b["parent"], set(), "unattached"
            while cur and cur not in seen:
                seen.add(cur)
                if cur in off_ids: grp = cur; break
                cur = beta_parents.get(cur, "")
            betas_by_parent.setdefault(grp, []).append(b)
        return {"pins_dir": pins_rel, "latest_release_id": latest_id, "official_releases": officials, "betas": betas, "betas_by_parent": betas_by_parent, "counts": {"official": len(officials), "betas": len(betas)}}

    @classmethod
    def _render_release_pointer_cell(cls: Any, dag: str, ptr: Mapping[str, Any], page_p: Path, root_dir: Path, ctx: Mapping[str, Any]) -> str:
        e, st = html.escape, str(ptr.get("status") or "ABSENT")
        if st == "ABSENT": return '<td class="ptr-cell"><span class="kpi-sub">-</span></td>'
        own, inh_from, badges = str(ptr.get("ownership") or ""), str(ptr.get("inherited_from") or ""), []  # type: Tuple[str, str, List[str]]
        if own == "OWN": badges.append('<span class="badge badge-own">OWN</span>')
        elif own == "INH": badges.append(f'<span class="badge badge-inh" title="Inherited from {e(inh_from, quote=True)}">INH</span>')
        if st == "BROKEN": badges.append('<span class="badge badge-missing">BROKEN</span>')
        src_id, rev_id, drel = str(ptr.get("source_run_id") or ""), str(ptr.get("revision_id") or ""), str(ptr.get("disk_rel") or "")
        disp = rev_id if (dag == "infra" and rev_id) else (src_id or Path(str(ptr.get("target_rel") or "")).name or "-")
        href = ""
        if dag == "infra" and rev_id and rev_id in ctx["idx_revs"]: href = cls.detail_page_relpath("infra_rev", rev_id)
        elif dag in _PIN_DAG_KIND and src_id and src_id in ctx["idx_runs"]: href = cls.detail_page_relpath(_PIN_DAG_KIND[dag], src_id)
        elif drel and (tp := root_dir / drel).exists(): href = cls.rel_fs_href(page_p, tp)
        lbl_h = f'<a href="{e(href, quote=True)}"><code>{e(disp, quote=True)}</code></a>' if href else f"<code>{e(disp, quote=True)}</code>"
        return f'<td class="ptr-cell">{" ".join(badges)} {lbl_h}</td>'

    @classmethod
    def _render_release_vertical_svg(cls: Any, rel: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
        e, idx_runs, rel_id, ing = html.escape, ctx["idx_runs"], str(rel.get("release_id") or ""), (rel.get("release_ingestion") or {})
        stages: List[Mapping[str, Any]] = list(ing.get("stages") or [])
        by_dag, total_s = (ing.get("by_dag") or {}), float(ing.get("total_duration_s") or 0.0)
        if not stages:
            return f'<svg class="e2e-vsvg" viewBox="0 0 960 72" role="img" aria-label="Pinned Release {e(rel_id, quote=True)} Empty SVG"><rect x="0" y="0" width="960" height="72" rx="6" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/><text x="480" y="40" text-anchor="middle" fill="var(--muted)" font-size="11">No stage_metrics.parquet rows matched frozen source_run_ids for {e(rel_id, quote=True)}.</text></svg>'
        row_h, y_start, bar_x, bar_max_w = 26.0, 42.0, 345.0, 310.0
        y_foot, tot_h = y_start + float(len(stages)) * row_h + 12.0, int(y_start + float(len(stages)) * row_h + 56.0)
        parts: List[str] = [
            f'<svg class="e2e-vsvg" viewBox="0 0 960 {tot_h}" role="img" aria-label="Pinned Release {e(rel_id, quote=True)} Stage Ingestion"><rect x="0" y="0" width="960" height="{tot_h}" rx="6" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/>',
            f'<text x="16" y="24" fill="var(--text)" font-size="12" font-weight="700">Pinned Release {e(rel_id, quote=True)} Stage Flow (100%)</text><text x="944" y="24" text-anchor="end" fill="var(--muted)" font-size="11" font-weight="600">{len(stages)} stages &middot; {total_s:,.1f}s ({total_s / 3600.0:.2f}h)</text><line x1="12" y1="34" x2="948" y2="34" stroke="var(--border)" stroke-width="1"/>',
        ]
        for i, st in enumerate(stages):
            cy, dn, rid = y_start + float(i) * row_h + 13.0, str(st.get("dag_name") or "iso").lower(), str(st.get("source_run_id") or "")
            col, d_tag = _PIN_SVG_COLOR.get(dn, "var(--accent)"), _PIN_SVG_TAG.get(dn, dn.upper()[:3])
            flbl = f"{int(st.get('stage_idx') or 0):02d}_{str(st.get('stage_id') or '')}"; dlbl = (flbl[:33] + "..") if len(flbl) > 35 else flbl
            dur_s, pct, rss_v, sp_v = float(st.get("wall_duration_s") or 0.0), max(0.0, float(st.get("duration_pct") or 0.0)), st.get("max_rss_mb"), st.get("temp_spill_mb")
            on_d, tip = (bool(st.get("on_disk")) and rid in idx_runs and dn in _PIN_DAG_KIND), e(f"{flbl} ({dn.upper()}) | run={rid} | {dur_s:.2f}s ({pct:.2f}%)", quote=True)
            tnode = f'<text x="56" y="{cy + 4.0:.1f}" fill="{"var(--accent)" if on_d else "var(--text)"}" font-size="11" font-family="ui-monospace,monospace">{e(dlbl, quote=True)}<title>{tip}</title></text>'
            bw, ram_s, sp_s = min(bar_max_w, max(4.0, (pct / 100.0) * bar_max_w)), (f"{float(rss_v) / 1024.0:.1f}G" if rss_v is not None else "-"), (f"{float(sp_v) / 1024.0:.1f}G" if (sp_v is not None and float(sp_v) > 0.0) else "0")
            parts.append(f'<rect x="16" y="{cy - 8.0:.1f}" width="32" height="16" rx="3" fill="{col}" fill-opacity="0.18" stroke="{col}" stroke-width="1"/><text x="32" y="{cy + 3.5:.1f}" text-anchor="middle" fill="{col}" font-size="9" font-weight="700">{e(d_tag, quote=True)}</text>{f"<a href={chr(34)}{e(cls.detail_page_relpath(_PIN_DAG_KIND[dn], rid), quote=True)}{chr(34)}>{tnode}</a>" if on_d else tnode}<rect x="{bar_x:.1f}" y="{cy - 6.0:.1f}" width="{bar_max_w:.1f}" height="12" rx="3" fill="var(--chip)"/><rect x="{bar_x:.1f}" y="{cy - 6.0:.1f}" width="{bw:.1f}" height="12" rx="3" fill="{col}"><title>{tip}</title></rect><text x="{bar_x + bar_max_w + 8.0:.1f}" y="{cy + 4.0:.1f}" fill="var(--text)" font-size="10" font-weight="700">{pct:.2f}%</text><text x="805" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--text)" font-size="10">{dur_s:,.1f}s</text><text x="875" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--muted)" font-size="10">{e(ram_s, quote=True)}</text><text x="944" y="{cy + 4.0:.1f}" text-anchor="end" fill="var(--muted)" font-size="10">{e(sp_s, quote=True)}</text>')
        cur_x, stack_w, leg = 24.0, 912.0, []
        parts.append(f'<rect x="24.0" y="{y_foot:.1f}" width="{stack_w:.1f}" height="14" rx="4" fill="var(--chip)"/>')
        for dn in _ING_DAGS:
            dm: Mapping[str, Any] = by_dag.get(dn) or {}
            dp, ds_v = max(0.0, float(dm.get("duration_pct") or 0.0)), float(dm.get("duration_s") or 0.0)
            if (sw := (dp / 100.0) * stack_w) > 0.0: parts.append(f'<rect x="{cur_x:.1f}" y="{y_foot:.1f}" width="{sw:.1f}" height="14" fill="{_PIN_SVG_COLOR[dn]}"/>'); cur_x += sw
            if dp > 0.0 or int(dm.get("stages_count") or 0) > 0: leg.append(f"{dn.upper()} {dp:.1f}% ({ds_v:,.1f}s)")
        parts.append(f'<text x="480" y="{y_foot + 28.0:.1f}" text-anchor="middle" fill="var(--muted)" font-size="10" font-weight="600">{e(" · ".join(leg) or "100.0%", quote=True)}</text></svg>')
        return "".join(parts)

    @classmethod
    def render_pinned_releases_section(cls: Any, index: Mapping[str, Any], page_p: Path, root_dir: Path, ctx: Mapping[str, Any]) -> str:
        e = html.escape
        pr: Mapping[str, Any] = (index.get("e2e_timeline") or {}).get("pinned_releases") or index.get("pinned_releases") or {}
        officials: List[Mapping[str, Any]] = list(pr.get("official_releases") or [])
        betas_by_parent: Mapping[str, List[Mapping[str, Any]]] = pr.get("betas_by_parent") or {}
        if not officials and not betas_by_parent:
            return '<section class="card"><h2>Official Pinned Releases</h2><p class="kpi-sub">No pinned releases under <code>data/pins/v*/release.json</code> yet (sentinels excluded from E2E releases).</p></section>'
        rel_rows: List[str] = []; svg_blocks: List[str] = []; beta_blocks: List[str] = []
        for r in officials:
            rid, par_v, ver_raw = str(r.get("release_id") or ""), str(r.get("parent") or ""), str(r.get("go_verdict_report") or "")
            orig_v, reason_v = str(r.get("origin_dag") or "").strip(), str(r.get("change_reason") or "").strip()
            orig_t = f' title="{e(reason_v, quote=True)}"' if reason_v else ""
            orig_b = f' <span class="chip"{orig_t}>origin:{e(orig_v, quote=True)}</span>' if orig_v else ""
            lat_b, ver_p = (' <span class="badge badge-latest">LATEST</span>' if r.get("is_latest") else ""), ((root_dir / ver_raw) if ver_raw else None)
            ver_h = f'<a class="link-pill" href="{e(cls.rel_fs_href(page_p, ver_p), quote=True)}">GO Verdict</a>' if (ver_p is not None and ver_p.is_file()) else (f"<code>{e(ver_raw, quote=True)}</code>" if ver_raw else "-")
            ptr_cells = "".join(cls._render_release_pointer_cell(dk, (r.get("pointers") or {}).get(dk) or {}, page_p, root_dir, ctx) for dk in PIN_DAG_KEYS)
            dr_s = f"{float(r['total_duration_s']):,.1f}s" if r.get("total_duration_s") is not None else "-"
            rs_s = f"{float(r['peak_rss_mb']) / 1024.0:.1f} GB" if r.get("peak_rss_mb") is not None else "-"
            rel_rows.append(f'<tr><td><code>{e(rid, quote=True)}</code> <span class="badge badge-release">RELEASE</span>{lat_b}</td><td>{f"<code>{e(par_v, quote=True)}</code>" if par_v else "-"}</td><td><span class="chip">{e(str(r.get("promotion_mode") or "-"), quote=True)}</span>{orig_b}</td><td><code>{e(str(r.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(r.get("git_commit") or "-"), quote=True)}</code></td><td>{ver_h}</td>{ptr_cells}<td>{e(dr_s, quote=True)} / {e(rs_s, quote=True)}</td></tr>')
            ing = r.get("release_ingestion") or {}
            svg_blocks.append(f'<details class="release-svg-details"><summary>Release {e(rid, quote=True)} Stage Ingestion SVG ({int(ing.get("stages_count") or 0)} stages &middot; {float(ing.get("total_duration_s") or 0.0):,.1f}s)</summary><div class="vsvg-wrap">{cls._render_release_vertical_svg(r, ctx)}</div></details>')
        off_order = [str(r["release_id"]) for r in officials]
        for pkey in [*off_order, *[k for k in sorted(betas_by_parent) if k not in set(off_order)]]:
            if not (blist := list(betas_by_parent.get(pkey) or [])): continue
            b_rows: List[str] = []
            for b in blist:
                bcells = "".join(cls._render_release_pointer_cell(dk, (b.get("pointers") or {}).get(dk) or {}, page_p, root_dir, ctx) for dk in PIN_DAG_KEYS)
                bd_s, br_s = (f"{float(b['total_duration_s']):,.1f}s" if b.get("total_duration_s") is not None else "-"), (f"{float(b['peak_rss_mb']) / 1024.0:.1f} GB" if b.get("peak_rss_mb") is not None else "-")
                b_rows.append(f'<tr><td><code>{e(str(b.get("release_id") or ""), quote=True)}</code> <span class="badge badge-beta">BETA</span> <span class="badge badge-purgeable">PURGEABLE</span></td><td><code>{e(str(b.get("parent") or "-"), quote=True)}</code></td><td><code>{e(str(b.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(b.get("git_commit") or "-"), quote=True)}</code></td>{bcells}<td>{e(bd_s, quote=True)} / {e(br_s, quote=True)}</td></tr>')
            beta_blocks.append(f'<details class="beta-branch"><summary>Beta iterations from {e(pkey, quote=True)} ({len(blist)} betas &mdash; purgeable unless locked)</summary><div class="table-wrap"><table><thead><tr><th>Beta</th><th>Parent</th><th>Build / Git</th><th>overture_raw</th><th>overture</th><th>infra</th><th>iso</th><th>exports</th><th>Duration / RAM</th></tr></thead><tbody>{"".join(b_rows)}</tbody></table></div></details>')
        tbl_h = f'<div class="table-wrap"><table><thead><tr><th>Release</th><th>Parent</th><th>Mode</th><th>Build / Git</th><th>Verdict</th><th>overture_raw</th><th>overture</th><th>infra</th><th>iso</th><th>exports</th><th>Duration / RAM</th></tr></thead><tbody>{"".join(rel_rows)}</tbody></table></div>' if rel_rows else '<p class="kpi-sub">No official RELEASE pins yet; see beta branches below.</p>'
        return f'<section class="card"><h2>Official Pinned Releases ({len(officials)})</h2>{tbl_h}{"".join(svg_blocks)}{"".join(beta_blocks)}</section>'
