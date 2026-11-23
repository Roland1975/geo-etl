# executors/exec_infra_prep_gtfs.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_infra_prep_gtfs import InfraPrepGtfsProcessor
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraPrepGtfsExecutor(BaseExecutor):
    """[REG-GEN-DAT-01], [GLOBAL-ARC-11], [GLOBAL-ARC-25] & [GLOBAL-ARC-52] INFRA stage 00 executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "force_repatch",
            "export_ascii_reports",
            "global.valhalla_osm_pbf_path",
            "global.gtfs_base_dir",
            "global.gtfs_patched_base_dir",
            "global.gtfs_release",
            "global.transit_reference_date",
        )
        with self.managed_processor(InfraPrepGtfsProcessor, context_id="infra_prep_gtfs") as (_, proc):
            res = proc.process_prep_gtfs(self.run_dir, self.out_dir)
            logger.info(
                f"[REG-GEN-DAT-01] infra_prep_gtfs status={res['status']} -> {res['patched_dir']}"
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraPrepGtfsExecutor(config, run_dir, dag_id, inputs_dict).execute()
