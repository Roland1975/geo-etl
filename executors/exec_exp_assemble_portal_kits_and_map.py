# executors/exec_exp_assemble_portal_kits_and_map.py

import errno
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import DATARADE_PACK_THEME_MAP, DATARADE_SKU_FILE_PREFIX
from core.utils.dag.dag_stage_paths import get_stage_dir_name, resolve_overture_derived_divisions_dir
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)
_PART_SUFFIX_RE = re.compile(r"^(?P<theme>.+)_part(?P<idx>\d+)$")


class ExpAssemblePortalKitsAndMapExecutor(BaseExecutor):
    """
    [REG-EXP-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-31], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    EXPORTS DAG Stage 30: 4 sealed portal kits, dual-vocation notebooks, Enterprise DDL, legal docs & interactive SVG map.
    """

    def _hydrate_staging_from_flat_portal(
        self,
        prev_release_dir: Path,
        staging_canonical_root: Path,
        staging_rollups_root: Path,
    ) -> int:
        """Rehydrates canonical/rollups staging via zero-copy hardlinks from a sealed datarade/data flat tree (EXDEV -> copy2)."""
        prev_data_root = Path(prev_release_dir) / "datarade" / "data"
        theme_to_pack: Dict[str, str] = {theme: pack_id for pack_id, theme in DATARADE_PACK_THEME_MAP.items()}
        hydrated = 0
        for cat_dir in sorted(prev_data_root.iterdir()):
            if not cat_dir.is_dir():
                continue
            for terr_dir in sorted(cat_dir.iterdir()):
                if not terr_dir.is_dir():
                    continue
                t_slug = terr_dir.name
                for sku_dir in sorted(terr_dir.iterdir()):
                    if not sku_dir.is_dir() or sku_dir.name not in DATARADE_SKU_FILE_PREFIX:
                        continue
                    pfx_tok = f"{DATARADE_SKU_FILE_PREFIX[sku_dir.name]}_"
                    for src_f in sorted(sku_dir.iterdir()):
                        if not src_f.is_file() or src_f.name.endswith(".txt") or not src_f.name.startswith(pfx_tok):
                            continue
                        rest = src_f.name[len(pfx_tok):]
                        targets: List[Path] = []
                        if rest == "06_neighborhood_res9.geoparquet":
                            targets.append(staging_rollups_root / "geoparquet" / "rollup_geo_res9" / f"territory={t_slug}" / "rollup_geo_res9.geoparquet")
                            targets.append(staging_rollups_root / "parquet" / "rollup_res9" / f"territory={t_slug}" / "rollup_res9.parquet")
                        elif rest == "06_neighborhood_res9.gpkg":
                            targets.append(staging_rollups_root / "gpkg" / f"territory={t_slug}" / "rollup_res9.gpkg")
                        elif rest == "06_neighborhood_res9.csv.gz":
                            targets.append(staging_rollups_root / "csv_gz" / f"territory={t_slug}" / "rollup_res9.csv.gz")
                        elif rest.endswith(".parquet"):
                            stem_body = rest[:-len(".parquet")]
                            m_part = _PART_SUFFIX_RE.match(stem_body)
                            if m_part is not None:
                                theme, dst_name = m_part.group("theme"), f"part-{max(0, int(m_part.group('idx')) - 1):05d}.parquet"
                            else:
                                theme = stem_body
                                dst_name = "poles_hierarchy_ref.parquet" if (theme in theme_to_pack and theme_to_pack[theme] == "poles_hierarchy_ref") else "part-00000.parquet"
                            if theme in theme_to_pack:
                                targets.append(staging_canonical_root / theme_to_pack[theme] / f"territory={t_slug}" / dst_name)
                        real_src = src_f.resolve()
                        for dst_f in targets:
                            if dst_f.exists():
                                continue
                            dst_f.parent.mkdir(parents=True, exist_ok=True)
                            try:
                                os.link(real_src, dst_f)
                            except OSError as exc:
                                if exc.errno == errno.EXDEV:
                                    shutil.copy2(real_src, dst_f)
                                else:
                                    tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-27] Failed staging hardlink '{real_src.as_posix()}' -> '{dst_f.as_posix()}': {exc}"
                                    logger.error(tagged_msg)
                                    raise OSError(tagged_msg) from exc
                            hydrated += 1
        return hydrated

    def execute(self) -> None:
        logger.info("Starting Executor: EXPORTS Stage 30 Portal Kits & Interactive SVG Map under stage '%s'.", self.dag_id)
        self.require_config_keys(
            "playbooks_and_legal_templates_yaml", "sql_and_notebook_templates_yaml", "datarade_business_sql_templates_yaml",
            "business_sql_preview_rows", "sql_minimap_bbox_overrides", "s3_bucket_uri", "s3_region", "svg_max_bytes",
            "svg_simplify_tolerance_m", "commercial_territories_cfg_csv", "commercial_portal_routing_cfg_csv",
            "commercial_columns_cfg_csv", "gtfs_sources_cfg_csv", "export_ascii_reports",
            "exp_build_canonical_packs.catalog_version", "exp_build_canonical_packs.release_mode", "global.metric_crs",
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
        staging_is_ephemeral = False
        if not canonical_root.is_dir() or not rollups_root.is_dir():
            prev_release_dir = stage10_dir.parent / f"release_{catalog_version}"
            if (prev_release_dir / "datarade" / "data").is_dir():
                staging_canonical = release_dir / "data" / "canonical"
                staging_rollups = release_dir / "data" / "rollups"
                hydrated = self._hydrate_staging_from_flat_portal(prev_release_dir, staging_canonical, staging_rollups)
                logger.info(
                    "[REG-EXP-03] Rehydrated %d zero-copy staging files from sealed flat portal '%s' for incremental Stage 30.",
                    hydrated, prev_release_dir.as_posix(),
                )
                canonical_root, rollups_root = staging_canonical, staging_rollups
                staging_is_ephemeral = True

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
                canonical_root=canonical_root, rollups_root=rollups_root, release_dir=release_dir,
                reports_out_dir=self.out_dir, run_reports_dir=self.run_dir / "reports", lineage_meta=lineage_meta,
                overture_divisions_dir=overture_div_dir, root_dir=base_dir, run_dir=self.run_dir,
                prune_shared_staging_data=True, staging_is_ephemeral=staging_is_ephemeral,
            )
            sm = result["summary_metrics"]
            logger.info(
                "[REG-EXP-03] Stage 30 completed: portal_kits=%d, routes=%d, playbooks=%d, sql=%d, client_nb=%d, qa_nb=%d, svgs=%d, svg_bytes=%d.",
                sm["portal_kits_count"], sm["active_routes_count"], sm["playbooks_count"], sm["sql_scripts_count"],
                sm["client_notebooks_count"], sm["qa_notebooks_count"], sm["asset_svgs_count"], sm["svg_size_bytes"],
            )
        audit_pqs: List[Path] = [result["audit_parquet"]] if result["audit_parquet"] is not None else []
        self.finalize_audits(files=audit_pqs, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ExpAssemblePortalKitsAndMapExecutor(config, run_dir, dag_id, inputs_dict).execute()
