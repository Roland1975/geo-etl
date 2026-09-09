# steps/step_3.py
import os
import logging
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_3 import Step3Processor
from core.engine import get_duckdb_connection

logger = logging.getLogger(__name__)

def _execute_clipping_and_export(config: Dict[str, Any], source_expr: str, theme: str, res: int, step3_run_dir: str, toi_name: str) -> int:
    """
    Exécution locale par Thread : Instancie une base DuckDB via la Factory.
    Si engine.mode='disk', le thread aura son propre dossier de Swap isolé.
    """
    context_id = f"{theme}_res{res}"
    
    # Appel de la Factory avec le contexte du thread
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step3Processor(conn)
    
    table_name = f"tmp_clipped_{theme}_res{res}"
    out_parquet = os.path.join(step3_run_dir, f"{theme}_clipped_res{res}_{toi_name}.parquet")
    
    theme_to_geom = {
        "buildings": "MULTIPOLYGON",
        "transportation": "MULTILINESTRING",
        "places": "MULTIPOINT"
    }
    expected_geom = theme_to_geom.get(theme, "GEOMETRY")
    
    logger.info(f"Executing Spatial Clipping for {theme} at H3 Resolution {res}...")
    processor.process_clipping(source_expr, table_name, res, expected_geom_type=expected_geom)
    
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    
    logger.info(f"Exporting 1-N clipped table for {theme} (Res {res})...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    logger.info(f"Successfully clipped {theme} at Res {res} -> \033[1;92m{count}\033[0m row fragments saved.")
    
    conn.close()
    return count

def run_step_3(config: Dict[str, Any], run_dir: str) -> None:
    if not config.get("step_3.enabled", False):
        logger.info("Step 3 (Spatial Clipping) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 3: Spatial Clipping (1-N Cardinality Generation).")
    toi_name = config.get("global.toi_name", "unknown")
    h3_resolutions = config.get("step_1.h3_resolutions", [8, 9, 10, 11])
    
    input_dir = config.get("step_3.input_dir")
    if not input_dir: raise ValueError("step_3.input_dir must be configured.")

    step3_run_dir = os.path.join(run_dir, "step_3")
    os.makedirs(step3_run_dir, exist_ok=True)
    
    themes = [t for t in ["buildings", "transportation", "places"] if config.get(f"step_2.{t}", False)]
    if not themes: return

    total_fragments = 0
    with ThreadPoolExecutor(max_workers=min(len(themes) * len(h3_resolutions), 12)) as executor:
        futures_map = {}
        for theme in themes:
            local_input_path = os.path.join(input_dir, f"out_filtered_{theme}_{toi_name}.parquet" if "step_2" not in input_dir else f"{theme}_{toi_name}.parquet")
            if not os.path.exists(local_input_path): raise FileNotFoundError(local_input_path)
            
            for res in h3_resolutions:
                # On passe 'config' en premier paramètre
                future = executor.submit(_execute_clipping_and_export, config, f"read_parquet('{local_input_path}')", theme, res, step3_run_dir, toi_name)
                futures_map[future] = f"{theme}_res{res}"
                
        for future in as_completed(futures_map):
            try: 
                total_fragments += future.result()
            except Exception as e: 
                raise e
                
    logger.info(f"Step 3 processing successfully concluded. Grand total fragments generated: \033[1;92m{total_fragments}\033[0m.")