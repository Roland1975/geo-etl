# executors/exec_30_compute_metrics.py
# VERSION ID: 14

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_30_compute_metrics import MetricsComputeProcessor
from executors.base_executor import BaseRoutingExecutor

logger = logging.getLogger(__name__)


class ComputeMetricsExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-42], [GLOBAL-ARC-45] & [GLOBAL-ARC-31] Map Phase: Distributed Scalar Metrics Computation.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Analytics Map Phase (Scalar Metrics) under alias '{self.alias_name}'.")

        chunks_dir = self.out_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)

        context_id = f"exec_map_metrics_{self.alias_name}"
        conn = get_duckdb_connection(self.config, context_id=context_id)
        processor = MetricsComputeProcessor(conn, self.config)

        try:
            for profile, costing, contour, task_label in self.iter_routing_profiles(sep="_"):
                try:
                    target_res = int(profile["target_res"])
                except KeyError as e:
                    logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
                    raise

                fs_filename = f"feature_store_res{target_res}_{self.toi_name}.parquet"
                matrix_filename = self.iso_filename(costing, contour)

                fs_file = self.find_upstream_file(fs_filename)
                matrix_file = self.find_upstream_file(matrix_filename)

                if not matrix_file:
                    logger.warning(f"Isochrone matrix missing for {task_label} in upstream dependencies. Skipping.")
                    continue

                if not fs_file:
                    logger.warning(f"Feature Store missing for target_res={target_res} in upstream dependencies. Skipping.")
                    continue

                logger.info(f"Processing Accessibility Metrics (Map Phase) for {task_label} (Target Res {target_res})...")

                fs_expr = f"read_parquet('{fs_file.as_posix()}')"
                matrix_expr = f"read_parquet('{matrix_file.as_posix()}')"
                profile_chunks_dir = chunks_dir / task_label

                processor.process_metrics(
                    matrix_expr=matrix_expr,
                    fs_expr=fs_expr,
                    chunks_dir=profile_chunks_dir
                )

                logger.info(f"Map Phase for {task_label} successfully snapshotted.")

        except Exception as e:
            logger.error(f"Critical execution error in Metrics Map Phase: {e}")
            raise e
        finally:
            conn.close()


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeMetricsExecutor(config, run_dir, alias_name, inputs_dict).execute()