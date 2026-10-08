# executors/exec_qa_portal.py
# VERSION ID: 01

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

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Automated Post-Run Quality Assurance (QA).
    Agnostic execution: fully driven by its dynamically assigned 'alias_name'.
    Dynamically maps upstream dependencies via 'qa_role' to feed the MVC controllers 
    without hardcoded step numbers.
    """
    logger.info(f"Starting Executor: Automated Post-Run Quality Assurance under alias '{alias_name}'.")
    
    run_name = run_dir.name
    base_dir = run_dir.parents[2]
    
    # 1. Résolution dynamique des dossiers par qa_role [Option 3A]
    role_dirs: Dict[str, Path] = {}
    
    for dep_alias, dep_path in inputs_dict.items():
        # Injecte le nom de l'alias natif pour les analyses génériques (ex: scanner tous les TXT)
        role_dirs[dep_alias] = dep_path
        
        # Identifie le rôle sémantique de l'alias s'il est explicitement qualifié
        qa_role_key = f"{dep_alias}.qa_role"
        if qa_role_key in config:
            role = str(config[qa_role_key])
            role_dirs[role] = dep_path
            
    try:
        run_semantic = str(config[f"{alias_name}.run_semantic_matrix"]).lower() == "true"
        run_spatial = str(config[f"{alias_name}.run_spatial_analytics"]).lower() == "true"
        run_exploration = str(config[f"{alias_name}.run_exploration_queries"]).lower() == "true"
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing QA module toggle in alias '{alias_name}': {e}")
        raise
        
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)
        
    try:
        # 2. PURE MVC MODULES (Strictly Decoupled from DuckDB)
        if run_semantic:
            logger.info("   🔍 Triggering Semantic Matrix Audit [TOOL-AUDIT-02]...")
            run_semantic_matrix_audit(run_name, base_dir, role_dirs, out_dir)
            
        if run_spatial:
            logger.info("   🗺️  Triggering Spatial Analytics Audit [TOOL-AUDIT-05]...")
            run_spatial_analytics_audit(run_name, base_dir, role_dirs, out_dir)
            
        # 3. DYNAMIC MODULES (Requiring DuckDB Connection)
        context_id = f"exec_qa_dynamic_{alias_name}"
        conn = get_duckdb_connection(config, context_id=context_id)
        try:
            if run_exploration:
                logger.info("   🚀 Triggering Data Exploration Audit [TOOL-AUDIT-06]...")
                run_exploration_audit(run_name, base_dir, conn, role_dirs, out_dir)
                
            # [UI-PORTAL-02] Execute strictly limited QA Hub & Spoke Generation
            run_qa_hub(config, run_name, base_dir, conn, role_dirs, out_dir)
        finally:
            conn.close()
            
        # 4. Portal Assembly
        logger.info("   🌐 Generating QA Hub Portal [UI-PORTAL-01]...")
        generate_qa_portal(config, run_name, base_dir, role_dirs, out_dir)
        
    except Exception as e:
        logger.error(f"Critical failure during QA Portal automation: {str(e)}")
        # [GLOBAL-ARC-27] Strict Exception Bubbling
        raise e
    
    logger.info("Automated QA Audits & Portal successfully concluded.")