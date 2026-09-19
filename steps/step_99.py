# VERSION ID: ST928
import logging
from pathlib import Path
from typing import Dict, Any
from core.engine import get_duckdb_connection

from tools.dictionary_matrix_parquet import run_semantic_matrix_audit
from tools.audit_spatial_analytics import run_spatial_analytics_audit

logger = logging.getLogger(__name__)

def run_step_99(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-QA-01] Executes automated Post-Run Quality Assurance (QA).
    """
    if not config.get("step_99.enabled", False):
        logger.info("Step 99 (Post-Run QA) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 99: Automated Post-Run Quality Assurance.")
    
    run_name = run_dir.name
    # Navigate up 3 levels from run_dir to get project root: ISO_X -> runs -> data -> project_root
    base_dir = run_dir.parents[2]
    
    context_id = "step99_qa"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    try:
        if config.get("step_99.run_semantic_matrix", True):
            logger.info("   🔍 Triggering Semantic Matrix Audit [TOOL-AUDIT-02, TOOL-AUDIT-03]...")
            run_semantic_matrix_audit(run_name, base_dir, conn)
            
        if config.get("step_99.run_spatial_analytics", True):
            logger.info("   🗺️  Triggering Spatial Analytics Audit [TOOL-AUDIT-05]...")
            run_spatial_analytics_audit(run_name, base_dir, conn)
            
    except Exception as e:
        logger.error(f"Critical failure during Step 99 QA automation: {str(e)}")
        raise e
    finally:
        conn.close()
    
    logger.info("Step 99 QA Audits successfully concluded.")