# executors/exec_reduce_res8_reports.py
# VERSION ID: 07

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_reduce_res8_reports import Res8ReportsReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from core.utils.utils_stats import parse_cell_filter_list
from executors.base_executor import BaseExecutor
from tools.audit_tripartite import audit_tripartite

logger = logging.getLogger(__name__)


class ReduceRes8ReportsExecutor(BaseExecutor):
    """
    [TOOL-STATS-01], [GLOBAL-ARC-31], [GLOBAL-ARC-36] & [GLOBAL-ARC-43]
    DAG Stage 99: Reduce Phase Late Cartesian Hydration, Pre-Aggregated OLAP Parquet Data Mart,
    ASCII Reports & End-of-Run Tripartite Reconciliation Tollgate.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Late Cartesian Hydrated Reports (Reduce Phase) under stage '{self.dag_id}'.")
        try:
            active_res = int(self.config["global.active_h3_resolution"])
            raw_cell_filter = self.config[f"{self.dag_id}.cell_filter"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}") from e

        export_ascii_key = f"{self.dag_id}.export_ascii_txt"
        export_ascii = bool(self.config[export_ascii_key]) if export_ascii_key in self.config else True

        cube_filename = f"datamart_res8_cube_res{active_res}.parquet"
        cube_file = self.find_upstream_file(cube_filename)
        if not cube_file:
            logger.warning(f"[GLOBAL-ARC-14] Upstream cube '{cube_filename}' not found. Skipping Reduce reports.")
            return

        contract = ParquetContractValidator.get_reduced_reports_contract()
        out_table = f"out_reduced_reports_res{active_res}"
        out_parquet = self.out_dir / f"datamart_reduced_reports_res{active_res}.parquet"
        cell_filter = parse_cell_filter_list(raw_cell_filter)

        with self.managed_processor(Res8ReportsReduceProcessor, context_id=f"exec_{self.dag_id}") as (conn, processor):
            num_reports = processor.process_reports(
                cube_path=cube_file, out_dir=self.out_dir, resolution=active_res,
                cell_filter=cell_filter, output_table_name=out_table, export_ascii=export_ascii
            )
            count = self.export_and_validate(
                conn=conn, table_name=out_table, out_parquet=out_parquet, contract=contract,
                rule_tag="[TOOL-STATS-01]", require_misc=False, strict_row_group=True
            )
            logger.info(
                f"Successfully exported Reduced OLAP Data Mart -> \033[1;92m{count}\033[0m rows saved "
                f"({out_parquet.name}) & \033[1;92m{num_reports}\033[0m ASCII reports "
                f"in {self.out_dir.as_posix()} | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="datamart_reduced_reports_*.parquet", audit_fn=trigger_continuous_audits)

        if bool(self.config["global.export_parquet"]) and out_parquet.exists() and not cell_filter:
            audit_tripartite(
                run_override=self.run_dir.as_posix(),
                res_override=active_res,
                runs_base_dir=self.run_dir.parent,
                config=self.config,
                enforce_ok=True,
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ReduceRes8ReportsExecutor(config, run_dir, dag_id, inputs_dict).execute()