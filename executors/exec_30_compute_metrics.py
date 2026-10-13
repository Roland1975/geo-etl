# executors/exec_30_compute_metrics.py
# VERSION ID: 13
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_30_compute_metrics import MetricsComputeProcessor

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    logger.info(f"Starting Executor: Analytics Map Phase (Scalar Metrics) under alias '{alias_name}'.")

    try:
        routing_profiles = config["global.routing_profiles"]
        if not isinstance(routing_profiles, list):
            raise ValueError("[GLOBAL-ARC-25] global.routing_profiles must be a valid list.")
            
        toi_name = str(config["global.toi_name"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise
    
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)
    chunks_dir = out_dir / "chunks"
    chunks_dir.mkdir(exist_ok=True)
    
    context_id = f"exec_map_metrics_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = MetricsComputeProcessor(conn, config)

    try:
        for profile in routing_profiles:
            try:
                costing = str(profile["mode"])
                contour = int(profile["contour"])
                target_res = int(profile["target_res"])
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
                raise
                
            task_label = f"{costing}_{contour}m"
            fs_filename = f"feature_store_res{target_res}_{toi_name}.parquet"
            matrix_filename = f"isochrones_{task_label}_{toi_name}.parquet"
            
            fs_file = None
            matrix_file = None
            
            for dep_dir in inputs_dict.values():
                if not fs_file:
                    candidate_fs = dep_dir / fs_filename
                    if candidate_fs.exists():
                        fs_file = candidate_fs
                if not matrix_file:
                    candidate_matrix = dep_dir / matrix_filename
                    if candidate_matrix.exists():
                        matrix_file = candidate_matrix
                        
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