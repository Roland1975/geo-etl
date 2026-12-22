# tools/mixins/datalake_cockpit/mixin_cockpit_link_helpers.py

import html
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple
from urllib.parse import quote

_OV_HASH_KEYS: Tuple[str, ...] = ("overture_origins_hash", "overture_targets_hash")
_INFRA_HASH_KEYS: Tuple[str, ...] = ("routing_cfg_hash", "osm_pbf_hash", "osm_graph_hash", "gtfs_bundle_hash", "tiles_hash", "valhalla_graph_hash", "cache_res6_hash")
_EMPTY_TOKENS = frozenset({"", "-", "missing", "n/a", "none"})


class CockpitLinkHelpersMixin:
    """[TOOL-DEVEX-12] Universal relative disk link builder (0 file://) and clickable hash/entity link resolver."""

    @staticmethod
    def rel_fs_href(page_path: Path, target_path: Path) -> str:
        rel_log = os.path.relpath(os.path.abspath(str(target_path)), os.path.abspath(str(page_path.parent)))
        rel_res = os.path.relpath(str(target_path.resolve()), str(page_path.parent.resolve()))
        best = min((rel_log, rel_res), key=lambda r: (r.split(os.sep).count(".."), len(r)))
        posix_rel = best.replace(os.sep, "/")
        return f"{posix_rel}/" if (target_path.is_dir() and not posix_rel.endswith("/")) else posix_rel

    @classmethod
    def build_link_context(cls: Any, index: Mapping[str, Any], root_dir: Path) -> Dict[str, Any]:
        ov, inf, runs, tri = index["overture"], index["infra"], index["runs"], index["triangle"]
        ov_datasets: Mapping[str, Any] = ov.get("datasets") or {}
        idx_ds: Set[str] = set(ov_datasets.keys())
        act_rev_id = str(inf.get("revision_id") or "").strip()
        revs_all: List[Mapping[str, Any]] = ([inf] if act_rev_id else []) + [
            rv for rv in (inf.get("revisions") or []) if str(rv.get("revision_id") or "").strip() not in ("", act_rev_id)
        ]
        idx_revs: Set[str] = {str(r.get("revision_id") or "").strip() for r in revs_all if str(r.get("revision_id") or "").strip()}
        idx_runs: Dict[str, str] = {str(r["run_id"]): str(r.get("dag_name") or "").lower() for r in runs}

        ov_manifest_p = root_dir / str(ov.get("manifest_path") or "data/in/overture/manifests/overture_manifest.json")
        infra_manifest_p = root_dir / str(inf.get("manifest_path") or "data/infra/manifests/infra_manifest.json")
        ov_base_dir = ov_manifest_p.parent.parent
        ov_ds_dir_map: Dict[str, Path] = {}
        for dk, ds_rec in ov_datasets.items():
            ds_dir = ov_base_dir / str(ds_rec.get("release") or "") / str(ds_rec.get("dataset") or "")
            if not ds_dir.is_dir():
                for dm in (ds_rec.get("derived_manifests") or {}).values():
                    if isinstance(dm, Mapping) and dm.get("path") and len((mp := root_dir / str(dm["path"])).parents) >= 3:
                        ds_dir = mp.parents[2]
                        break
            ov_ds_dir_map[str(dk)] = ds_dir

        tmi: Mapping[str, Any] = inf.get("tile_meta_index") or {}
        act_prof = str(inf.get("active_gtfs_profile") or "").strip()
        prof_ent: Mapping[str, Any] = tmi.get(act_prof) or (next(iter(tmi.values()), {}) if tmi else {})
        infra_table_dirs: Dict[str, Path] = {
            str(tn): (Path(str(td)) if Path(str(td)).is_absolute() else (root_dir / str(td)))
            for tn, td in (prof_ent.get("table_dirs") or {}).items()
        }

        ov_hash_to_ds: Dict[Tuple[str, str], str] = {}
        for ds_rec in sorted(ov_datasets.values(), key=lambda x: (not bool(x.get("is_active_release")), str(x.get("key")))):
            for hk in _OV_HASH_KEYS:
                if hv := str(ds_rec.get(hk) or "").strip().lower():
                    ov_hash_to_ds.setdefault((hk, hv), str(ds_rec["key"]))

        ov_hash_to_run: Dict[Tuple[str, str], str] = {}
        infra_hash_to_run: Dict[Tuple[str, str], str] = {}
        for r in runs:
            rid, dgn, rh = str(r["run_id"]), str(r.get("dag_name") or "").lower(), (r.get("hashes") or {})
            if dgn == "overture":
                for hk in _OV_HASH_KEYS:
                    if hv := str(rh.get(hk) or "").strip().lower(): ov_hash_to_run.setdefault((hk, hv), rid)
            elif dgn == "infra":
                for hk in _INFRA_HASH_KEYS:
                    if hv := str(rh.get(hk) or "").strip().lower(): infra_hash_to_run.setdefault((hk, hv), rid)

        infra_hash_to_rev: Dict[Tuple[str, str], str] = {}
        rev_hashes: Dict[str, Dict[str, str]] = {}
        for rv in revs_all:
            rv_id = str(rv.get("revision_id") or "").strip()
            rev_hashes[rv_id] = {hk: str((rv.get("hashes") or {}).get(hk) or "").strip().lower() for hk in _INFRA_HASH_KEYS}
            for hk, hv in rev_hashes[rv_id].items():
                if hv: infra_hash_to_rev.setdefault((hk, hv), rv_id)

        batch_report_map: Dict[str, Path] = {}
        for rec in (*runs, *(index.get("batches") or [])):
            rp_s = str(rec.get("report_path") or "").strip()
            if not rp_s: continue
            rp = Path(rp_s) if Path(rp_s).is_absolute() else (root_dir / rp_s)
            if not rp.is_file(): continue
            for kn in ("batch_id", "lot_id", "build_id"):
                kv = str(rec.get(kn) or "").strip()
                if kv and kv.lower() != "manual": batch_report_map.setdefault(kv, rp)

        active_ov_ds_key = str(tri.get("active_dataset_key") or "").strip()
        if active_ov_ds_key not in idx_ds and idx_ds:
            active_ov_ds_key = next((str(d["key"]) for d in ov_datasets.values() if d.get("is_active_release")), "")
        return {
            "idx_ds": idx_ds, "idx_revs": idx_revs, "idx_runs": idx_runs, "ov_datasets": ov_datasets,
            "active_ov_ds_key": active_ov_ds_key, "active_infra_rev_id": act_rev_id,
            "ov_manifest_p": ov_manifest_p, "infra_manifest_p": infra_manifest_p,
            "ov_ds_dir_map": ov_ds_dir_map, "infra_table_dirs": infra_table_dirs,
            "ov_hash_to_ds": ov_hash_to_ds, "ov_hash_to_run": ov_hash_to_run,
            "infra_hash_to_rev": infra_hash_to_rev, "infra_hash_to_run": infra_hash_to_run,
            "rev_hashes": rev_hashes, "batch_report_map": batch_report_map,
        }

    @classmethod
    def render_hash_link(
        cls: Any, key: str, digest: str, page_path: Path, depth: int, ctx: Mapping[str, Any],
        is_snapshot: bool = False, is_active_col: bool = False,
        run_rec: Optional[Mapping[str, Any]] = None, relations: Optional[Mapping[str, Any]] = None,
    ) -> str:
        raw, pfx, href = str(digest or "").strip(), "../" * max(0, int(depth)), ""
        d = raw.lower()
        if d in _EMPTY_TOKENS: return f"<code>{html.escape(raw or 'MISSING', quote=True)}</code>"
        esc_d = html.escape(raw, quote=True)

        if key in _OV_HASH_KEYS:
            run_dk = f"{run_rec.get('overture_release') or ''}/{run_rec.get('overture_dataset') or ''}".strip("/") if run_rec else ""
            if is_snapshot:
                cand_dk = run_dk if run_dk in ctx["ov_ds_dir_map"] else (ctx["ov_hash_to_ds"].get((key, d)) or ctx["active_ov_ds_key"])
                ds_dir: Optional[Path] = ctx["ov_ds_dir_map"].get(cand_dk)
                cands: List[Path] = (([ds_dir / "derived/routing/origins_manifest.json"] if key == "overture_origins_hash" else []) + [ds_dir / "derived/routing/routing_manifest.json", ds_dir / "dataset_manifest.json"]) if ds_dir is not None else []
                cands.append(ctx["ov_manifest_p"])
                href = next((cls.rel_fs_href(page_path, cp) for cp in cands if cp.is_file()), "")
            else:
                tk, ti, ov_m = "", "", ctx["ov_datasets"]
                act_dk = str(ctx["active_ov_ds_key"] or "")
                if not is_active_col and run_dk in ctx["idx_ds"] and str(ov_m[run_dk].get(key) or "").strip().lower() == d: tk, ti = "ov_ds", run_dk
                elif is_active_col and act_dk in ctx["idx_ds"] and str(ov_m[act_dk].get(key) or "").strip().lower() == d: tk, ti = "ov_ds", act_dk
                elif (m_ds := ctx["ov_hash_to_ds"].get((key, d))) and m_ds in ctx["idx_ds"]: tk, ti = "ov_ds", m_ds
                elif (m_run := ctx["ov_hash_to_run"].get((key, d))) and m_run in ctx["idx_runs"]: tk, ti = "ov_run", m_run
                elif not is_active_col and run_dk in ctx["idx_ds"]: tk, ti = "ov_ds", run_dk
                elif is_active_col and act_dk in ctx["idx_ds"]: tk, ti = "ov_ds", act_dk
                href = (cls.detail_page_relpath(tk, ti).split("/", 1)[1] if depth == 1 else f"{pfx}{cls.detail_page_relpath(tk, ti)}") if tk else f"{pfx}overture.html?q={quote(d, safe='')}"
        elif is_snapshot:
            if ctx["infra_manifest_p"].is_file(): href = cls.rel_fs_href(page_path, ctx["infra_manifest_p"])
        else:
            up_revs: List[str] = []
            up_runs: List[str] = []
            if run_rec and relations:
                rid, dgn = str(run_rec.get("run_id") or ""), str(run_rec.get("dag_name") or "").lower()
                if dgn == "iso":
                    up_i = relations["iso_run_to_upstream"].get(rid) or {}
                    up_revs, up_runs = list(up_i.get("infra_revision_ids") or []), list(up_i.get("infra_run_ids") or [])
                elif dgn == "infra":
                    up_revs, up_runs = list((relations["infra_run_to_upstream"].get(rid) or {}).get("produced_revision_ids") or []), [rid]
            act_rev, tk, ti = str(ctx["active_infra_rev_id"] or ""), "", ""
            if not is_active_col:
                for rv in up_revs:
                    if rv in ctx["idx_revs"] and ctx["rev_hashes"].get(rv, {}).get(key) == d:
                        tk, ti = "infra_rev", rv
                        break
            if not tk and (m_rv := ctx["infra_hash_to_rev"].get((key, d))) and m_rv in ctx["idx_revs"]: tk, ti = "infra_rev", m_rv
            elif not tk and (m_ir := ctx["infra_hash_to_run"].get((key, d))) and m_ir in ctx["idx_runs"]: tk, ti = "infra_run", m_ir
            elif not tk and (is_active_col or key == "cache_res6_hash"):
                if is_active_col and act_rev in ctx["idx_revs"]: tk, ti = "infra_rev", act_rev
                elif up_revs and up_revs[0] in ctx["idx_revs"]: tk, ti = "infra_rev", up_revs[0]
                elif up_runs and up_runs[0] in ctx["idx_runs"]: tk, ti = "infra_run", up_runs[0]
                elif act_rev in ctx["idx_revs"]: tk, ti = "infra_rev", act_rev
            href = (cls.detail_page_relpath(tk, ti).split("/", 1)[1] if depth == 1 else f"{pfx}{cls.detail_page_relpath(tk, ti)}") if tk else f"{pfx}infra.html?q={quote(d, safe='')}"
        return f'<a href="{html.escape(href, quote=True)}"><code>{esc_d}</code></a>' if href else f"<code>{esc_d}</code>"

    @classmethod
    def render_entity_link(
        cls: Any, kind: str, value: str, page_path: Path, depth: int, ctx: Mapping[str, Any],
        is_snapshot: bool = False, fallback_page: str = "", fallback_path: Optional[Path] = None,
        code: bool = True, label: str = "",
    ) -> str:
        raw, disp = str(value or "").strip(), str(label or str(value or "").strip())
        inner = f"<code>{html.escape(disp or '-', quote=True)}</code>" if code else html.escape(disp or "-", quote=True)
        if kind != "file" and raw.lower() in _EMPTY_TOKENS: return inner
        pfx, href = "../" * max(0, int(depth)), ""
        if kind == "file":
            tp = fallback_path if fallback_path is not None else (Path(raw) if raw else None)
            if tp is not None and tp.exists(): href = cls.rel_fs_href(page_path, tp)
        elif is_snapshot:
            if kind == "trace" and (rp := ctx["batch_report_map"].get(raw)) is not None and rp.is_file(): href = cls.rel_fs_href(page_path, rp)
            elif fallback_path is not None and fallback_path.exists(): href = cls.rel_fs_href(page_path, fallback_path)
        elif kind in ("ov_ds", "infra_rev", "infra_run", "ov_run", "iso", "exp_run"):
            is_val = (raw in ctx["idx_ds"]) if kind == "ov_ds" else ((raw in ctx["idx_revs"]) if kind == "infra_rev" else (raw in ctx["idx_runs"]))
            if is_val:
                relp = cls.detail_page_relpath(kind, raw)
                href = relp.split("/", 1)[1] if depth == 1 else f"{pfx}{relp}"
            elif fallback_path is not None and fallback_path.exists(): href = cls.rel_fs_href(page_path, fallback_path)
            elif fallback_page: href = f"{pfx}{fallback_page}?q={quote(raw, safe='')}"
        elif kind == "trace":
            if (rp := ctx["batch_report_map"].get(raw)) is not None and rp.is_file(): href = cls.rel_fs_href(page_path, rp)
            elif fallback_path is not None and fallback_path.exists(): href = cls.rel_fs_href(page_path, fallback_path)
            elif fallback_page: href = f"{pfx}{fallback_page}?q={quote(raw, safe='')}"
        elif kind == "filter":
            if fallback_page: href = f"{pfx}{fallback_page}?q={quote(raw, safe='')}"
            elif fallback_path is not None and fallback_path.exists(): href = cls.rel_fs_href(page_path, fallback_path)
        return f'<a href="{html.escape(href, quote=True)}">{inner}</a>' if href else inner
