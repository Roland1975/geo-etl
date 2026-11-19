# executors/exec_prep_origins_res11.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_origins_res11 import PrepOriginsRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class PrepOriginsRes11Executor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 30: H3 Res 12 -> Origin Res 11 Reduction & Directional Offset Map.
    """

    def _discover_prep_origins_inputs(self) -> Tuple[Optional[str], Optional[str]]:
        """1. Discovers Stage 18 road_topology_res12 and Stage 21 super_magnet_index (with fallback on road_magnets_res12)."""
        road_topo_expr = self._resolve_pq("build_road_magnets_res12", "road_topology_res12.parquet")
        magnets_expr = self._resolve_pq("build_daas_index_res12", "super_magnet_index.parquet") or (
            self._resolve_pq("build_road_magnets_res12", "road_magnets_res12.parquet")
        )
        return road_topo_expr, magnets_expr

    def execute(self) -> None:
        """1. Runs PrepOriginsRes11Processor and exports/validates origins_res11.parquet and origin_res12_to_res11_map.parquet."""
        logger.info(f"Starting Executor: Prepare Origins Res 11 & Offset Map under stage '{self.dag_id}'.")
        self.require_config_keys("oneway_offset_penalty_factor", "max_offset_alert_m")

        road_topo_expr, magnets_expr = self._discover_prep_origins_inputs()
        t_orig = "out_origins_res11"
        t_map = "out_origin_res12_to_res11_map"
        pq_orig = self.out_dir / "origins_res11.parquet"
        pq_map = self.out_dir / "origin_res12_to_res11_map.parquet"

        with self.managed_processor(PrepOriginsRes11Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_origins_res11(
                road_topo_expr,
                magnets_expr,
                t_orig,
                t_map,
                reports_out_dir=self.out_dir,
            )
            c_orig = self.export_and_validate(
                conn,
                t_orig,
                pq_orig,
                ParquetContractValidator.get_origins_res11_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="origin_res11",
                strict_row_group=True,
            )
            c_map = self.export_and_validate(
                conn,
                t_map,
                pq_map,
                ParquetContractValidator.get_origin_res12_to_res11_map_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully prepared Origins Res 11 -> \033[1;92m{c_orig}\033[0m origins_res11, "
                f"\033[1;92m{c_map}\033[0m res12->res11 map rows & \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepOriginsRes11Executor(config, run_dir, dag_id, inputs_dict).execute()
