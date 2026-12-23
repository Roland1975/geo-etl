# core/mixins/builder_sources/mixin_builder_sources.py

import json
from pathlib import Path
from typing import Any, Dict, List
import yaml


class BuilderSourcesMixin:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Read-only upstream resolver for locked exports pin & geo-etl SSOT."""

    def resolve_exports_release_dir(self: Any) -> Dict[str, Path]:
        """1. Resolves the locked exports pin and release_{catalog_version}/datarade directory Fail-Fast."""
        pin_raw = str(self.config["sources.exports_pin"]).strip()
        catalog_version = str(self.config["sources.catalog_version"]).strip()
        pin_path = self.resolve_path(pin_raw)
        if not pin_path.exists():
            raise FileNotFoundError(
                f"[BUILDER-ARCH-01] Locked exports pin does not exist: '{pin_path.as_posix()}'."
            )
        run_dir = pin_path.resolve()
        release_dir = run_dir / f"release_{catalog_version}"
        datarade_dir = release_dir / "datarade"
        if not datarade_dir.is_dir():
            raise FileNotFoundError(
                f"[BUILDER-ARCH-01] Missing datarade kit under locked release: '{datarade_dir.as_posix()}'."
            )
        return {
            "pin_path": pin_path,
            "run_dir": run_dir,
            "release_dir": release_dir,
            "datarade_dir": datarade_dir,
        }

    def validate_ssot_snapshot(self: Any) -> Dict[str, Any]:
        """2. Validates optional or required geo-etl data/ssot/<ssot_build_id>/ssot_manifest.json read-only."""
        ssot_root = self.resolve_path(str(self.config["sources.ssot_root_dir"]))
        build_id = str(self.config["sources.ssot_build_id"]).strip()
        required = bool(self.config["sources.require_ssot_snapshot"])
        snapshot_dir = ssot_root / build_id
        manifest_path = snapshot_dir / "ssot_manifest.json"
        if not manifest_path.is_file():
            if required:
                raise FileNotFoundError(
                    f"[BUILDER-ARCH-01] Required geo-etl SSOT snapshot missing: '{manifest_path.as_posix()}'."
                )
            return {
                "available": False,
                "required": False,
                "build_id": build_id,
                "snapshot_dir": snapshot_dir.as_posix(),
                "manifest": {},
            }
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"[BUILDER-ARCH-01] Invalid JSON in SSOT manifest '{manifest_path.as_posix()}': {exc}"
            ) from exc
        manifest_bid = str(manifest.get("build_id", "")).strip() if isinstance(manifest, dict) else ""
        if manifest_bid and manifest_bid != build_id:
            raise ValueError(
                f"[BUILDER-ARCH-01] SSOT build_id mismatch: expected '{build_id}', got '{manifest_bid}'."
            )
        return {
            "available": True,
            "required": required,
            "build_id": build_id,
            "snapshot_dir": snapshot_dir.as_posix(),
            "manifest": manifest,
        }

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
            raise ValueError(
                f"[BUILDER-BUILD-03] Zero territory features parsed from '{gj_path.as_posix()}'."
            )
        return metrics

    def load_upstream_context(self: Any) -> Dict[str, Any]:
        """4. Loads locked release manifest, public catalog YAML, territory metrics, legal docs, and SSOT status."""
        paths = self.resolve_exports_release_dir()
        datarade_dir = paths["datarade_dir"]
        ssot_info = self.validate_ssot_snapshot()
        mf_path = datarade_dir / "manifests" / "release_manifest.json"
        if not mf_path.is_file():
            raise FileNotFoundError(
                f"[BUILDER-BUILD-03] Missing datarade release_manifest.json: '{mf_path.as_posix()}'."
            )
        release_manifest = json.loads(mf_path.read_text(encoding="utf-8"))
        catalog_path = self.resolve_path(str(self.config["paths.public_catalog_yaml"]))
        if not catalog_path.is_file():
            raise FileNotFoundError(
                f"[BUILDER-SITE-02] Missing public catalog YAML: '{catalog_path.as_posix()}'."
            )
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
        if not isinstance(catalog, dict):
            raise ValueError(
                f"[BUILDER-SITE-02] Invalid public catalog YAML payload in '{catalog_path.as_posix()}'."
            )
        metrics = self.load_territory_metrics(datarade_dir)
        allowed_pub: List[str] = [
            tok.strip()
            for tok in str(self.config["public_scope.allowed_public_territories"]).split(",")
            if tok.strip()
        ]
        allowed_smp: List[str] = [
            tok.strip()
            for tok in str(self.config["public_scope.allowed_sample_territories"]).split(",")
            if tok.strip()
        ]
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
        return {
            "paths": paths,
            "ssot": ssot_info,
            "release_manifest": release_manifest,
            "catalog": catalog,
            "territory_metrics": metrics,
        }
