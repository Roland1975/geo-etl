# core/mixins/builder_sources/source_validators.py
"""[BUILDER-ARCH-01] [BUILDER-SITE-02] Pure Fail-Fast validators for the sealed :ro upstream triangle."""

import csv
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Tuple

from core.mixins.builder_sources.manifest_validators import (
    ADDITIVE_PIN_FIELDS as ADDITIVE_PIN_FIELDS,
    load_json_object,
    validate_additive_pin_metadata as validate_additive_pin_metadata,
    validate_common_bundle_manifest as validate_common_bundle_manifest,
    validate_ssot_manifest as validate_ssot_manifest,
)

LATEST_RE = re.compile(r"(?:^|[/\\._-])latest(?:$|[/\\._-])", re.IGNORECASE)
RELEASE_ID_RE = re.compile(r"^v\d+\.\d{1,2}(?:\.\d{2})?$")
BUILD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _read_csv_rows(csv_path: Path, missing_label: str) -> List[Dict[str, str]]:
    """Read non-comment CSV rows as stripped string dicts Fail-Fast."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"[BUILDER-ARCH-01] {missing_label}: '{csv_path.as_posix()}'.")
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return [{str(k): str(v).strip() for k, v in row.items() if k is not None} for row in csv.DictReader(lines)]


def load_strict_sources_config(config: Dict[str, Any], resolve_path: Callable[[str], Path]) -> Dict[str, Any]:
    """Read strict sources.* keys, reject latest/malformed release_id, and resolve canonical roots."""
    values: Dict[str, str] = {
        k: str(config[f"sources.{k}"]).strip()
        for k in ("release_id", "build_id", "pins_root_dir", "common_root_dir", "ssot_root_dir")
    }
    for key, val in values.items():
        if not val or LATEST_RE.search(val):
            raise ValueError(f"[BUILDER-ARCH-01] Invalid or forbidden 'latest' alias in 'sources.{key}': '{val}'.")
    release_id, build_id = values["release_id"], values["build_id"]
    if not RELEASE_ID_RE.fullmatch(release_id):
        raise ValueError(f"[BUILDER-ARCH-01] Invalid release_id format '{release_id}' (expected vX.XX or vX.XX.YY).")
    if not BUILD_ID_RE.fullmatch(build_id) or ".." in build_id:
        raise ValueError(f"[BUILDER-ARCH-01] Invalid build_id format '{build_id}'.")
    pins_root = resolve_path(values["pins_root_dir"])
    common_root = resolve_path(values["common_root_dir"])
    ssot_root = resolve_path(values["ssot_root_dir"])
    common_root_res = common_root.resolve()
    ssot_root_res = ssot_root.resolve()
    common_dir = (common_root / f"{release_id}_{build_id}").resolve()
    ssot_dir = (ssot_root / build_id).resolve()
    if common_dir == common_root_res or not common_dir.is_relative_to(common_root_res):
        raise ValueError(
            f"[BUILDER-ARCH-01] Resolved common_dir '{common_dir.as_posix()}' escapes common_root '{common_root_res.as_posix()}'."
        )
    if ssot_dir == ssot_root_res or not ssot_dir.is_relative_to(ssot_root_res):
        raise ValueError(
            f"[BUILDER-ARCH-01] Resolved ssot_dir '{ssot_dir.as_posix()}' escapes ssot_root '{ssot_root_res.as_posix()}'."
        )
    pin_dir = pins_root / release_id
    return {
        "release_id": release_id, "build_id": build_id, "pins_root": pins_root,
        "common_root": common_root, "ssot_root": ssot_root, "pin_dir": pin_dir,
        "release_pin_path": pin_dir / "release.json",
        "common_dir": common_dir,
        "ssot_dir": ssot_dir,
    }


def load_and_validate_release_pin(src_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Load and validate release.json (release_pin_v1, status=RELEASE, release_id, ssot_build_id)."""
    release_id, build_id = str(src_cfg["release_id"]), str(src_cfg["build_id"])
    pin_doc = load_json_object(src_cfg["release_pin_path"], "release pin", "Locked release pin manifest does not exist")
    if str(pin_doc.get("schema_version", "")).strip() != "release_pin_v1":
        raise ValueError(f"[BUILDER-ARCH-01] Unsupported release pin schema_version: '{pin_doc.get('schema_version')}'.")
    if str(pin_doc.get("release_id", "")).strip() != release_id:
        raise ValueError(f"[BUILDER-ARCH-01] Release pin release_id mismatch: expected '{release_id}', got '{pin_doc.get('release_id')}'.")
    if str(pin_doc.get("status", "")).strip() != "RELEASE":
        raise ValueError(f"[BUILDER-ARCH-01] Release pin status must be 'RELEASE', got '{pin_doc.get('status')}'.")
    if str(pin_doc.get("ssot_build_id", "")).strip() != build_id:
        raise ValueError(f"[BUILDER-ARCH-01] Release pin ssot_build_id mismatch: expected '{build_id}', got '{pin_doc.get('ssot_build_id')}'.")
    return pin_doc


def resolve_validated_exports_paths(src_cfg: Dict[str, Any], pin_doc: Dict[str, Any]) -> Dict[str, Path]:
    """Validate release pin relative paths, exports symlink, and release_<release_id>/datarade kit."""
    release_id = str(src_cfg["release_id"])
    pins_root: Path = src_cfg["pins_root"]
    pin_dir: Path = src_cfg["pin_dir"]
    release_pin_path: Path = src_cfg["release_pin_path"]
    expected_common_dir: Path = src_cfg["common_dir"]
    expected_ssot_dir: Path = src_cfg["ssot_dir"]

    common_export_rel = str(pin_doc.get("common_export_rel", "")).strip()
    ssot_snapshot_rel = str(pin_doc.get("ssot_snapshot_rel", "")).strip()
    exports_meta = pin_doc.get("exports")
    if not isinstance(exports_meta, dict):
        raise ValueError("[BUILDER-ARCH-01] Release pin missing 'exports' object.")
    exports_symlink = str(exports_meta.get("symlink", "")).strip()
    exports_target_rel = str(exports_meta.get("target_rel", "")).strip()
    for label, rel_val in (("common_export_rel", common_export_rel), ("ssot_snapshot_rel", ssot_snapshot_rel), ("exports.symlink", exports_symlink)):
        rel_p = Path(rel_val)
        if not rel_val or rel_p.is_absolute() or ".." in rel_p.parts or LATEST_RE.search(rel_val):
            raise ValueError(f"[BUILDER-ARCH-01] Invalid or forbidden 'latest' path in pin '{label}': '{rel_val}'.")
    if exports_target_rel and LATEST_RE.search(exports_target_rel):
        raise ValueError(f"[BUILDER-ARCH-01] Forbidden 'latest' alias in pin 'exports.target_rel': '{exports_target_rel}'.")

    data_base = pins_root.parent
    common_rel_clean = common_export_rel[5:] if common_export_rel.startswith("data/") else common_export_rel
    ssot_rel_clean = ssot_snapshot_rel[5:] if ssot_snapshot_rel.startswith("data/") else ssot_snapshot_rel
    if (data_base / common_rel_clean).resolve() != expected_common_dir:
        raise ValueError(f"[BUILDER-ARCH-01] Pin common_export_rel '{common_export_rel}' does not match '{expected_common_dir.as_posix()}'.")
    if (data_base / ssot_rel_clean).resolve() != expected_ssot_dir:
        raise ValueError(f"[BUILDER-ARCH-01] Pin ssot_snapshot_rel '{ssot_snapshot_rel}' does not match '{expected_ssot_dir.as_posix()}'.")

    exports_path = pin_dir / exports_symlink
    if not exports_path.exists():
        raise FileNotFoundError(f"[BUILDER-ARCH-01] Locked exports pin does not exist: '{exports_path.as_posix()}'.")
    run_dir = exports_path.resolve()
    if any(LATEST_RE.search(part) for part in run_dir.parts):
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


def validate_catalog_routing_csv(common_dir: Path, catalog: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """Cross-check public_datasets and public_samples route_id entries against commercial_portal_routing_cfg.csv."""
    rows = _read_csv_rows(common_dir / "catalog" / "commercial_portal_routing_cfg.csv", "Missing commercial portal routing CSV")
    all_routes: Dict[str, Dict[str, str]] = {r["route_id"]: r for r in rows if r.get("route_id")}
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
            row.get("target_portal") != "datarade" or row.get("enabled", "").lower() != "true"
            or row.get("exposure_mode") != expected_mode
            or row.get("territory_slug") != str(entry["territory_slug"]).strip()
            or row.get("sku_id") != str(entry["sku_id"]).strip()
        ):
            raise ValueError(f"[BUILDER-SITE-02] Route contract violation for '{rid}' (expected datarade/true/{expected_mode}).")
        routing_index[rid] = row
    return routing_index


def validate_gtfs_operators_count(common_dir: Path, common_manifest: Dict[str, Any]) -> int:
    """Count active GTFS operators from gtfs_sources_cfg.csv and verify exact parity with common_manifest.json."""
    rows = _read_csv_rows(common_dir / "catalog" / "gtfs_sources_cfg.csv", "Missing GTFS sources CSV")
    gtfs_count = sum(1 for r in rows if r.get("enabled", "").lower() == "true")
    cat_summary = common_manifest.get("catalog_summary")
    mf_gtfs = cat_summary.get("gtfs_operators_count") if isinstance(cat_summary, dict) else None
    if isinstance(mf_gtfs, bool) or not isinstance(mf_gtfs, int) or gtfs_count <= 0 or gtfs_count != mf_gtfs:
        raise ValueError(f"[BUILDER-ARCH-01] GTFS active operators count mismatch: csv={gtfs_count}, manifest={mf_gtfs}.")
    return gtfs_count
