# core/logic_exp_assemble_portal_kits_and_map.py

import logging
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional
import duckdb
import yaml

from core.base_processor import BaseProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    LotsInteractiveSvgMixin,
    PortalPlaybooksAndDocsMixin,
    PortalSqlAndNotebooksMixin,
)
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows

logger = logging.getLogger(__name__)

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_BANNED_R2_RE = re.compile(r"\bcloudflare\s*r2\b|r2\.cloudflarestorage\.com", re.IGNORECASE)
_ALLOWED_S3_REGIONS = frozenset({"eu-west-1", "eu-central-1"})


class ExpAssemblePortalKitsAndMapProcessor(
    PortalPlaybooksAndDocsMixin,
    PortalSqlAndNotebooksMixin,
    LotsInteractiveSvgMixin,
    BaseProcessor,
):
    """
    [REG-EXP-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-31] & [TOOL-AUDIT-00]
    EXPORTS Stage 30 processor: 4 portal kits, PUBLISH_PLAYBOOK_{portal}.md, SQL, notebooks, legal docs & interactive SVG map.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _resolve_cfg_path(self, raw_rel: str, root_dir: Path) -> Path:
        p = Path(str(raw_rel).strip().strip('"').strip("'"))
        return p if p.is_absolute() else (root_dir / p)

    def _load_yaml_template(self, yaml_path: Path) -> Dict[str, Any]:
        if not yaml_path.is_file():
            tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-25] Missing YAML template file: {yaml_path.as_posix()}"
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)
        raw_text = yaml_path.read_text(encoding="utf-8")
        if _BANNED_CRS_RE.search(raw_text):
            tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in YAML template: {yaml_path.as_posix()}"
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        if _BANNED_R2_RE.search(raw_text):
            tagged_msg = f"[REG-EXP-03] Forbidden Cloudflare R2 reference in YAML template: {yaml_path.as_posix()}"
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        try:
            loaded = yaml.safe_load(raw_text)
        except yaml.YAMLError as exc:
            tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-27] Invalid YAML syntax in {yaml_path.as_posix()}: {exc}"
            logger.error(tagged_msg)
            raise ValueError(tagged_msg) from exc
        if not isinstance(loaded, dict):
            tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-27] Expected mapping root in YAML template: {yaml_path.as_posix()}"
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        return loaded

    def process_portal_kits_and_map(
        self,
        canonical_root: Path,
        rollups_root: Path,
        release_dir: Path,
        reports_out_dir: Optional[Path] = None,
        run_reports_dir: Optional[Path] = None,
        lineage_meta: Optional[Mapping[str, Any]] = None,
        overture_divisions_dir: Optional[Path] = None,
        root_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Assembles all 4 portal kits, PUBLISH_PLAYBOOK_*.md guides, SQL, notebooks, legal docs, interactive SVG map and manifests."""
        base_root = Path(root_dir) if root_dir is not None else Path(".")
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
        release_mode = str(self.config["exp_build_canonical_packs.release_mode"]).strip().strip('"').strip("'").upper()
        s3_bucket_uri = str(self.config["exp_assemble_portal_kits_and_map.s3_bucket_uri"]).strip().strip('"').strip("'")
        s3_region = str(self.config["exp_assemble_portal_kits_and_map.s3_region"]).strip().strip('"').strip("'")
        svg_max_bytes = int(self.config["exp_assemble_portal_kits_and_map.svg_max_bytes"])
        simplify_tol_m = float(self.config["exp_assemble_portal_kits_and_map.svg_simplify_tolerance_m"])
        export_ascii = bool(self.config["exp_assemble_portal_kits_and_map.export_ascii_reports"])

        if not s3_bucket_uri.startswith("s3://") or s3_region not in _ALLOWED_S3_REGIONS:
            tagged_msg = (
                f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid AWS S3 startup config: "
                f"s3_bucket_uri={s3_bucket_uri!r}, s3_region={s3_region!r} (expected s3://... in {sorted(_ALLOWED_S3_REGIONS)})."
            )
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        if svg_max_bytes <= 0 or simplify_tol_m <= 0.0:
            tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid SVG parameters: svg_max_bytes={svg_max_bytes}, svg_simplify_tolerance_m={simplify_tol_m}."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        for cfg_key in (
            "exp_assemble_portal_kits_and_map.commercial_territories_cfg_csv",
            "exp_assemble_portal_kits_and_map.commercial_portal_routing_cfg_csv",
            "exp_assemble_portal_kits_and_map.commercial_columns_cfg_csv",
            "exp_assemble_portal_kits_and_map.gtfs_sources_cfg_csv",
        ):
            cfg_p = self._resolve_cfg_path(str(self.config[cfg_key]), base_root)
            if not cfg_p.is_file():
                tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-25] Missing configured SSOT CSV '{cfg_key}': {cfg_p.as_posix()}"
                logger.error(tagged_msg)
                raise FileNotFoundError(tagged_msg)

        pb_tpl_path = self._resolve_cfg_path(
            str(self.config["exp_assemble_portal_kits_and_map.playbooks_and_legal_templates_yaml"]), base_root
        )
        sql_tpl_path = self._resolve_cfg_path(
            str(self.config["exp_assemble_portal_kits_and_map.sql_and_notebook_templates_yaml"]), base_root
        )
        pb_templates = self._load_yaml_template(pb_tpl_path)
        sql_templates = self._load_yaml_template(sql_tpl_path)

        if not Path(canonical_root).is_dir() or not Path(rollups_root).is_dir():
            tagged_msg = (
                f"[REG-EXP-03] Missing Stage 10/20 directories: "
                f"canonical={Path(canonical_root).as_posix()}, rollups={Path(rollups_root).as_posix()}."
            )
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)

        catalog = validate_commercial_exports_catalog(root_dir=base_root)
        gtfs_csv = self._resolve_cfg_path(str(self.config["exp_assemble_portal_kits_and_map.gtfs_sources_cfg_csv"]), base_root)
        gtfs_rows = load_ssot_csv_rows(gtfs_csv.parent)[gtfs_csv.name]
        lineage = dict(lineage_meta) if lineage_meta is not None else {}

        logger.info(
            "[REG-EXP-03] Stage 30 start: catalog=%s mode=%s routes=%d territories=%d s3=%s (%s)",
            catalog_version, release_mode, catalog["routes_count"], catalog["territories_count"], s3_bucket_uri, s3_region,
        )

        rel_root = Path(release_dir)
        geojson_path, territory_metrics = self.build_territory_boundaries_geojson(
            release_dir=rel_root,
            canonical_root=Path(canonical_root),
            rollups_root=Path(rollups_root),
            territories_cfg=catalog["territories"],
        )
        dict_path, changelog_path = self.build_data_dictionary_and_changelog(
            release_dir=rel_root,
            columns_cfg=catalog["columns"],
            lineage_meta=lineage,
            templates=pb_templates,
            catalog_version=catalog_version,
            release_mode=release_mode,
            s3_bucket_uri=s3_bucket_uri,
            s3_region=s3_region,
            gtfs_rows=gtfs_rows,
        )
        docs_res = self.render_portal_playbooks_and_listings(
            release_dir=rel_root,
            catalog=catalog,
            territory_metrics=territory_metrics,
            templates=pb_templates,
            catalog_version=catalog_version,
            s3_bucket_uri=s3_bucket_uri,
            s3_region=s3_region,
        )
        legal_res = self.render_legal_and_manifests(
            release_dir=rel_root,
            catalog=catalog,
            lineage_meta=lineage,
            templates=pb_templates,
            catalog_version=catalog_version,
            s3_bucket_uri=s3_bucket_uri,
            s3_region=s3_region,
            gtfs_rows=gtfs_rows,
        )
        sql_files = self.render_portal_sql_scripts(
            release_dir=rel_root,
            templates=sql_templates,
            catalog_version=catalog_version,
            s3_bucket_uri=s3_bucket_uri,
            s3_region=s3_region,
        )
        nb_files = self.render_portal_notebooks(
            release_dir=rel_root,
            templates=sql_templates,
            catalog_version=catalog_version,
        )

        map_geom = self._extract_res6_tile_matrix_and_contours(
            canonical_root=Path(canonical_root),
            territories_cfg=catalog["territories"],
            overture_divisions_dir=overture_divisions_dir,
            simplify_tol_m=simplify_tol_m,
        )
        svg_dir = Path(run_reports_dir) if run_reports_dir is not None else (rel_root.parent / "reports")
        svg_res = self.render_commercial_lots_map_svg(
            out_svg_path=svg_dir / "commercial_lots_map.svg",
            catalog=catalog,
            territory_metrics=territory_metrics,
            map_geom=map_geom,
            svg_max_bytes=svg_max_bytes,
            catalog_version=catalog_version,
        )
        asset_svgs = self.render_marketing_asset_svgs(
            release_dir=rel_root,
            templates=pb_templates,
            territory_metrics=territory_metrics,
            interactive_svg_text=str(svg_res["svg_text"]),
            catalog_version=catalog_version,
            gtfs_count=int(legal_res["gtfs_operators_count"]),
        )

        summary_metrics = {
            "territories_count": int(catalog["territories_count"]),
            "active_routes_count": int(docs_res["total_active_routes"]),
            "playbooks_count": len(docs_res["playbooks"]),
            "listings_count": len(docs_res["listings"]),
            "legal_files_count": len(legal_res["legal_files"]),
            "sql_scripts_count": len(sql_files),
            "notebooks_count": len(nb_files),
            "asset_svgs_count": len(asset_svgs),
            "gtfs_operators_count": int(legal_res["gtfs_operators_count"]),
            "svg_size_bytes": int(svg_res["size_bytes"]),
            "res6_tiles_mapped": int(svg_res["res6_tiles_count"]),
        }
        manifest_res = self.write_release_manifest_and_audit_report(
            release_dir=rel_root,
            reports_out_dir=reports_out_dir,
            lineage_meta=lineage,
            catalog_version=catalog_version,
            release_mode=release_mode,
            summary_metrics=summary_metrics,
            export_ascii=export_ascii,
        )
        return {
            "playbooks": docs_res["playbooks"],
            "listings": docs_res["listings"],
            "data_dictionary": dict_path,
            "changelog": changelog_path,
            "legal_files": legal_res["legal_files"],
            "delta_sharing_config": legal_res["delta_sharing_config"],
            "territory_boundaries": geojson_path,
            "sql_files": sql_files,
            "notebooks": nb_files,
            "interactive_svg": svg_res["svg_path"],
            "asset_svgs": asset_svgs,
            "release_manifest": manifest_res["release_manifest"],
            "reports": manifest_res["reports"],
            "audit_parquet": manifest_res["audit_parquet"],
            "summary_metrics": summary_metrics,
        }
