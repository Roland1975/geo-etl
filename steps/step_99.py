# steps/step_99.py
# VERSION ID: 12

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
    [GLOBAL-CFG-2] Executes automated Post-Run Quality Assurance (QA).
    [REG-GEN-SRC-01] Dynamically resolves the source of truth for each step via strict INI definitions (Encapsulation).
    QGIS Workspaces are fully deprecated and purged from the pipeline.
    """
    # [GLOBAL-ARC-25] Strict Config Enforcement
    if not bool(config["alias_qa.enabled"]):
        return

    logger.info("Starting Step 99: Automated Post-Run Quality Assurance.")
    
    run_name = run_dir.name
    base_dir = run_dir.parents[2]
    
    out_dir = run_dir / "step_99"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    step_dirs = {}
    for i in range(6):
        # Lecture rigoureuse et encapsulée des variables de l'Étape 99
        current_key = f"alias_qa.load_step_{i}_current_run"
        fallback_key = f"alias_qa.in_fallback_dir_step_{i}"
            
        try:
            use_current = bool(config[current_key])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing routing strategy key: {e}")
            raise
            
        if use_current:
            step_dirs[f"step_{i}"] = run_dir / f"step_{i}"
        else:
            try:
                fallback_path = str(config[fallback_key])
                step_dirs[f"step_{i}"] = base_dir / fallback_path
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Missing fallback routing key: {e}")
                raise
    
    try:
        try:
            run_semantic = bool(config["alias_qa.run_semantic_matrix"])
            run_spatial = bool(config["alias_qa.run_spatial_analytics"])
            run_exploration = bool(config["alias_qa.run_exploration_queries"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing QA module toggle: {e}")
            raise
            
        # 1. PURE MVC MODULES (Strictly Decoupled from DuckDB)
        if run_semantic:
            logger.info("   🔍 Triggering Semantic Matrix Audit [TOOL-AUDIT-02]...")
            run_semantic_matrix_audit(run_name, base_dir, step_dirs, out_dir)
            
        if run_spatial:
            logger.info("   🗺️  Triggering Spatial Analytics Audit [TOOL-AUDIT-05]...")
            run_spatial_analytics_audit(run_name, base_dir, step_dirs, out_dir)
            
        # 2. DYNAMIC MODULES (Requiring DuckDB Connection)
        context_id = "step99_qa_dynamic"
        conn = get_duckdb_connection(config, context_id=context_id)
        try:
            if run_exploration:
                logger.info("   🚀 Triggering Data Exploration Audit [TOOL-AUDIT-06]...")
                run_exploration_audit(run_name, base_dir, conn, step_dirs, out_dir)
                
            # [UI-PORTAL-02] Execute strictly limited QA Hub & Spoke Generation
            run_qa_hub(config, run_name, base_dir, conn, step_dirs, out_dir)
        finally:
            conn.close()
            
        # [UI-PORTAL-01] Execute portal generator last to index all generated files
        logger.info("   🌐 Generating QA Hub Portal [UI-PORTAL-01]...")
        generate_qa_portal(config, run_name, base_dir, step_dirs, out_dir)
            
    except Exception as e:
        logger.error(f"Critical failure during Step 99 QA automation: {str(e)}")
        # [GLOBAL-ARC-27] Strict Exception Bubbling
        raise e
    
    logger.info("Step 99 QA Audits & Portal successfully concluded.")