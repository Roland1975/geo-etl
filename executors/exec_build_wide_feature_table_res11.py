# executors/exec_build_wide_feature_table_res11.py
# VERSION ID: 04

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits

logger = logging.getLogger(__name__)


class BuildWideFeatureTableRes11Executor(BaseExecutor):
    """
    [REG-WIDE-01], [REG-SUPER-01], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 52: Targeted Res 10 -> Res 11 C++ Spatial Clipping & Wide Boolean Feature Table Executor.
    """
    def _discover_inputs(self) -> Tuple[Optional[str], Dict[str, str], Optional[str], Optional[str]]:
        ctx_file = self.find_upstream_file("context_store_res10.parquet")
        ctx_expr = f"read_parquet('{ctx_file.as_posix()}')" if ctx_file else None

        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building",
                "addresses_address",
                "places_place",
                "transportation_segment",
                "transit_route",
                "transit_stop",
            ],
            dep_id="filter_entity_store"
        )

        topo_file = self.find_upstream_file("face_to_face_store.parquet")
        topo_expr = f"read_parquet('{topo_file.as_posix()}')" if topo_file else None

        super_file = self.find_upstream_file("super_entities_atomic.parquet")
        super_expr = f"read_parquet('{super_file.as_posix()}')" if super_file else None
        return ctx_expr, flt_tables, topo_expr, super_expr

    def execute(self) -> None:
        logger.info(f"Starting Executor: Wide Boolean Feature Table Res 11 under stage '{self.dag_id}'.")
        try:
            only_eligible = bool(self.config[f"{self.dag_id}.only_eligible_res10_cells"])
            _ = self.config[f"{self.dag_id}.cube_dimensions"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise

        ctx_expr, flt_tables, topo_expr, super_expr = self._discover_inputs()
        contract = ParquetContractValidator.get_wide_feature_table_res11_contract(self.config)
        out_table = "out_wide_feature_table_res11"
        out_parquet = self.out_dir / "wide_feature_table_res11.parquet"

        with self.managed_processor(WideFeatureTableRes11Processor, context_id=f"exec_{self.dag_id}") as (conn, processor):
            processor.process_wide_table(
                context_res10_expr=ctx_expr,
                flt_tables=flt_tables,
                topo_store_expr=topo_expr,
                output_table_name=out_table,
                only_eligible_res10_cells=only_eligible,
                super_atomic_expr=super_expr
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
            self.finalize_audits(glob_pattern="wide_feature_table_res11*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildWideFeatureTableRes11Executor(config, run_dir, dag_id, inputs_dict).execute()