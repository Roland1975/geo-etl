# executors/exec_26_polyfill_isochrones.py
# VERSION ID: 04

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_26_polyfill_isochrones import IsochronePolyfillProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseRoutingExecutor
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class PolyfillIsochronesExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-47], [GLOBAL-ARC-48] & [GLOBAL-ARC-31] Alias 26: CPU-Bound Flat H3 Polyfill Engine.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: H3 Polyfill Engine (CPU Bound / ProcessPool) under alias '{self.alias_name}'.")
        default_res = int(self.config["global.active_h3_resolution"]) if "global.active_h3_resolution" in self.config else 9
        contract = ParquetContractValidator.get_flat_h3_schema_contract()
        total_cells_saved = 0

        for profile, mode, contour, task_label in self.iter_routing_profiles(sep="-"):
            raw_filename = self.iso_filename(mode, contour)
            raw_file = self.find_upstream_file(raw_filename)
            if not raw_file:
                logger.warning(f"Raw WKB Isochrone file '{raw_filename}' missing in upstream dependencies. Skipping {task_label}.")
                continue

            target_res = int(profile["target_res"]) if "target_res" in profile else default_res
            out_table = f"out_polyfill_{mode}_{contour}"
            out_parquet = self.out_dir / raw_filename
            logger.info(f"Computing Flat H3 Polyfill '{mode}' ({contour}m) at Resolution {target_res}...")

            conn = get_duckdb_connection(self.config, context_id=f"exec_polyfill_{task_label}")
            processor = IsochronePolyfillProcessor(conn=conn, config=self.config)
            try:
                processor.process_polyfill(f"read_parquet('{raw_file.as_posix()}')", out_table, target_res=target_res)
                count = self.export_and_validate(
                    conn, out_table, out_parquet, contract, "[REG-H3-SCH-03]",
                    order_by="origin_h3_cell, isochrone_h3_cell", strict_row_group=True
                )
                logger.info(f"Successfully polyfilled {task_label} -> \033[1;92m{count}\033[0m flat H3 cells saved.")
                total_cells_saved += count
            except Exception as e:
                logger.error(f"Critical execution error in Polyfill Executor '{task_label}': {e}")
                raise e
            finally:
                processor.cleanup()
                conn.close()

        logger.info(f"H3 Polyfill processing concluded. Total flat H3 cells saved: \033[1;92m{total_cells_saved}\033[0m.")
        self.finalize_audits(glob_pattern="isochrones_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    PolyfillIsochronesExecutor(config, run_dir, alias_name, inputs_dict).execute()