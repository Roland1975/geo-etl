# core/mixins/builder_sources/manifest_validators.py
"""[BUILDER-ARCH-01] Pure Fail-Fast manifest and SHA-256 validators for the sealed :ro upstream triangle."""

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ADDITIVE_PIN_FIELDS: Tuple[str, ...] = ("origin_dag", "change_reason", "promotion_mode")


def load_json_object(path: Path, label: str, missing_label: str) -> Dict[str, Any]:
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

    common_mf = load_json_object(common_dir / "common_manifest.json", "common manifest", "Missing common bundle manifest")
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
    ssot_mf = load_json_object(ssot_mf_path, "SSOT manifest", "Required geo-etl SSOT snapshot missing")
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
