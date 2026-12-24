# core/mixins/builder_sources/mixin_builder_sources.py

import json
from pathlib import Path
from typing import Any, Dict
import yaml

from core.mixins.builder_sources.source_validators import (
    load_and_validate_release_pin,
    load_strict_sources_config,
    resolve_validated_exports_paths,
    validate_catalog_routing_csv,
    validate_common_bundle_manifest,
    validate_gtfs_operators_count,
    validate_ssot_manifest,
)


class BuilderSourcesMixin:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Read-only upstream resolver for sealed (release_id, build_id) triangle."""

    def resolve_exports_release_dir(self: Any) -> Dict[str, Path]:
        """1. Resolves the sealed release pin, common/ssot paths, and release_<release_id>/datarade directory Fail-Fast."""
        src_cfg = load_strict_sources_config(self.config, self.resolve_path)
        pin_doc = load_and_validate_release_pin(src_cfg)
        return resolve_validated_exports_paths(src_cfg, pin_doc)

    def validate_ssot_snapshot(self: Any) -> Dict[str, Any]:
        """2. Validates the 3-way sealed triangle release.json <-> common_manifest.json <-> ssot_manifest.json."""
        src_cfg = load_strict_sources_config(self.config, self.resolve_path)
        required = bool(self.config["sources.require_ssot_snapshot"])
        pin_doc = load_and_validate_release_pin(src_cfg)
        common_mf, additive_meta, verified_count, common_sha, pin_ssot_sha = (
            validate_common_bundle_manifest(src_cfg, pin_doc, self.sha256_file)
        )
        return validate_ssot_manifest(
            src_cfg=src_cfg,
            pin_doc=pin_doc,
            common_mf=common_mf,
            additive_meta=additive_meta,
            common_files_verified=verified_count,
            common_bundle_sha=common_sha,
            pin_ssot_sha=pin_ssot_sha,
            required=required,
        )

    def load_territory_metrics(self: Any, datarade_dir: Path) -> Dict[str, Dict[str, Any]]:
        """3. Loads territory KPI metrics from datarade/manifests/territory_boundaries.geojson."""
        gj_path = Path(datarade_dir) / "manifests" / "territory_boundaries.geojson"
        if not gj_path.is_file():
            raise FileNotFoundError(
                f"[BUILDER-BUILD-03] Missing territory boundaries GeoJSON: '{gj_path.as_posix()}'."
            )
        doc = json.loads(gj_path.read_text(encoding="utf-8"))
        metrics: Dict[str, Dict[str, Any]] = {}
        for feat in doc.get("features", []):
            props = feat.get("properties", {}) if isinstance(feat, dict) else {}
            slug = str(props.get("territory_slug", "")).strip()
            if not slug:
                continue
            metrics[slug] = {
                "territory_slug": slug,
                "display_name": str(props.get("display_name", slug)),
                "res12_cells": int(props.get("res12_cells", 0)),
                "res9_cells": int(props.get("res9_cells", 0)),
                "res6_tiles": int(props.get("res6_tiles", 0)),
                "total_zstd_mb": float(props.get("total_zstd_mb", 0.0)),
                "bounds_caveat_note": str(props.get("bounds_caveat_note", "")),
            }
        if not metrics:
            raise ValueError(f"[BUILDER-BUILD-03] Zero territory features parsed from '{gj_path.as_posix()}'.")
        return metrics

    def load_upstream_context(self: Any) -> Dict[str, Any]:
        """4. Loads sealed triangle context, catalog YAML, territory metrics, routing CSV, and GTFS operator count."""
        paths = self.resolve_exports_release_dir()
        ssot_info = self.validate_ssot_snapshot()
        datarade_dir, common_dir = paths["datarade_dir"], paths["common_dir"]
        release_id = str(self.config["sources.release_id"]).strip()
        build_id = str(self.config["sources.build_id"]).strip()

        mf_path = datarade_dir / "manifests" / "release_manifest.json"
        if not mf_path.is_file():
            raise FileNotFoundError(
                f"[BUILDER-BUILD-03] Missing datarade release_manifest.json: '{mf_path.as_posix()}'."
            )
        release_manifest = json.loads(mf_path.read_text(encoding="utf-8"))
        catalog_path = self.resolve_path(str(self.config["paths.public_catalog_yaml"]))
        if not catalog_path.is_file():
            raise FileNotFoundError(f"[BUILDER-SITE-02] Missing public catalog YAML: '{catalog_path.as_posix()}'.")
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
        if not isinstance(catalog, dict):
            raise ValueError(f"[BUILDER-SITE-02] Invalid public catalog YAML payload in '{catalog_path.as_posix()}'.")
        metrics = self.load_territory_metrics(datarade_dir)
        allowed_pub = [t.strip() for t in str(self.config["public_scope.allowed_public_territories"]).split(",") if t.strip()]
        allowed_smp = [t.strip() for t in str(self.config["public_scope.allowed_sample_territories"]).split(",") if t.strip()]
        for ds in catalog["public_datasets"]:
            if str(ds["territory_slug"]) not in allowed_pub:
                raise ValueError(
                    f"[BUILDER-SITE-02] Dataset territory '{ds['territory_slug']}' is outside allowed_public_territories."
                )
        for sm in catalog["public_samples"]:
            if str(sm["territory_slug"]) not in allowed_smp:
                raise ValueError(
                    f"[BUILDER-SITE-02] Sample territory '{sm['territory_slug']}' is outside allowed_sample_territories."
                )

        routing_index = validate_catalog_routing_csv(common_dir, catalog)
        gtfs_operators_count = validate_gtfs_operators_count(common_dir, ssot_info["common_manifest"])
        return {
            "release_id": release_id,
            "build_id": build_id,
            "paths": paths,
            "ssot": ssot_info,
            "release_pin": ssot_info["release_pin"],
            "common_manifest": ssot_info["common_manifest"],
            "release_manifest": release_manifest,
            "catalog": catalog,
            "territory_metrics": metrics,
            "routing_index": routing_index,
            "gtfs_operators_count": gtfs_operators_count,
        }
