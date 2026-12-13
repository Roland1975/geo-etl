# executors/exec_exp_assemble_portal_kits_and_map.py

import errno
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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

    def _materialize_upstream_data_zero_copy(self, src_root: Path, dst_root: Path) -> Tuple[Path, int, int]:
        """Hardlinks (or relative-symlinks on EXDEV) upstream Stage 10/20 data trees into local release_dir/data with 0 Parquet duplication."""
        if not src_root.is_dir():
            return src_root, 0, 0
        if dst_root.exists() and src_root.resolve() == dst_root.resolve():
            return dst_root, 0, 0
        hardlinked, symlinked = 0, 0
        dst_root.mkdir(parents=True, exist_ok=True)
        for cur_dir, _, filenames in os.walk(src_root, followlinks=True):
            cur_path = Path(cur_dir)
            target_dir = dst_root / cur_path.relative_to(src_root)
            target_dir.mkdir(parents=True, exist_ok=True)
            for fname in sorted(filenames):
                if ".tmp." in fname:
                    continue
                real_src = (cur_path / fname).resolve()
                dst_file = target_dir / fname
                if dst_file.exists() or dst_file.is_symlink():
                    if not dst_file.is_symlink() and dst_file.exists() and os.path.samefile(real_src, dst_file):
                        continue
                    dst_file.unlink()
                try:
                    os.link(real_src, dst_file)
                    hardlinked += 1
                except OSError as exc:
                    if exc.errno == errno.EXDEV:
                        os.symlink(os.path.relpath(real_src, start=dst_file.parent), dst_file)
                        symlinked += 1
                    else:
                        tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-27] Failed zero-copy link '{real_src.as_posix()}' -> '{dst_file.as_posix()}': {exc}"
                        logger.error(tagged_msg)
                        raise OSError(tagged_msg) from exc
        return dst_root, hardlinked, symlinked

    def execute(self) -> None:
        logger.info("Starting Executor: EXPORTS Stage 30 Portal Kits & Interactive SVG Map under stage '%s'.", self.dag_id)
        self.require_config_keys(
            "playbooks_and_legal_templates_yaml",
            "sql_and_notebook_templates_yaml",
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
        local_canonical_root, canon_hl, canon_sl = self._materialize_upstream_data_zero_copy(canonical_root, release_dir / "data" / "canonical")
        local_rollups_root, roll_hl, roll_sl = self._materialize_upstream_data_zero_copy(rollups_root, release_dir / "data" / "rollups")
        if (canon_hl + canon_sl + roll_hl + roll_sl) > 0:
            logger.info(
                "[REG-EXP-03] Zero-copy upstream data reuse materialized: canonical(hardlinks=%d, symlinks=%d), rollups(hardlinks=%d, symlinks=%d).",
                canon_hl, canon_sl, roll_hl, roll_sl,
            )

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
                canonical_root=local_canonical_root,
                rollups_root=local_rollups_root,
                release_dir=release_dir,
                reports_out_dir=self.out_dir,
                run_reports_dir=self.run_dir / "reports",
                lineage_meta=lineage_meta,
                overture_divisions_dir=overture_div_dir,
                root_dir=base_dir,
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
