# executors/exec_map_res8_cube.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict

from core.engine import get_duckdb_connection
from core.logic_map_res8_cube import Res8CubeMapProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits

logger = logging.getLogger(__name__)


class MapRes8CubeExecutor(BaseExecutor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] DAG Stage 60: Map Phase Atomic Sparse Multi-Factor H3 Res 8 Cube.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Atomic Sparse H3 Res 8 Cube (Map Phase) under stage '{self.dag_id}'.")
        try:
            active_res = int(self.config["global.active_h3_resolution"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing 'global.active_h3_resolution' in config: {e}")
            raise

        contract = ParquetContractValidator._get_contract("exec_map_res8_cube")
        out_table = f"out_res8_cube_res{active_res}"
        out_parquet = self.out_dir / f"datamart_res8_cube_res{active_res}_{self.toi_name}.parquet"

        conn = get_duckdb_connection(self.config, context_id=f"exec_{self.dag_id}")
        processor = Res8CubeMapProcessor(conn, config=self.config)
        try:
            processor.process_cube(
                run_dir=self.run_dir,
                output_table_name=out_table,
                resolution=active_res,
                inputs_dict=self.inputs_dict
            )
            count = self.export_and_validate(
                conn=conn,
                table_name=out_table,
                out_parquet=out_parquet,
                contract=contract,
                rule_tag="[TOOL-STATS-01]",
                require_misc=False,
                strict_row_group=True
            )
            logger.info(
                f"Successfully exported H3 Res 8 Sparse Cube -> \033[1;92m{count}\033[0m records saved "
                f"({out_parquet.name}). | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="datamart_res8_cube_*.parquet", audit_fn=trigger_continuous_audits)
        except Exception as e:
            logger.error(f"Critical execution error in MapRes8CubeExecutor: {e}")
            raise e
        finally:
            conn.close()


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    MapRes8CubeExecutor(config, run_dir, dag_id, inputs_dict).execute()