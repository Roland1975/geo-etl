# executors/exec_build_division_store.py
# VERSION ID: 05

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_division_store import DIVISION_LEVELS, DivisionStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildDivisionStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [REG-DL-01], [GLOBAL-ARC-10], [GLOBAL-ARC-31], [GLOBAL-ARC-33],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 15: Regionalized Administrative Division Store Executor.
    """
    def _discover_inputs(self) -> Tuple[Optional[str], Optional[str]]:
        div_file = (
            self.find_upstream_file("divisions_division.parquet")
            or self.find_upstream_file("raw_divisions_division.parquet")
            or self.find_upstream_file(f"raw_divisions_division_{self.toi_name}.parquet")
        )
        area_file = (
            self.find_upstream_file("divisions_division_area.parquet")
            or self.find_upstream_file("raw_divisions_division_area.parquet")
            or self.find_upstream_file(f"raw_divisions_division_area_{self.toi_name}.parquet")
        )
        div_expr = f"read_parquet('{div_file.as_posix()}')" if div_file else None
        area_expr = f"read_parquet('{area_file.as_posix()}')" if area_file else None
        return div_expr, area_expr

    def execute(self) -> None:
        logger.info(f"Starting Executor: Administrative Division Store under stage '{self.dag_id}'.")
        try:
            toi_bbox = self.config["global.toi"]
            active_res = int(self.config["global.active_h3_resolution"])
            export_pq = bool(self.config["global.export_parquet"])
            if f"{self.dag_id}.levels_cfg_csv" in self.config:
                _ = str(self.config[f"{self.dag_id}.levels_cfg_csv"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}"
            ) from e

        div_expr, area_expr = self._discover_inputs()
        contour_contract = ParquetContractValidator.get_division_contour_contract()
        bridge_contract = ParquetContractValidator.get_division_bridge_contract()

        level_tables = {lvl: f"out_div_{label}" for lvl, label, _ in DIVISION_LEVELS}
        bridge_table = "out_div_h3_res9_bridge"

        with self.managed_processor(
            DivisionStoreProcessor,
            context_id=f"exec_{self.dag_id}",
            toi_bbox=toi_bbox,
            active_h3_resolution=active_res,
        ) as (conn, processor):
            processor.process_divisions(
                div_expr=div_expr,
                area_expr=area_expr,
                level_tables=level_tables,
                bridge_table_name=bridge_table,
            )

            total_contours = 0
            for lvl, label, _ in DIVISION_LEVELS:
                out_pq = self.out_dir / f"division_{label}.parquet"
                cnt = self.export_and_validate(
                    conn=conn,
                    table_name=level_tables[lvl],
                    out_parquet=out_pq,
                    contract=contour_contract,
                    rule_tag="[GLOBAL-ARC-36]",
                    require_misc=False,
                    order_by="division_id",
                    strict_row_group=True,
                )
                total_contours += cnt
                logger.info(
                    f"   -> Exported Division Contour [{label}] -> \033[1;92m{cnt}\033[0m features ({out_pq.name})."
                )

            bridge_pq = self.out_dir / "division_h3_res9_bridge.parquet"
            bridge_cnt = self.export_and_validate(
                conn=conn,
                table_name=bridge_table,
                out_parquet=bridge_pq,
                contract=bridge_contract,
                rule_tag="[GLOBAL-ARC-45]",
                require_misc=False,
                order_by="h3_cell, hierarchy_level, division_id",
                strict_row_group=True,
            )
            if export_pq:
                _, rep_txt = processor.generate_division_audit_report(self.out_dir)
                logger.info(f"   📋 Generated Division Hierarchy & Blindspots Report: {rep_txt.as_posix()}")

            logger.info(
                f"Successfully built Division Store -> \033[1;92m{total_contours}\033[0m contours (L1..L5) & "
                f"\033[1;92m{bridge_cnt}\033[0m flat H3 bridge rows ({bridge_pq.name}). | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="division_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildDivisionStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
