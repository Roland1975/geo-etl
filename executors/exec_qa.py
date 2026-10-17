# executors/exec_qa.py
# VERSION ID: 06

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from executors.base_executor import BaseExecutor
from steps.qa_semantic import run_semantic_matrix_audit
from steps.qa_spatial import run_spatial_analytics_audit
from steps.qa_exploration import run_exploration_audit
from steps.qa_portal import generate_qa_portal
from steps.qa_hub import run_qa_hub

logger = logging.getLogger(__name__)


class QAExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE] & [GLOBAL-ARC-31] Automated Post-Run Quality Assurance (QA) inheriting BaseExecutor.
    Agnostic execution: fully driven by its dynamically assigned primary key 'dag_id'.
    Dynamically maps upstream dependencies via 'qa_role' to feed the MVC controllers.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Automated Post-Run Quality Assurance under stage '{self.dag_id}'.")

        run_name = self.run_dir.name
        base_dir = self.run_dir.parents[2]

        role_dirs: Dict[str, Path] = {}
        for dep_id, dep_path in self.inputs_dict.items():
            role_dirs[dep_id] = dep_path
            qa_role_key = f"{dep_id}.qa_role"
            if qa_role_key in self.config:
                role = str(self.config[qa_role_key])
                role_dirs[role] = dep_path

        try:
            run_semantic = str(self.config[f"{self.dag_id}.run_semantic_matrix"]).lower() == "true"
            run_spatial = str(self.config[f"{self.dag_id}.run_spatial_analytics"]).lower() == "true"
            run_exploration = str(self.config[f"{self.dag_id}.run_exploration_queries"]).lower() == "true"
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing QA module toggle in stage '{self.dag_id}': {e}")
            raise

        try:
            if run_semantic:
                logger.info("   🔍 Triggering Semantic Matrix Audit [TOOL-AUDIT-02]...")
                run_semantic_matrix_audit(run_name, base_dir, role_dirs, self.out_dir)

            if run_spatial:
                logger.info("   🗺️  Triggering Spatial Analytics Audit [TOOL-AUDIT-05]...")
                run_spatial_analytics_audit(run_name, base_dir, role_dirs, self.out_dir)

            context_id = f"exec_qa_dynamic_{self.dag_id}"
            conn = get_duckdb_connection(self.config, context_id=context_id)
            try:
                if run_exploration:
                    logger.info("   🚀 Triggering Data Exploration Audit [TOOL-AUDIT-06]...")
                    run_exploration_audit(run_name, base_dir, conn, role_dirs, self.out_dir)

                run_qa_hub(self.config, run_name, base_dir, conn, role_dirs, self.out_dir)
            finally:
                conn.close()

            logger.info("   🌐 Generating QA Hub Portal [UI-PORTAL-01]...")
            generate_qa_portal(self.config, run_name, base_dir, role_dirs, self.out_dir)

        except Exception as e:
            logger.error(f"Critical failure during QA Portal automation: {str(e)}")
            raise e

        logger.info("Automated QA Audits & Portal successfully concluded.")


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    QAExecutor(config, run_dir, dag_id, inputs_dict).execute()