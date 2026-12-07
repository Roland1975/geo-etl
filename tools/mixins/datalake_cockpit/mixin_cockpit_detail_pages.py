# tools/mixins/datalake_cockpit/mixin_cockpit_detail_pages.py

import html
from pathlib import Path
from typing import Any, Dict, List, Mapping, Set, Tuple

from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS, OVERTURE_DERIVED_MANIFEST_SPECS

_BADGE_MAP: Dict[str, str] = {"ALIGNED": "badge-aligned", "OK": "badge-ok", "MATCH": "badge-ok", "DRIFTED": "badge-drifted", "STALE_HASH": "badge-warn", "ABSENT/LEGACY": "badge-legacy", "TRIANGLE_DRIFT": "badge-triangle", "INCOMPLETE": "badge-missing", "MISSING": "badge-missing", "MISMATCH": "badge-triangle", "N/A": "badge-arch"}
_DAG_KIND: Dict[str, str] = {"iso": "iso", "infra": "infra_run", "overture": "ov_run"}
_INFRA_VIEWS: Tuple[str, ...] = ("shared_isochrones", "edges_res11_cache", "macro_edges_res9_cache", "transit_isochrones", "transit_probes_res9_cache", "valhalla_isochrones_pyramid")


class CockpitDetailPagesMixin:
    """[TOOL-DEVEX-12] Renders offline HTML detail pages (ov_ds, infra_rev, ov_run, infra_run, iso & snapshots)."""

    @classmethod
    def _render_overture_dataset_detail(cls: Any, ds_rec: Mapping[str, Any], index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e = html.escape
        dk, rel, ds_name = str(ds_rec["key"]), str(ds_rec.get("release") or ""), str(ds_rec.get("dataset") or "")
        rels = index["relations"]
        idx_runs: Set[str] = {str(r["run_id"]) for r in index["runs"]}
        idx_revs: Set[str] = {str(r.get("revision_id") or "") for r in (index["infra"].get("revisions") or []) if r.get("revision_id")}
        if str(index["infra"].get("revision_id") or "").strip(): idx_revs.add(str(index["infra"]["revision_id"]).strip())
        der: Mapping[str, Any] = ds_rec.get("derived_manifests") or {}
        der_rows: List[str] = []
        ds_dir: Path = (root_dir / str(index["overture"].get("manifest_path") or "data/in/overture/manifests/overture_manifest.json")).parent.parent / rel / ds_name
        for skey, _, _ in OVERTURE_DERIVED_MANIFEST_SPECS:
            dm: Mapping[str, Any] = der.get(skey) or {}
            dst = str(dm.get("status") or "MISSING")
            mp = root_dir / str(dm.get("path") or "") if dm.get("path") else Path("")
            if skey == "divisions" and dm.get("path") and len(mp.parents) >= 3: ds_dir = mp.parents[2]
            uri_h = f'<a href="{e(mp.resolve().as_uri(), quote=True)}"><code>{e(mp.name, quote=True)}</code></a>' if (dm.get("path") and mp.is_file()) else "-"
            der_rows.append(
                f'<tr><td><code>{e(skey, quote=True)}</code></td><td><span class="badge {_BADGE_MAP.get(dst, "badge-arch")}">{e(dst, quote=True)}</span></td>'
                f'<td>{int(dm.get("artifacts_count") or 0)}</td><td>{int(dm.get("total_rows") or 0):,}</td><td>{float(dm.get("total_size_mb") or 0.0):.3f}</td>'
                f'<td>{int(dm.get("derived_csvs_count") or 0)}</td><td>{uri_h}</td></tr>'
            )
        flinks: List[str] = []
        if ds_dir.is_dir(): flinks.append(f'<a class="link-pill" href="{e(ds_dir.resolve().as_uri(), quote=True)}">Dataset Dir</a>')
        if (dm_p := ds_dir / "dataset_manifest.json").is_file(): flinks.append(f'<a class="link-pill" href="{e(dm_p.resolve().as_uri(), quote=True)}">dataset_manifest.json</a>')
        rel_blocks: List[str] = []
        for title_r, kind_r, items_r, valid_s in (("OVERTURE Runs", "ov_run", rels["ov_to_overture_runs"].get(dk, []), idx_runs), ("INFRA Revisions", "infra_rev", rels["ov_to_infra_revisions"].get(dk, []), idx_revs), ("INFRA Runs", "infra_run", rels["ov_to_infra_runs"].get(dk, []), idx_runs), ("ISO Runs", "iso", rels["ov_to_iso_runs"].get(dk, []), idx_runs)):
            pills = "".join(f'<a class="link-pill" href="{e(cls.detail_page_relpath(kind_r, x).split("/", 1)[1], quote=True)}">{e(x, quote=True)}</a>' if x in valid_s else f'<span class="chip">{e(x, quote=True)}</span>' for x in items_r) or '<span class="kpi-sub">None</span>'
            rel_blocks.append(f'<div><strong>{title_r} ({len(items_r)})</strong><div class="link-list">{pills}</div></div>')
        act_b = ' <span class="badge badge-ok">ACTIVE</span>' if ds_rec.get("is_active_release") else ""
        body = "\n".join([
            f'<section class="card"><h2>OVERTURE Dataset: <code>{e(dk, quote=True)}</code>{act_b}</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Release / Dataset</strong>{e(rel, quote=True)} / {e(ds_name, quote=True)}</div>'
            f'<div class="meta-item"><strong>Schema / Diff</strong><code>{e(str(ds_rec.get("schema_version") or "-"), quote=True)}</code> / {e(str(ds_rec.get("diff_severity") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Total Rows / Schemas</strong>{int(ds_rec.get("total_rows") or 0):,} / {int(ds_rec.get("schemas_count") or 0)}</div>'
            f'<div class="meta-item"><strong>Origins / Targets Hash</strong><code>{e(str(ds_rec.get("overture_origins_hash") or "-"), quote=True)}</code> / <code>{e(str(ds_rec.get("overture_targets_hash") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Build / Lot / Batch / Git</strong><code>{e(str(ds_rec.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(ds_rec.get("lot_id") or "-"), quote=True)}</code> / <code>{e(str(ds_rec.get("batch_id") or "-"), quote=True)}</code> / <code>{e(str(ds_rec.get("git_commit") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Updated UTC</strong>{e(str(ds_rec.get("updated_at_utc") or "-"), quote=True)}</div></div></section>',
            '<section class="card"><h2>6 Derived Manifests</h2><div class="table-wrap"><table><thead><tr><th>Layer</th><th>Status</th><th>Artifacts</th><th>Rows</th><th>Size MB</th><th>Derived CSVs</th><th>File</th></tr></thead><tbody>' + "".join(der_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>Direct Disk Links (file://)</h2><div class="link-list">' + ("".join(flinks) or '<span class="kpi-sub">None found on disk</span>') + "</div></section>",
            '<section class="card"><h2>Bidirectional 1-N Relations</h2>' + "".join(rel_blocks) + "</section>",
        ])
        return cls.write_text_atomic(out_dir / cls.detail_page_relpath("ov_ds", dk), cls.render_page_shell(f"OVERTURE Dataset — {dk}", "overture", body, depth=1, meta=index["summary"]))

    @classmethod
    def _render_infra_revision_detail(cls: Any, rev_rec: Mapping[str, Any], index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Path:
        e = html.escape
        rev_id, inf, rels = str(rev_rec["revision_id"]), index["infra"], index["relations"]
        idx_ds: Set[str] = set(index["overture"]["datasets"].keys())
        idx_runs: Set[str] = {str(r["run_id"]) for r in index["runs"]}
        r_h, a_h = (rev_rec.get("hashes") or {}), (inf.get("hashes") or {})
        diff_rows: List[str] = []
        for k in CANONICAL_9_HASH_KEYS:
            rv, av = str(r_h.get(k) or "").strip().lower(), str(a_h.get(k) or "").strip().lower()
            st = "MISSING" if not rv else ("MATCH" if (av and rv == av) else "MISMATCH")
            diff_rows.append(f'<tr><td><code>{e(k, quote=True)}</code></td><td><code>{e(rv or "MISSING", quote=True)}</code></td><td><code>{e(av or "MISSING", quote=True)}</code></td><td><span class="badge {_BADGE_MAP.get(st, "badge-arch")}">{st}</span></td></tr>')
        if rev_id == str(inf.get("revision_id") or ""):
            h3_r = "".join(f'<tr><td><code>{e(tn, quote=True)}</code></td><td>{int(t.get("covered") or 0)}/{int(t.get("expected") or 0)}</td><td>{int(t.get("sentinels") or 0)}</td><td>{int(t.get("stale_hash") or 0)}</td><td>{int(t.get("rows") or 0):,}</td><td>{float(t.get("size_mb") or 0.0):.3f}</td></tr>' for tn in _INFRA_VIEWS for t in [inf["tables"].get(tn) or {}])
            h3_sec = '<div class="table-wrap"><table><thead><tr><th>Table</th><th>Covered/Exp</th><th>Sentinels</th><th>Stale Hash</th><th>Rows</th><th>Size MB</th></tr></thead><tbody>' + h3_r + "</tbody></table></div>"
        else:
            h3_sec = f'<p>Compiled H3 Res 6 tiles recorded in revision: <strong>{int(rev_rec.get("compiled_tiles_count") or 0)}</strong></p>'
        im_p = root_dir / str(inf.get("manifest_path") or "data/infra/manifests/infra_manifest.json")
        flinks = [f'<a class="link-pill" href="{e(p.resolve().as_uri(), quote=True)}">{e(lbl, quote=True)}</a>' for lbl, p in ((f"{rev_id}.json", im_p.parent / "revisions" / f"{rev_id}.json"), ("infra_manifest.json", im_p)) if p.is_file()]
        ov_rel, ov_ds = str(rev_rec.get("overture_release") or ""), str(rev_rec.get("overture_dataset") or "")
        dk, prod_id = (f"{ov_rel}/{ov_ds}" if (ov_rel and ov_ds) else ""), str(rev_rec.get("producer_run_id") or "")
        iso_list: List[str] = list(rels["infra_rev_to_iso_runs"].get(rev_id, []))
        ov_pill = (f'<a class="link-pill" href="{e(cls.detail_page_relpath("ov_ds", dk).split("/", 1)[1], quote=True)}">{e(dk, quote=True)}</a>' if dk in idx_ds else (f'<span class="chip">{e(dk, quote=True)}</span>' if dk else '<span class="kpi-sub">None</span>'))
        prod_pill = (f'<a class="link-pill" href="{e(cls.detail_page_relpath("infra_run", prod_id).split("/", 1)[1], quote=True)}">{e(prod_id, quote=True)}</a>' if prod_id in idx_runs else (f'<span class="chip">{e(prod_id, quote=True)}</span>' if prod_id else '<span class="kpi-sub">None</span>'))
        iso_pills = "".join(f'<a class="link-pill" href="{e(cls.detail_page_relpath("iso", x).split("/", 1)[1], quote=True)}">{e(x, quote=True)}</a>' if x in idx_runs else f'<span class="chip">{e(x, quote=True)}</span>' for x in iso_list) or '<span class="kpi-sub">None</span>'
        body = "\n".join([
            f'<section class="card"><h2>INFRA Revision: <code>{e(rev_id, quote=True)}</code></h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Previous / Producer Run</strong><code>{e(str(rev_rec.get("previous_revision_id") or "-"), quote=True)}</code> / <code>{e(prod_id or "-", quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Profile / Layout</strong><code>{e(str(rev_rec.get("active_gtfs_profile") or "-"), quote=True)}</code> / <code>{e(str(rev_rec.get("cache_layout") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Overture / Tiles / Updated</strong><code>{e(dk or "-", quote=True)}</code> &middot; {int(rev_rec.get("compiled_tiles_count") or 0)}t &middot; {e(str(rev_rec.get("updated_at_utc") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Build / Lot / Batch / Git</strong><code>{e(str(rev_rec.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(rev_rec.get("lot_id") or "-"), quote=True)}</code> / <code>{e(str(rev_rec.get("batch_id") or "-"), quote=True)}</code> / <code>{e(str(rev_rec.get("git_commit") or "-"), quote=True)}</code></div></div></section>',
            '<section class="card"><h2>9-Key Diff (Revision vs Active INFRA Store)</h2><div class="table-wrap"><table><thead><tr><th>Canonical Key</th><th>Revision Value</th><th>Active INFRA Value</th><th>Status</th></tr></thead><tbody>' + "".join(diff_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>H3 Res 6 Cache Breakdown</h2>' + h3_sec + "</section>",
            '<section class="card"><h2>Direct Disk Links (file://)</h2><div class="link-list">' + ("".join(flinks) or '<span class="kpi-sub">None</span>') + "</div></section>",
            f'<section class="card"><h2>Bidirectional 1-N Relations</h2><div><strong>Upstream OVERTURE Dataset</strong><div class="link-list">{ov_pill}</div></div><div><strong>Producer INFRA Run</strong><div class="link-list">{prod_pill}</div></div><div><strong>Downstream ISO Runs ({len(iso_list)})</strong><div class="link-list">{iso_pills}</div></div></section>',
        ])
        return cls.write_text_atomic(out_dir / cls.detail_page_relpath("infra_rev", rev_id), cls.render_page_shell(f"INFRA Revision — {rev_id}", "infra", body, depth=1, meta=index["summary"]))

    @classmethod
    def render_run_detail_page(cls: Any, run_rec: Mapping[str, Any], index: Mapping[str, Any], out_path: Path, root_dir: Path, depth: int = 1) -> Path:
        e = html.escape
        rid, dgn, cst = str(run_rec["run_id"]), str(run_rec.get("dag_name") or "").lower(), str(run_rec.get("coherence_status") or "UNKNOWN")
        inf, rels = index["infra"], index["relations"]
        idx_ds: Set[str] = set(index["overture"]["datasets"].keys())
        idx_runs: Dict[str, str] = {str(r["run_id"]): str(r.get("dag_name") or "").lower() for r in index["runs"]}
        idx_revs: Set[str] = {str(r.get("revision_id") or "") for r in (inf.get("revisions") or []) if r.get("revision_id")}
        if str(inf.get("revision_id") or "").strip(): idx_revs.add(str(inf["revision_id"]).strip())
        toi_note = ' <span class="kpi-sub">(TOI-scoped)</span>'
        diff_rows = [
            f'<tr><td><code>{e(str(row["key"]), quote=True)}</code>{toi_note if row["key"] == "cache_res6_hash" else ""}</td>'
            f'<td><code>{e(str(row.get("run_value") or "MISSING"), quote=True)}</code></td><td><code>{e(str(row.get("active_value") or "-"), quote=True)}</code></td>'
            f'<td><span class="badge {_BADGE_MAP.get(str(row.get("status") or "N/A"), "badge-arch")}">{e(str(row.get("status") or "N/A"), quote=True)}</span></td></tr>'
            for row in ((run_rec.get("coherence") or {}).get("matrix") or [])
        ]
        res6_scope: List[str] = list(run_rec.get("res6_scope") or [])
        tiles_prev = " ".join(f'<span class="chip">{e(t, quote=True)}</span>' for t in res6_scope[:64]) or '<span class="kpi-sub">No tiles recorded</span>'
        h3_parts = [f'<p>Run H3 Res 6 scope: <strong>{len(res6_scope)}</strong> tiles (metric count: {int(run_rec.get("res6_tiles_count") or 0)}).</p>']
        if dgn in ("iso", "infra"):
            t_r = "".join(f'<tr><td><code>{e(tn, quote=True)}</code></td><td>{int(t.get("covered") or 0)}/{int(t.get("expected") or 0)}</td><td>{int(t.get("sentinels") or 0)}</td><td>{int(t.get("stale_hash") or 0)}</td><td>{float(t.get("size_mb") or 0.0):.3f}</td></tr>' for tn in _INFRA_VIEWS for t in [inf["tables"].get(tn) or {}])
            h3_parts.append('<div class="table-wrap"><table><thead><tr><th>Active INFRA Table</th><th>Covered/Exp</th><th>Sentinels</th><th>Stale</th><th>Size MB</th></tr></thead><tbody>' + t_r + "</tbody></table></div>")
        h3_parts.append(f'<details><summary>H3 Res 6 Scope Tiles (first {min(64, len(res6_scope))} of {len(res6_scope)})</summary><div class="link-list">{tiles_prev}</div></details>')

        rel_groups: List[Tuple[str, List[Tuple[str, str]]]] = []
        ov_dk = f"{run_rec.get('overture_release') or ''}/{run_rec.get('overture_dataset') or ''}".strip("/")
        if dgn == "iso":
            up = rels["iso_run_to_upstream"].get(rid, {})
            if up.get("overture_dataset_key"): rel_groups.append(("Upstream OVERTURE Dataset", [("ov_ds", str(up["overture_dataset_key"]))]))
            rel_groups.extend([("Upstream OVERTURE Runs", [("ov_run", x) for x in up.get("overture_run_ids", [])]), ("Upstream INFRA Revisions", [("infra_rev", x) for x in up.get("infra_revision_ids", [])]), ("Upstream INFRA Runs", [("infra_run", x) for x in up.get("infra_run_ids", [])])])
            sibs = sorted((set(rels["lot_to_runs"].get(str(run_rec.get("lot_id") or ""), [])) | set(rels["batch_to_runs"].get(str(run_rec.get("batch_id") or ""), []))) - {rid})
            rel_groups.append(("Sibling Runs (Same Lot / Batch)", [(_DAG_KIND.get(idx_runs.get(x, "iso"), "iso"), x) for x in sibs]))
        elif dgn == "infra":
            up_i = rels["infra_run_to_upstream"].get(rid, {})
            if up_i.get("overture_dataset_key"): rel_groups.append(("Upstream OVERTURE Dataset", [("ov_ds", str(up_i["overture_dataset_key"]))]))
            rel_groups.extend([("Upstream OVERTURE Runs", [("ov_run", x) for x in up_i.get("overture_run_ids", [])]), ("Produced INFRA Revisions", [("infra_rev", x) for x in up_i.get("produced_revision_ids", [])]), ("Downstream ISO Runs", [("iso", x) for x in rels["infra_run_to_iso_runs"].get(rid, [])])])
        else:
            if "/" in ov_dk: rel_groups.append(("OVERTURE Dataset", [("ov_ds", ov_dk)]))
            rel_groups.extend([("Downstream INFRA Revisions", [("infra_rev", x) for x in rels["ov_to_infra_revisions"].get(ov_dk, [])]), ("Downstream INFRA Runs", [("infra_run", x) for x in rels["ov_to_infra_runs"].get(ov_dk, [])]), ("Downstream ISO Runs", [("iso", x) for x in rels["ov_to_iso_runs"].get(ov_dk, [])])])

        rel_html: List[str] = []
        none_span = '<span class="kpi-sub">None</span>'
        for g_lbl, pairs in rel_groups:
            pills: List[str] = []
            for knd, item_id in pairs:
                relp = cls.detail_page_relpath(knd, item_id)
                href = relp.split("/", 1)[1] if depth == 1 else relp
                is_val = (item_id in idx_ds) if knd == "ov_ds" else ((item_id in idx_revs) if knd == "infra_rev" else (item_id in idx_runs))
                pills.append(f'<a class="link-pill" href="{e(href, quote=True)}">{e(item_id, quote=True)}</a>' if (is_val and (depth >= 1 or (out_path.parent / href).is_file())) else f'<span class="chip">{e(item_id, quote=True)}</span>')
            rel_html.append(f'<div><strong>{e(g_lbl, quote=True)} ({len(pairs)})</strong><div class="link-list">{"".join(pills) or none_span}</div></div>')

        rdir = root_dir / str(run_rec.get("run_rel_path") or "")
        flinks: List[str] = []
        if rdir.is_dir():
            flinks.append(f'<a class="link-pill" href="{e(rdir.resolve().as_uri(), quote=True)}">Capsule Dir</a>')
            if (lp := rdir / "lineage_manifest.json").is_file(): flinks.append(f'<a class="link-pill" href="{e(lp.resolve().as_uri(), quote=True)}">lineage_manifest.json</a>')
            exec_logs = sorted(rdir.glob("execution_*.txt")) or sorted(rdir.glob("execution_*.log"))
            if exec_logs: flinks.append(f'<a class="link-pill" href="{e(exec_logs[0].resolve().as_uri(), quote=True)}">{e(exec_logs[0].name, quote=True)}</a>')
            if (rep_d := rdir / "reports").is_dir(): flinks.append(f'<a class="link-pill" href="{e(rep_d.resolve().as_uri(), quote=True)}">reports/</a>')
        if run_rec.get("report_path") and (fr_p := root_dir / str(run_rec["report_path"])).is_file():
            flinks.append(f'<a class="link-pill" href="{e(fr_p.resolve().as_uri(), quote=True)}">final_report.md</a>')

        dur_s, rss_s = (f"{float(run_rec['wall_duration_s']):.2f}s" if run_rec.get("wall_duration_s") is not None else "-"), (f"{float(run_rec['max_rss_mb']):.1f} MB" if run_rec.get("max_rss_mb") is not None else "-")
        vrss_s, dsk_s = (f"{float(run_rec['valhalla_max_rss_mb']):.1f} MB" if run_rec.get("valhalla_max_rss_mb") is not None else "-"), (f"{float(run_rec['disk_output_mb']):.2f} MB" if run_rec.get("disk_output_mb") is not None else "-")
        r12_s, arch_b = (f"{int(run_rec['res12_cells_count']):,}" if run_rec.get("res12_cells_count") is not None else "-"), (' <span class="badge badge-arch">ARCHIVED</span>' if run_rec.get("is_archived") else "")
        body = "\n".join([
            f'<section class="card"><h2>{e(dgn.upper(), quote=True)} Run: <code>{e(rid, quote=True)}</code> <span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span>{arch_b}</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Status / Timestamp UTC</strong>{e(str(run_rec.get("status") or "-"), quote=True)} &middot; {e(str(run_rec.get("ts_utc") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Overture Release / Dataset</strong><code>{e(str(run_rec.get("overture_release") or "-"), quote=True)}</code> / <code>{e(str(run_rec.get("overture_dataset") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>TOI / Profile</strong><code>{e(str(run_rec.get("active_toi") or "-"), quote=True)}</code> / <code>{e(str(run_rec.get("profile") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Drop / OSM Bundle</strong>{e(str(run_rec.get("drop_date") or "-"), quote=True)} &middot; {e(str(run_rec.get("osm_bundle_id") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Build / Lot / Batch / Git</strong><code>{e(str(run_rec.get("build_id") or "-"), quote=True)}</code> / <code>{e(str(run_rec.get("lot_id") or "-"), quote=True)}</code> / <code>{e(str(run_rec.get("batch_id") or "-"), quote=True)}</code> / <code>{e(str(run_rec.get("git_commit") or "-"), quote=True)}</code></div>'
            f'<div class="meta-item"><strong>Trace Source / Duration</strong>{e(str(run_rec.get("traceability_source") or "-"), quote=True)} &middot; {e(dur_s, quote=True)}</div>'
            f'<div class="meta-item"><strong>RAM / Valhalla RAM / Disk</strong>{e(rss_s, quote=True)} / {e(vrss_s, quote=True)} / {e(dsk_s, quote=True)}</div>'
            f'<div class="meta-item"><strong>Res6 Tiles / Res12 Cells</strong>{int(run_rec.get("res6_tiles_count") or 0)} / {e(r12_s, quote=True)}</div></div></section>',
            '<section class="card"><h2>9-Key Diff Matrix (Run vs Active Store)</h2><div class="table-wrap"><table><thead><tr><th>Canonical Key</th><th>Run Value</th><th>Active Store Value</th><th>Status</th></tr></thead><tbody>' + "".join(diff_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>H3 Res 6 Breakdown</h2>' + "".join(h3_parts) + "</section>",
            '<section class="card"><h2>Direct Disk Links (file://)</h2><div class="link-list">' + ("".join(flinks) or '<span class="kpi-sub">None found on disk</span>') + "</div></section>",
            '<section class="card"><h2>Bidirectional 1-N Relations</h2>' + "".join(rel_html) + "</section>",
        ])
        meta_ctx: Dict[str, Any] = dict(index["summary"])
        meta_ctx["is_snapshot"] = depth == 0
        act_nav = "iso" if dgn == "iso" else ("infra" if dgn == "infra" else "overture")
        return cls.write_text_atomic(out_path, cls.render_page_shell(f"Run Detail — {rid}", act_nav, body, depth=depth, meta=meta_ctx))

    @classmethod
    def render_all_detail_pages(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Dict[str, int]:
        n_ov, n_ir, n_runs, revs_seen = 0, 0, 0, set()
        for ds_rec in index["overture"]["datasets"].values():
            cls._render_overture_dataset_detail(ds_rec, index, out_dir, root_dir)
            n_ov += 1
        for rev_rec in (index["infra"].get("revisions") or []):
            rv_id = str(rev_rec.get("revision_id") or "").strip()
            if not rv_id or rv_id in revs_seen: continue
            cls._render_infra_revision_detail(rev_rec, index, out_dir, root_dir)
            revs_seen.add(rv_id)
            n_ir += 1
        act_rv = str(index["infra"].get("revision_id") or "").strip()
        if act_rv and act_rv not in revs_seen:
            cls._render_infra_revision_detail(index["infra"], index, out_dir, root_dir)
            n_ir += 1
        for run_rec in index["runs"]:
            knd = _DAG_KIND.get(str(run_rec.get("dag_name") or "").lower(), "iso")
            cls.render_run_detail_page(run_rec, index, out_dir / cls.detail_page_relpath(knd, str(run_rec["run_id"])), root_dir, depth=1)
            n_runs += 1
        return {"overture_datasets": n_ov, "infra_revisions": n_ir, "runs": n_runs, "total": n_ov + n_ir + n_runs}
