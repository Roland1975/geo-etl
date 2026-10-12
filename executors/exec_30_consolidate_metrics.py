# executors/exec_30_consolidate_metrics.py
# VERSION ID: 12
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_30_consolidate_metrics import MetricsConsolidationProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    logger.info(f"Starting Executor: Analytical Consolidation & Multimodal Metrics under alias '{alias_name}'.")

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
    
    context_id = f"exec_metrics_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = MetricsConsolidationProcessor(conn, config)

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
            lookups_files = {}
            
            for dep_dir in inputs_dict.values():
                if not fs_file:
                    candidate_fs = dep_dir / fs_filename
                    if candidate_fs.exists():
                        fs_file = candidate_fs
                if not matrix_file:
                    candidate_matrix = dep_dir / matrix_filename
                    if candidate_matrix.exists():
                        matrix_file = candidate_matrix
                        
                candidate_bld_lookup = dep_dir / f"lookups_building_to_h3_{toi_name}.parquet"
                if candidate_bld_lookup.exists():
                    lookups_files["building_to_h3"] = f"read_parquet('{candidate_bld_lookup.as_posix()}')"
                    
            if not matrix_file:
                logger.warning(f"Isochrone matrix missing for {task_label} in upstream dependencies. Skipping.")
                continue
                
            if not fs_file:
                logger.warning(f"Feature Store missing for target_res={target_res} in upstream dependencies. Skipping.")
                continue
                
            logger.info(f"Processing Accessibility Metrics for {task_label} (Target Res {target_res})...")
            
            fs_expr = f"read_parquet('{fs_file.as_posix()}')"
            matrix_expr = f"read_parquet('{matrix_file.as_posix()}')"
            out_table = f"out_metrics_{task_label.replace('-', '_')}"
            out_parquet = out_dir / f"metrics_{task_label}_{toi_name}.parquet"
            
            processor.process_metrics(
                matrix_expr=matrix_expr, 
                fs_expr=fs_expr, 
                lookups=lookups_files,
                output_table_name=out_table, 
                target_res=target_res
            )
            
            res = conn.execute(f"SELECT COUNT(*) FROM {out_table}").fetchone()
            count = res[0] if res else 0
            
            export_pq = bool(config["global.export_parquet"])
            if export_pq:
                try:
                    row_group_size = int(config["global.parquet_row_group_size"])
                except KeyError:
                    raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
                    
                logger.info(f"       -> Streaming final GeoParquet from virtual VIEW...")
                conn.execute(f"COPY (SELECT * FROM {out_table}) TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
                
                contract = ParquetContractValidator.get_metrics_schema_contract()
                ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False, rule_tag="[REG-METRICS-01]")
                
            logger.info(f"Successfully processed metrics for {task_label} -> \033[1;92m{count}\033[0m origins consolidated.")

        exported_files = list(out_dir.glob("metrics_*.parquet"))
        trigger_continuous_audits(config, run_dir, alias_name, exported_files)

    except Exception as e:
        logger.error(f"Critical execution error in Metrics Consolidation: {e}")
        raise e
    finally:
        processor.cleanup()
        conn.close()