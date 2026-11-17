# executors/exec_prep_targets_2d_multi_street.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_targets_2d_multi_street import (
    PrepTargets2dMultiStreetProcessor,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class PrepTargets2dMultiStreetExecutor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 34: 2D Multi-Street Polygon Routing Targets (3 Entry Strategies & sn_perim_tiers R1/R2@Res11, R3@Res10).
    """

    def _discover_targets_2d_multi_inputs(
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
        ent_dir = (
            self.inputs_dict["build_entity_store"]
            if "build_entity_store" in self.inputs_dict
            else None
        )
        ent_bld_pq = (
            (ent_dir / "buildings_building.parquet")
            if (ent_dir and (ent_dir / "buildings_building.parquet").exists())
            else self.find_upstream_file("buildings_building.parquet")
        )
        ent_bld_expr = f"read_parquet('{ent_bld_pq.as_posix()}')" if ent_bld_pq else None

        rm_dir = (
            self.inputs_dict["build_road_magnets_res12"]
            if "build_road_magnets_res12" in self.inputs_dict
            else None
        )
        topo_pq = (
            (rm_dir / "road_topology_res12.parquet")
            if (rm_dir and (rm_dir / "road_topology_res12.parquet").exists())
            else self.find_upstream_file("road_topology_res12.parquet")
        )
        road_topo_expr = f"read_parquet('{topo_pq.as_posix()}')" if topo_pq else None

        snap_dir = (
            self.inputs_dict["snap_facade_entities_res12"]
            if "snap_facade_entities_res12" in self.inputs_dict
            else None
        )
        feat_pq = (
            (snap_dir / "super_magnet_features.parquet")
            if (snap_dir and (snap_dir / "super_magnet_features.parquet").exists())
            else self.find_upstream_file("super_magnet_features.parquet")
        )
        magnet_features_expr = f"read_parquet('{feat_pq.as_posix()}')" if feat_pq else None

        orig_dir = (
            self.inputs_dict["prep_origins_res11"]
            if "prep_origins_res11" in self.inputs_dict
            else None
        )
        orig_pq = (
            (orig_dir / "origins_res11.parquet")
            if (orig_dir and (orig_dir / "origins_res11.parquet").exists())
            else self.find_upstream_file("origins_res11.parquet")
        )
        origins_res11_expr = f"read_parquet('{orig_pq.as_posix()}')" if orig_pq else None

        return ent_bld_expr, flt_tables, road_topo_expr, magnet_features_expr, origins_res11_expr

    def execute(self) -> None:
        """1. Runs PrepTargets2dMultiStreetProcessor and exports/validates targets_2d_multi_street.parquet."""
        logger.info(f"Starting Executor: Prepare 2D Multi-Street Polygon Routing Targets under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.routing_tuples_cfg_csv"]
            _ = self.config[f"{self.dag_id}.facade_max_dist_m"]
            _ = self.config[f"{self.dag_id}.bosa_door_max_dist_m"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        ent_bld, flt_tables, road_topo, mag_feats, orig_r11 = self._discover_targets_2d_multi_inputs()
        t_2d_sn = "out_targets_2d_multi_street"
        pq_2d_sn = self.out_dir / "targets_2d_multi_street.parquet"

        with self.managed_processor(PrepTargets2dMultiStreetProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_targets_2d_multi_street(
                ent_bld,
                flt_tables,
                road_topo,
                mag_feats,
                orig_r11,
                t_2d_sn,
                reports_out_dir=self.out_dir,
            )
            c_2d_sn = self.export_and_validate(
                conn,
                t_2d_sn,
                pq_2d_sn,
                ParquetContractValidator.get_targets_2d_multi_street_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="target_node_id, tuple_slug, entity_id",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully prepared 2D Multi-Street Targets -> \033[1;92m{c_2d_sn}\033[0m targets "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepTargets2dMultiStreetExecutor(config, run_dir, dag_id, inputs_dict).execute()
