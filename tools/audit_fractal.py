# tools/audit_fractal.py
# VERSION ID: 01

import argparse
from pathlib import Path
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
    [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Predictive Fractal Line Ceiling Auditor & Simulator.
    """

    def execute(
        self,
        prod_sim: Optional[int] = None,
        sql_sim: Optional[int] = None,
        tool_sim: Optional[int] = None,
        test_sim: Optional[int] = None,
        ini_sim: Optional[int] = None,
        include_all: bool = False,
    ) -> List[Tuple[str, str, int, int, int, int, str]]:
        ini_ceilings, sim_ceilings = self.resolve_ini_and_sim_ceilings(
            prod_sim=prod_sim,
            sql_sim=sql_sim,
            tool_sim=tool_sim,
            test_sim=test_sim,
            ini_sim=ini_sim,
        )
        rows = self.scan_workspace_metrics(
            self.root_dir, ini_ceilings, sim_ceilings, include_all=include_all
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
) -> List[Tuple[str, str, int, int, int, int, str]]:
    return AuditFractalTool(root_dir=root_dir, config=config).execute(
        prod_sim=prod_sim,
        sql_sim=sql_sim,
        tool_sim=tool_sim,
        test_sim=test_sim,
        ini_sim=ini_sim,
        include_all=include_all,
    )


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Audit and simulate fractal line ceilings.")
    parser.add_argument("--prod", type=int, default=None)
    parser.add_argument("--sql", type=int, default=None)
    parser.add_argument("--tool", type=int, default=None)
    parser.add_argument("--test", type=int, default=None)
    parser.add_argument("--ini", type=int, default=None)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    run_fractal_audit(
        prod_sim=args.prod,
        sql_sim=args.sql,
        tool_sim=args.tool,
        test_sim=args.test,
        ini_sim=args.ini,
        include_all=bool(args.all),
    )


__all__ = ["AuditFractalTool", "run_fractal_audit", "main"]


if __name__ == "__main__":
    main()