# core/logic_exp_assemble_portal_kits_and_map.py

import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional, Tuple
import duckdb
import pyproj
import yaml

from core.base_processor import BaseProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    PORTAL_ORDER, DataradeBusinessSqlMixin, DataradeFlatCatalogMixin, DataradeHtmlPortalMixin,
    DataradeInteractiveMapMixin, DataradeSqlBasemapMixin, DataradeSqlSvgMapsMixin, LotsInteractiveSvgMixin,
    ParquetTxtAuditMixin, PortalKitScopingMixin, PortalPlaybooksAndDocsMixin, PortalPricingMatricesMixin,
    PortalSqlAndNotebooksMixin, PortalSvgMapsMixin, PortalThematicSvgMapsMixin,
)
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows

logger = logging.getLogger(__name__)

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_BANNED_R2_RE = re.compile(r"\bcloudflare\s*r2\b|r2\.cloudflarestorage\.com", re.IGNORECASE)
_ALLOWED_S3_REGIONS = frozenset({"eu-west-1", "eu-central-1"})


class ExpAssemblePortalKitsAndMapProcessor(
    DataradeBusinessSqlMixin, DataradeFlatCatalogMixin, DataradeHtmlPortalMixin, DataradeInteractiveMapMixin,
    DataradeSqlBasemapMixin, DataradeSqlSvgMapsMixin, ParquetTxtAuditMixin, PortalKitScopingMixin,
    PortalPlaybooksAndDocsMixin, PortalPricingMatricesMixin, PortalSqlAndNotebooksMixin,
    PortalThematicSvgMapsMixin, PortalSvgMapsMixin, LotsInteractiveSvgMixin, BaseProcessor,
):
    """
    [REG-EXP-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-23], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-31] & [TOOL-AUDIT-00]
    EXPORTS Stage 30 processor: 4 sealed portal kits, dual-vocation notebooks, Enterprise DDL, legal docs & interactive SVG map.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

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
        self, canonical_root: Path, rollups_root: Path, release_dir: Path,
        reports_out_dir: Optional[Path] = None, run_reports_dir: Optional[Path] = None,
        lineage_meta: Optional[Mapping[str, Any]] = None, overture_divisions_dir: Optional[Path] = None,
        root_dir: Optional[Path] = None, run_dir: Optional[Path] = None, prune_shared_staging_data: bool = False,
        staging_is_ephemeral: bool = False,
    ) -> Dict[str, Any]:
        """Assembles 4 autonomous sealed portal kits ({portal}/data/), pricing matrices, dual notebooks, Enterprise DDL, interactive SVG map and manifests."""
        rel_root = Path(release_dir)
        base_root = Path(root_dir) if root_dir is not None else Path(".")
        portal_data_materialized = False
        try:
            catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
            release_mode = str(self.config["exp_build_canonical_packs.release_mode"]).strip().strip('"').strip("'").upper()
            s3_bucket_uri = str(self.config["exp_assemble_portal_kits_and_map.s3_bucket_uri"]).strip().strip('"').strip("'")
            s3_region = str(self.config["exp_assemble_portal_kits_and_map.s3_region"]).strip().strip('"').strip("'")
            svg_max_bytes = int(self.config["exp_assemble_portal_kits_and_map.svg_max_bytes"])
            simplify_tol_m = float(self.config["exp_assemble_portal_kits_and_map.svg_simplify_tolerance_m"])
            export_ascii = bool(self.config["exp_assemble_portal_kits_and_map.export_ascii_reports"])
            raw_preview_rows = self.config["exp_assemble_portal_kits_and_map.business_sql_preview_rows"]
            try:
                business_sql_preview_rows = -1 if isinstance(raw_preview_rows, bool) else int(raw_preview_rows)
            except (TypeError, ValueError) as exc:
                logger.error("[REG-EXP-03] [GLOBAL-ARC-25] Invalid business_sql_preview_rows=%r: %s", raw_preview_rows, exc)
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid business_sql_preview_rows={raw_preview_rows!r}: {exc}") from exc
            if business_sql_preview_rows < 1:
                logger.error("[REG-EXP-03] [GLOBAL-ARC-25] Invalid business_sql_preview_rows=%r (expected >= 1).", raw_preview_rows)
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid business_sql_preview_rows={raw_preview_rows!r} (expected >= 1).")
            raw_bbox_overrides = str(self.config["exp_assemble_portal_kits_and_map.sql_minimap_bbox_overrides"])
            metric_crs = str(self.config["global.metric_crs"]).strip().strip('"').strip("'")
            bbox_overrides = self.parse_map_view_overrides(raw_bbox_overrides, metric_crs)

            if not s3_bucket_uri.startswith("s3://") or s3_region not in _ALLOWED_S3_REGIONS:
                tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid AWS S3 startup config: s3_bucket_uri={s3_bucket_uri!r}, s3_region={s3_region!r} (expected s3://... in {sorted(_ALLOWED_S3_REGIONS)})."
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            if svg_max_bytes <= 0 or simplify_tol_m <= 0.0:
                tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid SVG parameters: svg_max_bytes={svg_max_bytes}, svg_simplify_tolerance_m={simplify_tol_m}."
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)

            for cfg_key in ("exp_assemble_portal_kits_and_map.commercial_territories_cfg_csv", "exp_assemble_portal_kits_and_map.commercial_portal_routing_cfg_csv", "exp_assemble_portal_kits_and_map.commercial_columns_cfg_csv", "exp_assemble_portal_kits_and_map.gtfs_sources_cfg_csv"):
                cfg_p = self.resolve_cfg_path(str(self.config[cfg_key]), base_root)
                if not cfg_p.is_file():
                    tagged_msg = f"[REG-EXP-03] [GLOBAL-ARC-25] Missing configured SSOT CSV '{cfg_key}': {cfg_p.as_posix()}"
                    logger.error(tagged_msg)
                    raise FileNotFoundError(tagged_msg)

            pb_templates = self._load_yaml_template(self.resolve_cfg_path(str(self.config["exp_assemble_portal_kits_and_map.playbooks_and_legal_templates_yaml"]), base_root))
            sql_templates = self._load_yaml_template(self.resolve_cfg_path(str(self.config["exp_assemble_portal_kits_and_map.sql_and_notebook_templates_yaml"]), base_root))
            biz_sql_yaml_path = self.resolve_cfg_path(str(self.config["exp_assemble_portal_kits_and_map.datarade_business_sql_templates_yaml"]), base_root)
            biz_sql_templates = self._load_yaml_template(biz_sql_yaml_path)
            self.validate_business_sql_templates(biz_sql_templates)

            if not Path(canonical_root).is_dir() or not Path(rollups_root).is_dir():
                tagged_msg = f"[REG-EXP-03] Missing Stage 10/20 directories: canonical={Path(canonical_root).as_posix()}, rollups={Path(rollups_root).as_posix()}."
                logger.error(tagged_msg)
                raise FileNotFoundError(tagged_msg)

            catalog = validate_commercial_exports_catalog(root_dir=base_root)
            enabled_portals = {str(r["target_portal"]) for r in catalog["routes"].values() if bool(r["enabled"])}
            active_portals = tuple(p for p in PORTAL_ORDER if p in enabled_portals)
            portal_scopes = {portal: self.resolve_portal_scope(portal, catalog) for portal in active_portals}
            gtfs_csv = self.resolve_cfg_path(str(self.config["exp_assemble_portal_kits_and_map.gtfs_sources_cfg_csv"]), base_root)
            gtfs_rows = load_ssot_csv_rows(gtfs_csv.parent)[gtfs_csv.name]
            gtfs_count = sum(1 for r in gtfs_rows if str(r["enabled"]).strip().lower() == "true")
            lineage = dict(lineage_meta) if lineage_meta is not None else {}

            logger.info("[REG-EXP-03] Stage 30 start: catalog=%s mode=%s portals=%d routes=%d territories=%d s3=%s (%s)", catalog_version, release_mode, len(portal_scopes), catalog["routes_count"], catalog["territories_count"], s3_bucket_uri, s3_region)

            for inactive_p in PORTAL_ORDER:
                if inactive_p not in portal_scopes:
                    stale_p = rel_root / inactive_p
                    if stale_p.is_symlink(): stale_p.unlink()
                    elif stale_p.is_dir(): shutil.rmtree(stale_p)
            features_by_slug, territory_metrics = self.build_territory_boundaries_geojson(
                canonical_root=Path(canonical_root), rollups_root=Path(rollups_root), territories_cfg=catalog["territories"],
            )
            portal_data_counts: Dict[str, int] = {}
            s3_upload_manifest: Optional[Path] = None
            txt_companions_count = 0
            datarade_deliverables: List[Dict[str, Any]] = []
            datarade_companions: List[Dict[str, Any]] = []
            for portal, scope in portal_scopes.items():
                if portal == "datarade":
                    flat_res = self.materialize_datarade_flat_catalog(Path(canonical_root), Path(rollups_root), rel_root / portal, scope)
                    txt_res = self.generate_parquet_txt_companions(rel_root / portal, flat_res["deliverables"], catalog_version, release_mode)
                    s3_upload_manifest = self.write_datarade_s3_upload_manifest(
                        rel_root / portal, flat_res["deliverables"], txt_res["companions"],
                        catalog_version, release_mode, s3_bucket_uri, s3_region,
                    )
                    datarade_deliverables, datarade_companions = list(flat_res["deliverables"]), list(txt_res["companions"])
                    portal_data_counts[portal] = len(flat_res["files"])
                    txt_companions_count += len(txt_res["companions"])
                else:
                    portal_data_counts[portal] = len(self.materialize_portal_data_tree(Path(canonical_root), Path(rollups_root), rel_root / portal, scope))
            portal_data_materialized = True
            dict_paths, changelog_paths = self.build_data_dictionary_and_changelog(
                release_dir=rel_root, portal_scopes=portal_scopes, columns_cfg=catalog["columns"], lineage_meta=lineage,
                templates=pb_templates, catalog_version=catalog_version, release_mode=release_mode, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region, gtfs_rows=gtfs_rows)
            docs_res = self.render_portal_playbooks_and_listings(
                release_dir=rel_root, catalog=catalog, territory_metrics=territory_metrics, templates=pb_templates,
                catalog_version=catalog_version, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region, gtfs_count=gtfs_count)
            legal_res = self.render_legal_and_manifests(
                release_dir=rel_root, portal_scopes=portal_scopes, catalog=catalog, lineage_meta=lineage, templates=pb_templates,
                catalog_version=catalog_version, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region, gtfs_rows=gtfs_rows)
            sql_files = self.render_portal_sql_scripts(
                release_dir=rel_root, portal_scopes=portal_scopes, templates=sql_templates, catalog_version=catalog_version, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region)
            nb_res = self.render_portal_notebooks(release_dir=rel_root, portal_scopes=portal_scopes, templates=sql_templates, catalog_version=catalog_version)
            eff_run_dir = Path(run_dir) if run_dir is not None else rel_root.parent
            master_pricing_matrix = self.render_master_pricing_matrix(
                run_dir=eff_run_dir, release_dir=rel_root, portal_scopes=portal_scopes, catalog=catalog, territory_metrics=territory_metrics,
                templates=pb_templates, catalog_version=catalog_version, release_mode=release_mode, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region, gtfs_count=gtfs_count)
            portal_pricing_matrices = self.render_portal_pricing_matrices(
                release_dir=rel_root, portal_scopes=portal_scopes, catalog=catalog, territory_metrics=territory_metrics, templates=pb_templates,
                catalog_version=catalog_version, release_mode=release_mode, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region, gtfs_count=gtfs_count)

            map_geom = self._extract_res6_tile_matrix_and_contours(
                canonical_root=Path(canonical_root), territories_cfg=catalog["territories"],
                overture_divisions_dir=overture_divisions_dir, simplify_tol_m=simplify_tol_m,
                reference_cities=pb_templates["map_reference_cities"],
            )
            hull_xy: Dict[str, Dict[str, Any]] = {}
            if features_by_slug:
                hull_tf = pyproj.Transformer.from_crs("OGC:CRS84", metric_crs, always_xy=True)
                for h_slug, h_feat in features_by_slug.items():
                    h_geom = h_feat["geometry"] if (isinstance(h_feat, Mapping) and "geometry" in h_feat) else None
                    if not isinstance(h_geom, Mapping) or "type" not in h_geom or "coordinates" not in h_geom:
                        continue
                    g_t, g_c = str(h_geom["type"]), h_geom["coordinates"]
                    raw_rgs = [g_c[0]] if (g_t == "Polygon" and g_c) else ([pl[0] for pl in g_c if pl] if g_t == "MultiPolygon" else [])
                    p_rgs: List[List[Tuple[float, float]]] = [pr for rr in raw_rgs for pr in ([(float(px), float(py)) for c in rr if len(c) >= 2 for px, py in (hull_tf.transform(float(c[0]), float(c[1])),)],) if len(pr) >= 3]
                    if p_rgs:
                        hxs, hys = [pt[0] for rg in p_rgs for pt in rg], [pt[1] for rg in p_rgs for pt in rg]
                        hull_xy[str(h_slug)] = {"rings": p_rgs, "bounds": (min(hxs), max(hxs), min(hys), max(hys))}
            map_geom["territory_hull_xy"] = hull_xy
            map_geom["_bbox_overrides"] = bbox_overrides
            svg_dir = Path(run_reports_dir) if run_reports_dir is not None else (rel_root.parent / "reports")
            maps_res = self.render_portal_and_root_coverage_maps(
                release_dir=rel_root, run_reports_dir=svg_dir, portal_scopes=portal_scopes, catalog=catalog,
                territory_metrics=territory_metrics, map_geom=map_geom, templates=pb_templates,
                svg_max_bytes=svg_max_bytes, catalog_version=catalog_version,
            )
            editorial_svgs = self.render_marketing_asset_svgs(
                release_dir=rel_root, portal_scopes=portal_scopes, catalog=catalog, templates=pb_templates,
                territory_metrics=territory_metrics, catalog_version=catalog_version, gtfs_count=gtfs_count, s3_region=s3_region,
            )
            thematic_svgs = self.render_portal_thematic_map_svgs(
                release_dir=rel_root, portal_scopes=portal_scopes, territory_metrics=territory_metrics,
                map_geom=map_geom, templates=pb_templates, svg_max_bytes=svg_max_bytes, catalog_version=catalog_version,
            )
            asset_svgs = [*editorial_svgs, *thematic_svgs]
            biz_sql_res: Dict[str, Any] = {"path": None, "routes_count": 0, "rendered_queries_count": 0}
            sql_maps_res: Dict[str, Any] = {"assets_dir": None, "svg_paths": {}, "svgs_count": 0, "total_bytes": 0}
            html_portal_res: Dict[str, Any] = {"index_path": None, "pages": [], "pages_count": 0}
            if "datarade" in portal_scopes:
                dr_dir, dr_scope = rel_root / "datarade", portal_scopes["datarade"]
                yaml_dst = dr_dir / "docs" / "datarade_business_sql_templates.yaml"
                yaml_dst.parent.mkdir(parents=True, exist_ok=True)
                tmp_yaml = yaml_dst.with_suffix(f".tmp.{os.getpid()}.yaml")
                tmp_yaml.write_bytes(biz_sql_yaml_path.read_bytes())
                os.replace(tmp_yaml, yaml_dst)
                dr_bundles = [self.build_route_business_sql_bundle(r, datarade_deliverables, biz_sql_templates, preview_limit=business_sql_preview_rows) for r in dr_scope["routes"]]
                sql_previews = self.execute_business_sql_previews(dr_dir, dr_bundles)
                sql_maps_res = self.render_datarade_sql_minimap_svgs(dr_dir, dr_bundles, sql_previews, map_geom, catalog_version, overture_divisions_dir=overture_divisions_dir)
                biz_sql_res = self.render_datarade_business_sql_markdown(dr_dir, dr_scope, catalog, datarade_deliverables, biz_sql_templates, catalog_version, release_mode, preview_limit=business_sql_preview_rows, sql_previews=sql_previews, sql_svg_paths=sql_maps_res["svg_paths"])
                html_portal_res = self.render_datarade_html_portal(dr_dir, dr_scope, catalog, territory_metrics, datarade_deliverables, datarade_companions, catalog_version, release_mode, biz_sql_templates, preview_limit=business_sql_preview_rows, sql_previews=sql_previews, sql_svg_paths=sql_maps_res["svg_paths"], territory_features=features_by_slug)
        finally:
            if prune_shared_staging_data and (portal_data_materialized or staging_is_ephemeral) and (rel_root / "data").exists():
                shutil.rmtree(rel_root / "data")

        client_nb_cnt, qa_nb_cnt = sum(len(v) for v in nb_res["client_notebooks"].values()), (1 if nb_res["qa_notebook"] is not None else 0)
        summary_metrics = {
            "territories_count": int(catalog["territories_count"]), "active_routes_count": int(docs_res["total_active_routes"]),
            "portal_kits_count": len(portal_scopes), "playbooks_count": len(docs_res["playbooks"]),
            "listings_count": len(docs_res["listings"]), "legal_files_count": len(legal_res["legal_files"]),
            "sql_scripts_count": len(sql_files), "client_notebooks_count": client_nb_cnt, "qa_notebooks_count": qa_nb_cnt,
            "notebooks_count": len(nb_res["all_notebooks"]), "asset_svgs_count": len(asset_svgs),
            "portal_coverage_maps_count": len(maps_res["portal_maps"]), "portal_manifests_count": len(portal_scopes),
            "portal_pricing_matrices_count": len(portal_pricing_matrices), "portal_data_files_total": sum(portal_data_counts.values()),
            "txt_companions_count": txt_companions_count, "html_portal_pages_count": int(html_portal_res["pages_count"]),
            "business_sql_queries_count": int(biz_sql_res["rendered_queries_count"]),
            "business_sql_minimap_svgs_count": int(sql_maps_res["svgs_count"]),
            "gtfs_operators_count": int(legal_res["gtfs_operators_count"]), "svg_size_bytes": int(maps_res["root_size_bytes"]),
            "res6_tiles_mapped": int(maps_res["res6_tiles_count"]),
        }
        manifest_res = self.write_release_manifest_and_audit_report(rel_root, portal_scopes, features_by_slug, reports_out_dir, lineage, catalog_version, release_mode, summary_metrics, export_ascii)
        return {
            "portal_scopes": portal_scopes, "playbooks": docs_res["playbooks"], "listings": docs_res["listings"],
            "data_dictionaries": dict_paths, "changelogs": changelog_paths, "legal_files": legal_res["legal_files"],
            "delta_sharing_config": legal_res["delta_sharing_config"], "territory_boundaries": manifest_res["portal_geojsons"],
            "sql_files": sql_files, "notebooks": nb_res["all_notebooks"], "qa_notebook": nb_res["qa_notebook"],
            "client_notebooks": nb_res["client_notebooks"], "master_pricing_matrix": master_pricing_matrix,
            "portal_pricing_matrices": portal_pricing_matrices, "portal_data_counts": portal_data_counts,
            "s3_upload_manifest": s3_upload_manifest, "txt_companions_count": txt_companions_count,
            "datarade_business_sql_doc": biz_sql_res["path"], "datarade_business_sql_minimap_svgs": sql_maps_res["svg_paths"],
            "html_portal_index": html_portal_res["index_path"], "html_portal_pages": html_portal_res["pages"], "root_interactive_svg": maps_res["root_svg_path"],
            "interactive_svg": maps_res["mirror_svg_path"], "portal_coverage_maps": maps_res["portal_maps"],
            "asset_svgs": asset_svgs, "portal_manifests": manifest_res["portal_manifests"],
            "release_manifest": manifest_res["release_manifest"], "reports": manifest_res["reports"],
            "audit_parquet": manifest_res["audit_parquet"], "summary_metrics": summary_metrics,
        }
