# steps/step_6.py
# VERSION ID: 02
import logging
import ast
import json
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_step_6 import Step6TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import resolve_step_input_dir, trigger_continuous_audits

logger = logging.getLogger(__name__)

def run_step_6(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [GLOBAL-ARC-12] Orchestrator for Step 6: Street-to-Building Topology.
    """
    # [GLOBAL-ARC-25] Strict Config Enforcement
    if not bool(config["alias_topology.enabled"]):
        return

    logger.info("🏘️ Starting Step 6: Street-to-Building Topology (Face-to-Face)")

    try:
        toi_name = str(config["global.toi_name"])
        # [REG-GEN-SRC-01] Resolve input directory from Step 2
        input_dir = resolve_step_input_dir(config, run_dir, current_step_id=6, dependency_step_id=2)
        
        raw_params = config["alias_topology.road_parameters"]
        if isinstance(raw_params, str):
            try:
                road_params = json.loads(raw_params)
            except Exception:
                road_params = ast.literal_eval(raw_params)
        else:
            road_params = raw_params
            
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in Step 6 initialization: {e}")
        raise e

    step6_run_dir = run_dir / "step_6"
    step6_run_dir.mkdir(parents=True, exist_ok=True)

    road_file = input_dir / f"transportation_segment_{toi_name}.parquet"
    bld_file = input_dir / f"buildings_building_{toi_name}.parquet"
    
    out_table_a = "out_table_a_rays"
    out_table_b = "out_table_b_store"
    out_parquet_a = step6_run_dir / f"face_to_face_rays_{toi_name}.parquet"
    out_parquet_b = step6_run_dir / f"face_to_face_store_{toi_name}.parquet"

    context_id = "step6_topology_runner"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step6TopologyProcessor(conn)

    try:
        if not road_file.exists() or not bld_file.exists():
            logger.warning(f"[GLOBAL-ARC-14] Missing Step 2 inputs. Generating Empty State contracts for Step 6.")
            road_expr = "SELECT * FROM (VALUES (NULL)) WHERE 1=0"
            bld_expr = "SELECT * FROM (VALUES (NULL)) WHERE 1=0"
        else:
            road_expr = f"read_parquet('{road_file.as_posix()}')"
            bld_expr = f"read_parquet('{bld_file.as_posix()}')"
            
        processor.process_face_to_face(
            road_expr=road_expr, 
            bld_expr=bld_expr, 
            out_table_a=out_table_a, 
            out_table_b=out_table_b, 
            road_params=road_params
        )
        
        res_a = conn.execute(f"SELECT COUNT(*) FROM {out_table_a}").fetchone()
        res_b = conn.execute(f"SELECT COUNT(*) FROM {out_table_b}").fetchone()
        count_a = res_a[0] if res_a else 0
        count_b = res_b[0] if res_b else 0

        # [GLOBAL-ARC-25] Strict lookup
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            logger.info("Exporting Topology Tables to Parquet...")
            conn.execute(f"COPY {out_table_a} TO '{out_parquet_a.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            conn.execute(f"COPY {out_table_b} TO '{out_parquet_b.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            
            # [GLOBAL-ARC-36] Zero Trust Pre-Export Validation
            contract_a = ParquetContractValidator._get_contract("Step 6: Face-to-Face Rays")
            contract_b = ParquetContractValidator._get_contract("Step 6: Face-to-Face Store")
            
            if contract_a:
                ParquetContractValidator.validate_file(conn, out_parquet_a, contract_a, require_misc=False, rule_tag="[GLOBAL-ARC-36]")
            if contract_b:
                ParquetContractValidator.validate_file(conn, out_parquet_b, contract_b, require_misc=False, rule_tag="[GLOBAL-ARC-36]")

        logger.info(f"Successfully processed Topology -> Rays (Table A): \033[1;92m{count_a}\033[0m | Store (Table B): \033[1;92m{count_b}\033[0m")

    except Exception as e:
        logger.error(f"Critical execution error in Step 6: {e}")
        raise e
    finally:
        conn.close()

    # [TOOL-AUDIT-00] Continuous Audit generation for Step 6
    exported_files = list(step6_run_dir.glob("*.parquet"))
    trigger_continuous_audits(config, run_dir, "6", exported_files)