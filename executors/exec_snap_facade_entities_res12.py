# executors/exec_snap_facade_entities_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_snap_facade_entities_res12 import SnapFacadeEntitiesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class SnapFacadeEntitiesRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 19: Spawn LPT h3_res8 1-M Facade Snapping, BOSA Anti-Clone Lock & 3D Floor Cascade.
    """

    def _discover_facade_snapping_inputs(
        self,
    ) -> Tuple[Dict[str, str], Optional[str], Optional[str], Optional[str]]:
        """1. Discovers filtered entities, unclipped master buildings, and Stage 18 road magnets/topology."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building",
                "base_land_use",
                "addresses_address",
                "places_place",
                "transit_stop",
                "transit_route",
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
        rm_mag_pq = (
            (rm_dir / "road_magnets_res12.parquet")
            if (rm_dir and (rm_dir / "road_magnets_res12.parquet").exists())
            else self.find_upstream_file("road_magnets_res12.parquet")
        )
        rm_topo_pq = (
            (rm_dir / "road_topology_res12.parquet")
            if (rm_dir and (rm_dir / "road_topology_res12.parquet").exists())
            else self.find_upstream_file("road_topology_res12.parquet")
        )
        road_magnets_expr = f"read_parquet('{rm_mag_pq.as_posix()}')" if rm_mag_pq else None
        road_topo_expr = f"read_parquet('{rm_topo_pq.as_posix()}')" if rm_topo_pq else None

        return flt_tables, ent_bld_expr, road_magnets_expr, road_topo_expr

    def execute(self) -> None:
        """1. Runs SnapFacadeEntitiesRes12Processor and exports/validates the 3 GeoParquet tables."""
        logger.info(f"Starting Executor: Snap Facade Entities H3 Res 12 & BOSA 3D under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.facade_snapping_cfg_csv"]
            _ = self.config[f"{self.dag_id}.r8_micro_batch_size"]
            _ = self.config[f"{self.dag_id}.default_floor_height_m"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        flt_tables, ent_bld, road_mags, road_topo = self._discover_facade_snapping_inputs()
        t_feat = "out_super_magnet_features"
        t_stats = "out_magnet_bosa_stats_res12"
        t_bld3d = "out_building_3d_bosa_res12"

        pq_feat = self.out_dir / "super_magnet_features.parquet"
        pq_stats = self.out_dir / "magnet_bosa_stats_res12.parquet"
        pq_bld3d = self.out_dir / "building_3d_bosa_res12.parquet"

        with self.managed_processor(SnapFacadeEntitiesRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_snap_facade_entities_res12(
                flt_tables,
                ent_bld,
                road_mags,
                road_topo,
                t_feat,
                t_stats,
                t_bld3d,
                reports_out_dir=self.out_dir,
            )
            c_feat = self.export_and_validate(
                conn,
                t_feat,
                pq_feat,
                ParquetContractValidator.get_super_magnet_features_contract(),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="COALESCE(h3_res12, 0), entity_role, entity_id",
                strict_row_group=True,
            )
            c_stats = self.export_and_validate(
                conn,
                t_stats,
                pq_stats,
                ParquetContractValidator.get_magnet_bosa_stats_res12_contract(),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            c_bld3d = self.export_and_validate(
                conn,
                t_bld3d,
                pq_bld3d,
                ParquetContractValidator.get_building_3d_bosa_res12_contract(),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_res12, h3_res9, entity_id",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully snapped Facade Entities Res 12 -> \033[1;92m{c_feat}\033[0m features, "
                f"\033[1;92m{c_stats}\033[0m magnet stats (1:1), \033[1;92m{c_bld3d}\033[0m 3D BOSA buildings "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    SnapFacadeEntitiesRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
