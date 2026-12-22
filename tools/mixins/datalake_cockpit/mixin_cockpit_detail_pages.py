# tools/mixins/datalake_cockpit/mixin_cockpit_detail_pages.py

import html
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import quote

from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS, OVERTURE_DERIVED_MANIFEST_SPECS

_BADGE_MAP: Dict[str, str] = {"ALIGNED": "badge-aligned", "OK": "badge-ok", "MATCH": "badge-ok", "DRIFTED": "badge-drifted", "STALE_HASH": "badge-warn", "ABSENT/LEGACY": "badge-legacy", "TRIANGLE_DRIFT": "badge-triangle", "INCOMPLETE": "badge-missing", "MISSING": "badge-missing", "MISMATCH": "badge-triangle", "N/A": "badge-arch"}
_DAG_KIND: Dict[str, str] = {"iso": "iso", "infra": "infra_run", "overture": "ov_run", "exports": "exp_run"}
_INFRA_VIEWS: Tuple[str, ...] = ("shared_isochrones", "edges_res11_cache", "macro_edges_res9_cache", "transit_isochrones", "transit_probes_res9_cache", "valhalla_isochrones_pyramid")


class CockpitDetailPagesMixin:
    """[TOOL-DEVEX-12] [TOOL-DEVEX-13] Renders offline HTML detail pages (ov_ds, infra_rev, ov_run, infra_run, iso & snapshots)."""

    @classmethod
    def _render_overture_dataset_detail(cls: Any, ds_rec: Mapping[str, Any], index: Mapping[str, Any], out_dir: Path, root_dir: Path, link_ctx: Optional[Mapping[str, Any]] = None) -> Path:
        e, ctx = html.escape, (link_ctx if link_ctx is not None else cls.build_link_context(index, root_dir))
        dk, rel, ds_name = str(ds_rec["key"]), str(ds_rec.get("release") or ""), str(ds_rec.get("dataset") or "")
        page_p, rels, der = out_dir / cls.detail_page_relpath("ov_ds", dk), index["relations"], (ds_rec.get("derived_manifests") or {})
        ds_dir: Path = ctx["ov_ds_dir_map"].get(dk) or (ctx["ov_manifest_p"].parent.parent / rel / ds_name)
        dm_fp = (ds_dir / "dataset_manifest.json") if (ds_dir / "dataset_manifest.json").is_file() else None
        der_rows = [
            f'<tr><td><code>{e(skey, quote=True)}</code></td><td><span class="badge {_BADGE_MAP.get(dst, "badge-arch")}">{e(dst, quote=True)}</span></td>'
            f'<td>{int(dm.get("artifacts_count") or 0)}</td><td>{int(dm.get("total_rows") or 0):,}</td><td>{float(dm.get("total_size_mb") or 0.0):.3f}</td><td>{int(dm.get("derived_csvs_count") or 0)}</td>'
            f'<td>{f"<a href={chr(34)}{e(cls.rel_fs_href(page_p, mp), quote=True)}{chr(34)}><code>{e(mp.name, quote=True)}</code></a>" if (dm.get("path") and mp.is_file()) else "-"}</td></tr>'
            for skey, _, _ in OVERTURE_DERIVED_MANIFEST_SPECS for dm in [der.get(skey) or {}]
            for dst, mp in [(str(dm.get("status") or "MISSING"), root_dir / str(dm.get("path") or "") if dm.get("path") else Path(""))]
        ]
        flinks = ([f'<a class="link-pill" href="{e(cls.rel_fs_href(page_p, ds_dir), quote=True)}">Dataset Dir</a>'] if ds_dir.is_dir() else []) + ([f'<a class="link-pill" href="{e(cls.rel_fs_href(page_p, dm_fp), quote=True)}">dataset_manifest.json</a>'] if dm_fp is not None else [])
        q_ds = quote(ds_name or dk, safe="")
        rel_blocks = [
            f'<div><strong>{title_r} ({len(items_r)})</strong> &middot; <a class="kpi-sub" href="{e(flt_href, quote=True)}">Filter table &rarr;</a><div class="link-list">{"".join(f"<a class={chr(34)}link-pill{chr(34)} href={chr(34)}{e(cls.detail_page_relpath(kind_r, x).split(chr(47), 1)[1], quote=True)}{chr(34)}>{e(x, quote=True)}</a>" if x in valid_s else f"<span class={chr(34)}chip{chr(34)}>{e(x, quote=True)}</span>" for x in items_r) or "<span class=kpi-sub>None</span>"}</div></div>'
            for title_r, kind_r, items_r, valid_s, flt_href in (
                ("OVERTURE Runs", "ov_run", rels["ov_to_overture_runs"].get(dk, []), ctx["idx_runs"], f"../overture.html?q={q_ds}"),
                ("INFRA Revisions", "infra_rev", rels["ov_to_infra_revisions"].get(dk, []), ctx["idx_revs"], f"../infra.html?q={q_ds}"),
                ("INFRA Runs", "infra_run", rels["ov_to_infra_runs"].get(dk, []), ctx["idx_runs"], f"../infra.html?q={q_ds}"),
                ("ISO Runs", "iso", rels["ov_to_iso_runs"].get(dk, []), ctx["idx_runs"], f"../iso.html?q={q_ds}"),
            )
        ]
        o_mp = root_dir / str((der.get("origins") or {}).get("path") or "") if (der.get("origins") or {}).get("path") else Path("")
        r_mp = root_dir / str((der.get("routing") or {}).get("path") or "") if (der.get("routing") or {}).get("path") else Path("")
        oh_h = cls.render_entity_link("file", str(ds_rec.get("overture_origins_hash") or ""), page_p, 1, ctx, fallback_path=o_mp if o_mp.is_file() else (r_mp if r_mp.is_file() else dm_fp)) if ds_rec.get("overture_origins_hash") else "<code>-</code>"
        th_h = cls.render_entity_link("file", str(ds_rec.get("overture_targets_hash") or ""), page_p, 1, ctx, fallback_path=r_mp if r_mp.is_file() else dm_fp) if ds_rec.get("overture_targets_hash") else "<code>-</code>"
        tot_rows_s, act_b = f"{int(ds_rec.get('total_rows') or 0):,}", (' <span class="badge badge-ok">ACTIVE</span>' if ds_rec.get("is_active_release") else "")
        body = "\n".join([
            f'<section class="card"><h2>OVERTURE Dataset: <code>{e(dk, quote=True)}</code>{act_b}</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Release / Dataset</strong>{cls.render_entity_link("filter", rel, page_p, 1, ctx, fallback_page="overture.html", code=False)} / {cls.render_entity_link("file", ds_name, page_p, 1, ctx, fallback_path=dm_fp, code=False)}</div>'
            f'<div class="meta-item"><strong>Schema / Diff</strong>{cls.render_entity_link("file", str(ds_rec.get("schema_version") or ""), page_p, 1, ctx, fallback_path=dm_fp)} / {cls.render_entity_link("file", str(ds_rec.get("diff_severity") or ""), page_p, 1, ctx, fallback_path=dm_fp, code=False)}</div>'
            f'<div class="meta-item"><strong>Total Rows / Schemas</strong>{cls.render_entity_link("file", tot_rows_s, page_p, 1, ctx, fallback_path=dm_fp, code=False)} / {cls.render_entity_link("file", str(int(ds_rec.get("schemas_count") or 0)), page_p, 1, ctx, fallback_path=dm_fp, code=False)}</div>'
            f'<div class="meta-item"><strong>Origins / Targets Hash</strong>{oh_h} / {th_h}</div>'
            f'<div class="meta-item"><strong>Build / Lot / Batch / Git</strong>{cls.render_entity_link("trace", str(ds_rec.get("build_id") or ""), page_p, 1, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(ds_rec.get("lot_id") or ""), page_p, 1, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(ds_rec.get("batch_id") or ""), page_p, 1, ctx, fallback_page="overture.html")} / {cls.render_entity_link("trace", str(ds_rec.get("git_commit") or ""), page_p, 1, ctx, fallback_page="overture.html")}</div>'
            f'<div class="meta-item"><strong>Updated UTC</strong>{cls.render_entity_link("file", str(ds_rec.get("updated_at_utc") or ""), page_p, 1, ctx, fallback_path=dm_fp, code=False)}</div></div></section>',
            '<section class="card"><h2>6 Derived Manifests</h2><div class="table-wrap"><table><thead><tr><th>Layer</th><th>Status</th><th>Artifacts</th><th>Rows</th><th>Size MB</th><th>Derived CSVs</th><th>File</th></tr></thead><tbody>' + "".join(der_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>Direct Relative Disk Links</h2><div class="link-list">' + ("".join(flinks) or '<span class="kpi-sub">None found on disk</span>') + "</div></section>",
            '<section class="card"><h2>Bidirectional 1-N Relations</h2>' + "".join(rel_blocks) + "</section>",
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell(f"OVERTURE Dataset — {dk}", "overture", body, depth=1, meta=index["summary"]))

    @classmethod
    def _render_infra_revision_detail(cls: Any, rev_rec: Mapping[str, Any], index: Mapping[str, Any], out_dir: Path, root_dir: Path, link_ctx: Optional[Mapping[str, Any]] = None) -> Path:
        e, ctx = html.escape, (link_ctx if link_ctx is not None else cls.build_link_context(index, root_dir))
        rev_id, inf, rels = str(rev_rec["revision_id"]), index["infra"], index["relations"]
        page_p, r_h, a_h = out_dir / cls.detail_page_relpath("infra_rev", rev_id), (rev_rec.get("hashes") or {}), (inf.get("hashes") or {})
        diff_rows = [
            f'<tr><td><code>{e(k, quote=True)}</code></td><td>{cls.render_hash_link(k, rv, page_p, 1, ctx)}</td><td>{cls.render_hash_link(k, av, page_p, 1, ctx, is_active_col=True)}</td><td><span class="badge {_BADGE_MAP.get(st, "badge-arch")}">{st}</span></td></tr>'
            for k in CANONICAL_9_HASH_KEYS
            for rv, av in [(str(r_h.get(k) or "").strip().lower(), str(a_h.get(k) or "").strip().lower())]
            for st in ["MISSING" if not rv else ("MATCH" if (av and rv == av) else "MISMATCH")]
        ]
        tbl_dirs: Mapping[str, Path] = ctx["infra_table_dirs"]
        if rev_id == str(inf.get("revision_id") or ""):
            h3_r = "".join(f'<tr><td>{cls.render_entity_link("file", tn, page_p, 1, ctx, fallback_path=tbl_dirs[tn]) if (tn in tbl_dirs and tbl_dirs[tn].is_dir()) else f"<code>{e(tn, quote=True)}</code>"}</td><td>{int(t.get("covered") or 0)}/{int(t.get("expected") or 0)}</td><td>{int(t.get("sentinels") or 0)}</td><td>{int(t.get("stale_hash") or 0)}</td><td>{int(t.get("rows") or 0):,}</td><td>{float(t.get("size_mb") or 0.0):.3f}</td></tr>' for tn in _INFRA_VIEWS for t in [inf["tables"].get(tn) or {}])
            h3_sec = '<div class="table-wrap"><table><thead><tr><th>Table</th><th>Covered/Exp</th><th>Sentinels</th><th>Stale Hash</th><th>Rows</th><th>Size MB</th></tr></thead><tbody>' + h3_r + "</tbody></table></div>"
        else:
            h3_sec = f'<p>Compiled H3 Res 6 tiles recorded in revision: <strong>{int(rev_rec.get("compiled_tiles_count") or 0)}</strong></p>'
        im_p: Path = ctx["infra_manifest_p"]
        flinks = [f'<a class="link-pill" href="{e(cls.rel_fs_href(page_p, p), quote=True)}">{e(lbl, quote=True)}</a>' for lbl, p in ((f"{rev_id}.json", im_p.parent / "revisions" / f"{rev_id}.json"), ("infra_manifest.json", im_p)) if p.is_file()]
        ov_rel, ov_ds = str(rev_rec.get("overture_release") or ""), str(rev_rec.get("overture_dataset") or "")
        dk, prod_id, iso_list = (f"{ov_rel}/{ov_ds}" if (ov_rel and ov_ds) else ""), str(rev_rec.get("producer_run_id") or ""), list(rels["infra_rev_to_iso_runs"].get(rev_id, []))
        ov_pill = (f'<a class="link-pill" href="{e(cls.detail_page_relpath("ov_ds", dk).split("/", 1)[1], quote=True)}">{e(dk, quote=True)}</a>' if dk in ctx["idx_ds"] else (f'<span class="chip">{e(dk, quote=True)}</span>' if dk else '<span class="kpi-sub">None</span>'))
        prod_pill = (f'<a class="link-pill" href="{e(cls.detail_page_relpath("infra_run", prod_id).split("/", 1)[1], quote=True)}">{e(prod_id, quote=True)}</a>' if prod_id in ctx["idx_runs"] else (f'<span class="chip">{e(prod_id, quote=True)}</span>' if prod_id else '<span class="kpi-sub">None</span>'))
        iso_pills = "".join(f'<a class="link-pill" href="{e(cls.detail_page_relpath("iso", x).split("/", 1)[1], quote=True)}">{e(x, quote=True)}</a>' if x in ctx["idx_runs"] else f'<span class="chip">{e(x, quote=True)}</span>' for x in iso_list) or '<span class="kpi-sub">None</span>'
        body = "\n".join([
            f'<section class="card"><h2>INFRA Revision: <code>{e(rev_id, quote=True)}</code></h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Previous / Producer Run</strong>{cls.render_entity_link("infra_rev", str(rev_rec.get("previous_revision_id") or ""), page_p, 1, ctx, fallback_page="infra.html")} / {cls.render_entity_link("infra_run", prod_id, page_p, 1, ctx, fallback_page="infra.html")}</div>'
            f'<div class="meta-item"><strong>Profile / Layout</strong>{cls.render_entity_link("filter", str(rev_rec.get("active_gtfs_profile") or ""), page_p, 1, ctx, fallback_page="infra.html")} / {cls.render_entity_link("filter", str(rev_rec.get("cache_layout") or ""), page_p, 1, ctx, fallback_page="infra.html")}</div>'
            f'<div class="meta-item"><strong>Overture / Tiles / Updated</strong>{cls.render_entity_link("ov_ds", dk, page_p, 1, ctx, fallback_page="overture.html")} &middot; {int(rev_rec.get("compiled_tiles_count") or 0)}t &middot; {e(str(rev_rec.get("updated_at_utc") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Build / Lot / Batch / Git</strong>{cls.render_entity_link("trace", str(rev_rec.get("build_id") or ""), page_p, 1, ctx, fallback_page="infra.html")} / {cls.render_entity_link("trace", str(rev_rec.get("lot_id") or ""), page_p, 1, ctx, fallback_page="infra.html")} / {cls.render_entity_link("trace", str(rev_rec.get("batch_id") or ""), page_p, 1, ctx, fallback_page="infra.html")} / {cls.render_entity_link("trace", str(rev_rec.get("git_commit") or ""), page_p, 1, ctx, fallback_page="infra.html")}</div></div></section>',
            '<section class="card"><h2>9-Key Diff (Revision vs Active INFRA Store)</h2><div class="table-wrap"><table><thead><tr><th>Canonical Key</th><th>Revision Value</th><th>Active INFRA Value</th><th>Status</th></tr></thead><tbody>' + "".join(diff_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>H3 Res 6 Cache Breakdown</h2>' + h3_sec + "</section>",
            '<section class="card"><h2>Direct Relative Disk Links</h2><div class="link-list">' + ("".join(flinks) or '<span class="kpi-sub">None</span>') + "</div></section>",
            f'<section class="card"><h2>Bidirectional 1-N Relations</h2><div><strong>Upstream OVERTURE Dataset</strong><div class="link-list">{ov_pill}</div></div><div><strong>Producer INFRA Run</strong><div class="link-list">{prod_pill}</div></div><div><strong>Downstream ISO Runs ({len(iso_list)})</strong><div class="link-list">{iso_pills}</div></div></section>',
        ])
        return cls.write_text_atomic(page_p, cls.render_page_shell(f"INFRA Revision — {rev_id}", "infra", body, depth=1, meta=index["summary"]))

    @classmethod
    def render_run_detail_page(cls: Any, run_rec: Mapping[str, Any], index: Mapping[str, Any], out_path: Path, root_dir: Path, depth: int = 1, link_ctx: Optional[Mapping[str, Any]] = None) -> Path:
        e, is_snap, ctx = html.escape, (depth == 0), (link_ctx if link_ctx is not None else cls.build_link_context(index, root_dir))
        rid, dgn, cst = str(run_rec["run_id"]), str(run_rec.get("dag_name") or "").lower(), str(run_rec.get("coherence_status") or "UNKNOWN")
        inf, rels, act_nav = index["infra"], index["relations"], ("e2e" if dgn == "exports" else ("iso" if dgn == "iso" else ("infra" if dgn == "infra" else "overture")))
        coh_d: Mapping[str, Any] = run_rec.get("coherence") or {}
        fb_src, fb_keys = str(coh_d.get("lineage_fallback_source") or "").strip(), set(coh_d.get("fallback_keys") or [])
        toi_note, fb_tag = ' <span class="kpi-sub">(TOI-scoped)</span>', ' <span class="kpi-sub">(fallback)</span>'
        diff_rows = [
            f'<tr><td><code>{e(str(row["key"]), quote=True)}</code>{toi_note if row["key"] == "cache_res6_hash" else (fb_tag if row["key"] in fb_keys else "")}</td>'
            f'<td>{cls.render_hash_link(str(row["key"]), str(row.get("run_value") or ""), out_path, depth, ctx, is_snapshot=is_snap, run_rec=run_rec, relations=rels)}</td>'
            f'<td>{cls.render_hash_link(str(row["key"]), str(row.get("active_value") or ""), out_path, depth, ctx, is_snapshot=is_snap, is_active_col=True, run_rec=run_rec, relations=rels)}</td>'
            f'<td><span class="badge {_BADGE_MAP.get(str(row.get("status") or "N/A"), "badge-arch")}">{e(str(row.get("status") or "N/A"), quote=True)}</span></td></tr>'
            for row in (coh_d.get("matrix") or [])
        ]
        res6_scope, tbl_dirs = list(run_rec.get("res6_scope") or []), ctx["infra_table_dirs"]
        tiles_prev = " ".join(f'<span class="chip">{e(t, quote=True)}</span>' for t in res6_scope[:64]) or '<span class="kpi-sub">No tiles recorded</span>'
        h3_parts = [f'<p>Run H3 Res 6 scope: <strong>{len(res6_scope)}</strong> tiles (metric count: {int(run_rec.get("res6_tiles_count") or 0)}).</p>']
        if dgn in ("iso", "infra"):
            t_r = "".join(f'<tr><td>{cls.render_entity_link("file", tn, out_path, depth, ctx, is_snapshot=is_snap, fallback_path=tbl_dirs[tn]) if (tn in tbl_dirs and tbl_dirs[tn].is_dir()) else f"<code>{e(tn, quote=True)}</code>"}</td><td>{int(t.get("covered") or 0)}/{int(t.get("expected") or 0)}</td><td>{int(t.get("sentinels") or 0)}</td><td>{int(t.get("stale_hash") or 0)}</td><td>{float(t.get("size_mb") or 0.0):.3f}</td></tr>' for tn in _INFRA_VIEWS for t in [inf["tables"].get(tn) or {}])
            h3_parts.append('<div class="table-wrap"><table><thead><tr><th>Active INFRA Table</th><th>Covered/Exp</th><th>Sentinels</th><th>Stale</th><th>Size MB</th></tr></thead><tbody>' + t_r + "</tbody></table></div>")
        h3_parts.append(f'<details><summary>H3 Res 6 Scope Tiles (first {min(64, len(res6_scope))} of {len(res6_scope)})</summary><div class="link-list">{tiles_prev}</div></details>')

        rel_groups: List[Tuple[str, List[Tuple[str, str]]]] = []
        ov_rel, ov_ds = str(run_rec.get("overture_release") or ""), str(run_rec.get("overture_dataset") or "")
        ov_dk, up_iso = f"{ov_rel}/{ov_ds}".strip("/"), (rels["iso_run_to_upstream"].get(rid, {}) if dgn == "iso" else {})
        if dgn == "iso":
            if up_iso.get("overture_dataset_key"): rel_groups.append(("Upstream OVERTURE Dataset", [("ov_ds", str(up_iso["overture_dataset_key"]))]))
            rel_groups.extend([("Upstream OVERTURE Runs", [("ov_run", x) for x in up_iso.get("overture_run_ids", [])]), ("Upstream INFRA Revisions", [("infra_rev", x) for x in up_iso.get("infra_revision_ids", [])]), ("Upstream INFRA Runs", [("infra_run", x) for x in up_iso.get("infra_run_ids", [])])])
            sibs = sorted((set(rels["lot_to_runs"].get(str(run_rec.get("lot_id") or ""), [])) | set(rels["batch_to_runs"].get(str(run_rec.get("batch_id") or ""), []))) - {rid})
            rel_groups.append(("Sibling Runs (Same Lot / Batch)", [(_DAG_KIND.get(ctx["idx_runs"].get(x, "iso"), "iso"), x) for x in sibs]))
        elif dgn == "infra":
            up_i = rels["infra_run_to_upstream"].get(rid, {})
            if up_i.get("overture_dataset_key"): rel_groups.append(("Upstream OVERTURE Dataset", [("ov_ds", str(up_i["overture_dataset_key"]))]))
            rel_groups.extend([("Upstream OVERTURE Runs", [("ov_run", x) for x in up_i.get("overture_run_ids", [])]), ("Produced INFRA Revisions", [("infra_rev", x) for x in up_i.get("produced_revision_ids", [])]), ("Downstream ISO Runs", [("iso", x) for x in rels["infra_run_to_iso_runs"].get(rid, [])])])
        elif dgn == "exports":
            p_iso, u_ov = str(run_rec.get("parent_iso_run_id") or "").strip(), str(run_rec.get("overture_run_id") or "").strip()
            sibs = sorted((set(rels["lot_to_runs"].get(str(run_rec.get("lot_id") or ""), [])) | set(rels["batch_to_runs"].get(str(run_rec.get("batch_id") or ""), []))) - {rid})
            rel_groups.extend([*([("Parent ISO Run", [("iso", p_iso)])] if p_iso else []), *([("Upstream OVERTURE Dataset", [("ov_ds", ov_dk)])] if "/" in ov_dk else []), *([("Upstream OVERTURE Run", [("ov_run", u_ov)])] if u_ov else []), ("Sibling Runs (Same Lot / Batch)", [(_DAG_KIND.get(ctx["idx_runs"].get(x, "iso"), "iso"), x) for x in sibs])])
        else:
            if "/" in ov_dk: rel_groups.append(("OVERTURE Dataset", [("ov_ds", ov_dk)]))
            rel_groups.extend([("Downstream INFRA Revisions", [("infra_rev", x) for x in rels["ov_to_infra_revisions"].get(ov_dk, [])]), ("Downstream INFRA Runs", [("infra_run", x) for x in rels["ov_to_infra_runs"].get(ov_dk, [])]), ("Downstream ISO Runs", [("iso", x) for x in rels["ov_to_iso_runs"].get(ov_dk, [])])])

        rel_html: List[str] = []
        for g_lbl, pairs in rel_groups:
            pills = [
                f'<a class="link-pill" href="{e(href, quote=True)}">{e(item_id, quote=True)}</a>' if (is_val and (depth >= 1 or (out_path.parent / href).is_file())) else f'<span class="chip">{e(item_id, quote=True)}</span>'
                for knd, item_id in pairs
                for href in [cls.detail_page_relpath(knd, item_id).split("/", 1)[1] if depth == 1 else cls.detail_page_relpath(knd, item_id)]
                for is_val in [(item_id in ctx["idx_ds"]) if knd == "ov_ds" else ((item_id in ctx["idx_revs"]) if knd == "infra_rev" else (item_id in ctx["idx_runs"]))]
            ]
            rel_html.append(f'<div><strong>{e(g_lbl, quote=True)} ({len(pairs)})</strong><div class="link-list">{"".join(pills) or "<span class=kpi-sub>None</span>"}</div></div>')

        rdir, flinks = root_dir / str(run_rec.get("run_rel_path") or ""), []
        if rdir.is_dir():
            el = sorted(rdir.glob("execution_*.txt")) or sorted(rdir.glob("execution_*.log"))
            exp_rels = [(p.name, p, True) for p in sorted(rdir.glob("release_v*")) if p.is_dir()] if dgn == "exports" else []
            for lbl, p, ok in (("Capsule Dir", rdir, True), ("lineage_manifest.json", rdir / "lineage_manifest.json", (rdir / "lineage_manifest.json").is_file()), ("reproduce_e2e.sh", rdir / "reproduce_e2e.sh", (rdir / "reproduce_e2e.sh").is_file()), ("MASTER_CATALOG_AND_PRICING_MATRIX.md", rdir / "MASTER_CATALOG_AND_PRICING_MATRIX.md", (rdir / "MASTER_CATALOG_AND_PRICING_MATRIX.md").is_file()), *exp_rels, *([(el[0].name, el[0], True)] if el else []), ("reports/", rdir / "reports", (rdir / "reports").is_dir())):
                if ok: flinks.append(f'<a class="link-pill" href="{e(cls.rel_fs_href(out_path, p), quote=True)}">{e(lbl, quote=True)}</a>')
        fr_p = (root_dir / str(run_rec["report_path"])) if run_rec.get("report_path") else None
        if fr_p is not None and fr_p.is_file(): flinks.append(f'<a class="link-pill" href="{e(cls.rel_fs_href(out_path, fr_p), quote=True)}">final_report.md</a>')

        ov_ds_man = (ctx["ov_ds_dir_map"][ov_dk] / "dataset_manifest.json") if ov_dk in ctx["ov_ds_dir_map"] else None
        ov_ds_fp = ov_ds_man if (ov_ds_man is not None and ov_ds_man.is_file()) else (ctx["ov_manifest_p"] if ctx["ov_manifest_p"].is_file() else None)
        inf_fp = ctx["infra_manifest_p"] if ctx["infra_manifest_p"].is_file() else None
        up_inf_item = ""
        if dgn == "iso":
            u_revs, u_runs = list(up_iso.get("infra_revision_ids") or []), list(up_iso.get("infra_run_ids") or [])
            rv_lnk = cls.render_entity_link("infra_rev", u_revs[0], out_path, depth, ctx, is_snapshot=is_snap, fallback_page="infra.html", fallback_path=inf_fp) if u_revs else "<code>-</code>"
            ir_lnk = cls.render_entity_link("infra_run", u_runs[0], out_path, depth, ctx, is_snapshot=is_snap, fallback_page="infra.html", fallback_path=inf_fp) if u_runs else "<code>-</code>"
            up_inf_item = f'<div class="meta-item"><strong>Upstream INFRA (Rev / Run)</strong>{rv_lnk} / {ir_lnk}</div>'

        dur_s, rss_s = (f"{float(run_rec['wall_duration_s']):.2f}s" if run_rec.get("wall_duration_s") is not None else "-"), (f"{float(run_rec['max_rss_mb']):.1f} MB" if run_rec.get("max_rss_mb") is not None else "-")
        vrss_s, dsk_s = (f"{float(run_rec['valhalla_max_rss_mb']):.1f} MB" if run_rec.get("valhalla_max_rss_mb") is not None else "-"), (f"{float(run_rec['disk_output_mb']):.2f} MB" if run_rec.get("disk_output_mb") is not None else "-")
        r12_s, arch_b, src_v = (f"{int(run_rec['res12_cells_count']):,}" if run_rec.get("res12_cells_count") is not None else "-"), (' <span class="badge badge-arch">ARCHIVED</span>' if run_rec.get("is_archived") else ""), str(run_rec.get("traceability_source") or "")
        src_h = cls.render_entity_link("file", src_v, out_path, depth, ctx, is_snapshot=is_snap, fallback_path=fr_p, code=False, label=src_v) if (fr_p and fr_p.is_file() and src_v) else cls.render_entity_link("filter", src_v, out_path, depth, ctx, is_snapshot=is_snap, fallback_page=f"{act_nav}.html", code=False)
        fb_note = f'<p class="kpi-sub">Lineage fallback provenance: <code>{e(fb_src, quote=True)}</code> (inherited missing v3 hashes from active promoted store).</p>' if fb_src else ""
        body = "\n".join([
            f'<section class="card"><h2>{e(dgn.upper(), quote=True)} Run: <code>{e(rid, quote=True)}</code> <span class="badge {_BADGE_MAP.get(cst, "badge-arch")}">{e(cst, quote=True)}</span>{arch_b}</h2><div class="meta-grid">'
            f'<div class="meta-item"><strong>Status / Timestamp UTC</strong>{e(str(run_rec.get("status") or "-"), quote=True)} &middot; {e(str(run_rec.get("ts_utc") or "-"), quote=True)}</div>'
            f'<div class="meta-item"><strong>Overture Release / Dataset</strong>{cls.render_entity_link("filter", ov_rel, out_path, depth, ctx, is_snapshot=is_snap, fallback_page="overture.html", fallback_path=ctx["ov_manifest_p"] if ctx["ov_manifest_p"].is_file() else None)} / {cls.render_entity_link("ov_ds", ov_dk, out_path, depth, ctx, is_snapshot=is_snap, fallback_page="overture.html", fallback_path=ov_ds_fp, label=ov_ds or "-")}</div>{up_inf_item}'
            f'<div class="meta-item"><strong>TOI / Profile</strong>{cls.render_entity_link("filter", str(run_rec.get("active_toi") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page="iso.html")} / {cls.render_entity_link("filter", str(run_rec.get("profile") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page="infra.html", fallback_path=inf_fp)}</div>'
            f'<div class="meta-item"><strong>Drop / OSM Bundle</strong>{cls.render_entity_link("filter", str(run_rec.get("drop_date") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page="infra.html", fallback_path=inf_fp, code=False)} &middot; {cls.render_entity_link("filter", str(run_rec.get("osm_bundle_id") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page="infra.html", fallback_path=inf_fp, code=False)}</div>'
            f'<div class="meta-item"><strong>Build / Lot / Batch / Git</strong>{cls.render_entity_link("trace", str(run_rec.get("build_id") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page=f"{act_nav}.html")} / {cls.render_entity_link("trace", str(run_rec.get("lot_id") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page=f"{act_nav}.html")} / {cls.render_entity_link("trace", str(run_rec.get("batch_id") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page=f"{act_nav}.html")} / {cls.render_entity_link("trace", str(run_rec.get("git_commit") or ""), out_path, depth, ctx, is_snapshot=is_snap, fallback_page=f"{act_nav}.html")}</div>'
            f'<div class="meta-item"><strong>Trace Source / Duration</strong>{src_h} &middot; {e(dur_s, quote=True)}</div>'
            f'<div class="meta-item"><strong>RAM / Valhalla RAM / Disk</strong>{e(rss_s, quote=True)} / {e(vrss_s, quote=True)} / {e(dsk_s, quote=True)}</div>'
            f'<div class="meta-item"><strong>Res6 Tiles / Res12 Cells</strong>{int(run_rec.get("res6_tiles_count") or 0)} / {e(r12_s, quote=True)}</div></div></section>',
            f'<section class="card"><h2>9-Key Diff Matrix (Run vs Active Store)</h2>{fb_note}<div class="table-wrap"><table><thead><tr><th>Canonical Key</th><th>Run Value</th><th>Active Store Value</th><th>Status</th></tr></thead><tbody>' + "".join(diff_rows) + "</tbody></table></div></section>",
            '<section class="card"><h2>H3 Res 6 Breakdown</h2>' + "".join(h3_parts) + "</section>",
            '<section class="card"><h2>Direct Relative Disk Links</h2><div class="link-list">' + ("".join(flinks) or '<span class="kpi-sub">None found on disk</span>') + "</div></section>",
            '<section class="card"><h2>Bidirectional 1-N Relations</h2>' + "".join(rel_html) + "</section>",
        ])
        meta_ctx: Dict[str, Any] = dict(index["summary"])
        meta_ctx["is_snapshot"] = is_snap
        return cls.write_text_atomic(out_path, cls.render_page_shell(f"Run Detail — {rid}", act_nav, body, depth=depth, meta=meta_ctx))

    @classmethod
    def render_all_detail_pages(cls: Any, index: Mapping[str, Any], out_dir: Path, root_dir: Path) -> Dict[str, int]:
        ctx, n_ov, n_ir, n_runs, revs_seen = cls.build_link_context(index, root_dir), 0, 0, 0, set()
        for ds_rec in index["overture"]["datasets"].values(): cls._render_overture_dataset_detail(ds_rec, index, out_dir, root_dir, link_ctx=ctx); n_ov += 1
        for rev_rec in (index["infra"].get("revisions") or []):
            if not (rv_id := str(rev_rec.get("revision_id") or "").strip()) or rv_id in revs_seen: continue
            cls._render_infra_revision_detail(rev_rec, index, out_dir, root_dir, link_ctx=ctx); revs_seen.add(rv_id); n_ir += 1
        if (act_rv := str(index["infra"].get("revision_id") or "").strip()) and act_rv not in revs_seen:
            cls._render_infra_revision_detail(index["infra"], index, out_dir, root_dir, link_ctx=ctx); n_ir += 1
        for run_rec in index["runs"]:
            knd = _DAG_KIND.get(str(run_rec.get("dag_name") or "").lower(), "iso")
            cls.render_run_detail_page(run_rec, index, out_dir / cls.detail_page_relpath(knd, str(run_rec["run_id"])), root_dir, depth=1, link_ctx=ctx); n_runs += 1
        return {"overture_datasets": n_ov, "infra_revisions": n_ir, "runs": n_runs, "total": n_ov + n_ir + n_runs}
