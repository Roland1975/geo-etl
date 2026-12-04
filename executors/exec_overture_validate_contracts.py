# executors/exec_overture_validate_contracts.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_overture_validate_contracts import OvertureValidateContractsLogic
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class OvertureValidateContractsExecutor(BaseExecutor):
    """[REG-DL-03], [GLOBAL-ARC-11], [GLOBAL-ARC-25] & [GLOBAL-ARC-52] OVERTURE stage 10 contract dry-probe executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "fail_on_contract_break",
            "bbox_tolerance_deg",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "ingest_overture_transit.ingest_overture_transit_cfg_csv",
        )
        upstream_dir = (
            self.inputs_dict["overture_fetch_raw"]
            if "overture_fetch_raw" in self.inputs_dict
            else None
        )
        with self.managed_processor(
            OvertureValidateContractsLogic, context_id="overture_validate_contracts"
        ) as (_, proc):
            res = proc.process_validate_contracts(
                run_dir=self.run_dir,
                out_dir=self.out_dir,
                upstream_dir=upstream_dir,
            )
            logger.info(
                f"[REG-DL-03] overture_validate_contracts compatible={res['contract_compatible']} "
                f"active_ok={res['active_schemas_ok']} breaking={res['breaking_count']} "
                f"warn={res['warn_count']} info={res['info_count']}"
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureValidateContractsExecutor(config, run_dir, dag_id, inputs_dict).execute()
