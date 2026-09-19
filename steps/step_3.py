# VERSION ID: ST328
import logging
from pathlib import Path
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_3 import Step3Processor
from core.engine import get_duckdb_connection
from core.logic_step_1 import Step1Processor

logger = logging.getLogger(__name__)

from config.settings import OVERTURE_SCHEMAS

def _execute_clipping_and_export(config: Dict[str, Any], source_expr: str, schema: str, res: int, step3_run_dir: Path, toi_name: str, prune_area: float, prune_length: float) -> int:
    context_id = f"{schema}_res{res}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step3Processor(conn)
    table_name = f"tmp_clipped_{schema}_res{res}"
    out_parquet = step3_run_dir / f"{schema}_clipped_res{res}_{toi_name}.parquet"
    
    expected_geom = Step1Processor.SCHEMA_MAPPING.get(schema, {}).get("geom", "GEOMETRY")
    logger.info(f"Executing Spatial Clipping for {schema} at H3 Resolution {res}...")
    
    processor.process_clipping(
        source_expression=source_expr, 
        output_table_name=table_name, 
        resolution=res, 
        expected_geom_type=expected_geom,
        prune_area=prune_area,
        prune_length=prune_length
    )
    
    res_cnt = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
    count = res_cnt[0] if res_cnt else 0
    
    logger.info(f"Exporting 1-N clipped table for {schema} (Res {res})...")
    conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
    logger.info(f"Successfully clipped {schema} at Res {res} -> \033[1;92m{count}\033[0m row fragments saved.")
    
    conn.close()
    return int(count)

def run_step_3(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_3.enabled"]):
        logger.info("Step 3 (Spatial Clipping) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 3: Spatial Clipping (1-N Cardinality Generation).")
    
    toi_name = str(config["global.toi_name"])
    h3_resolutions = config["step_1.h3_resolutions"]
    if not isinstance(h3_resolutions, list):
        h3_resolutions = [8, 9, 10]
    
    prune_area = float(config["step_3.prune_debris_area_m2"])
    prune_length = float(config["step_3.prune_debris_length_m"])
    
    input_dir_str = config["step_3.input_dir"]
    if not input_dir_str: 
        raise ValueError("[GLOBAL-ARC-25] step_3.input_dir cannot be strictly empty.")
    input_dir = Path(str(input_dir_str))

    schemas_to_run = [s for s in OVERTURE_SCHEMAS if bool(config[f"step_2.{s}"])]
    if not schemas_to_run: return

    step3_run_dir = run_dir / "step_3"
    step3_run_dir.mkdir(parents=True, exist_ok=True)
    
    total_fragments = 0
    with ThreadPoolExecutor(max_workers=min(len(schemas_to_run) * len(h3_resolutions), 12)) as executor:
        futures_map = {}
        for schema in schemas_to_run:
            local_input_path = input_dir / f"{schema}_{toi_name}.parquet"
            
            if not local_input_path.exists():
                logger.warning(f"Source file not found: {local_input_path}. Skipping.")
                continue
            
            for res in h3_resolutions:
                future = executor.submit(
                    _execute_clipping_and_export, 
                    config, 
                    f"read_parquet('{local_input_path.as_posix()}')", 
                    schema, 
                    int(res), 
                    step3_run_dir, 
                    toi_name,
                    prune_area,
                    prune_length
                )
                futures_map[future] = f"{schema}_res{res}"
                
        for future in as_completed(futures_map):
            try: 
                total_fragments += future.result()
            except Exception as e: 
                raise e
                
    logger.info(f"Step 3 processing successfully concluded. Grand total fragments generated: \033[1;92m{total_fragments}\033[0m.")