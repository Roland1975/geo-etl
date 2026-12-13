# executors/exec_exp_validate_sandbox_and_publish.py

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_exp_validate_sandbox_and_publish import ExpValidateSandboxAndPublishProcessor
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ExpValidateSandboxAndPublishExecutor(BaseExecutor):
    """
    [REG-EXP-04], [TOOL-DEVEX-15], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    EXPORTS DAG Stage 40: Ephemeral DooD geo-sandbox 5-gate validation & atomic data/exports/active promotion.
    """

    def execute(self) -> None:
        logger.info("Starting Executor: EXPORTS Stage 40 DooD geo-sandbox & Publish under stage '%s'.", self.dag_id)
        self.require_config_keys(
            "sandbox_image",
            "sandbox_memory_limit",
            "sandbox_cpus",
            "sandbox_user",
            "sandbox_portals",
            "sandbox_gates",
            "sandbox_sample_only",
            "sandbox_notebook_timeout_sec",
            "active_exports_symlink",
            "exports_swap_lock_path",
            "export_ascii_reports",
            "exp_build_canonical_packs.catalog_version",
            "exp_build_canonical_packs.release_mode",
        )
        raw_root = self.resolve_workspace_root()
        base_dir = raw_root if (raw_root / "config" / "csv").is_dir() else Path(".")
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")

        stage30_dir = (
            Path(self.inputs_dict["exp_assemble_portal_kits_and_map"])
            if "exp_assemble_portal_kits_and_map" in self.inputs_dict
            else (self.run_dir / get_stage_dir_name(self.config, "exp_assemble_portal_kits_and_map", dag_name="exports"))
        )
        release_dir = stage30_dir.parent / f"release_{catalog_version}"
        if not release_dir.is_dir():
            release_dir = self.run_dir / f"release_{catalog_version}"

        with self.managed_processor(ExpValidateSandboxAndPublishProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            _ = conn
            result = proc.process_validate_sandbox_and_publish(
                run_dir=self.run_dir,
                out_dir=self.out_dir,
                release_dir=release_dir,
                root_dir=base_dir,
            )
            sm = result["summary"]
            logger.info(
                "[REG-EXP-04] [TOOL-DEVEX-15] Stage 40 completed: status=%s, mode=%s, parent_toi=%s, portals=%s, promotion=%s, pngs=%d, manifests=%d, elapsed=%.2fs.",
                sm["status"],
                sm["release_mode"],
                sm["parent_active_toi"],
                sm["sandbox_portals"],
                sm["promotion_status"],
                sm["pngs_synced"],
                sm["manifests_refreshed"],
                sm["elapsed_s"],
            )
        audit_pqs: List[Path] = [result["audit_parquet"]] if result["audit_parquet"] is not None else []
        self.finalize_audits(files=audit_pqs, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ExpValidateSandboxAndPublishExecutor(config, run_dir, dag_id, inputs_dict).execute()
