# executors/exec_compute_local_nuisances_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_compute_local_nuisances_res12 import ComputeLocalNuisancesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ComputeLocalNuisancesRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 20: Vectorized H3 Res 8 Halo 1D_TRACE, 2D_POLY_BOUNDARY & 0D_POINT_CLUSTER Nuisance Distances.
    """

    def _discover_local_nuisances_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Dict[str, str], Optional[str]]:
        """1. Discovers Stage 18 road magnets, Stage 19 snapped features, clipped roads, master buildings, and filtered entities."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building",
                "base_land_use",
                "places_place",
                "transportation_segment",
                "transit_route",
            ],
            dep_id="filter_entity_store",
        )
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
        road_magnets_expr = f"read_parquet('{rm_mag_pq.as_posix()}')" if rm_mag_pq else None

        clip_dir = (
            self.inputs_dict["build_entity_clipped_store"]
            if "build_entity_clipped_store" in self.inputs_dict
            else None
        )
        clip_road_pq = (
            (clip_dir / "transportation_segment.parquet")
            if (clip_dir and (clip_dir / "transportation_segment.parquet").exists())
            else self.find_upstream_file("transportation_segment.parquet")
        )
        clip_road_expr = f"read_parquet('{clip_road_pq.as_posix()}')" if clip_road_pq else None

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

        snap_dir = (
            self.inputs_dict["snap_facade_entities_res12"]
            if "snap_facade_entities_res12" in self.inputs_dict
            else None
        )
        snap_feat_pq = (
            (snap_dir / "super_magnet_features.parquet")
            if (snap_dir and (snap_dir / "super_magnet_features.parquet").exists())
            else self.find_upstream_file("super_magnet_features.parquet")
        )
        magnet_features_expr = f"read_parquet('{snap_feat_pq.as_posix()}')" if snap_feat_pq else None

        return road_magnets_expr, clip_road_expr, ent_bld_expr, flt_tables, magnet_features_expr

    def execute(self) -> None:
        """1. Runs ComputeLocalNuisancesRes12Processor and exports/validates magnet_nuisances_res12.parquet."""
        logger.info(f"Starting Executor: Compute Local Nuisances & Perimeter Distances Res 12 under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.local_nuisances_cfg_csv"]
            _ = self.config[f"{self.dag_id}.h3_res8_halo_ring_k"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        road_mags, clip_road, ent_bld, flt_tables, mag_feats = self._discover_local_nuisances_inputs()
        t_nuis = "out_magnet_nuisances_res12"
        pq_nuis = self.out_dir / "magnet_nuisances_res12.parquet"

        with self.managed_processor(ComputeLocalNuisancesRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_local_nuisances_res12(
                road_mags,
                clip_road,
                ent_bld,
                flt_tables,
                mag_feats,
                t_nuis,
                reports_out_dir=self.out_dir,
            )
            c_nuis = self.export_and_validate(
                conn,
                t_nuis,
                pq_nuis,
                ParquetContractValidator.get_magnet_nuisances_res12_contract(),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully computed Local Nuisances Res 12 -> \033[1;92m{c_nuis}\033[0m magnets (10 distances) "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeLocalNuisancesRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
