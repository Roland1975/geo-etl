# tools/audit_tripartite.py
# VERSION ID: 02

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.audit_tripartite import (
    TripartiteReporterMixin,
    TripartiteScannerMixin,
)


class AuditTripartiteTool(
    TripartiteReporterMixin,
    TripartiteScannerMixin,
    BaseCLITool,
):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] CLI Auditor reconciling MART (Stage 99),
    CUBE (Stage 98), and LIVE Stage Parquets + diagnosing transit_route / rail anomalies.
    """

    def execute(
        self,
        run_override: Optional[str] = None,
        res_override: Optional[int] = None,
        runs_base_dir: Path = Path("data/runs"),
        enforce_ok: bool = False,
    ) -> Path:
        return self.run_tripartite_audit(
            run_override=run_override,
            res_override=res_override,
            runs_base_dir=runs_base_dir,
            config=self.config,
            enforce_ok=enforce_ok,
        )


def audit_tripartite(
    run_override: Optional[str] = None,
    res_override: Optional[int] = None,
    runs_base_dir: Path = Path("data/runs"),
    config: Optional[Dict[str, Any]] = None,
    enforce_ok: bool = False,
) -> Path:
    return AuditTripartiteTool(config=config).execute(
        run_override=run_override,
        res_override=res_override,
        runs_base_dir=runs_base_dir,
        enforce_ok=enforce_ok,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run tripartite reconciliation (MART vs CUBE vs LIVE) and transit rail audit."
    )
    parser.add_argument("--run", type=str, default=None, help="Target ISO_* run directory.")
    parser.add_argument("--res", type=int, default=None, help="Target H3 resolution (default: 9).")
    parser.add_argument("--strict", action="store_true", help="Fail-fast if any status != OK.")
    args = parser.parse_args()
    audit_tripartite(run_override=args.run, res_override=args.res, enforce_ok=bool(args.strict))


__all__ = ["AuditTripartiteTool", "audit_tripartite", "main"]

if __name__ == "__main__":
    main()