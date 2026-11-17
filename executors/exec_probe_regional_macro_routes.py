# executors/exec_probe_regional_macro_routes.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ProbeRegionalMacroRoutesExecutor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 36: Regional Macro K-NN Routes & Multimodal Hub Probes at H3 Res 9.
    """

    def _discover_macro_routing_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str]]:
        """1. Discovers Stage 30 origins_res11 and Stages 31..34 target Parquets."""
        def _resolve_pq(stage_key: str, filename: str) -> Optional[str]:
            stg_dir = self.inputs_dict[stage_key] if stage_key in self.inputs_dict else None
            pq_path = (
                (stg_dir / filename)
                if (stg_dir and (stg_dir / filename).exists())
                else self.find_upstream_file(filename)
            )
            return f"read_parquet('{pq_path.as_posix()}')" if pq_path else None

        origins_expr = _resolve_pq("prep_origins_res11", "origins_res11.parquet")
        t0d_expr = _resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet")
        t1d_expr = _resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet")
        t2d_s1_expr = _resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet")
        t2d_sn_expr = _resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet")
        return origins_expr, t0d_expr, t1d_expr, t2d_s1_expr, t2d_sn_expr

    def execute(self) -> None:
        """1. Runs ProbeRegionalMacroRoutesProcessor and exports/validates macro_edges_res9.parquet & transit_hub_probes_res9.parquet."""
        logger.info(f"Starting Executor: Probe Regional Macro Routes & Multimodal Hub under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.routing_tuples_cfg_csv"]
            _ = self.config[f"{self.dag_id}.valhalla_api_urls"]
            _ = self.config[f"{self.dag_id}.macro_max_per_cat"]
            _ = self.config[f"{self.dag_id}.central_hub_lat"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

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
                f"\033[1;92m{c_prb}\033[0m transit_hub_probes_res9 & \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ProbeRegionalMacroRoutesExecutor(config, run_dir, dag_id, inputs_dict).execute()
