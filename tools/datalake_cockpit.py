# tools/datalake_cockpit.py

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.stats.stats_ascii_formatter import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.datalake_cockpit import (
    CockpitCoherenceMixin, CockpitE2eBaselineMixin, CockpitE2eIndexerMixin,
    CockpitE2eIngestionMixin, CockpitHtmlRenderer, CockpitReleasePinsMixin, CockpitRunsIndexerMixin, CockpitStoreScannerMixin,
)


DEFAULT_COCKPIT_REL_DIR = Path("data") / "cockpit"


class DatalakeCockpitTool(
    CockpitHtmlRenderer,
    CockpitReleasePinsMixin,
    CockpitE2eIngestionMixin,
    CockpitE2eBaselineMixin,
    CockpitE2eIndexerMixin,
    CockpitCoherenceMixin,
    CockpitRunsIndexerMixin,
    CockpitStoreScannerMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-12] Datalake Cockpit O(1) V3 store scanner, 9-key triangle coherence engine & offline HTML portal renderer."""

    def resolve_default_out_dir(self) -> Path:
        if "global.data_dir" in self.config and str(self.config["global.data_dir"]).strip():
            raw_data = Path(str(self.config["global.data_dir"]).strip().strip('"').strip("'"))
            return (raw_data if raw_data.is_absolute() else (self.root_dir / raw_data)) / "cockpit"
        return self.root_dir / DEFAULT_COCKPIT_REL_DIR

    def build_index(self, include_archive: bool = True) -> Dict[str, Any]:
        t0 = time.perf_counter()
        overture_store = self.scan_overture_store(self.root_dir, self.config)
        infra_store = self.scan_infra_store(self.root_dir, self.config, overture_store=overture_store)
        runs_bundle = self.scan_runs_index(self.root_dir, self.config, include_archive=include_archive)
        triangle = self.evaluate_triangle_coherence(overture_store, infra_store)

        cache_memo: Dict[Tuple[str, str, str, Tuple[str, ...]], str] = {}
        coherence_counts: Dict[str, int] = {"ALIGNED": 0, "DRIFTED": 0, "TRIANGLE_DRIFT": 0}
        runs_list: List[Dict[str, Any]] = runs_bundle["runs"]
        for run_rec in runs_list:
            coh = self.evaluate_run_9key_matrix(run_rec, overture_store, infra_store, triangle, cache_memo)
            run_rec["coherence_status"] = coh["coherence_status"]
            run_rec["coherence"] = coh
            c_key = str(coh["coherence_status"])
            coherence_counts[c_key] = coherence_counts.get(c_key, 0) + 1

        relations = self.build_bidirectional_relation_graph(overture_store, infra_store, runs_list)
        e2e_timeline = self.attach_e2e_ingestion_to_timeline(self.root_dir, self.config, self.build_e2e_crescendo_timeline(self.root_dir, self.config, overture_store, infra_store, runs_list))
        counts = runs_bundle["counts"]
        summary: Dict[str, Any] = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(), "elapsed_s": round(time.perf_counter() - t0, 3),
            "triangle_status": triangle["triangle_status"], "drift_reasons": triangle["drift_reasons"],
            "overture_active_release": overture_store["active_release"], "overture_datasets_count": len(overture_store["datasets"]),
            "overture_revisions_count": len(overture_store["revisions"]), "infra_revision_id": infra_store["revision_id"],
            "infra_cache_layout": infra_store["cache_layout"], "infra_compiled_tiles": infra_store["compiled_tiles_count"],
            "infra_complete_4_tables_status": infra_store["complete_4_tables_status"], "stale_hash_total": infra_store["stale_hash_total"],
            "infra_revisions_count": len(infra_store["revisions"]), "runs_total": counts["total"], "runs_active": counts["active"],
            "runs_archived": counts["archived"], "runs_by_dag": counts["by_dag"],
            "runs_by_traceability_source": counts["by_traceability_source"], "coherence_counts": coherence_counts,
            "cache_memo_size": len(cache_memo), "batches_count": len(runs_bundle["batches"]),
            "e2e_drops_count": e2e_timeline["summary"]["drops_count"], "e2e_corridor_runs": e2e_timeline["summary"]["corridor_runs_total"],
            "pinned_releases_count": e2e_timeline["summary"]["pinned_releases_count"], "pinned_betas_count": e2e_timeline["summary"]["pinned_betas_count"],
            "latest_release_id": e2e_timeline["summary"]["latest_release_id"],
        }
        return {"summary": summary, "triangle": triangle, "overture": overture_store, "infra": infra_store, "runs": runs_list, "batches": runs_bundle["batches"], "relations": relations, "e2e_timeline": e2e_timeline, "pinned_releases": e2e_timeline["pinned_releases"]}

    def render_html_portal(
        self, index: Mapping[str, Any], out_dir: Optional[Path] = None, snapshot_run: Optional[str] = None
    ) -> Dict[str, Any]:
        if snapshot_run is not None:
            target_run = next((r for r in index["runs"] if str(r.get("run_id")) == snapshot_run), None)
            if target_run is None:
                raise ValueError(f"[TOOL-DEVEX-12] Snapshot run '{snapshot_run}' not found in indexed runs.")
            snap_dir = out_dir if out_dir is not None else (self.root_dir / str(target_run["run_rel_path"]) / "reports/cockpit")
            self.write_cockpit_assets(snap_dir)
            idx_p = self.render_run_detail_page(target_run, index, snap_dir / "index.html", self.root_dir, depth=0)
            return {
                "mode": "snapshot",
                "run_id": snapshot_run,
                "out_dir": snap_dir.as_posix(),
                "index_html": idx_p.as_posix(),
                "pages_count": 1,
            }
        portal_dir = out_dir if out_dir is not None else self.resolve_default_out_dir()
        self.write_cockpit_assets(portal_dir)
        idx_p = self.render_index_page(index, portal_dir, self.root_dir)
        self.render_overture_page(index, portal_dir, self.root_dir)
        self.render_infra_page(index, portal_dir, self.root_dir)
        self.render_iso_page(index, portal_dir, self.root_dir)
        self.render_e2e_page(index, portal_dir, self.root_dir)
        detail_counts = self.render_all_detail_pages(index, portal_dir, self.root_dir)
        dag_kind = {"iso": "iso", "infra": "infra_run", "overture": "ov_run", "exports": "exp_run"}
        expected_details: Set[str] = {Path(self.detail_page_relpath("ov_ds", str(ds_rec["key"]))).name for ds_rec in index["overture"]["datasets"].values()}
        for rev_rec in (index["infra"].get("revisions") or []):
            rv_id = str(rev_rec.get("revision_id") or "").strip()
            if rv_id: expected_details.add(Path(self.detail_page_relpath("infra_rev", rv_id)).name)
        act_rv = str(index["infra"].get("revision_id") or "").strip()
        if act_rv: expected_details.add(Path(self.detail_page_relpath("infra_rev", act_rv)).name)
        for run_rec in index["runs"]:
            knd = dag_kind.get(str(run_rec.get("dag_name") or "").lower(), "iso")
            expected_details.add(Path(self.detail_page_relpath(knd, str(run_rec["run_id"]))).name)
        pruned_detail_pages = 0
        details_dir = portal_dir / "details"
        if details_dir.is_dir():
            for entry in sorted(details_dir.iterdir()):
                if entry.is_file() and ((entry.suffix == ".html" and entry.name not in expected_details) or ".tmp." in entry.name):
                    entry.unlink(missing_ok=True)
                    pruned_detail_pages += 1
        for scan_dir in (portal_dir, portal_dir / "assets"):
            if scan_dir.is_dir():
                for entry in scan_dir.iterdir():
                    if entry.is_file() and ".tmp." in entry.name:
                        entry.unlink(missing_ok=True)
        return {
            "mode": "portal",
            "out_dir": portal_dir.as_posix(),
            "index_html": idx_p.as_posix(),
            "overview_pages": 5,
            "detail_counts": detail_counts,
            "pruned_detail_pages": pruned_detail_pages,
            "pages_count": 5 + int(detail_counts["total"]),
        }

    def execute(
        self,
        include_archive: bool = True,
        json_summary: bool = False,
        out_dir: Optional[Path] = None,
        snapshot_run: Optional[str] = None,
    ) -> Dict[str, Any]:
        index = self.build_index(include_archive=include_archive)
        if out_dir is not None or snapshot_run is not None:
            if out_dir is None and snapshot_run is not None:
                target_run = next((r for r in index["runs"] if str(r.get("run_id")) == snapshot_run), None)
                if target_run is None:
                    raise ValueError(f"[TOOL-DEVEX-12] Snapshot run '{snapshot_run}' not found in indexed runs.")
                target_out = self.root_dir / str(target_run["run_rel_path"]) / "reports/cockpit"
            else:
                p_out = Path(out_dir)  # type: ignore[arg-type]
                target_out = p_out if p_out.is_absolute() else (self.root_dir / p_out)
            index["rendered_portal"] = self.render_html_portal(index, target_out, snapshot_run=snapshot_run)

        if json_summary:
            ov_ds_summary = {
                k: {"total_rows": v["total_rows"], "overture_origins_hash": v["overture_origins_hash"], "overture_targets_hash": v["overture_targets_hash"], "present_count": v["present_count"], "legacy_absent_count": v["legacy_absent_count"], "derived_statuses": {dk: dv["status"] for dk, dv in v["derived_manifests"].items()}}
                for k, v in index["overture"]["datasets"].items()
            }
            compact: Dict[str, Any] = {
                "summary": index["summary"], "triangle": index["triangle"],
                "overture": {"active_release": index["overture"]["active_release"], "schema_version": index["overture"]["schema_version"], "revision_id": index["overture"]["revision_id"], "symlink_target": index["overture"]["symlink_target"], "datasets": ov_ds_summary},
                "infra": {"schema_version": index["infra"]["schema_version"], "cache_layout": index["infra"]["cache_layout"], "revision_id": index["infra"]["revision_id"], "active_gtfs_profile": index["infra"]["active_gtfs_profile"], "compiled_tiles_count": index["infra"]["compiled_tiles_count"], "stale_hash_total": index["infra"]["stale_hash_total"], "complete_4_tables_status": index["infra"]["complete_4_tables_status"], "hashes": index["infra"]["hashes"], "tables": index["infra"]["tables"]},
                "recent_runs": [{"run_id": r["run_id"], "dag_name": r["dag_name"], "coherence_status": r["coherence_status"], "build_id": r["build_id"], "lot_id": r["lot_id"], "batch_id": r["batch_id"], "traceability_source": r["traceability_source"], "expected_cache_res6_hash": r["coherence"]["expected_cache_res6_hash"]} for r in index["runs"][:10]],
                "e2e_timeline": {"summary": index["e2e_timeline"]["summary"], "drops": [{"drop_key": d["drop_key"], "is_active": d["is_active"], "classification": (d.get("e2e_baseline") or {}).get("classification", ""), "reconstructed_duration_s": (d.get("e2e_ingestion") or {}).get("total_duration_s"), "counts": d["counts"], "infra_high_water_tiles": d["infra_high_water_tiles"], "infra_coverage_pct": d["infra_coverage_pct"], "iso_max_tiles": d["iso_max_tiles"], "iso_coverage_pct": d["iso_coverage_pct"], "gaps_count": len(d["gaps"])} for d in index["e2e_timeline"]["drops"]]},
                "pinned_releases": {"latest_release_id": index["pinned_releases"]["latest_release_id"], "counts": index["pinned_releases"]["counts"], "official_releases": [{"release_id": r["release_id"], "is_latest": r["is_latest"], "parent": r["parent"], "promotion_mode": r["promotion_mode"], "build_id": r["build_id"], "git_commit": r["git_commit"]} for r in index["pinned_releases"]["official_releases"]], "betas": [{"release_id": b["release_id"], "parent": b["parent"], "own": b["own"], "build_id": b["build_id"]} for b in index["pinned_releases"]["betas"]]},
            }
            if "rendered_portal" in index:
                compact["rendered_portal"] = index["rendered_portal"]
            print(json.dumps(compact, indent=2, sort_keys=True))
            return index

        s = index["summary"]
        rows: List[Tuple[str, ...]] = [
            ("Triangle Status", str(s["triangle_status"]), ", ".join(s["drift_reasons"]) or "OK"),
            ("OVERTURE v3", f"{s['overture_active_release']} ({s['overture_datasets_count']} datasets)", f"revs={s['overture_revisions_count']}"),
            ("INFRA v3", f"{s['infra_cache_layout']} | {s['infra_compiled_tiles']}t | 4T={s['infra_complete_4_tables_status']}", f"stale={s['stale_hash_total']}, revs={s['infra_revisions_count']}"),
            ("Capsules", f"total={s['runs_total']} (active={s['runs_active']}, arch={s['runs_archived']})", f"dag={s['runs_by_dag']}"),
            ("Coherence 9-Key", f"ALIGNED={s['coherence_counts']['ALIGNED']} DRIFTED={s['coherence_counts']['DRIFTED']} TRI={s['coherence_counts']['TRIANGLE_DRIFT']}", f"memo={s['cache_memo_size']}, {s['elapsed_s']:.3f}s"),
        ]
        if "rendered_portal" in index:
            rp = index["rendered_portal"]
            rows.append(("HTML Portal", f"mode={rp['mode']} | pages={rp['pages_count']}", str(rp["index_html"])))
        print(f"=== DATALAKE COCKPIT INDEX [TOOL-DEVEX-12] ===\n{format_ascii_table(('Domain', 'State', 'Details'), rows)}")
        return index


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-12] Datalake Cockpit O(1) index builder, 9-key triangle coherence & offline HTML portal renderer.")
    parser.add_argument("--root-dir", type=str, default=None, help="Optional workspace root directory.")
    parser.add_argument("--include-archive", dest="include_archive", action="store_true", default=True, help="Include _archive/ capsules (default: True).")
    parser.add_argument("--no-archive", dest="include_archive", action="store_false", help="Exclude _archive/ capsules.")
    parser.add_argument("--json-summary", action="store_true", help="Emit compact JSON summary to stdout.")
    parser.add_argument("--out", type=str, default=None, help="Output directory for offline multi-page HTML portal (or snapshot target).")
    parser.add_argument("--snapshot-run", type=str, default=None, help="Render standalone offline snapshot for a single run_id (defaults to <run_dir>/reports/cockpit).")
    args = parser.parse_args(argv)
    root = Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent
    out_p = Path(args.out) if args.out else None
    DatalakeCockpitTool(root_dir=root).execute(
        include_archive=bool(args.include_archive),
        json_summary=bool(args.json_summary),
        out_dir=out_p,
        snapshot_run=args.snapshot_run,
    )
    return 0


__all__ = ["DEFAULT_COCKPIT_REL_DIR", "DatalakeCockpitTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
