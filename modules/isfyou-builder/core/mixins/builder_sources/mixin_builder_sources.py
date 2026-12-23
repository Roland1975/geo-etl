# core/mixins/builder_sources/mixin_builder_sources.py

import csv
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import yaml

_LATEST_RE = re.compile(r"(?:^|[/\\._-])latest(?:$|[/\\._-])", re.IGNORECASE)
_RELEASE_ID_RE = re.compile(r"^v\d+\.\d{1,2}(?:\.\d{2})?$")
_ADDITIVE_PIN_FIELDS: Tuple[str, ...] = ("origin_dag", "change_reason", "promotion_mode")


class BuilderSourcesMixin:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Read-only upstream resolver for sealed (release_id, build_id) triangle."""

    def resolve_exports_release_dir(self: Any) -> Dict[str, Path]:
        """1. Resolves the sealed release pin, common/ssot paths, and release_<release_id>/datarade directory Fail-Fast."""
        cfg_vals = {
            k: str(self.config[f"sources.{k}"]).strip()
            for k in ("release_id", "build_id", "pins_root_dir", "common_root_dir", "ssot_root_dir")
        }
        for key, val in cfg_vals.items():
            if not val or _LATEST_RE.search(val):
                raise ValueError(f"[BUILDER-ARCH-01] Invalid or forbidden 'latest' alias in 'sources.{key}': '{val}'.")

        release_id, build_id = cfg_vals["release_id"], cfg_vals["build_id"]
        if not _RELEASE_ID_RE.fullmatch(release_id):
            raise ValueError(f"[BUILDER-ARCH-01] Invalid release_id format '{release_id}' (expected vX.XX or vX.XX.YY).")
        pins_root = self.resolve_path(cfg_vals["pins_root_dir"])
        common_root = self.resolve_path(cfg_vals["common_root_dir"])
        ssot_root = self.resolve_path(cfg_vals["ssot_root_dir"])
        pin_dir = pins_root / release_id
        release_pin_path = pin_dir / "release.json"
        if not release_pin_path.is_file():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Locked release pin manifest does not exist: '{release_pin_path.as_posix()}'.")
        try:
            pin_doc = json.loads(release_pin_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"[BUILDER-ARCH-01] Invalid JSON in release pin '{release_pin_path.as_posix()}': {exc}") from exc
        if not isinstance(pin_doc, dict):
            raise ValueError(f"[BUILDER-ARCH-01] Release pin '{release_pin_path.as_posix()}' must be a JSON object.")
        if str(pin_doc.get("schema_version", "")).strip() != "release_pin_v1":
            raise ValueError(f"[BUILDER-ARCH-01] Unsupported release pin schema_version: '{pin_doc.get('schema_version')}'.")
        if str(pin_doc.get("release_id", "")).strip() != release_id:
            raise ValueError(f"[BUILDER-ARCH-01] Release pin release_id mismatch: expected '{release_id}', got '{pin_doc.get('release_id')}'.")
        if str(pin_doc.get("status", "")).strip() != "RELEASE":
            raise ValueError(f"[BUILDER-ARCH-01] Release pin status must be 'RELEASE', got '{pin_doc.get('status')}'.")
        if str(pin_doc.get("ssot_build_id", "")).strip() != build_id:
            raise ValueError(f"[BUILDER-ARCH-01] Release pin ssot_build_id mismatch: expected '{build_id}', got '{pin_doc.get('ssot_build_id')}'.")

        common_export_rel = str(pin_doc.get("common_export_rel", "")).strip()
        ssot_snapshot_rel = str(pin_doc.get("ssot_snapshot_rel", "")).strip()
        exports_meta = pin_doc.get("exports")
        if not isinstance(exports_meta, dict):
            raise ValueError("[BUILDER-ARCH-01] Release pin missing 'exports' object.")
        exports_symlink = str(exports_meta.get("symlink", "")).strip()
        exports_target_rel = str(exports_meta.get("target_rel", "")).strip()
        for label, rel_val in (("common_export_rel", common_export_rel), ("ssot_snapshot_rel", ssot_snapshot_rel), ("exports.symlink", exports_symlink)):
            rel_p = Path(rel_val)
            if not rel_val or rel_p.is_absolute() or ".." in rel_p.parts or _LATEST_RE.search(rel_val):
                raise ValueError(f"[BUILDER-ARCH-01] Invalid or forbidden 'latest' path in pin '{label}': '{rel_val}'.")
        if exports_target_rel and _LATEST_RE.search(exports_target_rel):
            raise ValueError(f"[BUILDER-ARCH-01] Forbidden 'latest' alias in pin 'exports.target_rel': '{exports_target_rel}'.")

        data_base = pins_root.parent
        common_rel_clean = common_export_rel[5:] if common_export_rel.startswith("data/") else common_export_rel
        ssot_rel_clean = ssot_snapshot_rel[5:] if ssot_snapshot_rel.startswith("data/") else ssot_snapshot_rel
        expected_common_dir = (common_root / f"{release_id}_{build_id}").resolve()
        expected_ssot_dir = (ssot_root / build_id).resolve()
        if (data_base / common_rel_clean).resolve() != expected_common_dir:
            raise ValueError(f"[BUILDER-ARCH-01] Pin common_export_rel '{common_export_rel}' does not match '{expected_common_dir.as_posix()}'.")
        if (data_base / ssot_rel_clean).resolve() != expected_ssot_dir:
            raise ValueError(f"[BUILDER-ARCH-01] Pin ssot_snapshot_rel '{ssot_snapshot_rel}' does not match '{expected_ssot_dir.as_posix()}'.")

        exports_path = pin_dir / exports_symlink
        if not exports_path.exists():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Locked exports pin does not exist: '{exports_path.as_posix()}'.")
        run_dir = exports_path.resolve()
        if _LATEST_RE.search(run_dir.name):
            raise ValueError(f"[BUILDER-ARCH-01] Resolved exports directory must not use 'latest': '{run_dir.as_posix()}'.")
        release_dir = run_dir / f"release_{release_id}"
        datarade_dir = release_dir / "datarade"
        if not datarade_dir.is_dir():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Missing datarade kit under locked release: '{datarade_dir.as_posix()}'.")
        return {
            "pin_dir": pin_dir, "release_pin_path": release_pin_path, "pin_path": exports_path,
            "run_dir": run_dir, "release_dir": release_dir, "datarade_dir": datarade_dir,
            "common_dir": expected_common_dir, "ssot_dir": expected_ssot_dir,
        }

    def validate_ssot_snapshot(self: Any) -> Dict[str, Any]:
        """2. Validates the 3-way sealed triangle release.json <-> common_manifest.json <-> ssot_manifest.json."""
        cfg_vals = {
            k: str(self.config[f"sources.{k}"]).strip()
            for k in ("release_id", "build_id", "pins_root_dir", "common_root_dir", "ssot_root_dir")
        }
        required = bool(self.config["sources.require_ssot_snapshot"])
        for key, val in cfg_vals.items():
            if not val or _LATEST_RE.search(val):
                raise ValueError(f"[BUILDER-ARCH-01] Invalid or forbidden 'latest' alias in 'sources.{key}': '{val}'.")

        release_id, build_id = cfg_vals["release_id"], cfg_vals["build_id"]
        if not _RELEASE_ID_RE.fullmatch(release_id):
            raise ValueError(f"[BUILDER-ARCH-01] Invalid release_id format '{release_id}' (expected vX.XX or vX.XX.YY).")
        release_pin_path = self.resolve_path(cfg_vals["pins_root_dir"]) / release_id / "release.json"
        if not release_pin_path.is_file():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Missing release pin manifest: '{release_pin_path.as_posix()}'.")
        try:
            pin_doc = json.loads(release_pin_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"[BUILDER-ARCH-01] Invalid JSON in release pin '{release_pin_path.as_posix()}': {exc}") from exc
        if not isinstance(pin_doc, dict) or str(pin_doc.get("status", "")).strip() != "RELEASE":
            raise ValueError("[BUILDER-ARCH-01] Release pin must be a JSON object with status='RELEASE'.")
        if str(pin_doc.get("release_id", "")).strip() != release_id or str(pin_doc.get("ssot_build_id", "")).strip() != build_id:
            raise ValueError("[BUILDER-ARCH-01] Release pin (release_id, ssot_build_id) mismatch with config.")
        pin_common_sha = str(pin_doc.get("common_bundle_sha256", "")).strip()
        pin_ssot_sha = str(pin_doc.get("ssot_bundle_sha256", "")).strip()
        if not pin_common_sha or not pin_ssot_sha:
            raise ValueError("[BUILDER-ARCH-01] Release pin missing non-empty common/ssot bundle SHA-256 digests.")

        common_dir = (self.resolve_path(cfg_vals["common_root_dir"]) / f"{release_id}_{build_id}").resolve()
        common_mf_path = common_dir / "common_manifest.json"
        if not common_mf_path.is_file():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Missing common bundle manifest: '{common_mf_path.as_posix()}'.")
        try:
            common_mf = json.loads(common_mf_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"[BUILDER-ARCH-01] Invalid JSON in common manifest '{common_mf_path.as_posix()}': {exc}") from exc
        if not isinstance(common_mf, dict):
            raise ValueError("[BUILDER-ARCH-01] Common manifest must be a JSON object.")
        if (
            str(common_mf.get("schema_version", "")).strip() != "common_release_v1"
            or str(common_mf.get("release_id", "")).strip() != release_id
            or str(common_mf.get("build_id", "")).strip() != build_id
        ):
            raise ValueError("[BUILDER-ARCH-01] Common manifest schema_version/release_id/build_id mismatch.")
        pins_ref = common_mf.get("pins_ref")
        if not isinstance(pins_ref, dict) or str(pins_ref.get("release_id", "")).strip() != release_id:
            raise ValueError("[BUILDER-ARCH-01] Common manifest pins_ref.release_id mismatch.")

        additive_meta: Dict[str, Optional[str]] = {}
        for field in _ADDITIVE_PIN_FIELDS:
            pin_val, common_val = pin_doc.get(field), common_mf.get(field)
            if pin_val is None and common_val is None:
                additive_meta[field] = None
                continue
            if not isinstance(pin_val, str) or not isinstance(common_val, str):
                raise ValueError(f"[BUILDER-ARCH-01] Additive metadata '{field}' must be a non-empty string in both release.json and common_manifest.json.")
            pin_clean, common_clean = pin_val.strip(), common_val.strip()
            if not pin_clean or not common_clean:
                raise ValueError(f"[BUILDER-ARCH-01] Additive metadata '{field}' must be non-empty in both release.json and common_manifest.json.")
            if pin_clean != common_clean:
                raise ValueError(f"[BUILDER-ARCH-01] Additive metadata '{field}' parity mismatch: pin='{pin_clean}', common='{common_clean}'.")
            additive_meta[field] = pin_clean

        cert = common_mf.get("certification")
        exit_code = cert.get("exit_code") if isinstance(cert, dict) else None
        if (
            not isinstance(cert, dict)
            or str(cert.get("status", "")).strip() != "PASS"
            or str(cert.get("global_status", "")).strip() != "PASS"
            or isinstance(exit_code, bool)
            or exit_code != 0
            or str(cert.get("release_mode", "")).strip() != "CERTIFIED_COMMERCIAL"
        ):
            raise ValueError("[BUILDER-ARCH-01] Stage 40 certification gate failed in common_manifest.json.")

        common_bundle_sha = str(common_mf.get("bundle_sha256", "")).strip()
        if common_bundle_sha != pin_common_sha:
            raise ValueError("[BUILDER-ARCH-01] Common bundle_sha256 parity mismatch with release.json.")
        files, file_count = common_mf.get("files"), common_mf.get("file_count")
        if not isinstance(files, list) or isinstance(file_count, bool) or not isinstance(file_count, int) or file_count <= 0 or len(files) != file_count:
            raise ValueError("[BUILDER-ARCH-01] Common manifest file_count mismatch or empty files list.")

        digest_pairs: List[Tuple[str, str]] = []
        for entry in files:
            if not isinstance(entry, dict):
                raise ValueError("[BUILDER-ARCH-01] Invalid non-dict entry in common_manifest.json files.")
            rel_path = str(entry.get("path", "")).strip()
            rel_p = Path(rel_path)
            if not rel_path or rel_p.is_absolute() or ".." in rel_p.parts:
                raise ValueError(f"[BUILDER-ARCH-01] Unsafe file path in common manifest: '{rel_path}'.")
            target = (common_dir / rel_p).resolve()
            if not target.is_relative_to(common_dir):
                raise ValueError(f"[BUILDER-ARCH-01] Common manifest path escapes bundle root: '{rel_path}'.")
            if not target.is_file():
                raise FileNotFoundError(f"[BUILDER-ARCH-01] Missing common bundle file: '{target.as_posix()}'.")
            exp_size = entry.get("size_bytes")
            if isinstance(exp_size, bool) or not isinstance(exp_size, int) or target.stat().st_size != exp_size:
                raise ValueError(f"[BUILDER-ARCH-01] Size mismatch for common bundle file '{rel_path}'.")
            exp_sha = str(entry.get("sha256", "")).strip()
            if self.sha256_file(target) != exp_sha:
                raise ValueError(f"[BUILDER-ARCH-01] SHA-256 mismatch for common bundle file '{rel_path}'.")
            digest_pairs.append((rel_path, exp_sha))

        agg_payload = "\n".join(f"{p}:{h}" for p, h in sorted(digest_pairs, key=lambda x: x[0]))
        if hashlib.sha256(agg_payload.encode("utf-8")).hexdigest() != common_bundle_sha:
            raise ValueError("[BUILDER-ARCH-01] Common manifest aggregated bundle_sha256 digest mismatch.")

        ssot_ref = common_mf.get("ssot_ref")
        ssot_ref_sha = str(ssot_ref.get("bundle_sha256", "")).strip() if isinstance(ssot_ref, dict) else ""
        if not isinstance(ssot_ref, dict) or str(ssot_ref.get("build_id", "")).strip() != build_id or ssot_ref_sha != pin_ssot_sha:
            raise ValueError("[BUILDER-ARCH-01] Common manifest ssot_ref mismatch with release.json/build_id.")

        snapshot_dir = (self.resolve_path(cfg_vals["ssot_root_dir"]) / build_id).resolve()
        ssot_mf_path = snapshot_dir / "ssot_manifest.json"
        if not ssot_mf_path.is_file():
            if required:
                raise FileNotFoundError(f"[BUILDER-ARCH-01] Required geo-etl SSOT snapshot missing: '{ssot_mf_path.as_posix()}'.")
            return {
                "available": False, "required": False, "build_id": build_id, "release_id": release_id,
                "snapshot_dir": snapshot_dir.as_posix(), "manifest": {}, "release_pin": pin_doc,
                "common_manifest": common_mf, "common_files_verified": len(digest_pairs),
                "common_bundle_sha256": common_bundle_sha, "ssot_bundle_sha256": pin_ssot_sha,
                **additive_meta,
            }
        try:
            ssot_mf = json.loads(ssot_mf_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"[BUILDER-ARCH-01] Invalid JSON in SSOT manifest '{ssot_mf_path.as_posix()}': {exc}") from exc
        if not isinstance(ssot_mf, dict):
            raise ValueError("[BUILDER-ARCH-01] SSOT manifest must be a JSON object.")
        manifest_bid = str(ssot_mf.get("build_id", "")).strip()
        if manifest_bid != build_id:
            raise ValueError(f"[BUILDER-ARCH-01] SSOT build_id mismatch: expected '{build_id}', got '{manifest_bid}'.")
        ssot_bundle_sha = str(ssot_mf.get("bundle_sha256", "")).strip()
        if not ssot_bundle_sha or ssot_bundle_sha != ssot_ref_sha or ssot_bundle_sha != pin_ssot_sha:
            raise ValueError("[BUILDER-ARCH-01] 3-way SSOT bundle_sha256 parity mismatch.")
        return {
            "available": True, "required": required, "build_id": build_id, "release_id": release_id,
            "snapshot_dir": snapshot_dir.as_posix(), "manifest": ssot_mf, "release_pin": pin_doc,
            "common_manifest": common_mf, "common_files_verified": len(digest_pairs),
            "common_bundle_sha256": common_bundle_sha, "ssot_bundle_sha256": ssot_bundle_sha,
            **additive_meta,
        }

    def load_territory_metrics(self: Any, datarade_dir: Path) -> Dict[str, Dict[str, Any]]:
        """3. Loads territory KPI metrics from datarade/manifests/territory_boundaries.geojson."""
        gj_path = Path(datarade_dir) / "manifests" / "territory_boundaries.geojson"
        if not gj_path.is_file():
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing territory boundaries GeoJSON: '{gj_path.as_posix()}'.")
        doc = json.loads(gj_path.read_text(encoding="utf-8"))
        metrics: Dict[str, Dict[str, Any]] = {}
        for feat in doc.get("features", []):
            props = feat.get("properties", {}) if isinstance(feat, dict) else {}
            slug = str(props.get("territory_slug", "")).strip()
            if not slug:
                continue
            metrics[slug] = {
                "territory_slug": slug, "display_name": str(props.get("display_name", slug)),
                "res12_cells": int(props.get("res12_cells", 0)), "res9_cells": int(props.get("res9_cells", 0)),
                "res6_tiles": int(props.get("res6_tiles", 0)), "total_zstd_mb": float(props.get("total_zstd_mb", 0.0)),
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
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing datarade release_manifest.json: '{mf_path.as_posix()}'.")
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
                raise ValueError(f"[BUILDER-SITE-02] Dataset territory '{ds['territory_slug']}' is outside allowed_public_territories.")
        for sm in catalog["public_samples"]:
            if str(sm["territory_slug"]) not in allowed_smp:
                raise ValueError(f"[BUILDER-SITE-02] Sample territory '{sm['territory_slug']}' is outside allowed_sample_territories.")

        routing_csv = common_dir / "catalog" / "commercial_portal_routing_cfg.csv"
        if not routing_csv.is_file():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Missing commercial portal routing CSV: '{routing_csv.as_posix()}'.")
        routing_lines = [ln for ln in routing_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        all_routes: Dict[str, Dict[str, str]] = {
            str(r["route_id"]).strip(): {str(k): str(v).strip() for k, v in r.items() if k is not None}
            for r in csv.DictReader(routing_lines) if r.get("route_id")
        }
        routing_index: Dict[str, Dict[str, str]] = {}
        expected_entries: List[Tuple[Dict[str, Any], str]] = [
            *((ds, "PUBLIC_LISTING") for ds in catalog["public_datasets"]),
            *((sm, "FREE_SAMPLE") for sm in catalog["public_samples"]),
        ]
        for entry, expected_mode in expected_entries:
            rid = str(entry["route_id"]).strip()
            if rid not in all_routes:
                raise ValueError(f"[BUILDER-SITE-02] Unknown route_id '{rid}' in commercial_portal_routing_cfg.csv.")
            row = all_routes[rid]
            if (
                row.get("target_portal") != "datarade"
                or row.get("enabled", "").lower() != "true"
                or row.get("exposure_mode") != expected_mode
                or row.get("territory_slug") != str(entry["territory_slug"]).strip()
                or row.get("sku_id") != str(entry["sku_id"]).strip()
            ):
                raise ValueError(f"[BUILDER-SITE-02] Route contract violation for '{rid}' (expected datarade/true/{expected_mode}).")
            routing_index[rid] = row

        gtfs_csv = common_dir / "catalog" / "gtfs_sources_cfg.csv"
        if not gtfs_csv.is_file():
            raise FileNotFoundError(f"[BUILDER-ARCH-01] Missing GTFS sources CSV: '{gtfs_csv.as_posix()}'.")
        gtfs_lines = [ln for ln in gtfs_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        gtfs_operators_count = sum(1 for r in csv.DictReader(gtfs_lines) if str(r.get("enabled", "")).strip().lower() == "true")
        cat_summary = ssot_info["common_manifest"].get("catalog_summary")
        mf_gtfs = cat_summary.get("gtfs_operators_count") if isinstance(cat_summary, dict) else None
        if isinstance(mf_gtfs, bool) or not isinstance(mf_gtfs, int) or gtfs_operators_count <= 0 or gtfs_operators_count != mf_gtfs:
            raise ValueError(f"[BUILDER-ARCH-01] GTFS active operators count mismatch: csv={gtfs_operators_count}, manifest={mf_gtfs}.")

        return {
            "release_id": release_id, "build_id": build_id, "paths": paths, "ssot": ssot_info,
            "release_pin": ssot_info["release_pin"], "common_manifest": ssot_info["common_manifest"],
            "release_manifest": release_manifest, "catalog": catalog, "territory_metrics": metrics,
            "routing_index": routing_index, "gtfs_operators_count": gtfs_operators_count,
        }
