# executors/exec_polyfill_isochrones.py
# VERSION ID: 09

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_polyfill_isochrones import IsochronePolyfillProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseRoutingExecutor

logger = logging.getLogger(__name__)


class PolyfillIsochronesExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-47] & [GLOBAL-ARC-48] polyfill_isochrones: CPU-Bound Flat H3 Polyfill Engine.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: H3 Polyfill Engine (CPU Bound / ProcessPool) under stage '{self.dag_id}'.")
        try:
            default_res = int(self.config["global.active_h3_resolution"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing 'global.active_h3_resolution' in config: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.active_h3_resolution' in config: {e}") from e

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

            with self.managed_processor(IsochronePolyfillProcessor, context_id=f"exec_polyfill_{task_label}") as (conn, processor):
                processor.process_polyfill(f"read_parquet('{raw_file.as_posix()}')", out_table, target_res=target_res)
                count = self.export_and_validate(
                    conn, out_table, out_parquet, contract, "[REG-H3-SCH-03]",
                    order_by="origin_h3_cell, isochrone_h3_cell", strict_row_group=True
                )
                logger.info(f"Successfully polyfilled {task_label} -> \033[1;92m{count}\033[0m flat H3 cells saved.")
                total_cells_saved += count

        logger.info(f"H3 Polyfill processing concluded. Total flat H3 cells saved: \033[1;92m{total_cells_saved}\033[0m.")
        self.finalize_audits(glob_pattern="isochrones_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PolyfillIsochronesExecutor(config, run_dir, dag_id, inputs_dict).execute()