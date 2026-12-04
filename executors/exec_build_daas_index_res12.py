# executors/exec_build_daas_index_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildDaasIndexRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 21: 3D BOSA Cascade, Commercial Brands, 24 DaaS Variables & 63-Column Super Magnet Index.
    """

    def _discover_daas_index_inputs(
        self,
    ) -> Tuple[
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Dict[str, str],
    ]:
        """1. Discovers Stage 18/19/20 Parquet outputs and clipped/master/filtered upstream tables."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building",
                "base_land_use",
                "addresses_address",
                "places_place",
                "transportation_segment",
            ],
            dep_id="filter_entity_store",
        )
        return (
            self._resolve_pq("build_road_magnets_res12", "road_magnets_res12.parquet"),
            self._resolve_pq("snap_facade_entities_res12", "magnet_bosa_stats_res12.parquet"),
            self._resolve_pq("snap_facade_entities_res12", "super_magnet_features.parquet"),
            self._resolve_pq("snap_facade_entities_res12", "building_3d_bosa_res12.parquet"),
            self._resolve_pq("compute_local_nuisances_res12", "magnet_nuisances_res12.parquet"),
            self._resolve_pq("build_entity_clipped_store", "transportation_segment.parquet"),
            self._resolve_pq("build_entity_store", "buildings_building.parquet"),
            flt_tables,
        )

    def execute(self) -> None:
        """1. Runs BuildDaasIndexRes12Processor and exports/validates super_magnet_index.parquet."""
        logger.info(f"Starting Executor: Build DaaS Index Res 12 & Super Magnet Index under stage '{self.dag_id}'.")
        self.require_config_keys(
            "daas_variables_cfg_csv",
            "brands_affluence_cfg_csv",
            "filter_entity_store_cfg_csv",
            "building_3d_rules_cfg_csv",
        )

        (
            road_mags,
            mag_stats,
            mag_feats,
            bld_3d,
            mag_nuis,
            clip_road,
            ent_bld,
            flt_tables,
        ) = self._discover_daas_index_inputs()

        t_idx = "out_super_magnet_index"
        pq_idx = self.out_dir / "super_magnet_index.parquet"

        with self.managed_processor(BuildDaasIndexRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_daas_index_res12(
                road_mags,
                mag_stats,
                mag_feats,
                bld_3d,
                mag_nuis,
                clip_road,
                ent_bld,
                flt_tables,
                t_idx,
                reports_out_dir=self.out_dir,
            )
            c_idx = self.export_and_validate(
                conn,
                t_idx,
                pq_idx,
                ParquetContractValidator.get_super_magnet_index_contract(metric_crs=proc.metric_crs),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully built DaaS Index Res 12 -> \033[1;92m{c_idx}\033[0m super magnets (63 cols) "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildDaasIndexRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
