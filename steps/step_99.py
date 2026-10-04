# steps/step_99.py
# VERSION ID: 05

import logging
from pathlib import Path
from typing import Dict, Any
from core.engine import get_duckdb_connection

from steps.step_99_semantic import run_semantic_matrix_audit
from steps.step_99_spatial import run_spatial_analytics_audit
from steps.step_99_exploration import run_exploration_audit
from steps.step_99_portal import generate_qa_portal
from steps.step_99_hub import run_qa_hub

logger = logging.getLogger(__name__)

def run_step_99(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-QA-01] Executes automated Post-Run Quality Assurance (QA).
    [REG-GEN-SRC-01] Dynamically resolves the source of truth for each step (Current Run vs Fallback).
    """
    if not bool(config["step_99.enabled"]):
        logger.info("Step 99 (Post-Run QA) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 99: Automated Post-Run Quality Assurance.")
    
    run_name = run_dir.name
    # Navigate up 3 levels from run_dir to get project root: ISO_X -> runs -> data -> project_root
    base_dir = run_dir.parents[2]
    
    # Resolve directories dynamically based on [REG-GEN-SRC-01] Fallbacks
    step_dirs = {}
    for i in range(6):
        use_current = bool(config[f"step_99.load_step_{i}_current_run"])
        if use_current:
            step_dirs[f"step_{i}"] = run_dir / f"step_{i}"
        else:
            fallback_path = str(config[f"step_99.in_fallback_dir_step_{i}"])
            step_dirs[f"step_{i}"] = base_dir / fallback_path
    
    context_id = "step99_qa"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    try:
        if bool(config["step_99.run_semantic_matrix"]):
            logger.info("   🔍 Triggering Semantic Matrix Audit [TOOL-AUDIT-02]...")
            run_semantic_matrix_audit(run_name, base_dir, conn, step_dirs)
            
        if bool(config["step_99.run_spatial_analytics"]):
            logger.info("   🗺️  Triggering Spatial Analytics Audit [TOOL-AUDIT-05]...")
            run_spatial_analytics_audit(run_name, base_dir, conn, step_dirs)
            
        if bool(config["step_99.run_exploration_queries"]):
            logger.info("   🚀 Triggering Data Exploration Audit [TOOL-AUDIT-06]...")
            run_exploration_audit(run_name, base_dir, conn, step_dirs)
            
        # [UI-PORTAL-02] Execute strictly limited QA Hub & Spoke Generation
        run_qa_hub(config, run_name, base_dir, conn, step_dirs)
            
        # [UI-PORTAL-01] Execute portal generator last to index all generated files
        logger.info("   🌐 Generating QA Hub Portal [UI-PORTAL-01]...")
        generate_qa_portal(config, run_name, base_dir, step_dirs)
            
    except Exception as e:
        # [GLOBAL-ARC-27] Strict Exception Bubbling
        logger.error(f"Critical failure during Step 99 QA automation: {str(e)}")
        raise e
    finally:
        conn.close()
    
    logger.info("Step 99 QA Audits & Portal successfully concluded.")