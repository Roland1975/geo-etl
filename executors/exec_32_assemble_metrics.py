# executors/exec_32_assemble_metrics.py
# VERSION ID: 01
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_32_assemble_metrics import MetricsAssembleProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    logger.info(f"Starting Executor: Analytics Reduce Phase (Assembly) under alias '{alias_name}'.")

    try:
        routing_profiles = config["global.routing_profiles"]
        toi_name = str(config["global.toi_name"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise
    
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    context_id = f"exec_reduce_metrics_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = MetricsAssembleProcessor(conn)

    map_alias_dir = None
    for dep_dir in inputs_dict.values():
        if dep_dir.name.startswith("alias_30"):
            map_alias_dir = dep_dir
            break
            
    if not map_alias_dir or not (map_alias_dir / "chunks").exists():
        logger.error(f"[GLOBAL-ARC-27] Map phase chunks directory missing from upstream dependency.")
        raise FileNotFoundError("Chunks directory from Alias 30 is missing.")

    try:
        for profile in routing_profiles:
            try:
                costing = str(profile["mode"])
                contour = int(profile["contour"])
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
                raise
                
            task_label = f"{costing}_{contour}m"
            chunks_profile_dir = map_alias_dir / "chunks" / task_label
            
            logger.info(f"Assembling Accessibility Metrics (Reduce Phase) for {task_label}...")
            
            out_table = f"out_metrics_{task_label.replace('-', '_')}"
            out_parquet = out_dir / f"metrics_{task_label}_{toi_name}.parquet"
            
            processor.process_reduce(chunks_dir=chunks_profile_dir, output_table_name=out_table)
            
            res = conn.execute(f"SELECT COUNT(*) FROM {out_table}").fetchone()
            count = res[0] if res else 0
            
            export_pq = bool(config["global.export_parquet"])
            if export_pq:
                try:
                    row_group_size = int(config["global.parquet_row_group_size"])
                except KeyError:
                    raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
                    
                conn.execute(f"COPY {out_table} TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
                
                contract = ParquetContractValidator._get_contract("exec_32_assemble_metrics")
                ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False, rule_tag="[GLOBAL-ARC-36]")
                
            logger.info(f"Successfully assembled metrics for {task_label} -> \033[1;92m{count}\033[0m origins finalized.")

        exported_files = list(out_dir.glob("metrics_*.parquet"))
        trigger_continuous_audits(config, run_dir, alias_name, exported_files)

    except Exception as e:
        logger.error(f"Critical execution error in Metrics Reduce Phase: {e}")
        raise e
    finally:
        conn.close()