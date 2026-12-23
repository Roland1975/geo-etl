# tools/mixins/export_common_release/mixin_common_release_writer.py

import hashlib, json, os, re, shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from tools.mixins.export_common_release import COMMON_MANIFEST_FILENAME, COMMON_SCHEMA_VERSION, RELEASE_SEAL_KEYS
from tools.mixins.publish_ssot import SSOT_MANIFEST_FILENAME
from tools.publish_ssot import PublishSsotTool

_GIT_BUILD_ID_RE = re.compile(r"^(?:\[[a-z0-9_-]+\]\s+)?(?:\[)?(b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?)(?:\])?(?:\s+\[[a-z0-9_-]+\])?(?::|\s|$)")


class CommonReleaseWriterMixin:
    """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Git/SSOT resolution, atomic common bundle write, and release.json sealing."""

    def resolve_git_and_build_state(self: Any, build_id: Optional[str], dry_run: bool, allow_dirty: bool) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] Enforces clean Git tree (unless dry_run/allow_dirty) and resolves build_id."""
        if not self.root_dir.is_dir():
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Root directory does not exist: '{self.root_dir.as_posix()}'.")
        try:
            porcelain = PublishSsotTool._run_git(self.root_dir, ["status", "--porcelain"]).strip()
            raw_commit = PublishSsotTool._run_git(self.root_dir, ["rev-parse", "HEAD"])
            raw_branch = PublishSsotTool._run_git(self.root_dir, ["rev-parse", "--abbrev-ref", "HEAD"])
            head_subject = PublishSsotTool._run_git(self.root_dir, ["log", "-1", "--format=%s"]).strip()
        except RuntimeError as exc:
            raise RuntimeError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Git provenance resolution failed: {exc}") from exc

        is_dirty = bool(porcelain)
        if is_dirty and not dry_run and not allow_dirty:
            raise RuntimeError(
                f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to export common release from dirty Git working tree in '{self.root_dir.as_posix()}' (commit first or use --dry-run / --allow-dirty)."
            )
        try:
            git_commit = PublishSsotTool._validate_token("git_commit", raw_commit)
            git_branch = PublishSsotTool._validate_token("git_branch", raw_branch)
            env_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
            m_git = _GIT_BUILD_ID_RE.match(head_subject)
            raw_bid = build_id.strip() if (build_id is not None and build_id.strip()) else (m_git.group(1) if m_git else env_bid)
            resolved_bid = PublishSsotTool._validate_token("build_id", raw_bid, forbid_path_chars=True)
        except ValueError as exc:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] {exc}") from exc
        return {
            "build_id": resolved_bid, "git_commit": git_commit, "git_commit_short": git_commit[:8],
            "git_branch": git_branch, "git_dirty": is_dirty,
        }

    def ensure_ssot_snapshot(
        self: Any, build_id: str, git_commit: str, is_dirty: bool, data_dir: Path, dry_run: bool, allow_dirty: bool,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] Ensures data/ssot/{build_id}/ (full) or computes in-memory digest on dry_run/dirty."""
        ssot_out = Path(data_dir) / "ssot"
        snap_dir, snapshot_rel = ssot_out / build_id, f"ssot/{build_id}"
        snap_manifest, pub_tool = snap_dir / SSOT_MANIFEST_FILENAME, PublishSsotTool(root_dir=self.root_dir)

        if not dry_run and not is_dirty:
            res = pub_tool.publish(build_id=build_id, scope="full", output_dir=ssot_out, dry_run=False)
            m = res["manifest"]
            return {
                "status": res["status"], "build_id": str(m["build_id"]), "snapshot_rel": snapshot_rel,
                "target_dir": str(res["target_dir"]), "bundle_sha256": str(m["bundle_sha256"]),
                "source_scope": str(m["source_scope"]), "file_count": int(m["file_count"]),
            }

        if snap_dir.exists():
            try:
                existing = json.loads(snap_manifest.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing SSOT snapshot '{snap_dir.as_posix()}' has missing/unreadable {SSOT_MANIFEST_FILENAME}: {exc}") from exc
            req_keys = ("build_id", "git_commit", "bundle_sha256", "source_scope", "file_count")
            if not isinstance(existing, dict) or any(k not in existing for k in req_keys):
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing SSOT snapshot '{snap_dir.as_posix()}' has invalid {SSOT_MANIFEST_FILENAME} schema.")
            if str(existing["build_id"]).strip() != build_id or str(existing["source_scope"]).strip() != "full":
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing SSOT snapshot '{snap_dir.as_posix()}' mismatches build_id='{build_id}' or scope='full'.")
            if not is_dirty and str(existing["git_commit"]).strip() != git_commit:
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing SSOT snapshot '{snap_dir.as_posix()}' git_commit mismatch.")
            return {
                "status": "already_published", "build_id": build_id, "snapshot_rel": snapshot_rel,
                "target_dir": snap_dir.as_posix(), "bundle_sha256": str(existing["bundle_sha256"]),
                "source_scope": "full", "file_count": int(existing["file_count"]),
            }

        digests = [(rp, self.sha256_file(ap)) for rp, ap, _sc in pub_tool.collect_ssot_files(scope="full")]
        bundle_sha256 = hashlib.sha256("\n".join(f"{rp}:{sh}" for rp, sh in digests).encode("utf-8")).hexdigest()
        return {
            "status": "dry_run" if dry_run else ("in_memory_dirty" if allow_dirty else "dry_run"),
            "build_id": build_id, "snapshot_rel": snapshot_rel, "target_dir": snap_dir.as_posix(),
            "bundle_sha256": bundle_sha256, "source_scope": "full", "file_count": len(digests),
        }

    def materialize_common_bundle_atomic(
        self: Any, data_dir: Path, release_id: str, build_id: str,
        collected: Dict[str, Path], manifest: Dict[str, Any], dry_run: bool,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomically materializes immutable data/common/{release_id}_{build_id}/ (idempotent if identical)."""
        common_root, bundle_name = Path(data_dir) / "common", f"{release_id}_{build_id}"
        target_dir, common_rel = common_root / bundle_name, f"common/{bundle_name}"

        if target_dir.exists() or target_dir.is_symlink():
            if target_dir.is_symlink() or not target_dir.is_dir():
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing common bundle path is not a directory: '{target_dir.as_posix()}'.")
            try:
                existing = json.loads((target_dir / COMMON_MANIFEST_FILENAME).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing common bundle '{target_dir.as_posix()}' has missing/unreadable {COMMON_MANIFEST_FILENAME}: {exc}") from exc
            req = ("schema_version", "release_id", "build_id", "bundle_sha256", "ssot_ref", "files")
            if not isinstance(existing, dict) or any(k not in existing for k in req) or not isinstance(existing["ssot_ref"], dict) or not isinstance(existing["files"], list):
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing common bundle '{target_dir.as_posix()}' has corrupted {COMMON_MANIFEST_FILENAME}.")
            same_meta = (
                existing["schema_version"] == COMMON_SCHEMA_VERSION and existing["release_id"] == release_id
                and existing["build_id"] == build_id and existing["bundle_sha256"] == manifest["bundle_sha256"]
                and existing["ssot_ref"].get("bundle_sha256") == manifest["ssot_ref"]["bundle_sha256"]
            )
            if not same_meta:
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to overwrite immutable common bundle '{target_dir.as_posix()}' (manifest divergence).")
            for f_ent in existing["files"]:
                fp = target_dir / str(f_ent["path"])
                if not fp.is_file() or fp.is_symlink() or self.sha256_file(fp) != str(f_ent["sha256"]):
                    raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing common bundle '{target_dir.as_posix()}' payload corrupted at '{f_ent['path']}'.")
            expected_rels = {str(f_ent["path"]) for f_ent in existing["files"]} | {COMMON_MANIFEST_FILENAME}
            actual_rels = {p.relative_to(target_dir).as_posix() for p in target_dir.rglob("*") if p.is_file() or p.is_symlink()}
            if actual_rels != expected_rels:
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Existing common bundle '{target_dir.as_posix()}' contains unexpected/missing files: extra={sorted(actual_rels - expected_rels)}, missing={sorted(expected_rels - actual_rels)}.")
            return {
                "status": "already_exported", "common_export_rel": common_rel, "target_dir": target_dir.as_posix(),
                "bundle_sha256": str(existing["bundle_sha256"]), "manifest": existing,
            }

        if dry_run:
            return {
                "status": "dry_run", "common_export_rel": common_rel, "target_dir": target_dir.as_posix(),
                "bundle_sha256": str(manifest["bundle_sha256"]), "manifest": manifest,
            }

        common_root.mkdir(parents=True, exist_ok=True)
        tmp_dir = common_root / f".{bundle_name}.tmp.{os.getpid()}"
        shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            tmp_dir.mkdir(parents=True, exist_ok=False)
            for rel_p, src_p in sorted(collected.items()):
                dst = tmp_dir / rel_p
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_p.resolve(), dst)
            self.atomic_write_json(tmp_dir / COMMON_MANIFEST_FILENAME, manifest, rule_tag="[TOOL-DEVEX-14]")
            os.replace(tmp_dir, target_dir)
        except Exception as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise RuntimeError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomic common bundle write failed for '{target_dir.as_posix()}': {exc}") from exc
        return {
            "status": "exported", "common_export_rel": common_rel, "target_dir": target_dir.as_posix(),
            "bundle_sha256": str(manifest["bundle_sha256"]), "manifest": manifest,
        }

    def seal_release_manifest_atomic(
        self: Any, manifest_path: Path, release_doc: Dict[str, Any], seal_fields: Dict[str, str], dry_run: bool,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomically seals release.json with the 5 additive keys (idempotent if identical, Fail-Fast on divergence)."""
        if set(seal_fields.keys()) != set(RELEASE_SEAL_KEYS) or any(not str(v).strip() for v in seal_fields.values()):
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid release seal_fields (expected non-empty values for {list(RELEASE_SEAL_KEYS)}).")
        present: List[str] = [k for k in RELEASE_SEAL_KEYS if k in release_doc]
        if present:
            if len(present) != len(RELEASE_SEAL_KEYS):
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Partial seal keys detected in '{manifest_path.as_posix()}': present={present}, expected={list(RELEASE_SEAL_KEYS)}.")
            diffs = {k: (release_doc[k], seal_fields[k]) for k in RELEASE_SEAL_KEYS if release_doc[k] != seal_fields[k]}
            if diffs:
                raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to overwrite diverging release.json seal in '{manifest_path.as_posix()}': {diffs}.")
            return {"status": "already_sealed", "manifest_path": manifest_path.as_posix(), "seal_fields": dict(seal_fields)}
        if dry_run:
            return {"status": "dry_run", "manifest_path": manifest_path.as_posix(), "seal_fields": dict(seal_fields)}
        sealed_doc: Dict[str, Any] = dict(release_doc)
        sealed_doc.update(seal_fields)
        self.atomic_write_json(manifest_path, sealed_doc, rule_tag="[TOOL-DEVEX-14]")
        return {"status": "sealed", "manifest_path": manifest_path.as_posix(), "seal_fields": dict(seal_fields)}
