#!/usr/bin/env python3
# tools/batch_spawn_plan.py
"""[TOOL-DEVEX-07] [TOOL-DEVEX-16] CLI entrypoint spawning WRITE_COMMIT child batches from READ_ONLY_PLAN (and legacy READ_ONLY) reports with bounded Tier-1 deterministic self-healing."""

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.batch_scheduler import BatchSchedulerTool


class BatchSpawnPlanTool(BaseCLITool):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] CLI tool wrapping BatchSchedulerTool.spawn_plan_from_report."""

    def execute(
        self,
        batch_dir: Path,
        seq: str,
        report_file: Optional[Path] = None,
        auto_start: bool = False,
        dry_run: bool = False,
    ) -> Optional[Dict[str, Any]]:
        scheduler = BatchSchedulerTool(root_dir=self.root_dir if self.root_dir != Path(".") else None, config=self.config)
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
            tagged_msg = raw_msg if "[TOOL-DEVEX-" in raw_msg else f"[TOOL-DEVEX-16] {raw_msg}"
            if not dry_run:
                cls_res = scheduler.classify_premature_exit(
                    phase="spawn",
                    mode="READ_ONLY_PLAN",
                    exit_code=1,
                    stderr_text=raw_msg,
                )
                if cls_res["category"] == "recoverable_deterministic":
                    bdir = batch_dir if batch_dir.is_absolute() else (scheduler.root_dir / batch_dir)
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
    parser = argparse.ArgumentParser(
        description="[TOOL-DEVEX-07] Spawn a WRITE_COMMIT child batch from a READ_ONLY_PLAN (or legacy READ_ONLY) report manifest (max_spawn_depth=1)."
    )
    parser.add_argument("--batch-dir", required=True, type=str, help="Parent batch directory path.")
    parser.add_argument("--seq", required=True, type=str, help="Parent step sequence ID (e.g. '01').")
    parser.add_argument("--report-file", default=None, type=str, help="Optional explicit path to final_report.md.")
    parser.add_argument("--auto-start", action="store_true", help="Start detached worker if none is running.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and preview without disk mutations.")
    args = parser.parse_args(argv)
    tool = BatchSpawnPlanTool()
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
    elif res.get("dry_run"):
        print(f"🔍 [DRY-RUN AUTO-SPAWN] parent={res['parent_batch_id']} -> ids={','.join(res['mission_ids'])} (depth={res['spawn_depth']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
