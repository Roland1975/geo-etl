# tools/overture_admin.py

import argparse
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import CONFIG
from tools.base_tool import BaseCLITool
from tools.mixins.overture_admin import OvertureBootstrapMixin, OvertureLifecycleMixin
from tools.reproduce_script import ReproduceScriptTool

logger = logging.getLogger(__name__)


class OvertureAdminTool(OvertureLifecycleMixin, OvertureBootstrapMixin, BaseCLITool):
    """[REG-DL-03], [GLOBAL-ARC-52], [TOOL-DEVEX-01] & [TOOL-DEVEX-13] CLI lifecycle manager for Overture Bronze & capsule-backed derived releases."""

    def execute(  # type: ignore[override]
        self,
        config_override: Optional[Dict[str, Any]] = None,
        overture_status: bool = False,
        overture_check: bool = False,
        overture_diff: bool = False,
        overture_promote: bool = False,
        overture_rollback: bool = False,
        overture_bootstrap: bool = False,
        release: Optional[str] = None,
        baseline: Optional[str] = None,
        dataset: Optional[str] = None,
        run_id: Optional[str] = None,
        rev: Optional[str] = None,
        force_warn: bool = False,
        sync_ini: bool = False,
        dry_run: bool = False,
        ini_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        cfg = config_override if config_override is not None else self.config
        if overture_status:
            return self.render_overture_status(cfg)
        if overture_check:
            return self.run_overture_check(cfg, release_override=release, dataset_override=dataset)
        if overture_diff:
            return self.render_overture_diff_summary(
                cfg, release_override=release, baseline_override=baseline, dataset_override=dataset
            )
        if overture_promote:
            if not release or not release.strip():
                logger.error("[REG-DL-03] [TOOL-DEVEX-01] --overture-promote requires --release <release>.")
                raise ValueError("[REG-DL-03] [TOOL-DEVEX-01] --overture-promote requires --release <release>.")
            res = self.promote_overture_release(
                cfg,
                target_release=release,
                dataset_filter=dataset,
                run_id=run_id,
                force_warn=force_warn,
                sync_ini=sync_ini,
                ini_path=ini_path,
            )
            try:
                ReproduceScriptTool.refresh_after_promote(cfg, self.root_dir, dag_name="overture", promote_result=res)
            except (OSError, ValueError, KeyError, RuntimeError) as repro_exc:
                logger.warning(f"[TOOL-DEVEX-13] Non-blocking post-promote reproduce_e2e.sh refresh failed: {repro_exc}")
            return res
        if overture_rollback:
            return self.rollback_overture_revision(
                cfg, revision_id=rev, sync_ini=sync_ini, ini_path=ini_path
            )
        if overture_bootstrap:
            return self.bootstrap_overture_release(cfg, release_override=release, dry_run=dry_run)
        logger.error("[REG-DL-03] [TOOL-DEVEX-01] No Overture lifecycle action specified.")
        raise ValueError("[REG-DL-03] [TOOL-DEVEX-01] No Overture lifecycle action specified.")


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description="GEO-ETL Overture Bronze Lifecycle CLI (overture_v1)")
    parser.add_argument("--overture-status", action="store_true", help="Display overture_v1 status and releases")
    parser.add_argument("--overture-check", action="store_true", help="Fail-Fast check of overture_v1 manifests and Parquets")
    parser.add_argument("--overture-diff", action="store_true", help="Display or compute Overture diff summary")
    parser.add_argument("--overture-promote", action="store_true", help="Atomically promote a validated Overture release")
    parser.add_argument("--overture-rollback", action="store_true", help="O(1) rollback to previous or explicit OVERTURE_REV_*")
    parser.add_argument("--overture-bootstrap", action="store_true", help="Bootstrap overture_v1 manifests from existing disk")
    parser.add_argument("--release", type=str, default=None, help="Target Overture release tag")
    parser.add_argument("--baseline", type=str, default=None, help="Baseline Overture release tag for --overture-diff")
    parser.add_argument("--dataset", type=str, default=None, help="Optional dataset filter")
    parser.add_argument("--run", dest="run_id", type=str, default=None, help="Optional OVERTURE_* capsule run ID for --overture-promote")
    parser.add_argument("--rev", type=str, default=None, help="Explicit OVERTURE_REV_* revision ID for rollback")
    parser.add_argument("--force-warn", action="store_true", help="Allow promotion when diff_severity == WARN")
    parser.add_argument("--sync-ini", action="store_true", help="Atomically update global_routing_cube.ini overture_release")
    parser.add_argument("--dry-run", action="store_true", help="Simulate bootstrap without mutating disk")
    args = parser.parse_args(list(argv) if argv is not None else None)
    OvertureAdminTool(config=CONFIG).execute(
        overture_status=args.overture_status,
        overture_check=args.overture_check,
        overture_diff=args.overture_diff,
        overture_promote=args.overture_promote,
        overture_rollback=args.overture_rollback,
        overture_bootstrap=args.overture_bootstrap,
        release=args.release,
        baseline=args.baseline,
        dataset=args.dataset,
        run_id=args.run_id,
        rev=args.rev,
        force_warn=args.force_warn,
        sync_ini=args.sync_ini,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
