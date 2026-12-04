# executors/exec_infra_build_transit_baseline.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_infra_build_transit_baseline import InfraBuildTransitBaselineProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraBuildTransitBaselineExecutor(BaseExecutor):
    """[REG-GTFS-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-43], [GLOBAL-ARC-52] & [TOOL-AUDIT-00] INFRA stage 10 executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "force_rebuild_baseline",
            "export_ascii_reports",
            "global.infra_prepared_dir",
            "global.active_gtfs_profile",
            "global.gtfs_patched_base_dir",
            "global.transit_baseline_dir",
            "global.parquet_row_group_size",
        )
        upstream_prep = self.inputs_dict["infra_prep_gtfs"]
        logger.info(f"[REG-GTFS-01] Upstream infra_prep_gtfs resolved: {upstream_prep.as_posix()}")
        with self.managed_processor(
            InfraBuildTransitBaselineProcessor, context_id="infra_build_transit_baseline"
        ) as (conn, proc):
            res = proc.process_build_transit_baseline(self.run_dir, self.out_dir)
            stop_pq: Path = res["stop_parquet"]
            route_pq: Path = res["route_parquet"]
            ParquetContractValidator.validate_file(
                conn,
                stop_pq,
                ParquetContractValidator.get_transit_stop_baseline_contract(),
                require_misc=True,
                rule_tag="[REG-GTFS-01]",
            )
            ParquetContractValidator.validate_file(
                conn,
                route_pq,
                ParquetContractValidator.get_transit_route_baseline_contract(),
                require_misc=True,
                rule_tag="[REG-GTFS-01]",
            )
        self.finalize_audits(files=[stop_pq, route_pq])


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraBuildTransitBaselineExecutor(config, run_dir, dag_id, inputs_dict).execute()
