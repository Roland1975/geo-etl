# executors/exec_25_build_isochrones.py
# VERSION ID: 15

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseRoutingExecutor
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class BuildIsochronesExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-47] & [GLOBAL-ARC-31] Alias 25: Pure I/O Valhalla WKB Extractor (128 HTTP Threads).
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Valhalla Raw WKB Extraction (I/O Bound) under alias '{self.alias_name}'.")

        src_filename = f"routing_origins_{self.toi_name}.parquet"
        src_file = self.find_upstream_file(src_filename)
        if not src_file:
            logger.warning(f"Routing Origins output '{src_filename}' missing in upstream dependencies. Exiting.")
            return

        source_expr = f"read_parquet('{src_file.as_posix()}')"
        contract = ParquetContractValidator.get_raw_isochrone_schema_contract()
        total_saved = 0

        for profile, mode, contour, task_label in self.iter_routing_profiles(sep="-"):
            out_table = f"out_iso_raw_{mode}_{contour}"
            out_parquet = self.out_dir / self.iso_filename(mode, contour)
            logger.info(f"Extracting Raw WKB '{mode}' ({contour}m) Isochrones via Origin Preparator (Res 10)...")

            conn = get_duckdb_connection(self.config, context_id=f"exec_valhalla_{task_label}")
            processor = ValhallaRoutingProcessor(conn=conn, config=self.config)
            try:
                processor.process_isochrones(source_expression=source_expr, output_table_name=out_table, profile=profile)
                count = self.export_and_validate(
                    conn, out_table, out_parquet, contract, "[GLOBAL-ARC-47]",
                    order_by="origin_h3_res10, costing, contour", strict_row_group=True
                )
                logger.info(
                    f"Successfully extracted {task_label} raw WKB isochrones -> \033[1;92m{count}\033[0m features saved. "
                    f"(Peak RAM: {processor.peak_memory_mb:.1f} MB)"
                )
                total_saved += count
            except Exception as e:
                logger.error(f"Critical execution error in Valhalla Routing Worker '{task_label}': {e}")
                raise e
            finally:
                processor.cleanup()
                conn.close()

        logger.info(f"Valhalla WKB Extraction concluded. Total raw isochrones saved: \033[1;92m{total_saved}\033[0m.")
        self.finalize_audits(glob_pattern="isochrones_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    BuildIsochronesExecutor(config, run_dir, alias_name, inputs_dict).execute()