# executors/exec_exp_build_canonical_packs.py

import logging
from pathlib import Path
from typing import Any, Dict
import duckdb

from core.logic_exp_build_canonical_packs import ExpBuildCanonicalPacksProcessor
from core.utils.dag.exports_preflight_guard import verify_exports_preflight
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ExpBuildCanonicalPacksExecutor(BaseExecutor):
    """
    [REG-EXP-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-20], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49],
    [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    EXPORTS DAG Stage 10: Autonomous SPINE QA derivation and 10 canonical commercial packs builder.
    """

    def _export_poles_ref_table(
        self,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        out_parquet: Path,
        contract: Dict[str, str],
    ) -> int:
        return self.export_and_validate(
            conn,
            table_name,
            out_parquet,
            contract,
            rule_tag="[REG-EXP-01]",
            require_misc=False,
            order_by="pole_id",
            strict_row_group=True,
        )

    def execute(self) -> None:
        logger.info("Starting Executor: EXPORTS Stage 10 Canonical Packs under stage '%s'.", self.dag_id)
        self.require_config_keys(
            "parent_iso_run",
            "catalog_version",
            "release_mode",
            "max_rows_per_file",
            "chunk_threshold_mb",
            "poles_halo_buffer_km",
            "commercial_territories_cfg_csv",
            "commercial_portal_routing_cfg_csv",
            "commercial_columns_cfg_csv",
            "gtfs_sources_cfg_csv",
            "routing_tuples_cfg_csv",
            "export_ascii_reports",
            "global.metric_crs",
            "global.overture_base_dir",
            "global.output_base_dir",
            "global.parquet_row_group_size",
        )
        raw_root = self.resolve_workspace_root()
        base_dir = raw_root if (raw_root / "config" / "csv").is_dir() else Path(".")
        preflight = verify_exports_preflight(self.config, [self.dag_id], root_dir=base_dir)
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
        release_dir = self.run_dir / f"release_{catalog_version}"

        with self.managed_processor(ExpBuildCanonicalPacksProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            _ = conn
            result = proc.process_canonical_packs(
                source_tables=preflight["source_tables"],
                release_dir=release_dir,
                parent_iso_run_dir=preflight["parent_iso_run_dir"],
                reports_out_dir=self.out_dir,
                root_dir=base_dir,
                export_ref_fn=self._export_poles_ref_table,
            )
            stats = result["spine_stats"]
            logger.info(
                "[REG-EXP-01] Stage 10 completed: spine=%d cells, files=%d (%.2f MB), reports=%d.",
                stats["spine_cells"],
                stats["exported_files_cnt"],
                stats["total_size_mb"],
                len(result["reports"]),
            )
        self.finalize_audits(files=result["exported_files"], audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ExpBuildCanonicalPacksExecutor(config, run_dir, dag_id, inputs_dict).execute()
