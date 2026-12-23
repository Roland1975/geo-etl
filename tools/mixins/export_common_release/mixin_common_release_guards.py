# tools/mixins/export_common_release/mixin_common_release_guards.py

import csv, hashlib, json, os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.utils.dag.pin_resolver import PATCH_RELEASE_ID_RE, PIN_DAG_KEYS, RELEASE_ID_RE, RELEASE_MANIFEST_FILENAME, RELEASE_SCHEMA_VERSION
from tools.base_tool import now_brussels
from tools.mixins.export_common_release import COMMON_CATALOG_CSVS, COMMON_EXPORTS_META_FILES, COMMON_LEGAL_FILES, COMMON_SCHEMA_VERSION, FORBIDDEN_COMMON_EXTS
from tools.mixins.manage_pins import ORIGIN_TO_PATCH_MODE, PATCH_CASCADE_OWN_DAGS, PATCH_ORIGIN_DAGS, PinReleaseGuardMixin


class CommonReleaseGuardsMixin:
    """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Fail-Fast RELEASE guards, Option A collector, and common manifest builder."""

    def validate_release_pin_and_targets(self: Any, release_id: str, data_dir: Path) -> Tuple[str, Path, Path, Dict[str, Any], Dict[str, Path]]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Validates official RELEASE pin, confined symlinks, Stage 40 certification, and inter-DAG coherence."""
        clean_id = str(release_id).strip()
        if not clean_id or not RELEASE_ID_RE.match(clean_id):
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid official RELEASE id {release_id!r} (expected ^v\\d+\\.\\d{{2}}(?:\\.\\d{{2}})?$; BETA/TEST_ONLY rejected).")
        data_root, rel_dir = Path(data_dir).resolve(), Path(data_dir) / "pins" / clean_id
        if rel_dir.is_symlink() or not rel_dir.is_dir():
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Official RELEASE pin directory not found: '{rel_dir.as_posix()}'.")
        manifest_path = rel_dir / RELEASE_MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing release manifest: '{manifest_path.as_posix()}'.")
        try:
            release_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unreadable release manifest '{manifest_path.as_posix()}': {exc}") from exc
        if not isinstance(release_doc, dict):
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Release manifest must be a JSON object: '{manifest_path.as_posix()}'.")
        if str(release_doc.get("schema_version") or "").strip() != RELEASE_SCHEMA_VERSION:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unsupported release manifest schema_version={release_doc.get('schema_version')!r} (expected '{RELEASE_SCHEMA_VERSION}').")
        status = str(release_doc.get("status") or "").strip().upper()
        if status != "RELEASE":
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing non-RELEASE pin '{clean_id}' with status={status!r} (BETA/TEST_ONLY forbidden).")
        doc_rid = str(release_doc.get("release_id") or "").strip()
        if doc_rid != clean_id:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Release manifest release_id mismatch: '{doc_rid}' != '{clean_id}'.")
        is_patch, promo, raw_origin = bool(PATCH_RELEASE_ID_RE.match(clean_id)), str(release_doc.get("promotion_mode") or "").strip().upper(), str(release_doc.get("origin_dag") or "").strip().lower()
        if is_patch and promo not in PATCH_CASCADE_OWN_DAGS:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' requires PATCH_* promotion_mode (got {promo!r}).")
        if is_patch and raw_origin and (raw_origin not in PATCH_ORIGIN_DAGS or ORIGIN_TO_PATCH_MODE[raw_origin] != promo):
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' origin_dag={raw_origin!r} conflicts with promotion_mode={promo!r}.")
        if not is_patch and (promo in PATCH_CASCADE_OWN_DAGS or raw_origin):
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Non-patch RELEASE '{clean_id}' forbids PATCH_* promotion_mode={promo!r} or origin_dag={raw_origin!r}.")

        resolved_targets: Dict[str, Path] = {}
        for dk in PIN_DAG_KEYS:
            lk = rel_dir / dk
            if not lk.is_symlink():
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing or non-symlink DAG pointer '{clean_id}/{dk}' at '{lk.as_posix()}'.")
            raw_target = os.readlink(lk)
            if Path(raw_target).is_absolute():
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Absolute symlink forbidden for '{clean_id}/{dk}' -> '{raw_target}'.")
            resolved = lk.resolve()
            if not resolved.is_relative_to(data_root) or resolved == data_root:
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Symlink '{clean_id}/{dk}' escapes data_dir confinement: '{resolved.as_posix()}'.")
            if not resolved.exists():
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Broken symlink '{clean_id}/{dk}' -> '{raw_target}'.")
            resolved_targets[dk] = resolved

        PinReleaseGuardMixin.validate_exports_certification_and_coherence(resolved_targets)
        return clean_id, rel_dir, manifest_path, release_doc, resolved_targets

    def collect_option_a_sources(self: Any, release_id: str, exports_dir: Path, root_dir: Path) -> Tuple[Path, Dict[str, Path]]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Collects the 14 Option A payload files (4 catalog CSV, 7 exports_meta, 3 legal; 0 .py, 0 .parquet)."""
        exp_path, repo_path = Path(exports_dir), Path(root_dir)
        exact_rel = exp_path / f"release_{release_id}"
        if exact_rel.is_dir():
            release_dir = exact_rel
        else:
            rel_cands = [p for p in sorted(exp_path.glob("release_*")) if p.is_dir()]
            if len(rel_cands) != 1:
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Expected exactly 1 release_* directory under '{exp_path.as_posix()}', found {len(rel_cands)}.")
            release_dir = rel_cands[0]

        collected: Dict[str, Path] = {}
        for csv_name in COMMON_CATALOG_CSVS:
            cap_csv, cfg_csv = exp_path / "csv" / csv_name, repo_path / "config/csv" / csv_name
            src_csv = cap_csv if cap_csv.is_file() else (cfg_csv if cfg_csv.is_file() else None)
            if src_csv is None:
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing Option A catalog CSV '{csv_name}' in '{cap_csv.parent.as_posix()}' and '{cfg_csv.parent.as_posix()}'.")
            collected[f"catalog/{csv_name}"] = src_csv

        for dest_name, rel_src in COMMON_EXPORTS_META_FILES:
            if dest_name == "MASTER_CATALOG_AND_PRICING_MATRIX.md":
                root_doc, fb_doc = exp_path / dest_name, release_dir / rel_src
                src_meta = root_doc if root_doc.is_file() else (fb_doc if fb_doc.is_file() else None)
            else:
                cand_meta = release_dir / rel_src
                src_meta = cand_meta if cand_meta.is_file() else None
            if src_meta is None:
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing Option A exports_meta file '{dest_name}' under '{release_dir.as_posix()}'.")
            collected[f"exports_meta/{dest_name}"] = src_meta

        for legal_name in COMMON_LEGAL_FILES:
            src_legal = release_dir / "datarade/legal" / legal_name
            if not src_legal.is_file():
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing Option A legal file '{legal_name}': '{src_legal.as_posix()}'.")
            collected[f"legal/{legal_name}"] = src_legal

        expected_count = len(COMMON_CATALOG_CSVS) + len(COMMON_EXPORTS_META_FILES) + len(COMMON_LEGAL_FILES)
        if len(collected) != expected_count:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Option A payload count mismatch: got {len(collected)}, expected {expected_count}.")
        for dst_rel, src_p in collected.items():
            if Path(dst_rel).suffix.lower() in FORBIDDEN_COMMON_EXTS or src_p.suffix.lower() in FORBIDDEN_COMMON_EXTS:
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Forbidden Option A file extension for '{dst_rel}' -> '{src_p.as_posix()}'.")
        return release_dir, dict(sorted(collected.items()))

    def compute_catalog_and_exports_summary(self: Any, collected: Dict[str, Path], exports_dir: Path) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Computes dynamic CSV catalog counts (0 hardcoded constants) and parses exports/Stage 40 manifests."""
        csv_rows_map: Dict[str, List[Dict[str, str]]] = {}
        for csv_name, req_cols in (
            ("commercial_territories_cfg.csv", ("territory_slug", "enabled")),
            ("commercial_portal_routing_cfg.csv", ("route_id", "enabled")),
            ("commercial_columns_cfg.csv", ("col_name",)),
            ("gtfs_sources_cfg.csv", ("operator_name", "enabled")),
        ):
            csv_path = collected[f"catalog/{csv_name}"]
            data_lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            reader = csv.DictReader(data_lines)
            if not reader.fieldnames or not set(req_cols).issubset(set(reader.fieldnames)):
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing required CSV columns {list(req_cols)} in '{csv_path.as_posix()}'.")
            csv_rows_map[csv_name] = list(reader)

        ter_rows = csv_rows_map["commercial_territories_cfg.csv"]
        rt_rows = csv_rows_map["commercial_portal_routing_cfg.csv"]
        col_rows = csv_rows_map["commercial_columns_cfg.csv"]
        gtfs_rows = csv_rows_map["gtfs_sources_cfg.csv"]
        territories_enabled = sum(1 for item in ter_rows if item["enabled"].strip().lower() == "true")
        routes_active = sum(1 for item in rt_rows if item["enabled"].strip().lower() == "true")
        routes_reserve = sum(1 for item in rt_rows if item["enabled"].strip().lower() == "false")
        gtfs_enabled = sum(1 for item in gtfs_rows if item["enabled"].strip().lower() == "true")
        if gtfs_enabled <= 0:
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Dynamic gtfs_operators_count resolved to 0 enabled operators in gtfs_sources_cfg.csv.")

        try:
            rm_doc = json.loads(collected["exports_meta/release_manifest.json"].read_text(encoding="utf-8"))
            s3_doc = json.loads(collected["exports_meta/s3_upload_manifest.json"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unreadable Datarade manifest JSON: {exc}") from exc
        if not isinstance(rm_doc, dict) or not isinstance(s3_doc, dict):
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Datarade release_manifest.json and s3_upload_manifest.json must be JSON objects.")

        crs, s3_bucket_uri, s3_region = str(rm_doc.get("crs") or "").strip(), str(s3_doc.get("s3_bucket_uri") or "").strip(), str(s3_doc.get("s3_region") or "").strip()
        if not crs or not s3_bucket_uri or not s3_region:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing required Datarade manifest fields (crs={crs!r}, s3_bucket_uri={s3_bucket_uri!r}, s3_region={s3_region!r}).")
        if crs != "OGC:CRS84":
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unsupported Datarade CRS {crs!r} (expected strict 'OGC:CRS84').")

        s40_cands = [p for p in sorted(Path(exports_dir).glob("*_exp_validate_sandbox_and_publish")) if p.is_dir()]
        if not s40_cands:
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing exp_validate_sandbox_and_publish directory under '{Path(exports_dir).as_posix()}'.")
        s40_json = s40_cands[0] / "sandbox_validation_report.json"
        try:
            s40_doc = json.loads(s40_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unreadable Stage 40 report '{s40_json.as_posix()}': {exc}") from exc
        if not isinstance(s40_doc, dict):
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Stage 40 report must be a JSON object: '{s40_json.as_posix()}'.")

        routed_ter = [str(x) for x in (rm_doc.get("routed_territories") or [])] if isinstance(rm_doc.get("routed_territories"), list) else []
        sample_ter = [str(x) for x in (rm_doc.get("sample_territories") or [])] if isinstance(rm_doc.get("sample_territories"), list) else []
        raw_ec = s40_doc.get("exit_code")
        exit_code = int(raw_ec) if (raw_ec is not None and not isinstance(raw_ec, bool)) else -1
        return {
            "crs": crs, "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region,
            "catalog_summary": {"territories_total": len(ter_rows), "territories_enabled": territories_enabled, "portal_routes_total": len(rt_rows), "portal_routes_active": routes_active, "portal_routes_reserve": routes_reserve, "commercial_columns_count": len(col_rows), "gtfs_operators_total": len(gtfs_rows), "gtfs_operators_count": gtfs_enabled},
            "exports_summary": {"deliverable_files_count": int(rm_doc.get("deliverable_files_count") or 0), "qa_companion_txt_count": int(rm_doc.get("qa_companion_txt_count") or 0), "routed_territories": routed_ter, "routed_territories_count": len(routed_ter), "sample_territories": sample_ter, "sample_territories_count": len(sample_ter)},
            "certification": {"stage_dir": s40_cands[0].name, "status": str(s40_doc.get("status") or "").strip().upper(), "global_status": str(s40_doc.get("global_status") or s40_doc.get("status") or "").strip().upper(), "exit_code": exit_code, "spec_id": str(s40_doc.get("spec_id") or "REG-EXP-04").strip(), "release_mode": "CERTIFIED_COMMERCIAL", "baseline_toi": "benelux_fr_de"},
        }

    def build_common_manifest(
        self: Any, release_id: str, build_id: str, git_state: Dict[str, Any],
        release_doc: Dict[str, Any], ssot_info: Dict[str, Any],
        collected: Dict[str, Path], summary: Dict[str, Any],
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [TOOL-DEVEX-17] Builds deterministic common_release_v1 manifest with per-file SHA-256 and bundle_sha256."""
        files_meta: List[Dict[str, Any]] = [
            {"path": rel_p, "sha256": self.sha256_file(src_p), "size_bytes": int(src_p.stat().st_size)}
            for rel_p, src_p in sorted(collected.items())
        ]
        bundle_sha256 = hashlib.sha256("\n".join(f"{item['path']}:{item['sha256']}" for item in files_meta).encode("utf-8")).hexdigest()
        exp_ptr = release_doc["exports"] if isinstance(release_doc.get("exports"), dict) else {}
        iso_ptr = release_doc["iso"] if isinstance(release_doc.get("iso"), dict) else {}
        return {
            "schema_version": COMMON_SCHEMA_VERSION, "release_id": release_id, "build_id": build_id,
            "git_commit": git_state["git_commit"], "git_commit_short": git_state["git_commit_short"],
            "git_branch": git_state["git_branch"], "git_dirty": bool(git_state["git_dirty"]),
            "promotion_mode": release_doc.get("promotion_mode"),
            "origin_dag": str(release_doc.get("origin_dag") or "").strip().lower() or None, "change_reason": str(release_doc.get("change_reason") or "").strip() or None,
            "exported_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "exported_at_brussels": now_brussels().isoformat(timespec="seconds"),
            "file_count": len(files_meta), "total_bytes": sum(int(item["size_bytes"]) for item in files_meta),
            "bundle_sha256": bundle_sha256, "crs": summary["crs"], "s3_bucket_uri": summary["s3_bucket_uri"], "s3_region": summary["s3_region"],
            "pins_ref": {
                "release_id": release_id, "pin_dir_rel": f"pins/{release_id}", "release_manifest_rel": f"pins/{release_id}/{RELEASE_MANIFEST_FILENAME}",
                "producer_build_id": release_doc.get("build_id"), "producer_git_commit": release_doc.get("git_commit"),
                "parent": release_doc.get("parent"), "exports_source_run_id": exp_ptr.get("source_run_id"), "iso_source_run_id": iso_ptr.get("source_run_id"),
                "own": [str(x) for x in release_doc["own"]] if isinstance(release_doc.get("own"), list) else [],
                "inherited": {str(k): str(v) for k, v in release_doc["inherited"].items()} if isinstance(release_doc.get("inherited"), dict) else {},
            },
            "ssot_ref": {
                "build_id": ssot_info["build_id"], "snapshot_rel": ssot_info["snapshot_rel"], "bundle_sha256": ssot_info["bundle_sha256"],
                "source_scope": ssot_info["source_scope"], "file_count": int(ssot_info["file_count"]), "status": ssot_info["status"],
            },
            "certification": summary["certification"], "catalog_summary": summary["catalog_summary"],
            "exports_summary": summary["exports_summary"], "files": files_meta,
        }
