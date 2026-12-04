# executors/exec_probe_regional_macro_routes.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ProbeRegionalMacroRoutesExecutor(BaseExecutor):
    """
    [REG-VAL-05], [REG-VAL-07], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 36: Regional Macro K-NN Routes & Multimodal Hub Probes at H3 Res 9.
    """

    def _discover_macro_routing_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str]]:
        """1. Discovers Stage 30 origins_res11 and Stages 31..34 target Parquets."""
        return (
            self._resolve_pq("prep_origins_res11", "origins_res11.parquet"),
            self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet"),
            self._resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet"),
            self._resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet"),
            self._resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet"),
        )

    def execute(self) -> None:
        """1. Runs ProbeRegionalMacroRoutesProcessor and exports/validates macro_edges_res9.parquet & transit_hub_probes_res9.parquet."""
        logger.info(f"Starting Executor: Probe Regional Macro Routes & Multimodal Hub under stage '{self.dag_id}'.")
        self.require_config_keys(
            "routing_tuples_cfg_csv",
            "gtfs_route_types_cfg_csv",
            "valhalla_api_urls",
            "central_hub_lat",
            "offset_walk_speed_mps",
            "offset_auto_speed_mps",
            "transit_wait_penalty_sec",
            "transit_tram_rail_speed_mps",
            "transit_bus_speed_mps",
            "transit_fallback_walk_sec",
            "probe_fallback_tt_sec",
            "probe_fallback_min_auto_dist_m",
            "probe_dedup_min_parents",
            "hub_min_dist_m",
            "hub_priority_macro_cats",
            "stop_access_grid_m",
            "block_res8_wave_size",
            "use_valhalla_cache",
        )

        orig_r11, t0d, t1d, t2d_s1, t2d_sn = self._discover_macro_routing_inputs()
        t_macro = "out_macro_edges_res9"
        t_probes = "out_transit_hub_probes_res9"
        pq_macro = self.out_dir / "macro_edges_res9.parquet"
        pq_probes = self.out_dir / "transit_hub_probes_res9.parquet"

        with self.managed_processor(ProbeRegionalMacroRoutesProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_regional_macro_routes(
                orig_r11,
                t0d,
                t1d,
                t2d_s1,
                t2d_sn,
                t_macro,
                t_probes,
                reports_out_dir=self.out_dir,
            )
            c_mac = self.export_and_validate(
                conn,
                t_macro,
                pq_macro,
                ParquetContractValidator.get_macro_edges_res9_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="parent_res9, target_res11, mode",
                strict_row_group=True,
            )
            c_prb = self.export_and_validate(
                conn,
                t_probes,
                pq_probes,
                ParquetContractValidator.get_transit_hub_probes_res9_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="parent_res9",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully probed Regional Macro Routes -> \033[1;92m{c_mac}\033[0m macro_edges_res9, "
                f"\033[1;92m{c_prb}\033[0m transit_hub_probes_res9 & \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ProbeRegionalMacroRoutesExecutor(config, run_dir, dag_id, inputs_dict).execute()
