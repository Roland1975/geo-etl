# executors/exec_smooth_isochrones.py
# VERSION ID: 07

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_smooth_isochrones import IsochroneSmoothingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseRoutingExecutor

logger = logging.getLogger(__name__)


class SmoothIsochronesExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-31], [GLOBAL-ARC-47] & [GLOBAL-ARC-48] smooth_isochrones: Optional CPU-Bound Morphological Hull Engine.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Adaptive Hull Smoothing (CPU Bound / ProcessPool) under stage '{self.dag_id}'.")
        contract = ParquetContractValidator.get_smooth_hull_schema_contract()
        total_saved = 0

        for profile, mode, contour, task_label in self.iter_routing_profiles(sep="-"):
            flat_filename = self.iso_filename(mode, contour)
            flat_file = self.find_upstream_file(flat_filename)
            if not flat_file:
                logger.warning(f"Flat H3 file '{flat_filename}' missing in upstream dependencies. Skipping {task_label}.")
                continue

            out_table = f"out_smooth_{mode}_{contour}"
            out_parquet = self.out_dir / flat_filename
            logger.info(f"Smoothing Morphological H3 Hulls for '{mode}' ({contour}m)...")

            with self.managed_processor(IsochroneSmoothingProcessor, context_id=f"exec_smooth_{task_label}") as (conn, processor):
                processor.process_smoothing(f"read_parquet('{flat_file.as_posix()}')", out_table, profile=profile)
                count = self.export_and_validate(
                    conn, out_table, out_parquet, contract, "[REG-VAL-06]",
                    order_by="origin_h3_cell, costing, contour", strict_row_group=True
                )
                logger.info(f"Successfully smoothed {task_label} hulls -> \033[1;92m{count}\033[0m features saved.")
                total_saved += count

        logger.info(f"Isochrone Hull Smoothing concluded. Total hulls computed: \033[1;92m{total_saved}\033[0m.")
        self.finalize_audits(glob_pattern="isochrones_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    SmoothIsochronesExecutor(config, run_dir, dag_id, inputs_dict).execute()