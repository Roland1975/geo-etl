# executors/exec_exp_assemble_portal_kits_and_map.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.utils.dag.dag_stage_paths import get_stage_dir_name, resolve_overture_derived_divisions_dir
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ExpAssemblePortalKitsAndMapExecutor(BaseExecutor):
    """
    [REG-EXP-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-31], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    EXPORTS DAG Stage 30: 4 sealed portal kits, dual-vocation notebooks, Enterprise DDL, legal docs & interactive SVG map.
    """

    def execute(self) -> None:
        logger.info("Starting Executor: EXPORTS Stage 30 Portal Kits & Interactive SVG Map under stage '%s'.", self.dag_id)
        self.require_config_keys(
            "playbooks_and_legal_templates_yaml",
            "sql_and_notebook_templates_yaml",
            "datarade_business_sql_templates_yaml",
            "business_sql_preview_rows",
            "s3_bucket_uri",
            "s3_region",
            "svg_max_bytes",
            "svg_simplify_tolerance_m",
            "commercial_territories_cfg_csv",
            "commercial_portal_routing_cfg_csv",
            "commercial_columns_cfg_csv",
            "gtfs_sources_cfg_csv",
            "export_ascii_reports",
            "exp_build_canonical_packs.catalog_version",
            "exp_build_canonical_packs.release_mode",
            "global.metric_crs",
        )
        raw_root = self.resolve_workspace_root()
        base_dir = raw_root if (raw_root / "config" / "csv").is_dir() else Path(".")
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")

        stage10_dir = (
            Path(self.inputs_dict["exp_build_canonical_packs"])
            if "exp_build_canonical_packs" in self.inputs_dict
            else (self.run_dir / get_stage_dir_name(self.config, "exp_build_canonical_packs", dag_name="exports"))
        )
        stage20_dir = (
            Path(self.inputs_dict["exp_build_rollups_and_gis"])
            if "exp_build_rollups_and_gis" in self.inputs_dict
            else (self.run_dir / get_stage_dir_name(self.config, "exp_build_rollups_and_gis", dag_name="exports"))
        )
        canonical_root = stage10_dir.parent / f"release_{catalog_version}" / "data" / "canonical"
        rollups_root = stage20_dir.parent / f"release_{catalog_version}" / "data" / "rollups"
        release_dir = self.run_dir / f"release_{catalog_version}"

        lineage_meta: Dict[str, Any] = {}
        lineage_path = self.run_dir / "lineage_manifest.json"
        if lineage_path.is_file():
            try:
                loaded_lin = json.loads(lineage_path.read_text(encoding="utf-8"))
                if isinstance(loaded_lin, dict):
                    lineage_meta = loaded_lin
            except (OSError, ValueError) as exc:
                tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-27] Failed reading lineage_manifest.json at {lineage_path.as_posix()}: {exc}"
                logger.error(tagged_msg)
                raise ValueError(tagged_msg) from exc

        overture_div_dir: Optional[Path] = resolve_overture_derived_divisions_dir(self.config, base_dir)
        with self.managed_processor(ExpAssemblePortalKitsAndMapProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            _ = conn
            result = proc.process_portal_kits_and_map(
                canonical_root=canonical_root,
                rollups_root=rollups_root,
                release_dir=release_dir,
                reports_out_dir=self.out_dir,
                run_reports_dir=self.run_dir / "reports",
                lineage_meta=lineage_meta,
                overture_divisions_dir=overture_div_dir,
                root_dir=base_dir,
                run_dir=self.run_dir,
                prune_shared_staging_data=True,
            )
            sm = result["summary_metrics"]
            logger.info(
                "[REG-EXP-03] Stage 30 completed: portal_kits=%d, routes=%d, playbooks=%d, sql=%d, client_nb=%d, qa_nb=%d, svgs=%d, svg_bytes=%d.",
                sm["portal_kits_count"],
                sm["active_routes_count"],
                sm["playbooks_count"],
                sm["sql_scripts_count"],
                sm["client_notebooks_count"],
                sm["qa_notebooks_count"],
                sm["asset_svgs_count"],
                sm["svg_size_bytes"],
            )
        audit_pqs: List[Path] = [result["audit_parquet"]] if result["audit_parquet"] is not None else []
        self.finalize_audits(files=audit_pqs, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ExpAssemblePortalKitsAndMapExecutor(config, run_dir, dag_id, inputs_dict).execute()
