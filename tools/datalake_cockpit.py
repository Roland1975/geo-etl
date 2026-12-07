# tools/datalake_cockpit.py

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.stats.stats_ascii_formatter import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.datalake_cockpit import (
    CockpitCoherenceMixin,
    CockpitRunsIndexerMixin,
    CockpitStoreScannerMixin,
)


class DatalakeCockpitTool(
    CockpitCoherenceMixin,
    CockpitRunsIndexerMixin,
    CockpitStoreScannerMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-12] Read-only Datalake Cockpit index builder, O(1) V3 store scanner and 9-key triangle coherence engine."""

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
        }
        return {"summary": summary, "triangle": triangle, "overture": overture_store, "infra": infra_store, "runs": runs_list, "batches": runs_bundle["batches"], "relations": relations}

    def execute(self, include_archive: bool = True, json_summary: bool = False) -> Dict[str, Any]:
        index = self.build_index(include_archive=include_archive)
        if json_summary:
            ov_ds_summary = {
                k: {"total_rows": v["total_rows"], "overture_origins_hash": v["overture_origins_hash"], "overture_targets_hash": v["overture_targets_hash"], "present_count": v["present_count"], "legacy_absent_count": v["legacy_absent_count"], "derived_statuses": {dk: dv["status"] for dk, dv in v["derived_manifests"].items()}}
                for k, v in index["overture"]["datasets"].items()
            }
            compact = {
                "summary": index["summary"], "triangle": index["triangle"],
                "overture": {"active_release": index["overture"]["active_release"], "schema_version": index["overture"]["schema_version"], "revision_id": index["overture"]["revision_id"], "symlink_target": index["overture"]["symlink_target"], "datasets": ov_ds_summary},
                "infra": {"schema_version": index["infra"]["schema_version"], "cache_layout": index["infra"]["cache_layout"], "revision_id": index["infra"]["revision_id"], "active_gtfs_profile": index["infra"]["active_gtfs_profile"], "compiled_tiles_count": index["infra"]["compiled_tiles_count"], "stale_hash_total": index["infra"]["stale_hash_total"], "complete_4_tables_status": index["infra"]["complete_4_tables_status"], "hashes": index["infra"]["hashes"], "tables": index["infra"]["tables"]},
                "recent_runs": [{"run_id": r["run_id"], "dag_name": r["dag_name"], "coherence_status": r["coherence_status"], "build_id": r["build_id"], "lot_id": r["lot_id"], "batch_id": r["batch_id"], "traceability_source": r["traceability_source"], "expected_cache_res6_hash": r["coherence"]["expected_cache_res6_hash"]} for r in index["runs"][:10]],
            }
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
        print(f"=== DATALAKE COCKPIT INDEX [TOOL-DEVEX-12] ===\n{format_ascii_table(('Domain', 'State', 'Details'), rows)}")
        return index


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-12] Read-only Datalake Cockpit index builder & 9-key triangle coherence engine.")
    parser.add_argument("--root-dir", type=str, default=None, help="Optional workspace root directory.")
    parser.add_argument("--include-archive", dest="include_archive", action="store_true", default=True, help="Include _archive/ capsules (default: True).")
    parser.add_argument("--no-archive", dest="include_archive", action="store_false", help="Exclude _archive/ capsules.")
    parser.add_argument("--json-summary", action="store_true", help="Emit compact JSON summary to stdout.")
    args = parser.parse_args(argv)
    root = Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent
    DatalakeCockpitTool(root_dir=root).execute(include_archive=bool(args.include_archive), json_summary=bool(args.json_summary))
    return 0


__all__ = ["DatalakeCockpitTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
