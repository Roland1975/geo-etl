# tools/audit_fractal.py

import argparse
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.audit_fractal import (
    AsciiTableRendererMixin,
    IniCeilingLoaderMixin,
    WorkspaceScannerMixin,
)


class AuditFractalTool(
    AsciiTableRendererMixin,
    WorkspaceScannerMixin,
    IniCeilingLoaderMixin,
    BaseCLITool,
):
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [TOOL-DEVEX-06] Predictive Fractal Line Ceiling & AST Def Budget Auditor.
    """

    def execute(
        self,
        prod_sim: Optional[int] = None,
        sql_sim: Optional[int] = None,
        tool_sim: Optional[int] = None,
        test_sim: Optional[int] = None,
        ini_sim: Optional[int] = None,
        include_all: bool = False,
        dirty_only: bool = False,
        files_filter: Optional[List[str]] = None,
    ) -> List[Tuple[str, str, int, int, int, int, str, str]]:
        if not Path(self.root_dir).is_dir():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Root directory does not exist: '{self.root_dir}'."
            )
        ini_ceilings, sim_ceilings = self.resolve_ini_and_sim_ceilings(
            prod_sim=prod_sim,
            sql_sim=sql_sim,
            tool_sim=tool_sim,
            test_sim=test_sim,
            ini_sim=ini_sim,
        )
        rows = self.scan_workspace_metrics(
            self.root_dir,
            ini_ceilings,
            sim_ceilings,
            include_all=include_all,
            dirty_only=dirty_only,
            files_filter=files_filter,
        )
        print(self.render_fractal_report(rows, ini_ceilings, sim_ceilings))
        return rows


def run_fractal_audit(
    root_dir: Path = Path("."),
    config: Optional[Dict[str, Any]] = None,
    prod_sim: Optional[int] = None,
    sql_sim: Optional[int] = None,
    tool_sim: Optional[int] = None,
    test_sim: Optional[int] = None,
    ini_sim: Optional[int] = None,
    include_all: bool = False,
    dirty_only: bool = False,
    files_filter: Optional[List[str]] = None,
) -> List[Tuple[str, str, int, int, int, int, str, str]]:
    return AuditFractalTool(root_dir=root_dir, config=config).execute(
        prod_sim=prod_sim,
        sql_sim=sql_sim,
        tool_sim=tool_sim,
        test_sim=test_sim,
        ini_sim=ini_sim,
        include_all=include_all,
        dirty_only=dirty_only,
        files_filter=files_filter,
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit and simulate fractal line ceilings and AST def budgets.")
    parser.add_argument("--prod", type=int, default=None)
    parser.add_argument("--sql", type=int, default=None)
    parser.add_argument("--tool", type=int, default=None)
    parser.add_argument("--test", type=int, default=None)
    parser.add_argument("--ini", type=int, default=None)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--dirty", action="store_true")
    parser.add_argument("--files", type=str, default=None)
    parser.add_argument("--root-dir", type=str, default=None)
    args = parser.parse_args(argv)
    files_list = [f.strip() for f in re.split(r"[\s,]+", str(args.files).strip()) if f.strip()] if args.files else None
    rows = run_fractal_audit(
        root_dir=Path(args.root_dir) if args.root_dir else Path("."),
        prod_sim=args.prod,
        sql_sim=args.sql,
        tool_sim=args.tool,
        test_sim=args.test,
        ini_sim=args.ini,
        include_all=bool(args.all),
        dirty_only=bool(args.dirty),
        files_filter=files_list,
    )
    return 1 if any(int(r[5]) > 0 or str(r[6]) == "OVER" for r in rows) else 0


__all__ = ["AuditFractalTool", "run_fractal_audit", "main"]


if __name__ == "__main__":
    sys.exit(main())