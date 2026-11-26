# executors/exec_overture_diff_and_audit.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_overture_diff_and_audit import OvertureDiffAndAuditLogic
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class OvertureDiffAndAuditExecutor(BaseExecutor):
    """[REG-DL-03], [GLOBAL-ARC-11], [GLOBAL-ARC-25] & [GLOBAL-ARC-52] OVERTURE stage 20 diff & severity audit executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "baseline_release_override",
            "warn_row_drop_pct",
            "breaking_row_drop_pct",
            "min_rows_for_drop_guard",
            "warn_null_rate_delta_pct",
            "breaking_null_rate_delta_pct",
            "warn_bbox_shrink_deg",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.overture_manifest_path",
            "ingest_overture_transit.ingest_overture_transit_cfg_csv",
        )
        upstream_dir = (
            self.inputs_dict["overture_validate_contracts"]
            if "overture_validate_contracts" in self.inputs_dict
            else None
        )
        with self.managed_processor(
            OvertureDiffAndAuditLogic, context_id="overture_diff_and_audit"
        ) as (_, proc):
            res = proc.process_diff_and_audit(
                run_dir=self.run_dir,
                out_dir=self.out_dir,
                upstream_dir=upstream_dir,
            )
            logger.info(
                f"[REG-DL-03] overture_diff_and_audit mode={res['diff_mode']} "
                f"baseline={res['baseline_release']} severity={res['diff_severity']} "
                f"promotion_eligible={res['promotion_eligible']} "
                f"force_warn_allowed={res['force_warn_allowed']}"
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureDiffAndAuditExecutor(config, run_dir, dag_id, inputs_dict).execute()
