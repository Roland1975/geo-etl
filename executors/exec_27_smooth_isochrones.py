# executors/exec_27_smooth_isochrones.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_27_smooth_isochrones import IsochroneSmoothingProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseRoutingExecutor
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class SmoothIsochronesExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-47], [GLOBAL-ARC-48] & [GLOBAL-ARC-31] Alias 27: Optional CPU-Bound Morphological Hull Engine.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Adaptive Hull Smoothing (CPU Bound / ProcessPool) under alias '{self.alias_name}'.")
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

            conn = get_duckdb_connection(self.config, context_id=f"exec_smooth_{task_label}")
            processor = IsochroneSmoothingProcessor(conn=conn, config=self.config)
            try:
                processor.process_smoothing(f"read_parquet('{flat_file.as_posix()}')", out_table, profile=profile)
                count = self.export_and_validate(
                    conn, out_table, out_parquet, contract, "[REG-VAL-06]",
                    order_by="origin_h3_res10, costing, contour", strict_row_group=True
                )
                logger.info(f"Successfully smoothed {task_label} hulls -> \033[1;92m{count}\033[0m features saved.")
                total_saved += count
            except Exception as e:
                logger.error(f"Critical execution error in Smoothing Executor '{task_label}': {e}")
                raise e
            finally:
                processor.cleanup()
                conn.close()

        logger.info(f"Isochrone Hull Smoothing concluded. Total hulls computed: \033[1;92m{total_saved}\033[0m.")
        self.finalize_audits(glob_pattern="isochrones_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    SmoothIsochronesExecutor(config, run_dir, alias_name, inputs_dict).execute()