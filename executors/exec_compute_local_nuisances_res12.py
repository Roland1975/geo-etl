# executors/exec_compute_local_nuisances_res12.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_compute_local_nuisances_res12 import ComputeLocalNuisancesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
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
        return (
            self._resolve_pq("build_road_magnets_res12", "road_magnets_res12.parquet"),
            self._resolve_pq("build_entity_clipped_store", "transportation_segment.parquet"),
            self._resolve_pq("build_entity_store", "buildings_building.parquet"),
            flt_tables,
            self._resolve_pq("snap_facade_entities_res12", "super_magnet_features.parquet"),
        )

    def execute(self) -> None:
        """1. Runs ComputeLocalNuisancesRes12Processor and exports/validates magnet_nuisances_res12.parquet."""
        logger.info(f"Starting Executor: Compute Local Nuisances & Perimeter Distances Res 12 under stage '{self.dag_id}'.")
        self.require_config_keys("local_nuisances_cfg_csv", "h3_res8_halo_ring_k")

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
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeLocalNuisancesRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
