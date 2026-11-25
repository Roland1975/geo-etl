# executors/exec_overture_fetch_raw.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_overture_fetch_raw import OvertureFetchRawLogic
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class OvertureFetchRawExecutor(BaseExecutor):
    """[REG-DL-03], [GLOBAL-ARC-11], [GLOBAL-ARC-25] & [GLOBAL-ARC-52] OVERTURE stage 00 atomic fetch executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "candidate_release",
            "candidate_dataset",
            "lean_mode",
            "force_refetch",
            "connect_timeout_sec",
            "request_timeout_sec",
            "use_stac",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "global.overture_base_dir",
        )
        with self.managed_processor(OvertureFetchRawLogic, context_id="overture_fetch_raw") as (_, proc):
            res = proc.process_fetch_raw(run_dir=self.run_dir, out_dir=self.out_dir)
            logger.info(
                f"[REG-DL-03] overture_fetch_raw status={res['status']} "
                f"downloaded={res['schemas_downloaded']}/{res['schemas_total']} "
                f"skipped={res['schemas_skipped']} -> {res['target_dir']}"
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureFetchRawExecutor(config, run_dir, dag_id, inputs_dict).execute()
