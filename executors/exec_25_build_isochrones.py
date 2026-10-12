# executors/exec_25_build_isochrones.py
# VERSION ID: 10
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import (
    execute_concurrent_batch,
    get_max_threads,
    trigger_continuous_audits
)

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, profile: Dict[str, Any], task_label: str) -> int:
    logger.info(f"Generating '{profile['mode']}' ({profile['contour']}m) Isochrones via Network-Centric Seed (Origin Res {profile['origin_res']} -> Target Res {profile['target_res']})...")
    
    context_id = f"exec_valhalla_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    # [GLOBAL-ARC-25] Strict lookup sans aucun fallback permissif
    try:
        api_url = str(config["alias_25__build_isochrones.valhalla_api_url"])
        smoothing_profiles = config["alias_25__build_isochrones.isochrone_smoothing_profiles"]
        habitable_roads_classes = config["alias_25__build_isochrones.habitable_roads_classes"]
        segmentize_step_m = float(config["global.segmentize_step_m"])
        valhalla_timeout_sec = int(config["alias_25__build_isochrones.valhalla_timeout_sec"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement failed: {e}")
        raise
    
    processor = ValhallaRoutingProcessor(
        conn=conn,
        api_url=api_url,
        smoothing_profiles=smoothing_profiles,
        habitable_roads_classes=habitable_roads_classes,
        segmentize_step_m=segmentize_step_m,
        valhalla_timeout_sec=valhalla_timeout_sec,
        config=config
    )
    
    try:
        processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, profile=profile)
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            logger.info(f"Exporting Flattened Macro/Micro Table ({task_label}) to Parquet...")
            
            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError:
                raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
                
            # [GLOBAL-ARC-43] Parquet Row Group sizing applied to heavy MultiPolygons to cap RAM
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
            
            contract = ParquetContractValidator.get_coverage_schema_contract(profile['target_res'])
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False, rule_tag="[REG-H3-SCH-03]")
            
        peak_ram = processor.peak_memory_mb
        logger.info(f"Successfully processed {task_label} isochrones -> \033[1;92m{count}\033[0m features saved. (Peak RAM: {peak_ram:.1f} MB)")
        return int(count)
    except Exception as e:
        logger.error(f"Critical execution error in Valhalla Routing Thread '{task_label}': {e}")
        raise e
    finally:
        conn.close()

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    logger.info(f"Starting Executor: Network-Centric Valhalla Routing under alias '{alias_name}'.")
    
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
    
    tasks = []
    for profile in routing_profiles:
        try:
            mode = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
            raise
            
        task_label = f"{mode}-{contour}m"
        
        # [GLOBAL-ARC-12] Valhalla needs raw geometric network from the Semantic Filter to densify points.
        # It MUST NOT use the Feature Store which is already aggregated to Node Schema.
        src_filename = f"transportation_segment_{toi_name}.parquet"
        
        src_file = None
        for dep_dir in inputs_dict.values():
            candidate_src = dep_dir / src_filename
            if candidate_src.exists():
                src_file = candidate_src
                break
                
        if not src_file:
            logger.warning(f"Semantic Filter output '{src_filename}' missing in upstream dependencies. Skipping {task_label}.")
            continue
            
        source_expr = f"read_parquet('{src_file.as_posix()}')"
        out_table = f"out_iso_{mode}_{contour}"
        out_parquet = out_dir / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"
        
        args = (config, source_expr, out_table, out_parquet, profile, task_label)
        tasks.append((_execute_and_export, args, task_label))
        
    if not tasks:
        logger.warning("No valid transportation network matched in upstream dependencies. Exiting.")
        return
        
    try:
        max_workers = int(config["alias_25__build_isochrones.max_threads"])
    except KeyError:
        max_workers = get_max_threads(config)
        
    total_saved = execute_concurrent_batch(tasks, max_workers=max_workers)
    logger.info(f"Routing processing successfully concluded. Total origins routed: \033[1;92m{total_saved}\033[0m.")
    
    exported_files = list(out_dir.glob("isochrones_*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)