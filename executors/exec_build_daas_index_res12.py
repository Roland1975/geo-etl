# executors/exec_build_daas_index_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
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

        snap_dir = (
            self.inputs_dict["snap_facade_entities_res12"]
            if "snap_facade_entities_res12" in self.inputs_dict
            else None
        )
        stats_pq = (
            (snap_dir / "magnet_bosa_stats_res12.parquet")
            if (snap_dir and (snap_dir / "magnet_bosa_stats_res12.parquet").exists())
            else self.find_upstream_file("magnet_bosa_stats_res12.parquet")
        )
        feat_pq = (
            (snap_dir / "super_magnet_features.parquet")
            if (snap_dir and (snap_dir / "super_magnet_features.parquet").exists())
            else self.find_upstream_file("super_magnet_features.parquet")
        )
        bld3d_pq = (
            (snap_dir / "building_3d_bosa_res12.parquet")
            if (snap_dir and (snap_dir / "building_3d_bosa_res12.parquet").exists())
            else self.find_upstream_file("building_3d_bosa_res12.parquet")
        )
        magnet_bosa_stats_expr = f"read_parquet('{stats_pq.as_posix()}')" if stats_pq else None
        magnet_features_expr = f"read_parquet('{feat_pq.as_posix()}')" if feat_pq else None
        building_3d_expr = f"read_parquet('{bld3d_pq.as_posix()}')" if bld3d_pq else None

        nuis_dir = (
            self.inputs_dict["compute_local_nuisances_res12"]
            if "compute_local_nuisances_res12" in self.inputs_dict
            else None
        )
        nuis_pq = (
            (nuis_dir / "magnet_nuisances_res12.parquet")
            if (nuis_dir and (nuis_dir / "magnet_nuisances_res12.parquet").exists())
            else self.find_upstream_file("magnet_nuisances_res12.parquet")
        )
        magnet_nuisances_expr = f"read_parquet('{nuis_pq.as_posix()}')" if nuis_pq else None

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

        return (
            road_magnets_expr,
            magnet_bosa_stats_expr,
            magnet_features_expr,
            building_3d_expr,
            magnet_nuisances_expr,
            clip_road_expr,
            ent_bld_expr,
            flt_tables,
        )

    def execute(self) -> None:
        """1. Runs BuildDaasIndexRes12Processor and exports/validates super_magnet_index.parquet."""
        logger.info(f"Starting Executor: Build DaaS Index Res 12 & Super Magnet Index under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.daas_variables_cfg_csv"]
            _ = self.config[f"{self.dag_id}.brands_affluence_cfg_csv"]
            _ = self.config[f"{self.dag_id}.legal_speed_defaults_kmh"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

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
                ParquetContractValidator.get_super_magnet_index_contract(),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully built DaaS Index Res 12 -> \033[1;92m{c_idx}\033[0m super magnets (63 cols) "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildDaasIndexRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
