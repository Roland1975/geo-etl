# executors/exec_exp_build_rollups_and_gis.py

import logging
from pathlib import Path
from typing import Any, Dict
import duckdb

from core.logic_exp_build_rollups_and_gis import ExpBuildRollupsAndGisProcessor
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ExpBuildRollupsAndGisExecutor(BaseExecutor):
    """
    [REG-EXP-02], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-20], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-43], [GLOBAL-ARC-45],
    [GLOBAL-ARC-49], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    EXPORTS DAG Stage 20: H3 Res9/Res8 BI roll-ups and GeoParquet 1.1.0 / GPKG / CSV.gz GIS exporter.
    """

    def _export_rollup_res9_table(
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
            rule_tag="[REG-EXP-02]",
            require_misc=False,
            order_by="h3_res9",
            strict_row_group=True,
        )

    def _export_rollup_res8_table(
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
            rule_tag="[REG-EXP-02]",
            require_misc=False,
            order_by="h3_res8",
            strict_row_group=True,
        )

    def execute(self) -> None:
        logger.info("Starting Executor: EXPORTS Stage 20 Rollups & GIS under stage '%s'.", self.dag_id)
        self.require_config_keys(
            "partial_border_coverage_threshold",
            "commercial_territories_cfg_csv",
            "commercial_columns_cfg_csv",
            "export_ascii_reports",
            "exp_build_canonical_packs.catalog_version",
            "global.metric_crs",
            "global.parquet_row_group_size",
        )
        raw_root = self.resolve_workspace_root()
        base_dir = raw_root if (raw_root / "config" / "csv").is_dir() else Path(".")
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
        stage10_dir = (
            Path(self.inputs_dict["exp_build_canonical_packs"])
            if "exp_build_canonical_packs" in self.inputs_dict
            else (self.run_dir / get_stage_dir_name(self.config, "exp_build_canonical_packs", dag_name="exports"))
        )
        canonical_root = stage10_dir.parent / f"release_{catalog_version}" / "data" / "canonical"
        release_dir = self.run_dir / f"release_{catalog_version}"

        with self.managed_processor(ExpBuildRollupsAndGisProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            _ = conn
            result = proc.process_rollups_and_gis(
                canonical_root=canonical_root,
                release_dir=release_dir,
                reports_out_dir=self.out_dir,
                root_dir=base_dir,
                export_res9_fn=self._export_rollup_res9_table,
                export_res8_fn=self._export_rollup_res8_table,
            )
            stats = result["rollup_stats"]
            logger.info(
                "[REG-EXP-02] Stage 20 completed: bundles=%d, files=%d (%.2f MB), res9=%d, res8=%d, reports=%d.",
                stats["bundles_verified"],
                stats["files_exported"],
                stats["total_size_mb"],
                stats["total_res9_rows"],
                stats["total_res8_rows"],
                len(result["reports"]),
            )
        self.finalize_audits(files=result["parquet_audit_files"], audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ExpBuildRollupsAndGisExecutor(config, run_dir, dag_id, inputs_dict).execute()
