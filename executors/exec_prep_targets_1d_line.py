# executors/exec_prep_targets_1d_line.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_targets_1d_line import PrepTargets1dLineProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class PrepTargets1dLineExecutor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 32: 1D Network Entry Routing Targets (Motorway Onramp Junctions vs Primary/Secondary True Intersections) at H3 Res 11.
    """

    def _discover_targets_1d_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """1. Discovers Stage 18 road_topology_res12 + highway_access_targets and Stage 30 origins_res11."""
        return (
            self._resolve_pq("build_road_magnets_res12", "road_topology_res12.parquet"),
            self._resolve_pq("build_road_magnets_res12", "highway_access_targets.parquet"),
            self._resolve_pq("prep_origins_res11", "origins_res11.parquet"),
        )

    def execute(self) -> None:
        """1. Runs PrepTargets1dLineProcessor and exports/validates targets_1d_line_res11.parquet."""
        logger.info(f"Starting Executor: Prepare 1D Network Entry Routing Targets Res 11 under stage '{self.dag_id}'.")
        self.require_config_keys("routing_tuples_cfg_csv", "onramp_junction_max_dist_m")

        road_topo, hw_tgts, orig_r11 = self._discover_targets_1d_inputs()
        t_1d = "out_targets_1d_line_res11"
        pq_1d = self.out_dir / "targets_1d_line_res11.parquet"

        with self.managed_processor(PrepTargets1dLineProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_targets_1d_line(
                road_topo,
                hw_tgts,
                orig_r11,
                t_1d,
                reports_out_dir=self.out_dir,
            )
            c_1d = self.export_and_validate(
                conn,
                t_1d,
                pq_1d,
                ParquetContractValidator.get_targets_1d_line_res11_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="tuple_slug, target_res11",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully prepared 1D Network Entry Targets Res 11 -> \033[1;92m{c_1d}\033[0m targets "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepTargets1dLineExecutor(config, run_dir, dag_id, inputs_dict).execute()
