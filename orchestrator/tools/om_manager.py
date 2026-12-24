#!/usr/bin/env python3
# tools/om_manager.py
"""[ORCH-BATCH-01] Autonomous OM templates scaffolder, assembler, and Fail-Fast linter CLI."""

import argparse
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from tools.base_tool import BaseCLITool, resolve_orchestrator_root, resolve_repo_root
from tools.mixins.batch_scheduler.mixin_batch_target_scope import BatchTargetScopeMixin
from tools.mixins.om_manager import OM_MODE_SPECS, OmBlockPolicyMixin, OmLinterMixin, OmScaffoldMixin


class OmManagerTool(OmScaffoldMixin, OmLinterMixin, OmBlockPolicyMixin, BaseCLITool):
    """[ORCH-BATCH-01] Scaffolds, assembles, and lints flat OM missions across read/plan/write modes."""

    def __init__(
        self,
        root_dir: Optional[Path] = None,
        config: Optional[Dict[str, Any]] = None,
        ssot_dir: Optional[Path] = None,
        target: Optional[str] = None,
        orchestrator_root: Optional[Path] = None,
        repo_root: Optional[Path] = None,
    ) -> None:
        if orchestrator_root is not None:
            orch_p = Path(orchestrator_root).resolve()
            if not orch_p.is_dir():
                raise FileNotFoundError(
                    f"[ORCH-BATCH-01] Orchestrator root directory does not exist: '{orch_p.as_posix()}'."
                )
        else:
            orch_p = resolve_orchestrator_root()

        if repo_root is not None:
            repo_p = Path(repo_root).resolve()
            if not repo_p.is_dir():
                raise FileNotFoundError(
                    f"[ORCH-BATCH-01] Repository root directory does not exist: '{repo_p.as_posix()}'."
                )
        elif root_dir is not None:
            repo_p = Path(root_dir).resolve()
            if not repo_p.is_dir():
                raise FileNotFoundError(
                    f"[ORCH-BATCH-01] Root directory does not exist: '{repo_p.as_posix()}'."
                )
        elif env_root := os.environ.get("GEO_ETL_BATCH_ROOT", "").strip():
            env_p = Path(env_root).resolve()
            repo_p = env_p.parent.parent if (env_p.name == "batches" and env_p.parent.name == "data") else env_p
        else:
            repo_p = resolve_repo_root(orch_p)

        if target is not None and str(target).strip():
            t_spec = BatchTargetScopeMixin.resolve_target_spec(repo_p, target_ref=target, orchestrator_root=orch_p)
            eff_root = Path(t_spec["root_dir"]).resolve()
            if not eff_root.is_dir():
                raise FileNotFoundError(
                    f"[ORCH-BATCH-01] Target root directory does not exist: '{eff_root.as_posix()}'."
                )
            self.target_spec: Dict[str, Any] = t_spec
            self.target_name: str = str(t_spec["name"])
        else:
            eff_root = Path(root_dir).resolve() if root_dir is not None else repo_p
            if root_dir is not None and not eff_root.is_dir():
                raise FileNotFoundError(
                    f"[ORCH-BATCH-01] Root directory does not exist: '{eff_root.as_posix()}'."
                )
            catalog = BatchTargetScopeMixin.load_workspace_targets(repo_p, orchestrator_root=orch_p)
            def_name = str(catalog["default_target"])
            matched_name: Optional[str] = None
            for cand_name, cand_entry in catalog["targets"].items():
                if (repo_p / str(cand_entry["root_rel"])).resolve() == eff_root:
                    if cand_name != def_name or matched_name is None:
                        matched_name = cand_name
                        if cand_name != def_name:
                            break
            t_spec = BatchTargetScopeMixin.resolve_target_spec(repo_p, target_ref=matched_name, orchestrator_root=orch_p)
            self.target_spec = t_spec
            self.target_name = str(t_spec["name"])

        super().__init__(orchestrator_root=orch_p, repo_root=repo_p, config=config, ssot_dir=ssot_dir)
        self.root_dir = eff_root

    def execute(
        self,
        action: str,
        slug: Optional[str] = None,
        body: Optional[str] = None,
        from_lot: Optional[str] = None,
        dryrun: bool = False,
        title: Optional[str] = None,
        mission_id: Optional[str] = None,
        file_path: Optional[str] = None,
        lot: Optional[str] = None,
    ) -> int:
        clean_action = str(action or "").strip().lower()
        if clean_action in ("read", "plan", "write"):
            if not slug or not str(slug).strip():
                raise ValueError("[ORCH-BATCH-01] Missing required --slug argument.")
            body_p = Path(body.strip()) if (body and body.strip()) else None
            res = self.assemble_mission_markdown(
                clean_action,
                slug.strip(),
                body_path=body_p,
                from_lot=from_lot,
                title=title,
                dryrun=bool(dryrun),
            )
            if res["dryrun"]:
                print(res["content"], end="")
                print(self.format_lint_report(res["rel_path"], res["issues"]))
            else:
                mode_lbl = OM_MODE_SPECS[clean_action]["mode"]
                print(f"✅ [OM CREATED] {res['rel_path']} (mode={mode_lbl}, skeleton={res['skeleton']})")
            return 0
        if clean_action == "lint":
            target_p = self.resolve_lint_target(mission_id=mission_id, file_path=file_path, lot=lot)
            t_res, r_res = target_p.resolve(), self.root_dir.resolve()
            rel = t_res.relative_to(r_res).as_posix() if t_res.is_relative_to(r_res) else target_p.as_posix()
            issues = self.lint_mission_file(target_p, preflight=False)
            print(self.format_lint_report(rel, issues))
            return 0 if not issues else 1
        raise ValueError(f"[ORCH-BATCH-01] Unsupported om_manager action '{action}'. Expected read|plan|write|lint.")


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-BATCH-01] CLI entry point for OM scaffolding, assembly, and linting."""
    parser = argparse.ArgumentParser(description="[ORCH-BATCH-01] OM Templates Scaffolder & Fail-Fast Linter CLI.")
    parser.add_argument("--root-dir", dest="root_dir", default=None, type=str, help="Target workspace root directory.")
    parser.add_argument("--repo-root", dest="repo_root", default=None, type=str, help="Parent repository root directory.")
    parser.add_argument("--ssot-dir", dest="ssot_dir", default=None, type=str, help="Explicit SSOT snapshot directory (root or docs/ssot).")
    parser.add_argument("--target", dest="target", default=None, type=str, help="Workspace target name from agent_harness_contract.yaml.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for mode_cmd in ("read", "plan", "write"):
        sp = sub.add_parser(mode_cmd, help=f"Scaffold or assemble a {OM_MODE_SPECS[mode_cmd]['mode']} mission file.")
        sp.add_argument("--root-dir", dest="root_dir", default=argparse.SUPPRESS, type=str, help="Target workspace root directory.")
        sp.add_argument("--repo-root", dest="repo_root", default=argparse.SUPPRESS, type=str, help="Parent repository root directory.")
        sp.add_argument("--ssot-dir", dest="ssot_dir", default=argparse.SUPPRESS, type=str, help="Explicit SSOT snapshot directory (root or docs/ssot).")
        sp.add_argument("--target", dest="target", default=argparse.SUPPRESS, type=str, help="Workspace target name from agent_harness_contract.yaml.")
        sp.add_argument("--slug", required=True, type=str, help="Mission slug matching ^[a-z0-9_]+$.")
        sp.add_argument("--body", default=None, type=str, help="Optional Markdown file containing the 6 canonical sections.")
        sp.add_argument("--from-lot", dest="from_lot", default=None, type=str, help="Comma-separated source lot selector(s) (e.g. 176.1,177.0).")
        sp.add_argument("--dryrun", action="store_true", help="Render and lint to stdout without writing to disk.")
        sp.add_argument("--title", default=None, type=str, help="Optional human-readable mission title.")
    p_lint = sub.add_parser("lint", help="Lint a mission file (latest by default, or by --id / --lot / --file).")
    p_lint.add_argument("--root-dir", dest="root_dir", default=argparse.SUPPRESS, type=str, help="Target workspace root directory.")
    p_lint.add_argument("--repo-root", dest="repo_root", default=argparse.SUPPRESS, type=str, help="Parent repository root directory.")
    p_lint.add_argument("--ssot-dir", dest="ssot_dir", default=argparse.SUPPRESS, type=str, help="Explicit SSOT snapshot directory (root or docs/ssot).")
    p_lint.add_argument("--target", dest="target", default=argparse.SUPPRESS, type=str, help="Workspace target name from agent_harness_contract.yaml.")
    p_lint.add_argument("--id", dest="mission_id", default=None, type=str, help="Mission numeric ID (1..999).")
    p_lint.add_argument("--lot", dest="lot", default=None, type=str, help="Alias for --id: mission numeric ID (1..999).")
    p_lint.add_argument("--file", dest="file_path", default=None, type=str, help="Explicit mission file path.")
    args = parser.parse_args(argv)
    try:
        tool = OmManagerTool(
            root_dir=Path(args.root_dir) if args.root_dir else None,
            repo_root=Path(args.repo_root) if args.repo_root else None,
            ssot_dir=Path(args.ssot_dir) if args.ssot_dir else None,
            target=args.target,
        )
        if args.cmd in ("read", "plan", "write"):
            return tool.execute(
                args.cmd,
                slug=args.slug,
                body=args.body,
                from_lot=args.from_lot,
                dryrun=args.dryrun,
                title=args.title,
            )
        return tool.execute("lint", mission_id=args.mission_id, file_path=args.file_path, lot=args.lot)
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


__all__ = ["OmManagerTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
