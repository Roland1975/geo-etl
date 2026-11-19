# executors/exec_prep_targets_2d_single_street.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_targets_2d_single_street import (
    PrepTargets2dSingleStreetProcessor,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class PrepTargets2dSingleStreetExecutor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 33: 2D Single-Street Polygon Routing Targets (s1_facade_tiers R1/R2@Res11, R3@Res10).
    """

    def _discover_targets_2d_single_inputs(
        self,
    ) -> Tuple[Optional[str], Dict[str, str], Optional[str], Optional[str], Optional[str]]:
        """1. Discovers Stage 10 buildings, Stage 12 filtered tables, Stage 18 road topology, Stage 19 features, and Stage 30 origins."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building",
                "base_land_use",
                "addresses_address",
                "transportation_segment",
            ],
            dep_id="filter_entity_store",
        )
        return (
            self._resolve_pq("build_entity_store", "buildings_building.parquet"),
            flt_tables,
            self._resolve_pq("build_road_magnets_res12", "road_topology_res12.parquet"),
            self._resolve_pq("snap_facade_entities_res12", "super_magnet_features.parquet"),
            self._resolve_pq("prep_origins_res11", "origins_res11.parquet"),
        )

    def execute(self) -> None:
        """1. Runs PrepTargets2dSingleStreetProcessor and exports/validates targets_2d_single_street.parquet."""
        logger.info(f"Starting Executor: Prepare 2D Single-Street Polygon Routing Targets under stage '{self.dag_id}'.")
        self.require_config_keys(
            "routing_tuples_cfg_csv", "facade_max_dist_m", "bosa_door_max_dist_m"
        )

        ent_bld, flt_tables, road_topo, mag_feats, orig_r11 = self._discover_targets_2d_single_inputs()
        t_2d_s1 = "out_targets_2d_single_street"
        pq_2d_s1 = self.out_dir / "targets_2d_single_street.parquet"

        with self.managed_processor(PrepTargets2dSingleStreetProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_targets_2d_single_street(
                ent_bld,
                flt_tables,
                road_topo,
                mag_feats,
                orig_r11,
                t_2d_s1,
                reports_out_dir=self.out_dir,
            )
            c_2d_s1 = self.export_and_validate(
                conn,
                t_2d_s1,
                pq_2d_s1,
                ParquetContractValidator.get_targets_2d_single_street_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="target_node_id, tuple_slug, entity_id",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully prepared 2D Single-Street Targets -> \033[1;92m{c_2d_s1}\033[0m targets "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepTargets2dSingleStreetExecutor(config, run_dir, dag_id, inputs_dict).execute()
