# executors/exec_build_wide_feature_table_res11.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.engine import get_duckdb_connection
from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits

logger = logging.getLogger(__name__)


class BuildWideFeatureTableRes11Executor(BaseExecutor):
    """
    [REG-WIDE-01], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 52: Targeted Res 10 -> Res 11 C++ Spatial Clipping & Wide Boolean Feature Table Executor.
    """
    def _discover_inputs(self) -> Tuple[Optional[str], Dict[str, str], Optional[str]]:
        ctx_file = self.find_upstream_file(f"context_store_res10_{self.toi_name}.parquet")
        ctx_expr = f"read_parquet('{ctx_file.as_posix()}')" if ctx_file else None

        flt_tables: Dict[str, str] = {}
        flt_dir = self.inputs_dict.get("filter_entity_store") if "filter_entity_store" in self.inputs_dict else None
        for schema in ("buildings_building", "transportation_segment", "transit_route", "transit_stop"):
            fname = f"{schema}_{self.toi_name}.parquet"
            cand = (flt_dir / fname) if (flt_dir and (flt_dir / fname).exists()) else self.find_upstream_file(fname)
            if cand is not None and cand.exists():
                flt_tables[schema] = f"read_parquet('{cand.as_posix()}')"

        topo_file = self.find_upstream_file(f"face_to_face_store_{self.toi_name}.parquet")
        topo_expr = f"read_parquet('{topo_file.as_posix()}')" if topo_file else None
        return ctx_expr, flt_tables, topo_expr

    def execute(self) -> None:
        logger.info(f"Starting Executor: Wide Boolean Feature Table Res 11 under stage '{self.dag_id}'.")
        try:
            only_eligible = bool(self.config[f"{self.dag_id}.only_eligible_res10_cells"])
            _ = self.config[f"{self.dag_id}.cube_dimensions"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise

        ctx_expr, flt_tables, topo_expr = self._discover_inputs()
        contract = ParquetContractValidator.get_wide_feature_table_res11_contract(self.config)
        out_table = "out_wide_feature_table_res11"
        out_parquet = self.out_dir / f"wide_feature_table_res11_{self.toi_name}.parquet"

        conn = get_duckdb_connection(self.config, context_id=f"exec_{self.dag_id}")
        processor = WideFeatureTableRes11Processor(conn, config=self.config)
        try:
            processor.process_wide_table(
                context_res10_expr=ctx_expr,
                flt_tables=flt_tables,
                topo_store_expr=topo_expr,
                output_table_name=out_table,
                only_eligible_res10_cells=only_eligible
            )
            count = self.export_and_validate(
                conn=conn,
                table_name=out_table,
                out_parquet=out_parquet,
                contract=contract,
                rule_tag="[REG-WIDE-01]",
                require_misc=False,
                order_by="h3_res11, h3_res10, h3_res9, h3_res8",
                strict_row_group=True
            )
            logger.info(
                f"Successfully built Wide Feature Table Res 11 -> \033[1;92m{count}\033[0m cells saved "
                f"({out_parquet.name}). | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="wide_feature_table_res11_*.parquet", audit_fn=trigger_continuous_audits)
        except Exception as e:
            logger.error(f"Critical execution error in BuildWideFeatureTableRes11Executor: {e}")
            raise e
        finally:
            conn.close()


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildWideFeatureTableRes11Executor(config, run_dir, dag_id, inputs_dict).execute()