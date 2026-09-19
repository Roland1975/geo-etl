# steps/step_99.py
# VERSION ID: Q8X4P
import os
import logging
from pathlib import Path
from typing import Dict, Any
from core.engine import get_duckdb_connection

# Importation des fonctions encapsulées lors de la Phase 1
from tools.dictionary_matrix_parquet import run_semantic_matrix_audit
from tools.audit_spatial_analytics import run_spatial_analytics_audit

logger = logging.getLogger(__name__)

def run_step_99(config: Dict[str, Any], run_dir: str) -> None:
    """
    [REG-QA-01] Executes automated Post-Run Quality Assurance (QA).
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Verify if Step 99 is enabled in the configuration.
    2. Extract run name and root paths to map the audit artifacts correctly.
    3. Instantiate a dedicated In-Memory DuckDB connection to prevent catalog collisions.
    4. Execute the Semantic Matrix Audit if configured.
    5. Execute the Spatial Analytics Audit if configured.
    6. Close the connection gracefully.
    """
    # 1. Verify if Step 99 is enabled in the configuration.
    if not config.get("step_99.enabled", False):
        logger.info("Step 99 (Post-Run QA) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 99: Automated Post-Run Quality Assurance.")
    
    # 2. Extract run name and root paths to map the audit artifacts correctly.
    run_name = os.path.basename(run_dir)
    
    # Cast to pathlib.Path and navigate up 3 levels: ISO_X -> runs -> data -> project_root
    base_dir = Path(run_dir).parents[2]
    
    # 3. Instantiate a dedicated In-Memory DuckDB connection to prevent catalog collisions.
    context_id = "step99_qa"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    try:
        # 4. Execute the Semantic Matrix Audit if configured.
        if config.get("step_99.run_semantic_matrix", True):
            logger.info("   🔍 Triggering Semantic Matrix Audit [TOOL-AUDIT-02, TOOL-AUDIT-03]...")
            run_semantic_matrix_audit(run_name, base_dir, conn)
            
        # 5. Execute the Spatial Analytics Audit if configured.
        if config.get("step_99.run_spatial_analytics", True):
            logger.info("   🗺️  Triggering Spatial Analytics Audit [TOOL-AUDIT-05]...")
            run_spatial_analytics_audit(run_name, base_dir, conn)
            
    except Exception as e:
        logger.error(f"Critical failure during Step 99 QA automation: {str(e)}")
        raise e
    finally:
        # 6. Close the connection gracefully.
        conn.close()
    
    logger.info("Step 99 QA Audits successfully concluded.")