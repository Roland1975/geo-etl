# tools/audit_overture.py
# VERSION ID: 04

import argparse
import logging
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.audit_overture import OvertureInspectorMixin, OvertureReporterMixin

logger = logging.getLogger(__name__)


class AuditOvertureTool(OvertureReporterMixin, OvertureInspectorMixin, BaseCLITool):
    """[TOOL-DEVEX-03] & [TOOL-AUDIT-00] OOP Raw Overture Data Lake schema and samples auditor."""

    def execute(
        self,
        release_override: Optional[str] = None,
        dataset_override: Optional[str] = None,
        samples_override: Optional[int] = None,
        config_override: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[Path, Path]]:
        return self.run_audit_overture(
            release_override=release_override,
            dataset_override=dataset_override,
            samples_override=samples_override,
            config_override=config_override,
        )


audit_dataset_dir = AuditOvertureTool.audit_dataset_dir
_resolve_target_datasets = AuditOvertureTool._resolve_target_datasets


def audit_overture(
    release_override: Optional[str] = None,
    dataset_override: Optional[str] = None,
    samples_override: Optional[int] = None,
    config_override: Optional[Dict[str, Any]] = None,
) -> List[Tuple[Path, Path]]:
    return AuditOvertureTool().execute(
        release_override=release_override,
        dataset_override=dataset_override,
        samples_override=samples_override,
        config_override=config_override,
    )


__all__ = ["AuditOvertureTool", "_resolve_target_datasets", "audit_dataset_dir", "audit_overture"]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Audit Raw Overture Maps Data Lake Parquets.")
    parser.add_argument("--release", type=str, default=None)
    parser.add_argument("--dataset", type=str, default=None)
    parser.add_argument("--samples", type=int, default=None)
    args = parser.parse_args()
    audit_overture(
        release_override=args.release,
        dataset_override=args.dataset,
        samples_override=args.samples,
    )