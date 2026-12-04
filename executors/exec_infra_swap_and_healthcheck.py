# executors/exec_infra_swap_and_healthcheck.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_infra_swap_and_healthcheck import InfraSwapAndHealthcheckProcessor
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraSwapAndHealthcheckExecutor(BaseExecutor):
    """[REG-VAL-06], [REG-VAL-10], [REG-VAL-11], [GLOBAL-ARC-11] & [GLOBAL-ARC-52] INFRA stage 30 executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "compose_file",
            "valhalla_services",
            "health_wait_max_sec",
            "health_retry_interval_sec",
            "skip_docker_recreate",
            "export_ascii_reports",
            "global.valhalla_tiles_base_dir",
        )
        upstream_graph = self.inputs_dict["infra_build_valhalla_graph"]
        logger.info(f"[REG-VAL-06] Upstream infra_build_valhalla_graph resolved: {upstream_graph.as_posix()}")
        with self.managed_processor(
            InfraSwapAndHealthcheckProcessor, context_id="infra_swap_and_healthcheck"
        ) as (_, proc):
            res = proc.process_swap_and_healthcheck(self.run_dir, self.out_dir)
            logger.info(
                f"[REG-VAL-06] infra_swap_and_healthcheck active->{res['graph_hash']} "
                f"verified_at={res['health_verified_at_utc']}"
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraSwapAndHealthcheckExecutor(config, run_dir, dag_id, inputs_dict).execute()
