# tools/mixins/datalake_cockpit/mixin_cockpit_overview_pages.py

import html
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple
from urllib.parse import quote

from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS, OVERTURE_DERIVED_MANIFEST_SPECS

_BADGE_MAP: Dict[str, str] = {"ALIGNED": "badge-aligned", "OK": "badge-ok", "MATCH": "badge-ok", "DRIFTED": "badge-drifted", "STALE_HASH": "badge-warn", "ABSENT/LEGACY": "badge-legacy", "TRIANGLE_DRIFT": "badge-triangle", "INCOMPLETE": "badge-missing", "MISSING": "badge-missing", "MISMATCH": "badge-triangle", "CORRUPT": "badge-triangle"}
_DAG_KIND: Dict[str, str] = {"iso": "iso", "infra": "infra_run", "overture": "ov_run", "exports": "exp_run"}
_DAG_PAGE: Dict[str, str] = {"iso": "iso.html", "infra": "infra.html", "overture": "overture.html", "exports": "e2e.html"}
_INFRA_VIEWS: Tuple[str, ...] = ("shared_isochrones", "edges_res11_cache", "macro_edges_res9_cache", "transit_isochrones", "transit_probes_res9_cache", "valhalla_isochrones_pyramid")


class CockpitOverviewPagesMixin:
    """[TOOL-DEVEX-12] Renders the top-level offline HTML overview pages (index with E2E card, overture, infra, iso)."""

    @classmethod
    def render_index_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e, page_p, ctx = html.escape, out_dir / "index.html", cls.build_link_context(index, root_dir)
        s, tri, runs = index["summary"], index["triangle"], index["runs"]
        tri_st, coh_c, dag_c = str(tri.get("triangle_status") or "UNKNOWN"), s["coherence_counts"], s["runs_by_dag"]
        reasons = ", ".join(str(x) for x in (tri.get("drift_reasons") or [])) or "All active OVERTURE v3 and INFRA v3 hashes are aligned."
        ref_h: Mapping[str, Any] = tri.get("active_reference_hashes") or {}
        ref_rows = "".join(f'<tr><td><code>{e(k, quote=True)}</code></td><td>{cls.render_hash_link(k, str(ref_h.get(k) or ""), page_p, 0, ctx, is_active_col=True)}</td></tr>' for k in CANONICAL_9_HASH_KEYS)
        run_rows: List[str] = []
        for r in runs[:30]:
            rid, dgn, cst = str(r["run_id"]), str(r["dag_name"]).lower(), str(r.get("coherence_status") or "UNKNOWN")
            href, dpage = cls.detail_page_relpath(_DAG_KIND.get(dgn, "iso"), rid), _DAG_PAGE.get(dgn, "iso.html")
            eh, arch_b = e(href, quote=True), (' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else "")
            ts_v, dur = str(r.get("ts_utc") or "-"), (f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-")
            toi_v, ds_v, rel_v = str(r.get("active_toi") or ""), str(r.get("overture_dataset") or ""), str(r.get("overture_release") or "")
            ov_dk = f"{rel_v}/{ds_v}" if (rel_v and ds_v) else ""
            toi_h = cls.render_entity_link("filter", toi_v, page_p, 0, ctx, fallback_page="iso.html", code=False) if toi_v else (cls.render_entity_link("ov_ds", ov_dk, page_p, 0, ctx, fallback_page="overture.html", code=False, label=ds_v) if ov_dk in ctx["idx_ds"] else cls.render_entity_link("filter", ds_v, page_p, 0, ctx, fallback_page=dpage, code=False))
            src_v, rep_p = str(r.get("traceability_source") or ""), (root_dir / str(r["report_path"])) if r.get("report_path") else None
            src_h = cls.render_entity_link("file", src_v, page_p, 0, ctx, fallback_path=rep_p, code=False, label=src_v) if (rep_p and rep_p.is_file() and src_v) else cls.render_entity_link("filter", src_v, page_p, 0, ctx, fallback_page=dpage, code=False)
            run_rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}"><td><a href="{eh}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td>'
                f'<td><a href="{dpage}"><span class="chip">{e(dgn.upper(), quote=True)}</span></a></td><td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(ts_v, quote=True)}</a>" if ts_v != "-" else "-"}</td><td>{toi_h}</td>'
                f'<td><a href="{eh}"><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></a></td>'
                f'<td>{cls.render_entity_link("trace", str(r.get("build_id") or ""), page_p, 0, ctx, fallback_page=dpage)} / {cls.render_entity_link("trace", str(r.get("lot_id") or ""), page_p, 0, ctx, fallback_page=dpage)}</td>'
                f'<td>{src_h}</td><td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(dur, quote=True)}</a>" if dur != "-" else "-"}</td></tr>'
            )
        body = "\n".join([
            f'<div class="banner {"banner-ok" if tri_st == "ALIGNED" else "banner-err"}"><div><strong>Triangle Coherence:</strong> <span class="badge {_BADGE_MAP.get(tri_st, "badge-arch")}">{e(tri_st, quote=True)}</span> &mdash; {e(reasons, quote=True)}</div><div class="kpi-sub">Workspace: <code>{e(root_dir.as_posix(), quote=True)}</code></div></div>',
            '<section class="kpi-grid">'
            f'<div class="card"><h3>OVERTURE v3</h3><div class="kpi-val">{e(str(s["overture_active_release"] or "N/A"), quote=True)}</div><div class="kpi-sub">{int(s["overture_datasets_count"])} datasets &middot; {int(s["overture_revisions_count"])} revisions &middot; <a href="overture.html">Open OVERTURE &rarr;</a></div></div>'
            f'<div class="card"><h3>INFRA v3</h3><div class="kpi-val">{e(str(s["infra_cache_layout"] or "N/A"), quote=True)} &middot; {int(s["infra_compiled_tiles"])} tiles</div><div class="kpi-sub">4T: <span class="badge {_BADGE_MAP.get(str(s["infra_complete_4_tables_status"]), "badge-arch")}">{e(str(s["infra_complete_4_tables_status"]), quote=True)}</span> &middot; stale={int(s["stale_hash_total"])} &middot; {int(s["infra_revisions_count"])} revs &middot; <a href="infra.html">Open INFRA &rarr;</a></div></div>'
            f'<div class="card"><h3>Capsules</h3><div class="kpi-val">{int(s["runs_total"])} total</div><div class="kpi-sub">active={int(s["runs_active"])}, archived={int(s["runs_archived"])} &middot; iso={int(dag_c.get("iso", 0))}, infra={int(dag_c.get("infra", 0))}, ov={int(dag_c.get("overture", 0))}, exp={int(dag_c.get("exports", 0))} &middot; <a href="iso.html">Open ISO &rarr;</a></div></div>'
            f'<div class="card"><h3>9-Key Coherence</h3><div class="kpi-val"><a href="iso.html?q=ALIGNED">{int(coh_c.get("ALIGNED", 0))} ALIGNED</a></div><div class="kpi-sub"><a href="iso.html?q=DRIFTED">DRIFTED={int(coh_c.get("DRIFTED", 0))}</a> &middot; <a href="iso.html?q=TRIANGLE_DRIFT">TRIANGLE={int(coh_c.get("TRIANGLE_DRIFT", 0))}</a> &middot; batches={int(s["batches_count"])} &middot; index={float(s["elapsed_s"]):.3f}s</div></div></section>',
            cls.render_index_e2e_card(index),
            '<section class="card"><h2>Active Reference 9-Key Hashes</h2><div class="table-wrap"><table><thead><tr><th>Canonical Key</th><th>Active Store Digest</th></tr></thead><tbody>' + ref_rows + "</tbody></table></div></section>",
            '<section class="card filter-section"><h2>Recent Runs (Top 30)</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter recent runs..."><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>DAG</th><th data-sort>Timestamp UTC</th><th data-sort>TOI / Dataset</th><th data-sort>Coherence</th><th data-sort>Build / Lot</th><th data-sort>Trace Source</th><th data-sort>Duration</th></tr></thead><tbody>' + "".join(run_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell("GEO-ETL Cockpit — Overview", "index", body, depth=0, meta=s))

    @classmethod
    def render_overture_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e, page_p, ctx = html.escape, out_dir / "overture.html", cls.build_link_context(index, root_dir)
        s, ov, rels, man_p = index["summary"], index["overture"], index["relations"], ctx["ov_manifest_p"]
        man_lnk = cls.render_entity_link("file", "overture_manifest.json", page_p, 0, ctx, fallback_path=man_p) if man_p.is_file() else "<code>missing</code>"
        sym_t, sym_d = str(ov.get("symlink_target") or ""), man_p.parent.parent / "active"
        sym_lnk = cls.render_entity_link("file", sym_t, page_p, 0, ctx, fallback_path=sym_d, label=f"active -> {sym_t}") if (sym_t and sym_d.exists()) else "<code>active -&gt; NONE</code>"
        ov_rev_id = str(ov.get("revision_id") or "")
        ov_rev_p = man_p.parent / "revisions" / f"{ov_rev_id}.json"
        ov_rev_lnk = cls.render_entity_link("file", ov_rev_id, page_p, 0, ctx, fallback_path=ov_rev_p if ov_rev_p.is_file() else (man_p if man_p.is_file() else None)) if ov_rev_id else "<code>-</code>"
        ds_rows: List[str] = []
        for ds in sorted(ov["datasets"].values(), key=lambda x: (not bool(x.get("is_active_release")), str(x.get("key")))):
            dk, ds_name, ds_href, act_b, der = str(ds["key"]), str(ds.get("dataset") or ""), cls.detail_page_relpath("ov_ds", str(ds["key"])), (' <span class="badge badge-ok">ACTIVE</span>' if ds.get("is_active_release") else ""), (ds.get("derived_manifests") or {})
            der_b = " ".join(f'<a href="{e(cls.rel_fs_href(page_p, mp) if (dm.get("path") and mp.is_file()) else ds_href, quote=True)}"><span class="badge {_BADGE_MAP.get(str(dm.get("status") or "MISSING"), "badge-arch")}">{e(sk, quote=True)}:{e(str(dm.get("status") or "MISSING"), quote=True)}</span></a>' for sk, _, _ in OVERTURE_DERIVED_MANIFEST_SPECS for dm in [der.get(sk) or {}] for mp in [root_dir / str(dm.get("path") or "") if dm.get("path") else Path("")])
            oh_v, th_v = str(ds.get("overture_origins_hash") or ""), str(ds.get("overture_targets_hash") or "")
            o_mp = root_dir / str((der.get("origins") or {}).get("path") or "") if (der.get("origins") or {}).get("path") else Path("")
            r_mp = root_dir / str((der.get("routing") or {}).get("path") or "") if (der.get("routing") or {}).get("path") else Path("")
            oh_h = f'<a href="{e(cls.rel_fs_href(page_p, o_mp) if o_mp.is_file() else (cls.rel_fs_href(page_p, r_mp) if r_mp.is_file() else ds_href), quote=True)}"><code>{e(oh_v, quote=True)}</code></a>' if oh_v else "<code>-</code>"
            th_h = f'<a href="{e(cls.rel_fs_href(page_p, r_mp) if r_mp.is_file() else ds_href, quote=True)}"><code>{e(th_v, quote=True)}</code></a>' if th_v else "<code>-</code>"
            n_ir, n_in, n_is, q_ds = len(rels["ov_to_infra_revisions"].get(dk, [])), len(rels["ov_to_infra_runs"].get(dk, [])), len(rels["ov_to_iso_runs"].get(dk, [])), quote(ds_name or dk, safe="")
            ds_rows.append(f'<tr><td><a href="{e(ds_href, quote=True)}"><code>{e(dk, quote=True)}</code></a>{act_b}</td><td><a href="{e(ds_href, quote=True)}">{int(ds.get("total_rows") or 0):,}</a></td><td>{oh_h}</td><td>{th_h}</td><td>{der_b}</td><td><a href="infra.html?q={q_ds}">INFRA revs={n_ir} / runs={n_in}</a> &middot; <a href="iso.html?q={q_ds}">ISO={n_is}</a></td></tr>')
        rev_rows = [
            f'<tr><td>{cls.render_entity_link("file", rvid, page_p, 0, ctx, fallback_path=rv_fp) if rvid else "<code>-</code>"}</td><td>{cls.render_entity_link("filter", rrel, page_p, 0, ctx, fallback_page="overture.html", code=False)}</td>'
            f'<td>{cls.render_entity_link("file", str(rv.get("schema_version") or ""), page_p, 0, ctx, fallback_path=rv_fp, code=False)}</td><td>{cls.render_entity_link("file", str(rv.get("updated_at_utc") or ""), page_p, 0, ctx, fallback_path=rv_fp, code=False)}</td>'
            f'<td>{cls.render_entity_link("trace", str(rv.get("build_id") or ""), page_p, 0, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(rv.get("lot_id") or ""), page_p, 0, ctx, fallback_page="overture.html")}</td>'
            f'<td>{cls.render_entity_link("filter", rrel, page_p, 0, ctx, fallback_page="overture.html", code=False, label=str(len(rv.get("datasets") or {}))) if rrel else len(rv.get("datasets") or {})}</td></tr>'
            for rv in (ov.get("revisions") or []) for rvid, rrel in [(str(rv.get("revision_id") or ""), str(rv.get("active_release") or ""))]
            for rv_fp in [((man_p.parent / "revisions" / f"{rvid}.json") if (man_p.parent / "revisions" / f"{rvid}.json").is_file() else None)]
        ]
        ov_run_rows: List[str] = []
        for r in [x for x in index["runs"] if str(x.get("dag_name")).lower() == "overture"]:
            rid, cst, eh = str(r["run_id"]), str(r.get("coherence_status") or "UNKNOWN"), e(cls.detail_page_relpath("ov_run", str(r["run_id"])), quote=True)
            arch_b, ts_v, dur = (' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""), str(r.get("ts_utc") or "-"), (f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-")
            rel_v, ds_v = str(r.get("overture_release") or ""), str(r.get("overture_dataset") or "")
            ov_dk, src_v, rep_p = (f"{rel_v}/{ds_v}" if (rel_v and ds_v) else ""), str(r.get("traceability_source") or ""), ((root_dir / str(r["report_path"])) if r.get("report_path") else None)
            src_h = cls.render_entity_link("file", src_v, page_p, 0, ctx, fallback_path=rep_p, code=False, label=src_v) if (rep_p and rep_p.is_file() and src_v) else cls.render_entity_link("filter", src_v, page_p, 0, ctx, fallback_page="overture.html", code=False)
            ov_run_rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}"><td><a href="{eh}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td>'
                f'<td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(ts_v, quote=True)}</a>" if ts_v != "-" else "-"}</td>'
                f'<td>{cls.render_entity_link("filter", rel_v, page_p, 0, ctx, fallback_page="overture.html", code=False)}/{cls.render_entity_link("ov_ds", ov_dk, page_p, 0, ctx, fallback_page="overture.html", code=False, label=ds_v or "-")}</td>'
                f'<td><a href="{eh}"><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></a></td>'
                f'<td>{cls.render_entity_link("trace", str(r.get("build_id") or ""), page_p, 0, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(r.get("lot_id") or ""), page_p, 0, ctx, fallback_page="overture.html")}</td>'
                f'<td>{src_h}</td><td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(dur, quote=True)}</a>" if dur != "-" else "-"}</td></tr>'
            )
        body = "\n".join([
            '<section class="card"><h2>OVERTURE v3 Store Identity</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Active Release</strong>{cls.render_entity_link("filter", str(ov.get("active_release") or ""), page_p, 0, ctx, fallback_page="overture.html")}</div>'
            f'<div class="meta-item"><strong>Symlink</strong>{sym_lnk}</div><div class="meta-item"><strong>Revision ID</strong>{ov_rev_lnk}</div>'
            f'<div class="meta-item"><strong>Build / Lot / Git</strong>{cls.render_entity_link("trace", str(ov.get("build_id") or ""), page_p, 0, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(ov.get("lot_id") or ""), page_p, 0, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(ov.get("git_commit") or ""), page_p, 0, ctx, fallback_page="overture.html")}</div>'
            f'<div class="meta-item"><strong>Manifest</strong>{man_lnk}</div></div></section>',
            '<section class="card"><h2>Datasets &amp; 6 Derived Manifests</h2><div class="table-wrap"><table><thead><tr><th data-sort>Dataset</th><th data-sort>Total Rows</th><th>Origins Hash</th><th>Targets Hash</th><th>Derived Manifests</th><th>1-N Downstream</th></tr></thead><tbody>' + "".join(ds_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>Revisions (OVERTURE_REV_*)</h2><div class="table-wrap"><table><thead><tr><th data-sort>Revision ID</th><th data-sort>Release</th><th data-sort>Schema</th><th data-sort>Updated UTC</th><th>Build / Lot</th><th data-sort>Datasets</th></tr></thead><tbody>' + "".join(rev_rows) + "</tbody></table></div></section>",
            '<section class="card filter-section"><h2>OVERTURE Runs</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter OVERTURE runs..."><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>Timestamp UTC</th><th data-sort>Release / Dataset</th><th data-sort>Coherence</th><th data-sort>Build / Lot</th><th data-sort>Trace Source</th><th data-sort>Duration</th></tr></thead><tbody>' + "".join(ov_run_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell("GEO-ETL Cockpit — OVERTURE v3", "overture", body, depth=0, meta=s))

    @classmethod
    def render_infra_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e, page_p, ctx = html.escape, out_dir / "infra.html", cls.build_link_context(index, root_dir)
        s, inf, rels, im_p = index["summary"], index["infra"], index["relations"], ctx["infra_manifest_p"]
        im_lnk = cls.render_entity_link("file", "infra_manifest.json", page_p, 0, ctx, fallback_path=im_p) if im_p.is_file() else "<code>missing</code>"
        c4_st, act_rev_id, tbl_dirs = str(inf.get("complete_4_tables_status") or "UNKNOWN"), str(inf.get("revision_id") or "").strip(), ctx["infra_table_dirs"]
        tbl_rows = "".join(
            f'<tr><td>{cls.render_entity_link("file", tn, page_p, 0, ctx, fallback_path=tbl_dirs[tn]) if (tn in tbl_dirs and tbl_dirs[tn].is_dir()) else cls.render_entity_link("infra_rev", act_rev_id, page_p, 0, ctx, label=tn)}</td>'
            f'<td>{e(str(t.get("scope") or "-"), quote=True)}</td><td>{int(t.get("covered") or 0)}/{int(t.get("expected") or 0)}</td><td>{int(t.get("complete") or 0)}</td><td>{int(t.get("partial") or 0)}</td><td>{int(t.get("sentinels") or 0)}</td><td>{int(t.get("stale_hash") or 0)}</td><td>{int(t.get("rows") or 0):,}</td><td>{float(t.get("size_mb") or 0.0):.3f}</td></tr>'
            for tn in _INFRA_VIEWS for t in [inf["tables"].get(tn) or {}]
        )
        hash_rows = "".join(f'<tr><td><code>{e(k, quote=True)}</code></td><td>{cls.render_hash_link(k, str((inf.get("hashes") or {}).get(k) or ""), page_p, 0, ctx, is_active_col=True)}</td></tr>' for k in CANONICAL_9_HASH_KEYS)
        revs_all: List[Mapping[str, Any]] = ([inf] if (act_rev_id and all(str(r.get("revision_id") or "") != act_rev_id for r in (inf.get("revisions") or []))) else []) + list(inf.get("revisions") or [])
        rev_rows = [
            f'<tr><td><a href="{rh}"><code>{e(rvid, quote=True)}</code></a></td><td>{cls.render_entity_link("filter", str(rv.get("active_gtfs_profile") or ""), page_p, 0, ctx, fallback_page="infra.html", code=False)}</td>'
            f'<td><a href="{rh}">{e(str(rv.get("cache_layout") or "-"), quote=True)}</a></td><td>{cls.render_entity_link("filter", ov_rel, page_p, 0, ctx, fallback_page="overture.html", code=False)}/{cls.render_entity_link("ov_ds", ov_dk, page_p, 0, ctx, fallback_page="overture.html", code=False, label=ov_ds or "-")}</td>'
            f'<td><a href="{rh}">{int(rv.get("compiled_tiles_count") or 0)}</a></td><td>{cls.render_entity_link("filter", ov_ds, page_p, 0, ctx, fallback_page="iso.html", code=False, label=str(n_iso)) if ov_ds else f"<a href={chr(34)}{rh}{chr(34)}>{n_iso}</a>"}</td><td><a href="{rh}">{e(str(rv.get("updated_at_utc") or "-"), quote=True)}</a></td></tr>'
            for rv in revs_all if (rvid := str(rv.get("revision_id") or "").strip())
            for rh, ov_rel, ov_ds, n_iso in [(e(cls.detail_page_relpath("infra_rev", rvid), quote=True), str(rv.get("overture_release") or ""), str(rv.get("overture_dataset") or ""), len(rels["infra_rev_to_iso_runs"].get(rvid, [])))]
            for ov_dk in [f"{ov_rel}/{ov_ds}" if (ov_rel and ov_ds) else ""]
        ]
        inf_run_rows: List[str] = []
        for r in [x for x in index["runs"] if str(x.get("dag_name")).lower() == "infra"]:
            rid, cst, eh = str(r["run_id"]), str(r.get("coherence_status") or "UNKNOWN"), e(cls.detail_page_relpath("infra_run", str(r["run_id"])), quote=True)
            arch_b, ts_v, dur = (' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""), str(r.get("ts_utc") or "-"), (f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-")
            ov_rel, ov_ds = str(r.get("overture_release") or ""), str(r.get("overture_dataset") or "")
            ov_dk, src_v, rep_p = (f"{ov_rel}/{ov_ds}" if (ov_rel and ov_ds) else ""), str(r.get("traceability_source") or ""), ((root_dir / str(r["report_path"])) if r.get("report_path") else None)
            src_h = cls.render_entity_link("file", src_v, page_p, 0, ctx, fallback_path=rep_p, code=False, label=src_v) if (rep_p and rep_p.is_file() and src_v) else cls.render_entity_link("filter", src_v, page_p, 0, ctx, fallback_page="infra.html", code=False)
            inf_run_rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}"><td><a href="{eh}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td>'
                f'<td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(ts_v, quote=True)}</a>" if ts_v != "-" else "-"}</td><td>{cls.render_entity_link("filter", str(r.get("profile") or ""), page_p, 0, ctx, fallback_page="infra.html", code=False)}</td>'
                f'<td>{cls.render_entity_link("ov_ds", ov_dk, page_p, 0, ctx, fallback_page="overture.html", code=False, label=ov_ds or "-")}</td>'
                f'<td><a href="{eh}"><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></a></td>'
                f'<td>{cls.render_entity_link("trace", str(r.get("build_id") or ""), page_p, 0, ctx, fallback_page="infra.html")} / {cls.render_entity_link("trace", str(r.get("lot_id") or ""), page_p, 0, ctx, fallback_page="infra.html")}</td>'
                f'<td>{src_h}</td><td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(dur, quote=True)}</a>" if dur != "-" else "-"}</td></tr>'
            )
        body = "\n".join([
            '<section class="card"><h2>INFRA v3 Store Identity</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Schema / Layout</strong><code>{e(str(inf.get("schema_version") or "-"), quote=True)}</code> / <code>{e(str(inf.get("cache_layout") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Revision ID</strong>{cls.render_entity_link("infra_rev", act_rev_id, page_p, 0, ctx, fallback_page="infra.html")}</div>'
            f'<div class="meta-item"><strong>Profile / Bundle / Drop</strong>{cls.render_entity_link("filter", str(inf.get("active_gtfs_profile") or ""), page_p, 0, ctx, fallback_page="infra.html")} &middot; {cls.render_entity_link("filter", str(inf.get("osm_bundle_id") or ""), page_p, 0, ctx, fallback_page="infra.html", code=False)} &middot; {cls.render_entity_link("filter", str(inf.get("drop_date") or ""), page_p, 0, ctx, fallback_page="infra.html", code=False)}</div>'
            f'<div class="meta-item"><strong>Tiles / 4-Table Status / Stale</strong>{int(inf.get("compiled_tiles_count") or 0)}t &middot; <span class="badge {_BADGE_MAP.get(c4_st, "badge-arch")}">{e(c4_st, quote=True)}</span> &middot; stale={int(inf.get("stale_hash_total") or 0)}</div>'
            f'<div class="meta-item"><strong>Manifest</strong>{im_lnk}</div></div></section>',
            '<section class="card"><h2>H3 Res 6 Cache Breakdown (6 Views)</h2><div class="table-wrap"><table><thead><tr><th>Table</th><th>Scope</th><th>Covered/Exp</th><th data-sort>Complete</th><th data-sort>Partial</th><th data-sort>Sentinels</th><th data-sort>Stale Hash</th><th data-sort>Rows</th><th data-sort>Size MB</th></tr></thead><tbody>' + tbl_rows + "</tbody></table></div></section>",
            '<section class="card"><h2>Active INFRA 9 Canonical Keys</h2><div class="table-wrap"><table><thead><tr><th>Key</th><th>Digest</th></tr></thead><tbody>' + hash_rows + "</tbody></table></div></section>",
            '<section class="card"><h2>Revisions (REV_*)</h2><div class="table-wrap"><table><thead><tr><th data-sort>Revision ID</th><th data-sort>Profile</th><th data-sort>Layout</th><th data-sort>Overture</th><th data-sort>Tiles</th><th data-sort>ISO Runs</th><th data-sort>Updated UTC</th></tr></thead><tbody>' + "".join(rev_rows) + "</tbody></table></div></section>",
            '<section class="card filter-section"><h2>INFRA Runs</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter INFRA runs..."><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>Timestamp UTC</th><th data-sort>Profile</th><th data-sort>Overture</th><th data-sort>Coherence</th><th data-sort>Build / Lot</th><th data-sort>Trace Source</th><th data-sort>Duration</th></tr></thead><tbody>' + "".join(inf_run_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell("GEO-ETL Cockpit — INFRA v3", "infra", body, depth=0, meta=s))

    @classmethod
    def render_iso_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e, page_p, ctx = html.escape, out_dir / "iso.html", cls.build_link_context(index, root_dir)
        s, rels = index["summary"], index["relations"]
        iso_runs = [r for r in index["runs"] if str(r.get("dag_name")).lower() == "iso"]
        arch_c, coh_iso = sum(1 for r in iso_runs if r.get("is_archived")), {st: sum(1 for r in iso_runs if str(r.get("coherence_status")) == st) for st in ("ALIGNED", "DRIFTED", "TRIANGLE_DRIFT")}
        opt_coh = "".join(f'<option value="{st}">{st}</option>' for st in ("ALIGNED", "DRIFTED", "TRIANGLE_DRIFT"))
        opt_toi = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted({str(r.get("active_toi") or "") for r in iso_runs if str(r.get("active_toi") or "")}))
        opt_ds = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted({str(r.get("overture_dataset") or "") for r in iso_runs if str(r.get("overture_dataset") or "")}))
        opt_src = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted({str(r.get("traceability_source") or "") for r in iso_runs if str(r.get("traceability_source") or "")}))
        rows: List[str] = []
        for r in iso_runs:
            rid, cst, coh = str(r["run_id"]), str(r.get("coherence_status") or "UNKNOWN"), (r.get("coherence") or {})
            eh, m_lbl = e(cls.detail_page_relpath("iso", rid), quote=True), f'{int(coh.get("matched_count") or 0)}/{int(coh.get("applicable_count") or 0)}'
            arch_b, ts_v = (' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""), str(r.get("ts_utc") or "-")
            dur, rss = (f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-"), (f"{float(r['max_rss_mb']):.0f} MB" if r.get("max_rss_mb") is not None else "-")
            toi_v, rel_v, ds_v, src_v = str(r.get("active_toi") or ""), str(r.get("overture_release") or ""), str(r.get("overture_dataset") or ""), str(r.get("traceability_source") or "")
            ov_dk, up = (f"{rel_v}/{ds_v}" if (rel_v and ds_v) else ""), (rels["iso_run_to_upstream"].get(rid) or {})
            u_revs, u_runs = list(up.get("infra_revision_ids") or []), list(up.get("infra_run_ids") or [])
            inf_parts = ([cls.render_entity_link("infra_rev", u_revs[0], page_p, 0, ctx, fallback_page="infra.html")] if u_revs else []) + ([cls.render_entity_link("infra_run", u_runs[0], page_p, 0, ctx, fallback_page="infra.html")] if u_runs else [])
            rep_p = (root_dir / str(r["report_path"])) if r.get("report_path") else None
            src_h = cls.render_entity_link("file", src_v, page_p, 0, ctx, fallback_path=rep_p, code=False, label=src_v) if (rep_p and rep_p.is_file() and src_v) else cls.render_entity_link("filter", src_v, page_p, 0, ctx, fallback_page="iso.html", code=False)
            rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}" data-coherence="{e(cst, quote=True)}" data-toi="{e(toi_v, quote=True)}" data-dataset="{e(ds_v, quote=True)}" data-source="{e(src_v, quote=True)}">'
                f'<td><a href="{eh}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td><td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(ts_v, quote=True)}</a>" if ts_v != "-" else "-"}</td>'
                f'<td>{cls.render_entity_link("filter", toi_v, page_p, 0, ctx, fallback_page="iso.html", code=False)}</td>'
                f'<td>{cls.render_entity_link("filter", rel_v, page_p, 0, ctx, fallback_page="overture.html", code=False)}/{cls.render_entity_link("ov_ds", ov_dk, page_p, 0, ctx, fallback_page="overture.html", code=False, label=ds_v or "-")}</td>'
                f'<td>{" / ".join(inf_parts) if inf_parts else "-"}</td><td><a href="{eh}"><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></a> <span class="kpi-sub">{m_lbl}</span></td>'
                f'<td>{cls.render_entity_link("trace", str(r.get("build_id") or ""), page_p, 0, ctx, fallback_page="iso.html")}</td>'
                f'<td>{cls.render_entity_link("filter", str(r.get("lot_id") or ""), page_p, 0, ctx, fallback_page="iso.html")}</td><td>{src_h}</td>'
                f'<td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(dur, quote=True)}</a>" if dur != "-" else "-"}</td><td>{f"<a href={chr(34)}{eh}{chr(34)}>{e(rss, quote=True)}</a>" if rss != "-" else "-"}</td><td><a href="{eh}">{int(r.get("res6_tiles_count") or 0)}</a></td></tr>'
            )
        body = "\n".join([
            f'<section class="kpi-grid"><div class="card"><h3>ISO Capsules</h3><div class="kpi-val">{len(iso_runs)}</div><div class="kpi-sub">active={len(iso_runs) - arch_c} &middot; archived={arch_c}</div></div>'
            f'<div class="card"><h3><a href="iso.html?q=ALIGNED">ALIGNED</a></h3><div class="kpi-val"><a href="iso.html?q=ALIGNED">{coh_iso["ALIGNED"]}</a></div><div class="kpi-sub">9/9 active store match</div></div>'
            f'<div class="card"><h3><a href="iso.html?q=DRIFTED">DRIFTED</a></h3><div class="kpi-val"><a href="iso.html?q=DRIFTED">{coh_iso["DRIFTED"]}</a></div><div class="kpi-sub">stale or partial hashes</div></div>'
            f'<div class="card"><h3><a href="iso.html?q=TRIANGLE_DRIFT">TRIANGLE_DRIFT</a></h3><div class="kpi-val"><a href="iso.html?q=TRIANGLE_DRIFT">{coh_iso["TRIANGLE_DRIFT"]}</a></div><div class="kpi-sub">OVERTURE &lt;-&gt; INFRA mismatch</div></div></section>',
            '<section class="card filter-section"><h2>ISO Runs Inventory</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Search run_id, TOI, build, lot...">'
            f'<select data-filter-col="coherence"><option value="">All Coherence</option>{opt_coh}</select><select data-filter-col="toi"><option value="">All TOIs</option>{opt_toi}</select>'
            f'<select data-filter-col="dataset"><option value="">All Datasets</option>{opt_ds}</select><select data-filter-col="source"><option value="">All Trace Sources</option>{opt_src}</select>'
            '<label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>Timestamp UTC</th><th data-sort>TOI</th><th data-sort>Overture</th><th data-sort>INFRA</th><th data-sort>Coherence</th><th data-sort>Build</th><th data-sort>Lot</th><th data-sort>Source</th><th data-sort>Duration</th><th data-sort>Max RSS</th><th data-sort>Res6</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell("GEO-ETL Cockpit — ISO Runs", "iso", body, depth=0, meta=s))
