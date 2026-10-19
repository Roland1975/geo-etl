# executors/exec_reduce_res8_reports.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict

from core.engine import get_duckdb_connection
from core.logic_reduce_res8_reports import Res8ReportsReduceProcessor
from core.utils_stats import parse_cell_filter_list
from executors.base_executor import BaseExecutor
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class ReduceRes8ReportsExecutor(BaseExecutor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] DAG Stage 61: Reduce Phase Late Cartesian Hydration & ASCII Reports.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Late Cartesian Hydrated Reports (Reduce Phase) under stage '{self.dag_id}'.")
        try:
            active_res = int(self.config["global.active_h3_resolution"])
            raw_cell_filter = self.config[f"{self.dag_id}.cell_filter"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise

        cube_filename = f"datamart_res8_cube_res{active_res}_{self.toi_name}.parquet"
        cube_file = (
            self.find_upstream_file(cube_filename)
            or self.find_upstream_file(f"datamart_res8_cube_res{active_res}.parquet")
        )
        if not cube_file:
            logger.warning(f"[GLOBAL-ARC-14] Upstream cube '{cube_filename}' not found. Skipping Reduce reports.")
            return

        cell_filter = parse_cell_filter_list(raw_cell_filter)
        conn = get_duckdb_connection(self.config, context_id=f"exec_{self.dag_id}")
        processor = Res8ReportsReduceProcessor(conn, config=self.config)
        try:
            num_reports = processor.process_reports(
                cube_path=cube_file,
                out_dir=self.out_dir,
                resolution=active_res,
                cell_filter=cell_filter
            )
            logger.info(
                f"Successfully generated \033[1;92m{num_reports}\033[0m Late Cartesian Hydrated ASCII reports "
                f"in {self.out_dir.as_posix()} | {format_dual_docker_telemetry()}"
            )
        except Exception as e:
            logger.error(f"Critical execution error in ReduceRes8ReportsExecutor: {e}")
            raise e
        finally:
            conn.close()


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ReduceRes8ReportsExecutor(config, run_dir, dag_id, inputs_dict).execute()