# tools/batch_scheduler_cli.py
"""[ORCH-BATCH-01] Argparse parser builder and CLI dispatcher for BatchSchedulerTool."""

import argparse, os, sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Type

from tools.mixins.batch_scheduler import (
    DEFAULT_CONVERSATIONS_KEEP_RECENT,
    DEFAULT_TARGET_NAME,
    VALID_EFFORT_LEVELS,
)

_ArgSpec = Tuple[Tuple[str, ...], Dict[str, Any]]
_EXEC_ARGS: Tuple[_ArgSpec, ...] = (
    (("--model",), {"default": None, "type": str}),
    (("--inv-model",), {"default": None, "type": str}),
    (("--run-model",), {"default": None, "type": str}),
    (("--effort",), {"default": None, "choices": list(VALID_EFFORT_LEVELS), "type": str}),
    (("--timeout",), {"default": None, "type": float}),
    (("--idle-timeout",), {"default": None, "type": float}),
    (("--ssot-dir",), {"dest": "ssot_dir", "default": argparse.SUPPRESS, "type": str}),
)
_SUB_SPECS: Tuple[Tuple[str, Tuple[_ArgSpec, ...]], ...] = (
    ("plan", (
        (("--ids",), {"required": True, "type": str}), (("--lot",), {"default": None, "type": int}),
        (("--runs",), {"default": None, "type": str}), (("--no-start",), {"action": "store_true"}),
        (("--head",), {"action": "store_true"}), (("--after",), {"default": None, "type": str}),
        (("--target",), {"default": DEFAULT_TARGET_NAME, "type": str}),
        (("--om-targets",), {"dest": "om_targets", "default": None, "type": str}),
    )),
    ("resume", ((("--id", "--lot"), {"dest": "id", "default": None, "type": str}), (("--reinv",), {"action": "store_true"}))),
    ("worker", ((("--start-id",), {"default": None, "type": str}), (("--resume",), {"action": "store_true"}), (("--reinv",), {"action": "store_true"}))),
    ("cancel", ((("--id", "--lot"), {"dest": "id", "required": True, "type": str}),)),
    ("stop", ((("--lot", "--id"), {"dest": "lot", "default": None, "type": str}),)),
    ("update", ((("--lot", "--id"), {"dest": "lot", "required": True, "type": str}), (("--status",), {"required": True, "type": str}))),
    ("delete", ((("--lot", "--id"), {"dest": "lot", "required": True, "type": str}),)),
    ("archive", ((("--lot", "--id"), {"dest": "lot", "required": True, "type": str}), (("--dry-run",), {"action": "store_true"}))),
    ("status", ((("--lot", "--id"), {"dest": "lot", "default": None, "type": str}),)),
    ("resolve-log", ((("--id", "--lot"), {"dest": "id", "default": None, "type": str}),)),
    ("format-commit", (
        (("--batch-dir",), {"required": True, "type": str}), (("--slug",), {"required": True, "type": str}),
        (("--type",), {"dest": "commit_type", "default": None, "type": str}),
        (("--scope",), {"default": None, "type": str}), (("--target",), {"default": None, "type": str}),
    )),
    ("export-reports", ((("--lot", "--id"), {"dest": "lot", "default": None, "type": str}), (("--output",), {"default": None, "type": str}))),
    ("update-state", (
        (("--batch-dir",), {"required": True, "type": str}), (("--seq",), {"required": True, "type": str}),
        (("--status",), {"required": True, "choices": ("PENDING", "RUNNING_INV", "RUNNING_RUN", "DONE", "FAILED", "ABORTED")}),
        (("--exit-code",), {"default": None, "type": int}), (("--commit-sha",), {"default": None, "type": str}),
    )),
    ("heal", (
        (("--batch-dir",), {"required": True, "type": str}), (("--seq",), {"required": True, "type": str}),
        (("--slug",), {"required": True, "type": str}), (("--phase",), {"required": True, "choices": ("run", "qa", "spawn", "om_lint")}),
        (("--mode",), {"required": True, "choices": ("WRITE_COMMIT", "READ_ONLY_PLAN", "READ_ONLY")}),
        (("--exit-code",), {"required": True, "type": int}), (("--stderr",), {"default": "", "type": str}),
        (("--run-model",), {"default": None, "type": str}), (("--effort",), {"default": None, "choices": list(VALID_EFFORT_LEVELS), "type": str}),
        (("--max-attempts",), {"default": None, "type": int}), (("--timeout",), {"default": None, "type": float}),
        (("--target",), {"default": None, "type": str}),
    )),
    ("agy-clean", (
        (("--keep-recent",), {"default": DEFAULT_CONVERSATIONS_KEEP_RECENT, "type": int}),
        (("--compact",), {"action": "store_true"}), (("--dry-run",), {"action": "store_true"}),
        (("--prune-orphan-brains",), {"action": "store_true"}),
        (("--min-age-hours",), {"default": None, "type": float}), (("--brain-dir",), {"default": None, "type": str}),
    )),
    ("check-scope", (
        (("--target",), {"default": DEFAULT_TARGET_NAME, "type": str}),
        (("--from-head",), {"dest": "from_head", "default": None, "type": str}),
        (("--to-head",), {"dest": "to_head", "default": "HEAD", "type": str}),
    )),
)


def build_arg_parser() -> argparse.ArgumentParser:
    """[ORCH-BATCH-01] Construct the unified BatchSchedulerTool CLI argument parser."""
    parser = argparse.ArgumentParser(description="[ORCH-BATCH-01] Unified Autonomous Multi-Target Batch Scheduler & Controller.")
    root_specs: Tuple[_ArgSpec, ...] = (
        (("--archive-lots",), {"default": None, "type": str}), (("--dry-run",), {"action": "store_true"}),
        (("--ssot-dir",), {"dest": "ssot_dir", "default": None, "type": str}),
        (("--repo-root",), {"dest": "repo_root", "default": None, "type": str}),
        (("--orchestrator-root",), {"dest": "orchestrator_root", "default": None, "type": str}),
    )
    for flags, kw in root_specs:
        parser.add_argument(*flags, **kw)
    sub = parser.add_subparsers(dest="cmd", required=False)
    for name, arg_specs in _SUB_SPECS:
        sp = sub.add_parser(name)
        for flags, kw in arg_specs:
            sp.add_argument(*flags, **kw)
        if name in {"plan", "resume", "worker"}:
            for flags, kw in _EXEC_ARGS:
                sp.add_argument(*flags, **kw)
        if name in {"plan", "resume"}:
            sp.add_argument("--bg", dest="bg", action="store_true", default=True)
            sp.add_argument("--fg", dest="bg", action="store_false")
        sp.add_argument("--repo-root", dest="repo_root", default=argparse.SUPPRESS, type=str)
        sp.add_argument("--orchestrator-root", dest="orchestrator_root", default=argparse.SUPPRESS, type=str)
    return parser


def run_cli(argv: Optional[List[str]] = None, tool_cls: Optional[Type[Any]] = None) -> int:
    """[ORCH-BATCH-01] Parse CLI arguments and dispatch to the requested BatchSchedulerTool subcommand."""
    if tool_cls is None:
        from tools.batch_scheduler import BatchSchedulerTool
        resolved_cls: Type[Any] = BatchSchedulerTool
    else:
        resolved_cls = tool_cls
    parser = build_arg_parser()
    args = parser.parse_args(list(sys.argv[1:]) if argv is None else list(argv))
    tool = resolved_cls(
        ssot_dir=Path(args.ssot_dir) if args.ssot_dir else None,
        repo_root=Path(args.repo_root) if args.repo_root else None,
        orchestrator_root=Path(args.orchestrator_root) if args.orchestrator_root else None,
    )
    if args.archive_lots or args.cmd == "archive":
        tool.archive_batches(args.archive_lots or args.lot, dry_run=args.dry_run)
        return 0
    if not args.cmd:
        parser.error("the following arguments are required: cmd or --archive-lots")
    cmd = str(args.cmd)
    if cmd == "plan":
        tool.plan_batch(args.ids, lot_override=args.lot, model=args.model, runs_str=args.runs, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, bg=args.bg, auto_start=not args.no_start, head=args.head, after=args.after, timeout=args.timeout, idle_timeout=args.idle_timeout, target=args.target, om_targets=args.om_targets)
    elif cmd == "resume":
        return int(tool.resume_batch(batch_id=args.id, reinv=args.reinv, bg=args.bg, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout))
    elif cmd == "worker":
        return int(tool.run_worker_loop(start_batch_id=args.start_id, resume=args.resume, reinv=args.reinv, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout))
    elif cmd == "cancel":
        c = tool.cancel_batch(args.id)
        print(f"🗑️ [BATCH CANCELLED] {c['batch_id']} (lot{c['lot']}.{int(c.get('lot_minor') or 0)})" if "batch_id" in c else f"🗑️ [BATCHES CANCELLED] {c['count']} lot(s): {', '.join(c['batch_ids'])}")
    elif cmd == "update": tool.update_batch_status(args.lot, args.status)
    elif cmd == "delete": tool.delete_batch(args.lot)
    elif cmd == "stop":
        pid = tool.stop_active_batch(lot_query=args.lot)
        print(f"🛑 [BATCH STOPPED] Terminated active worker PID={pid}" if pid is not None else (f"⚪ [BATCH STOPPED] Reconciled target '{args.lot}' without interrupting unrelated worker." if args.lot else "⚪ [BATCH STOPPED] No active worker PID; reconciled stale RUNNING states."))
    elif cmd == "status": print(tool.render_batch_status(lot_query=args.lot))
    elif cmd == "resolve-log":
        log_p, root_r = tool.resolve_batch_log_path(args.id).resolve(), tool.repo_root.resolve()
        print(log_p.as_posix() if os.environ.get("GEO_ETL_BATCH_ROOT", "").strip() else (log_p.relative_to(root_r).as_posix() if log_p.is_relative_to(root_r) else log_p.as_posix()))
    elif cmd == "export-reports":
        res = tool.export_batch_reports(lot_query=args.lot, output_path=args.output)
        print(f"📦 [BATCH REPORTS EXPORTED] lots={res['lots_count']} | reports={res['reports_found']}/{res['missions_total']} (missing={res['reports_missing']}) -> {res['output_path']}")
    elif cmd == "format-commit":
        print(tool.format_lot_commit_message(Path(args.batch_dir), args.slug, commit_type=args.commit_type, scope=args.scope, target=args.target))
    elif cmd == "heal":
        tool.resolve_target_spec(tool.repo_root, target_ref=args.target, orchestrator_root=tool.orchestrator_root)
        return int(tool.run_self_heal_recovery(Path(args.batch_dir), args.seq, args.slug, args.phase, args.mode, args.exit_code, stderr_text=args.stderr, run_model=args.run_model, effort=args.effort, max_attempts=args.max_attempts, heal_timeout=args.timeout, target=args.target))
    elif cmd == "check-scope":
        t_spec = tool.resolve_target_spec(tool.repo_root, target_ref=args.target, orchestrator_root=tool.orchestrator_root)
        dirty = tool.assert_git_scope_confinement(tool.repo_root, t_spec, from_head=args.from_head, to_head=args.to_head)
        print(f"✅ [SCOPE OK] target={t_spec['name']} ({len(dirty)} dirty file(s))")
    elif cmd == "agy-clean":
        r = tool.run_conversations_hygiene(
            keep_recent=args.keep_recent, compact=args.compact, dry_run=args.dry_run,
            prune_orphan_brains=args.prune_orphan_brains, min_age_hours=args.min_age_hours,
            brain_dir=Path(args.brain_dir) if args.brain_dir else None, active_worker_pid=tool.get_active_worker_pid(),
        )
        detail = f"{r['message']} | cmds={'; '.join(' '.join(c) for c in r['commands'])}" if r["dry_run"] else (f"{r['message']} | stdout={r['stdout']}" if r["stdout"] else str(r["message"]))
        print(f"🧹 [AGY-CLEAN] status={r['status']} | keep_recent={r['keep_recent']} | compact={r['compact']} | dry_run={r['dry_run']} | {detail}")
        if isinstance((op := r.get("orphan_prune")), dict):
            print(f"🧹 [ORPHAN-PRUNE] status={op['status']} | candidates={op['candidates_count']} | pruned={op['pruned_count']} | skipped_recent={op['skipped_recent']} | blocked_by_active_worker={op['blocked_by_active_worker']}")
    else:
        tool.update_step_state(Path(args.batch_dir), args.seq, args.status, exit_code=args.exit_code, commit_sha=args.commit_sha)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-BATCH-01] CLI entry point delegating to run_cli()."""
    return run_cli(argv=argv)


__all__ = ["build_arg_parser", "main", "run_cli"]
