# executors/exec_build_super_magnet_store.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_division_store import DIVISION_LEVELS
from core.logic_build_super_magnet_store import SuperMagnetStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildSuperMagnetStoreExecutor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 18: H3 Res 12 1:1 Road Magnets, 1-M Facade Links, 24 DaaS Variables & 4 Direct ASCII Reports.
    """

    def _discover_magnet_inputs(
        self,
    ) -> Tuple[Dict[str, str], Optional[str], Optional[str], Optional[str], Dict[int, str], Optional[str], Optional[str]]:
        """1. Discovers filtered, unclipped building, clipped road, division, and origin Parquet inputs."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building", "base_land_use", "addresses_address", "places_place",
                "transit_stop", "base_water", "transportation_segment", "transit_route",
            ],
            dep_id="filter_entity_store",
        )
        ent_dir = self.inputs_dict["build_entity_store"] if "build_entity_store" in self.inputs_dict else None
        ent_bld_pq = (ent_dir / "buildings_building.parquet") if (ent_dir and (ent_dir / "buildings_building.parquet").exists()) else self.find_upstream_file("buildings_building.parquet")
        ent_bld_expr = f"read_parquet('{ent_bld_pq.as_posix()}')" if ent_bld_pq else None

        clip_dir = self.inputs_dict["build_entity_clipped_store"] if "build_entity_clipped_store" in self.inputs_dict else None
        clip_road_pq = (clip_dir / "transportation_segment.parquet") if (clip_dir and (clip_dir / "transportation_segment.parquet").exists()) else self.find_upstream_file("transportation_segment.parquet")
        clip_road_expr = f"read_parquet('{clip_road_pq.as_posix()}')" if clip_road_pq else None

        div_file = self.find_upstream_file("division_h3_res9_bridge.parquet")
        div_bridge_expr = f"read_parquet('{div_file.as_posix()}')" if div_file else None
        div_contours: Dict[int, str] = {}
        for lvl, label, _ in DIVISION_LEVELS:
            c_pq = self.find_upstream_file(f"division_{label}.parquet")
            if c_pq:
                div_contours[lvl] = f"read_parquet('{c_pq.as_posix()}')"

        o9_pq = self.find_upstream_file("routing_origins_res9.parquet")
        o8_pq = self.find_upstream_file("routing_origins_res8.parquet")
        o9_expr = f"read_parquet('{o9_pq.as_posix()}')" if o9_pq else None
        o8_expr = f"read_parquet('{o8_pq.as_posix()}')" if o8_pq else None
        return flt_tables, ent_bld_expr, clip_road_expr, div_bridge_expr, div_contours, o9_expr, o8_expr

    def execute(self) -> None:
        """1. Runs SuperMagnetStoreProcessor and exports/validates the 4 GeoParquet tables."""
        logger.info(f"Starting Executor: Super Magnet Store H3 Res 12 & DaaS under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.road_densify_step_m"]
            _ = self.config[f"{self.dag_id}.legal_speed_defaults_kmh"]
            _ = self.config[f"{self.dag_id}.affluence_scores"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        flt_tables, ent_bld, clip_road, div_br, div_cts, o9, o8 = self._discover_magnet_inputs()
        t_div, t_idx, t_feat, t_hw = "out_div_lookup", "out_super_magnet_index", "out_super_magnet_features", "out_hw_targets"
        pq_div = self.out_dir / "division_lookup.parquet"
        pq_idx = self.out_dir / "super_magnet_index.parquet"
        pq_feat = self.out_dir / "super_magnet_features.parquet"
        pq_hw = self.out_dir / "highway_access_targets.parquet"

        with self.managed_processor(SuperMagnetStoreProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_super_magnets(
                flt_tables, ent_bld, clip_road, div_br, div_cts, o9, o8,
                t_div, t_idx, t_feat, t_hw, reports_out_dir=self.out_dir,
            )
            c_div = self.export_and_validate(
                conn, t_div, pq_div, ParquetContractValidator.get_division_lookup_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="div_hash_id", strict_row_group=True,
            )
            c_idx = self.export_and_validate(
                conn, t_idx, pq_idx, ParquetContractValidator.get_super_magnet_index_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            c_feat = self.export_and_validate(
                conn, t_feat, pq_feat, ParquetContractValidator.get_super_magnet_features_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12, entity_role, entity_id", strict_row_group=True,
            )
            c_hw = self.export_and_validate(
                conn, t_hw, pq_hw, ParquetContractValidator.get_highway_access_targets_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="target_slug, target_res12", strict_row_group=True,
            )
            logger.info(
                f"Successfully built Super Magnet Store -> [1;92m{c_idx}[0m magnets, "
                f"[1;92m{c_feat}[0m features, [1;92m{c_div}[0m div hashes, "
                f"[1;92m{c_hw}[0m hw targets & [1;92m{len(reports)}[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildSuperMagnetStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
