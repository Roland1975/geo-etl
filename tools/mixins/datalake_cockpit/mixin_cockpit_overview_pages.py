# tools/mixins/datalake_cockpit/mixin_cockpit_overview_pages.py

import html
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS, OVERTURE_DERIVED_MANIFEST_SPECS

_BADGE_MAP: Dict[str, str] = {"ALIGNED": "badge-aligned", "OK": "badge-ok", "MATCH": "badge-ok", "DRIFTED": "badge-drifted", "STALE_HASH": "badge-warn", "ABSENT/LEGACY": "badge-legacy", "TRIANGLE_DRIFT": "badge-triangle", "INCOMPLETE": "badge-missing", "MISSING": "badge-missing", "MISMATCH": "badge-triangle", "CORRUPT": "badge-triangle"}
_DAG_KIND: Dict[str, str] = {"iso": "iso", "infra": "infra_run", "overture": "ov_run"}
_INFRA_VIEWS: Tuple[str, ...] = ("shared_isochrones", "edges_res11_cache", "macro_edges_res9_cache", "transit_isochrones", "transit_probes_res9_cache", "valhalla_isochrones_pyramid")


class CockpitOverviewPagesMixin:
    """[TOOL-DEVEX-12] Renders the 4 top-level offline HTML overview pages (index, overture, infra, iso)."""

    @classmethod
    def render_index_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e = html.escape
        s, tri, runs = index["summary"], index["triangle"], index["runs"]
        tri_st = str(tri.get("triangle_status") or "UNKNOWN")
        reasons = ", ".join(str(x) for x in (tri.get("drift_reasons") or [])) or "All active OVERTURE v3 and INFRA v3 hashes are aligned."
        coh_c, dag_c = s["coherence_counts"], s["runs_by_dag"]
        ref_h: Mapping[str, Any] = tri.get("active_reference_hashes") or {}
        ref_rows = "".join(f"<tr><td><code>{e(k, quote=True)}</code></td><td><code>{e(str(ref_h.get(k) or 'MISSING'), quote=True)}</code></td></tr>" for k in CANONICAL_9_HASH_KEYS)
        run_rows: List[str] = []
        for r in runs[:30]:
            rid, dgn, cst = str(r["run_id"]), str(r["dag_name"]).lower(), str(r.get("coherence_status") or "UNKNOWN")
            href = cls.detail_page_relpath(_DAG_KIND.get(dgn, "iso"), rid)
            arch_b = ' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""
            dur = f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-"
            run_rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}">'
                f'<td><a href="{e(href, quote=True)}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td>'
                f'<td><span class="chip">{e(dgn.upper(), quote=True)}</span></td><td>{e(str(r.get("ts_utc") or "-"), quote=True)}</td>'
                f'<td>{e(str(r.get("active_toi") or r.get("overture_dataset") or "-"), quote=True)}</td>'
                f'<td><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></td>'
                f'<td><code>{e(str(r.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(r.get("lot_id") or "-"), quote=True)}</code></td>'
                f'<td>{e(str(r.get("traceability_source") or "-"), quote=True)}</td><td>{e(dur, quote=True)}</td></tr>'
            )
        body = "\n".join([
            f'<div class="banner {"banner-ok" if tri_st == "ALIGNED" else "banner-err"}"><div><strong>Triangle Coherence:</strong> <span class="badge {_BADGE_MAP.get(tri_st, "badge-arch")}">{e(tri_st, quote=True)}</span> &mdash; {e(reasons, quote=True)}</div><div class="kpi-sub">Workspace: <code>{e(root_dir.as_posix(), quote=True)}</code></div></div>',
            '<section class="kpi-grid">'
            f'<div class="card"><h3>OVERTURE v3</h3><div class="kpi-val">{e(str(s["overture_active_release"] or "N/A"), quote=True)}</div><div class="kpi-sub">{int(s["overture_datasets_count"])} datasets &middot; {int(s["overture_revisions_count"])} revisions &middot; <a href="overture.html">Open OVERTURE &rarr;</a></div></div>'
            f'<div class="card"><h3>INFRA v3</h3><div class="kpi-val">{e(str(s["infra_cache_layout"] or "N/A"), quote=True)} &middot; {int(s["infra_compiled_tiles"])} tiles</div><div class="kpi-sub">4T: <span class="badge {_BADGE_MAP.get(str(s["infra_complete_4_tables_status"]), "badge-arch")}">{e(str(s["infra_complete_4_tables_status"]), quote=True)}</span> &middot; stale={int(s["stale_hash_total"])} &middot; {int(s["infra_revisions_count"])} revs &middot; <a href="infra.html">Open INFRA &rarr;</a></div></div>'
            f'<div class="card"><h3>Capsules</h3><div class="kpi-val">{int(s["runs_total"])} total</div><div class="kpi-sub">active={int(s["runs_active"])}, archived={int(s["runs_archived"])} &middot; iso={int(dag_c.get("iso", 0))}, infra={int(dag_c.get("infra", 0))}, ov={int(dag_c.get("overture", 0))} &middot; <a href="iso.html">Open ISO &rarr;</a></div></div>'
            f'<div class="card"><h3>9-Key Coherence</h3><div class="kpi-val">{int(coh_c.get("ALIGNED", 0))} ALIGNED</div><div class="kpi-sub">DRIFTED={int(coh_c.get("DRIFTED", 0))} &middot; TRIANGLE={int(coh_c.get("TRIANGLE_DRIFT", 0))} &middot; batches={int(s["batches_count"])} &middot; index={float(s["elapsed_s"]):.3f}s</div></div></section>',
            '<section class="card"><h2>Active Reference 9-Key Hashes</h2><div class="table-wrap"><table><thead><tr><th>Canonical Key</th><th>Active Store Digest</th></tr></thead><tbody>' + ref_rows + "</tbody></table></div></section>",
            '<section class="card filter-section"><h2>Recent Runs (Top 30)</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter recent runs..."><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>DAG</th><th data-sort>Timestamp UTC</th><th data-sort>TOI / Dataset</th><th data-sort>Coherence</th><th data-sort>Build / Lot</th><th data-sort>Trace Source</th><th data-sort>Duration</th></tr></thead><tbody>' + "".join(run_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(out_dir / "index.html", cls.render_page_shell("GEO-ETL Cockpit — Overview", "index", body, depth=0, meta=s))

    @classmethod
    def render_overture_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e = html.escape
        s, ov, rels = index["summary"], index["overture"], index["relations"]
        man_p = root_dir / str(ov.get("manifest_path") or "")
        man_uri = f'<a href="{e(man_p.resolve().as_uri(), quote=True)}"><code>overture_manifest.json</code></a>' if man_p.is_file() else "<code>missing</code>"
        ds_rows: List[str] = []
        for ds in sorted(ov["datasets"].values(), key=lambda x: (not bool(x.get("is_active_release")), str(x.get("key")))):
            dk = str(ds["key"])
            act_b = ' <span class="badge badge-ok">ACTIVE</span>' if ds.get("is_active_release") else ""
            der = ds.get("derived_manifests") or {}
            der_b = " ".join(f'<span class="badge {_BADGE_MAP.get(str((der.get(sk) or {}).get("status") or "MISSING"), "badge-arch")}">{e(sk, quote=True)}:{e(str((der.get(sk) or {}).get("status") or "MISSING"), quote=True)}</span>' for sk, _, _ in OVERTURE_DERIVED_MANIFEST_SPECS)
            n_ir, n_in, n_is = len(rels["ov_to_infra_revisions"].get(dk, [])), len(rels["ov_to_infra_runs"].get(dk, [])), len(rels["ov_to_iso_runs"].get(dk, []))
            ds_rows.append(
                f'<tr><td><a href="{e(cls.detail_page_relpath("ov_ds", dk), quote=True)}"><code>{e(dk, quote=True)}</code></a>{act_b}</td><td>{int(ds.get("total_rows") or 0):,}</td>'
                f'<td><code>{e(str(ds.get("overture_origins_hash") or "-"), quote=True)}</code></td><td><code>{e(str(ds.get("overture_targets_hash") or "-"), quote=True)}</code></td>'
                f"<td>{der_b}</td><td>INFRA revs={n_ir} / runs={n_in} &middot; ISO={n_is}</td></tr>"
            )
        rev_rows = "".join(
            f'<tr><td><code>{e(str(rv.get("revision_id") or "-"), quote=True)}</code></td><td>{e(str(rv.get("active_release") or "-"), quote=True)}</td><td>{e(str(rv.get("schema_version") or "-"), quote=True)}</td>'
            f'<td>{e(str(rv.get("updated_at_utc") or "-"), quote=True)}</td><td><code>{e(str(rv.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(rv.get("lot_id") or "-"), quote=True)}</code></td><td>{len(rv.get("datasets") or {})}</td></tr>'
            for rv in (ov.get("revisions") or [])
        )
        ov_run_rows: List[str] = []
        for r in [x for x in index["runs"] if str(x.get("dag_name")).lower() == "overture"]:
            rid, cst = str(r["run_id"]), str(r.get("coherence_status") or "UNKNOWN")
            arch_b = ' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""
            dur = f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-"
            ov_run_rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}"><td><a href="{e(cls.detail_page_relpath("ov_run", rid), quote=True)}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td>'
                f'<td>{e(str(r.get("ts_utc") or "-"), quote=True)}</td><td>{e(str(r.get("overture_release") or "-"), quote=True)}/{e(str(r.get("overture_dataset") or "-"), quote=True)}</td>'
                f'<td><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></td><td><code>{e(str(r.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(r.get("lot_id") or "-"), quote=True)}</code></td>'
                f'<td>{e(str(r.get("traceability_source") or "-"), quote=True)}</td><td>{e(dur, quote=True)}</td></tr>'
            )
        body = "\n".join([
            '<section class="card"><h2>OVERTURE v3 Store Identity</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Active Release</strong><code>{e(str(ov.get("active_release") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Symlink</strong><code>active -&gt; {e(str(ov.get("symlink_target") or "NONE"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Revision ID</strong><code>{e(str(ov.get("revision_id") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Build / Lot / Git</strong><code>{e(str(ov.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(ov.get("lot_id") or "-"), quote=True)}</code> / <code>{e(str(ov.get("git_commit") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Manifest</strong>{man_uri}</div></div></section>',
            '<section class="card"><h2>Datasets &amp; 6 Derived Manifests</h2><div class="table-wrap"><table><thead><tr><th data-sort>Dataset</th><th data-sort>Total Rows</th><th>Origins Hash</th><th>Targets Hash</th><th>Derived Manifests</th><th>1-N Downstream</th></tr></thead><tbody>' + "".join(ds_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>Revisions (OVERTURE_REV_*)</h2><div class="table-wrap"><table><thead><tr><th data-sort>Revision ID</th><th data-sort>Release</th><th data-sort>Schema</th><th data-sort>Updated UTC</th><th>Build / Lot</th><th data-sort>Datasets</th></tr></thead><tbody>' + rev_rows + "</tbody></table></div></section>",
            '<section class="card filter-section"><h2>OVERTURE Runs</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter OVERTURE runs..."><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>Timestamp UTC</th><th data-sort>Release / Dataset</th><th data-sort>Coherence</th><th data-sort>Build / Lot</th><th data-sort>Trace Source</th><th data-sort>Duration</th></tr></thead><tbody>' + "".join(ov_run_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(out_dir / "overture.html", cls.render_page_shell("GEO-ETL Cockpit — OVERTURE v3", "overture", body, depth=0, meta=s))

    @classmethod
    def render_infra_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e = html.escape
        s, inf, rels = index["summary"], index["infra"], index["relations"]
        im_p = root_dir / str(inf.get("manifest_path") or "")
        im_uri = f'<a href="{e(im_p.resolve().as_uri(), quote=True)}"><code>infra_manifest.json</code></a>' if im_p.is_file() else "<code>missing</code>"
        c4_st, act_rev_id = str(inf.get("complete_4_tables_status") or "UNKNOWN"), str(inf.get("revision_id") or "").strip()
        tbl_rows = "".join(
            f'<tr><td><code>{e(tn, quote=True)}</code></td><td>{e(str(t.get("scope") or "-"), quote=True)}</td><td>{int(t.get("covered") or 0)}/{int(t.get("expected") or 0)}</td><td>{int(t.get("complete") or 0)}</td>'
            f'<td>{int(t.get("partial") or 0)}</td><td>{int(t.get("sentinels") or 0)}</td><td>{int(t.get("stale_hash") or 0)}</td><td>{int(t.get("rows") or 0):,}</td><td>{float(t.get("size_mb") or 0.0):.3f}</td></tr>'
            for tn in _INFRA_VIEWS for t in [inf["tables"].get(tn) or {}]
        )
        hash_rows = "".join(f'<tr><td><code>{e(k, quote=True)}</code></td><td><code>{e(str((inf.get("hashes") or {}).get(k) or "MISSING"), quote=True)}</code></td></tr>' for k in CANONICAL_9_HASH_KEYS)
        revs_all: List[Mapping[str, Any]] = list(inf.get("revisions") or [])
        if act_rev_id and all(str(r.get("revision_id") or "") != act_rev_id for r in revs_all):
            revs_all = [inf, *revs_all]
        rev_rows = "".join(
            f'<tr><td><a href="{e(cls.detail_page_relpath("infra_rev", str(rv["revision_id"])), quote=True)}"><code>{e(str(rv["revision_id"]), quote=True)}</code></a></td><td>{e(str(rv.get("active_gtfs_profile") or "-"), quote=True)}</td>'
            f'<td>{e(str(rv.get("cache_layout") or "-"), quote=True)}</td><td>{e(str(rv.get("overture_release") or "-"), quote=True)}/{e(str(rv.get("overture_dataset") or "-"), quote=True)}</td>'
            f'<td>{int(rv.get("compiled_tiles_count") or 0)}</td><td>{len(rels["infra_rev_to_iso_runs"].get(str(rv["revision_id"]), []))}</td><td>{e(str(rv.get("updated_at_utc") or "-"), quote=True)}</td></tr>'
            for rv in revs_all if str(rv.get("revision_id") or "").strip()
        )
        inf_run_rows: List[str] = []
        for r in [x for x in index["runs"] if str(x.get("dag_name")).lower() == "infra"]:
            rid, cst = str(r["run_id"]), str(r.get("coherence_status") or "UNKNOWN")
            arch_b = ' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""
            dur = f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-"
            inf_run_rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}"><td><a href="{e(cls.detail_page_relpath("infra_run", rid), quote=True)}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td>'
                f'<td>{e(str(r.get("ts_utc") or "-"), quote=True)}</td><td>{e(str(r.get("profile") or "-"), quote=True)}</td>'
                f'<td><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span></td><td><code>{e(str(r.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(r.get("lot_id") or "-"), quote=True)}</code></td>'
                f'<td>{e(str(r.get("traceability_source") or "-"), quote=True)}</td><td>{e(dur, quote=True)}</td></tr>'
            )
        body = "\n".join([
            '<section class="card"><h2>INFRA v3 Store Identity</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Schema / Layout</strong><code>{e(str(inf.get("schema_version") or "-"), quote=True)}</code> / <code>{e(str(inf.get("cache_layout") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Revision ID</strong><code>{e(act_rev_id or "-", quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Profile / Bundle / Drop</strong><code>{e(str(inf.get("active_gtfs_profile") or "-"), quote=True)}</code> &middot; {e(str(inf.get("osm_bundle_id") or "-"), quote=True)} &middot; {e(str(inf.get("drop_date") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Tiles / 4-Table Status / Stale</strong>{int(inf.get("compiled_tiles_count") or 0)}t &middot; <span class="badge {_BADGE_MAP.get(c4_st, "badge-arch")}">{e(c4_st, quote=True)}</span> &middot; stale={int(inf.get("stale_hash_total") or 0)}</div>'
            f'<div class="meta-item"><strong>Manifest</strong>{im_uri}</div></div></section>',
            '<section class="card"><h2>H3 Res 6 Cache Breakdown (6 Views)</h2><div class="table-wrap"><table><thead><tr><th>Table</th><th>Scope</th><th>Covered/Exp</th><th data-sort>Complete</th><th data-sort>Partial</th><th data-sort>Sentinels</th><th data-sort>Stale Hash</th><th data-sort>Rows</th><th data-sort>Size MB</th></tr></thead><tbody>' + tbl_rows + "</tbody></table></div></section>",
            '<section class="card"><h2>Active INFRA 9 Canonical Keys</h2><div class="table-wrap"><table><thead><tr><th>Key</th><th>Digest</th></tr></thead><tbody>' + hash_rows + "</tbody></table></div></section>",
            '<section class="card"><h2>Revisions (REV_*)</h2><div class="table-wrap"><table><thead><tr><th data-sort>Revision ID</th><th data-sort>Profile</th><th data-sort>Layout</th><th data-sort>Overture</th><th data-sort>Tiles</th><th data-sort>ISO Runs</th><th data-sort>Updated UTC</th></tr></thead><tbody>' + rev_rows + "</tbody></table></div></section>",
            '<section class="card filter-section"><h2>INFRA Runs</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Filter INFRA runs..."><label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>Timestamp UTC</th><th data-sort>Profile</th><th data-sort>Coherence</th><th data-sort>Build / Lot</th><th data-sort>Trace Source</th><th data-sort>Duration</th></tr></thead><tbody>' + "".join(inf_run_rows) + "</tbody></table></div></section>",
        ])
        return cls.write_text_atomic(out_dir / "infra.html", cls.render_page_shell("GEO-ETL Cockpit — INFRA v3", "infra", body, depth=0, meta=s))

    @classmethod
    def render_iso_page(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e = html.escape
        s = index["summary"]
        iso_runs = [r for r in index["runs"] if str(r.get("dag_name")).lower() == "iso"]
        arch_c = sum(1 for r in iso_runs if r.get("is_archived"))
        coh_iso = {st: sum(1 for r in iso_runs if str(r.get("coherence_status")) == st) for st in ("ALIGNED", "DRIFTED", "TRIANGLE_DRIFT")}
        opt_coh = "".join(f'<option value="{st}">{st}</option>' for st in ("ALIGNED", "DRIFTED", "TRIANGLE_DRIFT"))
        opt_toi = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted({str(r.get("active_toi") or "") for r in iso_runs if str(r.get("active_toi") or "")}))
        opt_ds = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted({str(r.get("overture_dataset") or "") for r in iso_runs if str(r.get("overture_dataset") or "")}))
        opt_src = "".join(f'<option value="{e(v, quote=True)}">{e(v, quote=True)}</option>' for v in sorted({str(r.get("traceability_source") or "") for r in iso_runs if str(r.get("traceability_source") or "")}))
        rows: List[str] = []
        for r in iso_runs:
            rid, cst, coh = str(r["run_id"]), str(r.get("coherence_status") or "UNKNOWN"), (r.get("coherence") or {})
            m_lbl = f'{int(coh.get("matched_count") or 0)}/{int(coh.get("applicable_count") or 0)}'
            arch_b = ' <span class="badge badge-arch">ARCHIVED</span>' if r.get("is_archived") else ""
            dur = f"{float(r['wall_duration_s']):.1f}s" if r.get("wall_duration_s") is not None else "-"
            rss = f"{float(r['max_rss_mb']):.0f} MB" if r.get("max_rss_mb") is not None else "-"
            toi_v, ds_v, src_v = str(r.get("active_toi") or ""), str(r.get("overture_dataset") or ""), str(r.get("traceability_source") or "")
            rows.append(
                f'<tr data-archived="{"true" if r.get("is_archived") else "false"}" data-coherence="{e(cst, quote=True)}" data-toi="{e(toi_v, quote=True)}" data-dataset="{e(ds_v, quote=True)}" data-source="{e(src_v, quote=True)}">'
                f'<td><a href="{e(cls.detail_page_relpath("iso", rid), quote=True)}"><code>{e(rid, quote=True)}</code></a>{arch_b}</td><td>{e(str(r.get("ts_utc") or "-"), quote=True)}</td>'
                f'<td>{e(toi_v or "-", quote=True)}</td><td>{e(str(r.get("overture_release") or "-"), quote=True)}/{e(ds_v or "-", quote=True)}</td>'
                f'<td><span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span> <span class="kpi-sub">{m_lbl}</span></td>'
                f'<td><code>{e(str(r.get("build_id") or "-"), quote=True)}</code></td><td><code>{e(str(r.get("lot_id") or "-"), quote=True)}</code></td>'
                f'<td>{e(src_v or "-", quote=True)}</td><td>{e(dur, quote=True)}</td><td>{e(rss, quote=True)}</td><td>{int(r.get("res6_tiles_count") or 0)}</td></tr>'
            )
        body = "\n".join([
            f'<section class="kpi-grid"><div class="card"><h3>ISO Capsules</h3><div class="kpi-val">{len(iso_runs)}</div><div class="kpi-sub">active={len(iso_runs) - arch_c} &middot; archived={arch_c}</div></div>'
            f'<div class="card"><h3>ALIGNED</h3><div class="kpi-val">{coh_iso["ALIGNED"]}</div><div class="kpi-sub">9/9 active store match</div></div>'
            f'<div class="card"><h3>DRIFTED</h3><div class="kpi-val">{coh_iso["DRIFTED"]}</div><div class="kpi-sub">stale or partial hashes</div></div>'
            f'<div class="card"><h3>TRIANGLE_DRIFT</h3><div class="kpi-val">{coh_iso["TRIANGLE_DRIFT"]}</div><div class="kpi-sub">OVERTURE &lt;-&gt; INFRA mismatch</div></div></section>',
            '<section class="card filter-section"><h2>ISO Runs Inventory</h2><div class="filter-bar"><input type="search" data-filter-search placeholder="Search run_id, TOI, build, lot...">'
            f'<select data-filter-col="coherence"><option value="">All Coherence</option>{opt_coh}</select><select data-filter-col="toi"><option value="">All TOIs</option>{opt_toi}</select>'
            f'<select data-filter-col="dataset"><option value="">All Datasets</option>{opt_ds}</select><select data-filter-col="source"><option value="">All Trace Sources</option>{opt_src}</select>'
            '<label class="chk"><input type="checkbox" id="toggle-archive" checked> Show archived</label><span class="filter-count" data-filter-count></span></div>'
            '<div class="table-wrap"><table data-filterable><thead><tr><th data-sort>Run ID</th><th data-sort>Timestamp UTC</th><th data-sort>TOI</th><th data-sort>Overture</th><th data-sort>Coherence</th><th data-sort>Build</th><th data-sort>Lot</th><th data-sort>Source</th><th data-sort>Duration</th><th data-sort>Max RSS</th><th data-sort>Res6</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div></section>",
        ])
        _ = root_dir
        return cls.write_text_atomic(out_dir / "iso.html", cls.render_page_shell("GEO-ETL Cockpit — ISO Runs", "iso", body, depth=0, meta=s))
