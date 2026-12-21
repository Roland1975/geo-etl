#!/usr/bin/env python3
# tools/om_manager.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Portable OM templates scaffolder, assembler, and Fail-Fast linter CLI."""

import argparse
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool
from tools.mixins.om_manager import OM_MODE_SPECS, OmLinterMixin, OmScaffoldMixin


class OmManagerTool(OmScaffoldMixin, OmLinterMixin, BaseCLITool):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Scaffolds, assembles, and lints flat OM missions across read/plan/write modes."""

    def __init__(
        self,
        root_dir: Optional[Path] = None,
        config: Optional[Dict[str, Any]] = None,
        ssot_dir: Optional[Path] = None,
    ) -> None:
        if root_dir is not None:
            eff_root = Path(root_dir)
            if not eff_root.is_dir():
                raise FileNotFoundError(
                    f"[TOOL-DEVEX-07] [GLOBAL-ARC-27] Root directory does not exist: '{eff_root}'."
                )
        elif env_root := os.environ.get("GEO_ETL_BATCH_ROOT", "").strip():
            env_p = Path(env_root)
            eff_root = env_p.parent.parent if env_p.name == "batches" and env_p.parent.name == "data" else env_p
        else:
            eff_root = Path(__file__).resolve().parent.parent
        super().__init__(root_dir=eff_root, config=config, ssot_dir=ssot_dir)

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
                raise ValueError("[TOOL-DEVEX-07] Missing required --slug argument.")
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
            target = self.resolve_lint_target(mission_id=mission_id, file_path=file_path, lot=lot)
            t_res, r_res = target.resolve(), self.root_dir.resolve()
            rel = t_res.relative_to(r_res).as_posix() if t_res.is_relative_to(r_res) else target.as_posix()
            issues = self.lint_mission_file(target, preflight=False)
            print(self.format_lint_report(rel, issues))
            return 0 if not issues else 1
        raise ValueError(f"[TOOL-DEVEX-07] Unsupported om_manager action '{action}'. Expected read|plan|write|lint.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-07] OM Templates Scaffolder & Fail-Fast Linter CLI.")
    parser.add_argument("--root-dir", dest="root_dir", default=None, type=str, help="Target workspace root directory.")
    parser.add_argument("--ssot-dir", dest="ssot_dir", default=None, type=str, help="Explicit SSOT snapshot directory (root or docs/ssot).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for mode_cmd in ("read", "plan", "write"):
        sp = sub.add_parser(mode_cmd, help=f"Scaffold or assemble a {OM_MODE_SPECS[mode_cmd]['mode']} mission file.")
        sp.add_argument("--root-dir", dest="root_dir", default=argparse.SUPPRESS, type=str, help="Target workspace root directory.")
        sp.add_argument("--ssot-dir", dest="ssot_dir", default=argparse.SUPPRESS, type=str, help="Explicit SSOT snapshot directory (root or docs/ssot).")
        sp.add_argument("--slug", required=True, type=str, help="Mission slug matching ^[a-z0-9_]+$.")
        sp.add_argument("--body", default=None, type=str, help="Optional Markdown file containing the 6 canonical sections.")
        sp.add_argument("--from-lot", dest="from_lot", default=None, type=str, help="Comma-separated source lot selector(s) (e.g. 176.1,177.0).")
        sp.add_argument("--dryrun", action="store_true", help="Render and lint to stdout without writing to disk.")
        sp.add_argument("--title", default=None, type=str, help="Optional human-readable mission title.")
    p_lint = sub.add_parser("lint", help="Lint a mission file (latest by default, or by --id / --lot / --file).")
    p_lint.add_argument("--root-dir", dest="root_dir", default=argparse.SUPPRESS, type=str, help="Target workspace root directory.")
    p_lint.add_argument("--ssot-dir", dest="ssot_dir", default=argparse.SUPPRESS, type=str, help="Explicit SSOT snapshot directory (root or docs/ssot).")
    p_lint.add_argument("--id", dest="mission_id", default=None, type=str, help="Mission numeric ID (1..999).")
    p_lint.add_argument("--lot", dest="lot", default=None, type=str, help="Alias for --id: mission numeric ID (1..999).")
    p_lint.add_argument("--file", dest="file_path", default=None, type=str, help="Explicit mission file path.")
    args = parser.parse_args(argv)
    try:
        tool = OmManagerTool(
            root_dir=Path(args.root_dir) if args.root_dir else None,
            ssot_dir=Path(args.ssot_dir) if args.ssot_dir else None,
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
