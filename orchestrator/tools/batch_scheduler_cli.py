# tools/batch_scheduler_cli.py
"""[ORCH-BATCH-01] Argparse parser builder and CLI dispatcher for BatchSchedulerTool."""

import argparse, os, sys
from pathlib import Path
from typing import Any, List, Optional, Type

from tools.mixins.batch_scheduler import (
    DEFAULT_CONVERSATIONS_KEEP_RECENT,
    DEFAULT_TARGET_NAME,
    VALID_EFFORT_LEVELS,
)


def build_arg_parser() -> argparse.ArgumentParser:
    """[ORCH-BATCH-01] Construct the unified BatchSchedulerTool CLI argument parser."""
    parser = argparse.ArgumentParser(description="[ORCH-BATCH-01] Unified Autonomous Multi-Target Batch Scheduler & Controller.")
    parser.add_argument("--archive-lots", default=None, type=str)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--ssot-dir", dest="ssot_dir", default=None, type=str)
    parser.add_argument("--repo-root", dest="repo_root", default=None, type=str)
    parser.add_argument("--orchestrator-root", dest="orchestrator_root", default=None, type=str)
    sub = parser.add_subparsers(dest="cmd", required=False)

    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--ids", required=True, type=str)
    p_plan.add_argument("--lot", default=None, type=int)
    p_plan.add_argument("--runs", default=None, type=str)
    p_plan.add_argument("--no-start", action="store_true")
    p_plan.add_argument("--head", action="store_true")
    p_plan.add_argument("--after", default=None, type=str)
    p_plan.add_argument("--target", default=DEFAULT_TARGET_NAME, type=str)
    p_plan.add_argument("--om-targets", dest="om_targets", default=None, type=str)

    p_res = sub.add_parser("resume")
    p_res.add_argument("--id", "--lot", dest="id", default=None, type=str)
    p_res.add_argument("--reinv", action="store_true")

    p_wrk = sub.add_parser("worker")
    p_wrk.add_argument("--start-id", default=None, type=str)
    p_wrk.add_argument("--resume", action="store_true")
    p_wrk.add_argument("--reinv", action="store_true")

    for sp in (p_plan, p_res, p_wrk):
        sp.add_argument("--model", default=None, type=str)
        sp.add_argument("--inv-model", default=None, type=str)
        sp.add_argument("--run-model", default=None, type=str)
        sp.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str)
        sp.add_argument("--timeout", default=None, type=float)
        sp.add_argument("--idle-timeout", default=None, type=float)
        sp.add_argument("--ssot-dir", dest="ssot_dir", default=argparse.SUPPRESS, type=str)
    for sp in (p_plan, p_res):
        sp.add_argument("--bg", dest="bg", action="store_true", default=True)
        sp.add_argument("--fg", dest="bg", action="store_false")

    p_can = sub.add_parser("cancel")
    p_can.add_argument("--id", "--lot", dest="id", required=True, type=str)
    p_stop = sub.add_parser("stop")
    p_stop.add_argument("--lot", "--id", dest="lot", default=None, type=str)
    p_bu = sub.add_parser("update")
    p_bu.add_argument("--lot", "--id", dest="lot", required=True, type=str)
    p_bu.add_argument("--status", required=True, type=str)
    p_bd = sub.add_parser("delete")
    p_bd.add_argument("--lot", "--id", dest="lot", required=True, type=str)
    p_arc = sub.add_parser("archive")
    p_arc.add_argument("--lot", "--id", dest="lot", required=True, type=str)
    p_arc.add_argument("--dry-run", action="store_true")
    p_st = sub.add_parser("status")
    p_st.add_argument("--lot", "--id", dest="lot", default=None, type=str)
    p_rl = sub.add_parser("resolve-log")
    p_rl.add_argument("--id", "--lot", dest="id", default=None, type=str)

    p_fc = sub.add_parser("format-commit")
    p_fc.add_argument("--batch-dir", required=True, type=str)
    p_fc.add_argument("--slug", required=True, type=str)
    p_fc.add_argument("--type", dest="commit_type", default=None, type=str)
    p_fc.add_argument("--scope", default=None, type=str)
    p_fc.add_argument("--target", default=None, type=str)

    p_exp = sub.add_parser("export-reports")
    p_exp.add_argument("--lot", "--id", dest="lot", default=None, type=str)
    p_exp.add_argument("--output", default=None, type=str)

    p_upd = sub.add_parser("update-state")
    p_upd.add_argument("--batch-dir", required=True, type=str)
    p_upd.add_argument("--seq", required=True, type=str)
    p_upd.add_argument("--status", required=True, choices=("PENDING", "RUNNING_INV", "RUNNING_RUN", "DONE", "FAILED", "ABORTED"))
    p_upd.add_argument("--exit-code", default=None, type=int)
    p_upd.add_argument("--commit-sha", default=None, type=str)

    p_heal = sub.add_parser("heal")
    p_heal.add_argument("--batch-dir", required=True, type=str)
    p_heal.add_argument("--seq", required=True, type=str)
    p_heal.add_argument("--slug", required=True, type=str)
    p_heal.add_argument("--phase", required=True, choices=("run", "qa", "spawn", "om_lint"))
    p_heal.add_argument("--mode", required=True, choices=("WRITE_COMMIT", "READ_ONLY_PLAN", "READ_ONLY"))
    p_heal.add_argument("--exit-code", required=True, type=int)
    p_heal.add_argument("--stderr", default="", type=str)
    p_heal.add_argument("--run-model", default=None, type=str)
    p_heal.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str)
    p_heal.add_argument("--max-attempts", default=None, type=int)
    p_heal.add_argument("--timeout", default=None, type=float)
    p_heal.add_argument("--target", default=None, type=str)

    p_cln = sub.add_parser("agy-clean")
    p_cln.add_argument("--keep-recent", default=DEFAULT_CONVERSATIONS_KEEP_RECENT, type=int)
    p_cln.add_argument("--compact", action="store_true")
    p_cln.add_argument("--dry-run", action="store_true")
    p_cln.add_argument("--prune-orphan-brains", action="store_true")
    p_cln.add_argument("--min-age-hours", default=None, type=float)
    p_cln.add_argument("--brain-dir", default=None, type=str)

    p_cs = sub.add_parser("check-scope")
    p_cs.add_argument("--target", default=DEFAULT_TARGET_NAME, type=str)
    p_cs.add_argument("--from-head", dest="from_head", default=None, type=str)
    p_cs.add_argument("--to-head", dest="to_head", default="HEAD", type=str)

    for sp in (p_plan, p_res, p_wrk, p_can, p_stop, p_bu, p_bd, p_arc, p_st, p_rl, p_fc, p_exp, p_upd, p_heal, p_cln, p_cs):
        sp.add_argument("--repo-root", dest="repo_root", default=argparse.SUPPRESS, type=str)
        sp.add_argument("--orchestrator-root", dest="orchestrator_root", default=argparse.SUPPRESS, type=str)
    return parser


def run_cli(argv: Optional[List[str]] = None, tool_cls: Optional[Type[Any]] = None) -> int:
    """[ORCH-BATCH-01] Parse CLI arguments and dispatch to the requested BatchSchedulerTool subcommand."""
    resolved_cls: Type[Any]
    if tool_cls is None:
        from tools.batch_scheduler import BatchSchedulerTool
        resolved_cls = BatchSchedulerTool
    else:
        resolved_cls = tool_cls
    raw_argv = list(sys.argv[1:]) if argv is None else list(argv)
    parser = build_arg_parser()
    args = parser.parse_args(raw_argv)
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
    if args.cmd == "plan":
        tool.plan_batch(args.ids, lot_override=args.lot, model=args.model, runs_str=args.runs, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, bg=args.bg, auto_start=not args.no_start, head=args.head, after=args.after, timeout=args.timeout, idle_timeout=args.idle_timeout, target=args.target, om_targets=args.om_targets)
        return 0
    if args.cmd == "resume":
        return int(tool.resume_batch(batch_id=args.id, reinv=args.reinv, bg=args.bg, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout))
    if args.cmd == "worker":
        return int(tool.run_worker_loop(start_batch_id=args.start_id, resume=args.resume, reinv=args.reinv, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout))
    if args.cmd == "cancel":
        c = tool.cancel_batch(args.id)
        print(f"🗑️ [BATCH CANCELLED] {c['batch_id']} (lot{c['lot']}.{int(c.get('lot_minor') or 0)})" if "batch_id" in c else f"🗑️ [BATCHES CANCELLED] {c['count']} lot(s): {', '.join(c['batch_ids'])}")
        return 0
    if args.cmd == "update":
        tool.update_batch_status(args.lot, args.status)
        return 0
    if args.cmd == "delete":
        tool.delete_batch(args.lot)
        return 0
    if args.cmd == "stop":
        pid = tool.stop_active_batch(lot_query=args.lot)
        print(f"🛑 [BATCH STOPPED] Terminated active worker PID={pid}" if pid is not None else (f"⚪ [BATCH STOPPED] Reconciled target '{args.lot}' without interrupting unrelated worker." if args.lot else "⚪ [BATCH STOPPED] No active worker PID; reconciled stale RUNNING states."))
        return 0
    if args.cmd == "status":
        print(tool.render_batch_status(lot_query=args.lot))
        return 0
    if args.cmd == "resolve-log":
        log_p, root_r = tool.resolve_batch_log_path(args.id).resolve(), tool.repo_root.resolve()
        print(log_p.as_posix() if os.environ.get("GEO_ETL_BATCH_ROOT", "").strip() else (log_p.relative_to(root_r).as_posix() if log_p.is_relative_to(root_r) else log_p.as_posix()))
        return 0
    if args.cmd == "export-reports":
        res = tool.export_batch_reports(lot_query=args.lot, output_path=args.output)
        print(f"📦 [BATCH REPORTS EXPORTED] lots={res['lots_count']} | reports={res['reports_found']}/{res['missions_total']} (missing={res['reports_missing']}) -> {res['output_path']}")
        return 0
    if args.cmd == "format-commit":
        print(tool.format_lot_commit_message(Path(args.batch_dir), args.slug, commit_type=args.commit_type, scope=args.scope, target=args.target))
        return 0
    if args.cmd == "heal":
        tool.resolve_target_spec(tool.repo_root, target_ref=args.target, orchestrator_root=tool.orchestrator_root)
        return int(tool.run_self_heal_recovery(Path(args.batch_dir), args.seq, args.slug, args.phase, args.mode, args.exit_code, stderr_text=args.stderr, run_model=args.run_model, effort=args.effort, max_attempts=args.max_attempts, heal_timeout=args.timeout, target=args.target))
    if args.cmd == "check-scope":
        t_spec = tool.resolve_target_spec(tool.repo_root, target_ref=args.target, orchestrator_root=tool.orchestrator_root)
        dirty = tool.assert_git_scope_confinement(tool.repo_root, t_spec, from_head=args.from_head, to_head=args.to_head)
        print(f"✅ [SCOPE OK] target={t_spec['name']} ({len(dirty)} dirty file(s))")
        return 0
    if args.cmd == "agy-clean":
        r = tool.run_conversations_hygiene(
            keep_recent=args.keep_recent, compact=args.compact, dry_run=args.dry_run,
            prune_orphan_brains=args.prune_orphan_brains, min_age_hours=args.min_age_hours,
            brain_dir=Path(args.brain_dir) if args.brain_dir else None, active_worker_pid=tool.get_active_worker_pid(),
        )
        detail = f"{r['message']} | cmds={'; '.join(' '.join(c) for c in r['commands'])}" if r["dry_run"] else (f"{r['message']} | stdout={r['stdout']}" if r["stdout"] else str(r["message"]))
        print(f"🧹 [AGY-CLEAN] status={r['status']} | keep_recent={r['keep_recent']} | compact={r['compact']} | dry_run={r['dry_run']} | {detail}")
        if isinstance((op := r.get("orphan_prune")), dict):
            print(f"🧹 [ORPHAN-PRUNE] status={op['status']} | candidates={op['candidates_count']} | pruned={op['pruned_count']} | skipped_recent={op['skipped_recent']} | blocked_by_active_worker={op['blocked_by_active_worker']}")
        return 0
    tool.update_step_state(Path(args.batch_dir), args.seq, args.status, exit_code=args.exit_code, commit_sha=args.commit_sha)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-BATCH-01] CLI entry point delegating to run_cli()."""
    return run_cli(argv=argv)


__all__ = ["build_arg_parser", "main", "run_cli"]
