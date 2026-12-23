#!/usr/bin/env python3
# tools/batch_spawn_plan.py
"""[ORCH-BATCH-01] CLI entrypoint spawning WRITE_COMMIT child batches (or NO_OP_CLEAN) from READ_ONLY_PLAN reports."""

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from tools.base_tool import BaseCLITool
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import NO_OP_CLEAN_STATUS


class BatchSpawnPlanTool(BaseCLITool):
    """[ORCH-BATCH-01] CLI tool wrapping BatchSchedulerTool.spawn_plan_from_report with Tier-1 healing."""

    def execute(
        self,
        batch_dir: Path,
        seq: str,
        report_file: Optional[Path] = None,
        auto_start: bool = False,
        dry_run: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """[ORCH-BATCH-01] Spawns child WRITE_COMMIT batches or handles NO_OP_CLEAN with Tier-1 recovery."""
        scheduler = BatchSchedulerTool(
            orchestrator_root=self.orchestrator_root,
            repo_root=self.repo_root,
            config=self.config,
            ssot_dir=self.ssot_dir,
        )
        try:
            return scheduler.spawn_plan_from_report(
                batch_dir=batch_dir,
                seq=seq,
                report_path=report_file,
                auto_start=auto_start,
                dry_run=dry_run,
            )
        except (ValueError, RuntimeError) as exc:
            raw_msg = str(exc)
            tagged_msg = raw_msg if "[ORCH-BATCH-01]" in raw_msg else f"[ORCH-BATCH-01] {raw_msg}"
            if not dry_run:
                cls_res = scheduler.classify_premature_exit(
                    phase="spawn",
                    mode="READ_ONLY_PLAN",
                    exit_code=1,
                    stderr_text=raw_msg,
                )
                if cls_res["category"] == "recoverable_deterministic":
                    bdir = batch_dir if batch_dir.is_absolute() else (scheduler.repo_root / batch_dir)
                    rep_target = report_file
                    if rep_target is None and bdir.is_dir():
                        matched_steps = sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())
                        if matched_steps:
                            rep_target = matched_steps[0] / "final_report.md"
                    heal_res = scheduler.apply_tier1_deterministic_heal(
                        phase="spawn",
                        mode="READ_ONLY_PLAN",
                        batch_dir=batch_dir,
                        seq=seq,
                        target_path=rep_target,
                        stderr_text=raw_msg,
                    )
                    if heal_res["healed"]:
                        return scheduler.spawn_plan_from_report(
                            batch_dir=batch_dir,
                            seq=seq,
                            report_path=report_file,
                            auto_start=auto_start,
                            dry_run=dry_run,
                        )
            if isinstance(exc, ValueError):
                raise ValueError(tagged_msg) from exc
            raise RuntimeError(tagged_msg) from exc


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-BATCH-01] CLI entry point for auto-spawning WRITE_COMMIT batches from READ_ONLY_PLAN reports."""
    parser = argparse.ArgumentParser(
        description="[ORCH-BATCH-01] Spawn WRITE_COMMIT child batches (or close NO_OP_CLEAN) from a READ_ONLY_PLAN report."
    )
    parser.add_argument("--batch-dir", required=True, type=str, help="Parent batch directory path.")
    parser.add_argument("--seq", required=True, type=str, help="Parent step sequence ID (e.g. '01').")
    parser.add_argument("--report-file", default=None, type=str, help="Optional explicit path to final_report.md.")
    parser.add_argument("--auto-start", action="store_true", help="Start detached worker if none is running.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and preview without disk mutations.")
    parser.add_argument("--repo-root", dest="repo_root", default=None, type=str, help="Parent repository root directory.")
    parser.add_argument("--orchestrator-root", dest="orchestrator_root", default=None, type=str, help="Orchestrator root directory.")
    args = parser.parse_args(argv)
    tool = BatchSpawnPlanTool(
        orchestrator_root=Path(args.orchestrator_root) if args.orchestrator_root else None,
        repo_root=Path(args.repo_root) if args.repo_root else None,
    )
    try:
        res = tool.execute(
            batch_dir=Path(args.batch_dir),
            seq=args.seq,
            report_file=Path(args.report_file) if args.report_file else None,
            auto_start=args.auto_start,
            dry_run=args.dry_run,
        )
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    if res is None:
        print(f"⚪ [BATCH AUTO-SPAWN] No AUTO_PLAN_MANIFEST found for seq={args.seq} in {args.batch_dir}; nothing to spawn.")
    elif res.get("no_op_clean") or res.get("status") == NO_OP_CLEAN_STATUS:
        print(f"🟢 [NO_OP_CLEAN AUTO-SPAWN] parent={res['parent_batch_id']} (depth={res['spawn_depth']}) — {res.get('reason', '')}")
    elif res.get("dry_run"):
        print(f"🔍 [DRY-RUN AUTO-SPAWN] parent={res['parent_batch_id']} -> ids={','.join(res['mission_ids'])} (depth={res['spawn_depth']})")
    return 0


__all__ = ["BatchSpawnPlanTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
