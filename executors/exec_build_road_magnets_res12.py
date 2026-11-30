# executors/exec_build_road_magnets_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.logic_overture_build_division_store import OvertureDivisionStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import resolve_active_overture_release, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildRoadMagnetsRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 18: 1:N Road Topology, 1:1 H3 Res 12 Road Magnets, 0D Divisions & Highway Access Targets.
    """

    def _discover_road_magnet_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Dict[int, str]]:
        """1. Discovers clipped/filtered road segments and upstream L1..L5 division Parquet inputs."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=["transportation_segment"],
            dep_id="filter_entity_store",
        )
        clip_road = self._resolve_pq("build_entity_clipped_store", "transportation_segment.parquet")
        road_src_expr = clip_road or (
            flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else None
        )
        div_bridge_expr: Optional[str] = None
        div_contours: Dict[int, str] = {}
        if "global.overture_base_dir" in self.config and "ingest_overture_transit.overture_source_dataset" in self.config:
            ov_base_raw = str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'")
            ov_base_cand = (self.run_dir.parents[2] / ov_base_raw) if len(self.run_dir.parents) >= 3 else Path(ov_base_raw)
            ov_base = ov_base_cand if ov_base_cand.is_dir() else Path(ov_base_raw)
            ds_name = str(self.config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
            try:
                rel_name = resolve_active_overture_release(self.config)
            except (FileNotFoundError, KeyError, ValueError):
                rel_name = ""
            derived_div_dir = ov_base / rel_name / ds_name / "derived" / "divisions" if rel_name else None
            if derived_div_dir is not None and derived_div_dir.is_dir():
                br_p = derived_div_dir / "division_h3_res9_bridge.parquet"
                if br_p.is_file():
                    div_bridge_expr = f"read_parquet('{br_p.as_posix()}')"
                for lvl, _, out_fname in OvertureDivisionStoreProcessor.resolve_overture_division_level_specs(self.config):
                    c_p = derived_div_dir / out_fname
                    if c_p.is_file():
                        div_contours[lvl] = f"read_parquet('{c_p.as_posix()}')"
        return road_src_expr, div_bridge_expr, div_contours

    def execute(self) -> None:
        """1. Runs RoadMagnetsRes12Processor and exports/validates the 4 GeoParquet tables."""
        logger.info(f"Starting Executor: Road Topology 1:N & Road Magnets H3 Res 12 under stage '{self.dag_id}'.")
        self.require_config_keys(
            "road_magnets_cfg_csv",
            "street_lexical_rules_cfg_csv",
            "daas_variables_cfg_csv",
            "filter_entity_store_cfg_csv",
            "road_densify_step_m",
            "true_intersection_max_dist_m",
        )

        road_src, div_br, div_cts = self._discover_road_magnet_inputs()
        t_topo = "out_road_topology_res12"
        t_mag = "out_road_magnets_res12"
        t_div = "out_div_lookup"
        t_hw = "out_hw_targets"

        pq_topo = self.out_dir / "road_topology_res12.parquet"
        pq_mag = self.out_dir / "road_magnets_res12.parquet"
        pq_div = self.out_dir / "division_lookup.parquet"
        pq_hw = self.out_dir / "highway_access_targets.parquet"

        with self.managed_processor(RoadMagnetsRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            exported_topo_cnt: List[int] = []

            def on_topo_ready(tbl_name: str) -> Optional[Path]:
                c_t = self.export_and_validate(
                    conn, tbl_name, pq_topo, ParquetContractValidator.get_road_topology_res12_contract(metric_crs=proc.metric_crs),
                    rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12, class_prio, segment_id", strict_row_group=True,
                )
                exported_topo_cnt.append(c_t)
                return pq_topo if pq_topo.is_file() else None

            reports = proc.process_road_magnets_res12(
                road_src, div_br, div_cts,
                t_topo, t_mag, t_div, t_hw, reports_out_dir=self.out_dir,
                on_topo_ready=on_topo_ready,
            )
            if exported_topo_cnt:
                c_topo = exported_topo_cnt[0]
            else:
                c_topo = self.export_and_validate(
                    conn, t_topo, pq_topo, ParquetContractValidator.get_road_topology_res12_contract(metric_crs=proc.metric_crs),
                    rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12, class_prio, segment_id", strict_row_group=True,
                )
            c_mag = self.export_and_validate(
                conn, t_mag, pq_mag, ParquetContractValidator.get_road_magnets_res12_contract(metric_crs=proc.metric_crs),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            c_div = self.export_and_validate(
                conn, t_div, pq_div, ParquetContractValidator.get_division_lookup_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="div_hash_id", strict_row_group=True,
            )
            c_hw = self.export_and_validate(
                conn, t_hw, pq_hw, ParquetContractValidator.get_highway_access_targets_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="target_slug, target_res12", strict_row_group=True,
            )
            logger.info(
                f"Successfully built Road Magnets Res 12 -> \033[1;92m{c_topo}\033[0m topo rows (1:N), "
                f"\033[1;92m{c_mag}\033[0m magnets (1:1), \033[1;92m{c_div}\033[0m div hashes, "
                f"\033[1;92m{c_hw}\033[0m hw targets & \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildRoadMagnetsRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
