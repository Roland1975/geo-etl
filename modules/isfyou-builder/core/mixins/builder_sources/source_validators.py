# core/mixins/builder_sources/source_validators.py
"""[BUILDER-ARCH-01] [BUILDER-SITE-02] Pure Fail-Fast validators for the sealed :ro upstream triangle."""

import csv
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

LATEST_RE = re.compile(r"(?:^|[/\\._-])latest(?:$|[/\\._-])", re.IGNORECASE)
RELEASE_ID_RE = re.compile(r"^v\d+\.\d{1,2}(?:\.\d{2})?$")
ADDITIVE_PIN_FIELDS: Tuple[str, ...] = ("origin_dag", "change_reason", "promotion_mode")


def _load_json_object(path: Path, label: str, missing_label: str) -> Dict[str, Any]:
    """Load and verify a JSON object file Fail-Fast."""
    if not path.is_file():
        raise FileNotFoundError(f"[BUILDER-ARCH-01] {missing_label}: '{path.as_posix()}'.")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"[BUILDER-ARCH-01] Invalid JSON in {label} '{path.as_posix()}': {exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"[BUILDER-ARCH-01] {label} '{path.as_posix()}' must be a JSON object.")
    return doc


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
    pins_root = resolve_path(values["pins_root_dir"])
    common_root = resolve_path(values["common_root_dir"])
    ssot_root = resolve_path(values["ssot_root_dir"])
    pin_dir = pins_root / release_id
    return {
        "release_id": release_id, "build_id": build_id, "pins_root": pins_root,
        "common_root": common_root, "ssot_root": ssot_root, "pin_dir": pin_dir,
        "release_pin_path": pin_dir / "release.json",
        "common_dir": (common_root / f"{release_id}_{build_id}").resolve(),
        "ssot_dir": (ssot_root / build_id).resolve(),
    }


def load_and_validate_release_pin(src_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Load and validate release.json (release_pin_v1, status=RELEASE, release_id, ssot_build_id)."""
    release_id, build_id = str(src_cfg["release_id"]), str(src_cfg["build_id"])
    pin_doc = _load_json_object(src_cfg["release_pin_path"], "release pin", "Locked release pin manifest does not exist")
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
    if LATEST_RE.search(run_dir.name):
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


def validate_additive_pin_metadata(pin_doc: Dict[str, Any], common_mf: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """Verify Fail-Fast parity of optional additive pin metadata with legacy None/None compatibility."""
    additive_meta: Dict[str, Optional[str]] = {}
    for field in ADDITIVE_PIN_FIELDS:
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
    return additive_meta


def validate_common_bundle_manifest(
    src_cfg: Dict[str, Any],
    pin_doc: Dict[str, Any],
    sha256_file: Callable[[Path], str],
) -> Tuple[Dict[str, Any], Dict[str, Optional[str]], int, str, str]:
    """Verify common_manifest.json schema, Stage 40 certification, 14-file SHA-256, and ssot_ref."""
    release_id, build_id, common_dir = str(src_cfg["release_id"]), str(src_cfg["build_id"]), src_cfg["common_dir"]
    pin_common_sha = str(pin_doc.get("common_bundle_sha256", "")).strip()
    pin_ssot_sha = str(pin_doc.get("ssot_bundle_sha256", "")).strip()
    if not pin_common_sha or not pin_ssot_sha:
        raise ValueError("[BUILDER-ARCH-01] Release pin missing non-empty common/ssot bundle SHA-256 digests.")

    common_mf = _load_json_object(common_dir / "common_manifest.json", "common manifest", "Missing common bundle manifest")
    if (
        str(common_mf.get("schema_version", "")).strip() != "common_release_v1"
        or str(common_mf.get("release_id", "")).strip() != release_id
        or str(common_mf.get("build_id", "")).strip() != build_id
    ):
        raise ValueError("[BUILDER-ARCH-01] Common manifest schema_version/release_id/build_id mismatch.")
    pins_ref = common_mf.get("pins_ref")
    if not isinstance(pins_ref, dict) or str(pins_ref.get("release_id", "")).strip() != release_id:
        raise ValueError("[BUILDER-ARCH-01] Common manifest pins_ref.release_id mismatch.")

    additive_meta = validate_additive_pin_metadata(pin_doc, common_mf)
    cert = common_mf.get("certification")
    exit_code = cert.get("exit_code") if isinstance(cert, dict) else None
    if (
        not isinstance(cert, dict) or str(cert.get("status", "")).strip() != "PASS"
        or str(cert.get("global_status", "")).strip() != "PASS" or isinstance(exit_code, bool)
        or exit_code != 0 or str(cert.get("release_mode", "")).strip() != "CERTIFIED_COMMERCIAL"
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
        if sha256_file(target) != exp_sha:
            raise ValueError(f"[BUILDER-ARCH-01] SHA-256 mismatch for common bundle file '{rel_path}'.")
        digest_pairs.append((rel_path, exp_sha))

    agg_payload = "\n".join(f"{p}:{h}" for p, h in sorted(digest_pairs, key=lambda x: x[0]))
    if hashlib.sha256(agg_payload.encode("utf-8")).hexdigest() != common_bundle_sha:
        raise ValueError("[BUILDER-ARCH-01] Common manifest aggregated bundle_sha256 digest mismatch.")
    ssot_ref = common_mf.get("ssot_ref")
    ssot_ref_sha = str(ssot_ref.get("bundle_sha256", "")).strip() if isinstance(ssot_ref, dict) else ""
    if not isinstance(ssot_ref, dict) or str(ssot_ref.get("build_id", "")).strip() != build_id or ssot_ref_sha != pin_ssot_sha:
        raise ValueError("[BUILDER-ARCH-01] Common manifest ssot_ref mismatch with release.json/build_id.")
    return common_mf, additive_meta, len(digest_pairs), common_bundle_sha, pin_ssot_sha


def validate_ssot_manifest(
    src_cfg: Dict[str, Any],
    pin_doc: Dict[str, Any],
    common_mf: Dict[str, Any],
    additive_meta: Dict[str, Optional[str]],
    common_files_verified: int,
    common_bundle_sha: str,
    pin_ssot_sha: str,
    required: bool,
) -> Dict[str, Any]:
    """Verify ssot_manifest.json build_id and 3-way bundle_sha256 parity with graceful optional mode."""
    release_id, build_id, snapshot_dir = str(src_cfg["release_id"]), str(src_cfg["build_id"]), src_cfg["ssot_dir"]
    ssot_mf_path = snapshot_dir / "ssot_manifest.json"
    if not ssot_mf_path.is_file() and not required:
        return {
            "available": False, "required": False, "build_id": build_id, "release_id": release_id,
            "snapshot_dir": snapshot_dir.as_posix(), "manifest": {}, "release_pin": pin_doc,
            "common_manifest": common_mf, "common_files_verified": common_files_verified,
            "common_bundle_sha256": common_bundle_sha, "ssot_bundle_sha256": pin_ssot_sha, **additive_meta,
        }
    ssot_mf = _load_json_object(ssot_mf_path, "SSOT manifest", "Required geo-etl SSOT snapshot missing")
    manifest_bid = str(ssot_mf.get("build_id", "")).strip()
    if manifest_bid != build_id:
        raise ValueError(f"[BUILDER-ARCH-01] SSOT build_id mismatch: expected '{build_id}', got '{manifest_bid}'.")
    ssot_ref = common_mf.get("ssot_ref")
    ssot_ref_sha = str(ssot_ref.get("bundle_sha256", "")).strip() if isinstance(ssot_ref, dict) else ""
    ssot_bundle_sha = str(ssot_mf.get("bundle_sha256", "")).strip()
    if not ssot_bundle_sha or ssot_bundle_sha != ssot_ref_sha or ssot_bundle_sha != pin_ssot_sha:
        raise ValueError("[BUILDER-ARCH-01] 3-way SSOT bundle_sha256 parity mismatch.")
    return {
        "available": True, "required": required, "build_id": build_id, "release_id": release_id,
        "snapshot_dir": snapshot_dir.as_posix(), "manifest": ssot_mf, "release_pin": pin_doc,
        "common_manifest": common_mf, "common_files_verified": common_files_verified,
        "common_bundle_sha256": common_bundle_sha, "ssot_bundle_sha256": ssot_bundle_sha, **additive_meta,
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
