# steps/step_4.py
# VERSION ID: 10
import logging
from pathlib import Path
from typing import Dict, Any, List

from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch
from core.utils_execution import generate_txt_audit_step

logger = logging.getLogger(__name__)

def _execute_and_export(
    config: Dict[str, Any], 
    source_expr: str, 
    table_name: str, 
    out_parquet: Path, 
    profile: Dict[str, Any], 
    api_url: str, 
    smoothing_profiles: Dict[str, Any], 
    habitable_roads: List[str],
    segmentize_step_m: float,
    valhalla_timeout_sec: int
) -> int:
    try:
        costing = str(profile["mode"])
        contour = int(profile["contour"])
        target_res = int(profile["target_res"])
        origin_res = int(profile["origin_res"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in routing profile inside Thread. Missing key: {e}")
        raise
    
    logger.info(f"Generating '{costing}' ({contour}m) Isochrones via Network-Centric Seed (Origin Res {origin_res} -> Target Res {target_res})...")
    
    context_id = f"step4_{costing}_{contour}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step4ValhallaProcessor(
        conn, 
        api_url=api_url, 
        smoothing_profiles=smoothing_profiles, 
        habitable_roads_classes=habitable_roads,
        segmentize_step_m=segmentize_step_m,
        valhalla_timeout_sec=valhalla_timeout_sec,
        config=config
    )
    
    try:
        processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, profile=profile)
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        try:
            export_pq = bool(config["global.export_parquet"])
        except KeyError:
            export_pq = True
            
        if export_pq:
            logger.info(f"Exporting Flattened Macro/Micro Table ({costing}-{contour}m) to Parquet...")
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            
            # [GLOBAL-ARC-27] Enforce Data Contract via Fail-Fast natively linked to dynamic resolutions
            contract = ParquetContractValidator.get_coverage_schema_contract(target_res)
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False, rule_tag="[REG-H3-SCH-03]")
            
        logger.info(f"Successfully processed {costing}-{contour}m isochrones -> \033[1;92m{count}\033[0m features saved. (Peak RAM: {processor.peak_memory_mb:.1f} MB)")
        
    except Exception as e:
        logger.error(f"Critical execution error in Valhalla Thread '{costing}-{contour}m': {e}")
        raise e
    finally:
        conn.close()
        
    return int(count)

def run_step_4(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-H3-SCH-03] Network-Centric Routing & Adaptative Coverage.
    """
    try:
        if not bool(config["step_4.enabled"]):
            logger.info("Step 4 (Valhalla) is explicitly disabled. Skipping.")
            return
    except KeyError:
        pass

    logger.info("🗺️  Starting Step 4: Network-Centric Valhalla Routing & Macro/Micro Separation.")
    
    try:
        routing_profiles = config["step_4.routing_profiles"]
        if not isinstance(routing_profiles, list):
            raise ValueError("[GLOBAL-ARC-25] step_4.routing_profiles must be a strictly evaluated list of dictionaries.")
            
        try:
            api_url = str(config["step_4.valhalla_api_url"])
        except KeyError:
            api_url = "http://localhost:8002"
            
        try:
            smoothing_profiles = config["step_4.isochrone_smoothing_profiles"]
            if not isinstance(smoothing_profiles, dict): smoothing_profiles = {}
        except KeyError:
            smoothing_profiles = {}
            
        try:
            habitable_roads = config["step_4.habitable_roads_classes"]
            if not isinstance(habitable_roads, list): habitable_roads = ["primary", "secondary", "tertiary", "residential"]
        except KeyError:
            habitable_roads = ["primary", "secondary", "tertiary", "residential"]
            
        try:
            segmentize_step_m = float(config["step_1.segmentize_step_m"])
        except KeyError:
            segmentize_step_m = 5.0
            
        try:
            valhalla_timeout_sec = int(config["step_4.valhalla_timeout_sec"])
        except KeyError:
            valhalla_timeout_sec = 30
            
        try:
            toi_name = str(config["global.toi_name"])
        except KeyError:
            toi_name = "default"
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-25] Initialization failed during Step 4: {e}")
        raise
    
    step4_run_dir = run_dir / "step_4"
    step4_run_dir.mkdir(parents=True, exist_ok=True)
    
    # ---------------------------------------------------------
    # STRICT INI-DRIVEN FALLBACK RESOLUTION (No Globbing)
    # ---------------------------------------------------------
    try:
        load_s2_current = bool(config["step_4.load_step_2_current_run"])
    except KeyError:
        load_s2_current = True
        
    if not load_s2_current:
        try:
            input_dir = Path(str(config["step_4.in_fallback_dir"]))
            logger.info(f"   🔄 Fallback Routing Activated: Reading network strictly from INI -> {input_dir}")
        except KeyError:
            logger.error("[GLOBAL-ARC-25] 'step_4.in_fallback_dir' missing despite load_step_2_current_run=False.")
            raise
    else:
        input_dir = run_dir / "step_2"

    # [GLOBAL-ARC-31] Centralized task dispatching
    tasks = []
    for profile in routing_profiles:
        try:
            costing = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
            raise
        
        # Predict strict filename
        if costing == "transit":
            input_file = input_dir / f"transit_route_{toi_name}.parquet"
            
            # --- Application de la date/heure de référence globale SSOT ---
            try:
                ref_date = str(config["global.transit_reference_date"])
                ref_time = str(config["global.transit_reference_time"])
                profile["date_time"] = {
                    "type": 1,
                    "value": f"{ref_date}T{ref_time}"
                }
            except KeyError:
                logger.warning("Mode transit activé mais date/heure de référence absentes. (Risque de graphe vide).")
            # -------------------------------------------------------------------------
        else:
            input_file = input_dir / f"transportation_segment_{toi_name}.parquet"
            
        if not input_file.exists():
            logger.warning(f"Source Network file not found: {input_file}. Skipping Valhalla Routing for {costing}-{contour}m.")
            continue
            
        out_table = f"out_iso_{costing}_{contour}"
        out_parquet = step4_run_dir / f"isochrones_{costing}_{contour}m_{toi_name}.parquet"
        source_expr = f"read_parquet('{input_file.as_posix()}')"
        
        args = (config, source_expr, out_table, out_parquet, profile, api_url, smoothing_profiles, habitable_roads, segmentize_step_m, valhalla_timeout_sec)
        tasks.append((_execute_and_export, args, f"{costing}_{contour}m"))
        
    try:
        max_threads = int(config["global.max_threads"])
    except KeyError:
        max_threads = 4
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(routing_profiles), max_threads))
    logger.info(f"Step 4 routing processing successfully concluded. Total origins routed: \033[1;92m{total_saved}\033[0m.")

    # [TOOL-AUDIT-00] Continuous Audit generation for Step 4
    exported_files = list(step4_run_dir.glob("isochrones_*.parquet"))
    if exported_files:
        conn_audit = get_duckdb_connection(config, context_id="audit_step_4")
        try:
            audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id="4")
            logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
        finally:
            conn_audit.close()