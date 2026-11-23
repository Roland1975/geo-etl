# executors/exec_infra_build_valhalla_graph.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_infra_build_valhalla_graph import InfraBuildValhallaGraphProcessor
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraBuildValhallaGraphExecutor(BaseExecutor):
    """[REG-VAL-10], [REG-VAL-11], [GLOBAL-ARC-11] & [GLOBAL-ARC-52] INFRA stage 20 executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "valhalla_docker_image",
            "valhalla_docker_uid_gid",
            "mjolnir_max_cache_size",
            "force_rebuild",
            "export_ascii_reports",
            "global.valhalla_tiles_base_dir",
            "global.valhalla_osm_pbf_path",
            "global.gtfs_patched_base_dir",
        )
        upstream_prep = self.inputs_dict["infra_prep_gtfs"]
        logger.info(f"[REG-VAL-10] Upstream infra_prep_gtfs resolved: {upstream_prep.as_posix()}")
        with self.managed_processor(
            InfraBuildValhallaGraphProcessor, context_id="infra_build_valhalla_graph"
        ) as (_, proc):
            res = proc.process_build_valhalla_graph(self.run_dir, self.out_dir)
            logger.info(
                f"[REG-VAL-10] infra_build_valhalla_graph status={res['status']} hash={res['graph_hash']}"
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraBuildValhallaGraphExecutor(config, run_dir, dag_id, inputs_dict).execute()
