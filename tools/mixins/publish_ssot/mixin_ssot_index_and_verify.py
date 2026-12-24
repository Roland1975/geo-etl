# tools/mixins/publish_ssot/mixin_ssot_index_and_verify.py

from datetime import datetime, timezone
import hashlib, json, os
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple
from tools.base_tool import format_ascii_table

SSOT_INDEX_FILENAME = "INDEX.md"
SSOT_MANIFEST_FILENAME = "ssot_manifest.json"
CONSUMER_PIN_SCHEMA_VERSION = "1.0"
REQUIRED_MANIFEST_KEYS: FrozenSet[str] = frozenset({
    "schema_version", "source_repo", "source_scope", "build_id", "lot_id", "batch_id",
    "git_commit", "git_commit_short", "git_branch", "git_dirty", "published_at_utc",
    "published_at_brussels", "file_count", "total_bytes", "bundle_sha256", "files",
})
REQUIRED_CONSUMER_PIN_KEYS: FrozenSet[str] = frozenset({
    "schema_version", "source_repo", "build_id", "source_scope",
    "bundle_sha256", "git_commit", "snapshot_rel_path", "pinned_at_utc",
})


class SsotIndexAndVerifyMixin:
    """[TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Lists, indexes, verifies, and pins immutable SSOT snapshots."""

    DEFAULT_LIST_LIMIT: int = 10

    def list_published_snapshots(
        self: Any, output_dir: Path, *, limit: Optional[int] = None, show_all: bool = False, rendered_out: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Lists published non-hidden, non-symlink SSOT snapshots sorted newest-first, with bounded text rendering."""
        if limit is not None and show_all:
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-27] --limit cannot be combined with --all.")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0):
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid --limit value {limit!r} (expected positive integer).")
        eff_dir = Path(output_dir)
        rows: List[Dict[str, Any]] = []
        if eff_dir.exists():
            if not eff_dir.is_dir():
                raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] SSOT output_dir is not a directory: '{eff_dir}'.")
            for entry in sorted(eff_dir.iterdir(), key=lambda p: p.name):
                if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                    continue
                mf_path = entry / SSOT_MANIFEST_FILENAME
                if not mf_path.is_file() or mf_path.is_symlink():
                    raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Missing or invalid {SSOT_MANIFEST_FILENAME} in '{entry}'.")
                try:
                    doc = json.loads(mf_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Corrupt {SSOT_MANIFEST_FILENAME} in '{entry}': {exc}") from exc
                if (
                    not isinstance(doc, dict) or set(doc.keys()) != REQUIRED_MANIFEST_KEYS or doc["schema_version"] != "1.0"
                    or not isinstance(doc["files"], list) or isinstance(doc["file_count"], bool)
                    or not isinstance(doc["file_count"], int) or isinstance(doc["total_bytes"], bool) or not isinstance(doc["total_bytes"], int)
                ):
                    raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Incomplete or invalid manifest schema in '{entry}'.")
                rows.append({
                    "build_id": str(doc["build_id"]), "lot_id": str(doc["lot_id"]), "source_scope": str(doc["source_scope"]),
                    "git_commit": str(doc["git_commit"]), "git_commit_short": str(doc["git_commit_short"]),
                    "file_count": int(doc["file_count"]), "total_bytes": int(doc["total_bytes"]),
                    "bundle_sha256": str(doc["bundle_sha256"]), "published_at_utc": str(doc["published_at_utc"]),
                    "snapshot_dir": entry.as_posix(),
                })
            rows.sort(key=lambda r: (r["published_at_utc"], r["build_id"]), reverse=True)
        if rendered_out is not None:
            if not rows:
                rendered_out.append(f"ℹ️ [SSOT LIST] 0 published snapshots under {eff_dir.as_posix()}")
            else:
                eff_limit = None if show_all else (self.DEFAULT_LIST_LIMIT if limit is None else limit)
                shown = rows if eff_limit is None else rows[:eff_limit]
                tbl: List[Tuple[str, ...]] = [(str(r["build_id"]), str(r["lot_id"]), str(r["source_scope"]), str(r["git_commit_short"]), str(r["file_count"]), str(r["total_bytes"]), str(r["bundle_sha256"])[:12], str(r["published_at_utc"])) for r in shown]
                out_txt = format_ascii_table(("Build ID", "Lot", "Scope", "Git", "Files", "Bytes", "Bundle SHA-256", "Published At"), tbl)
                if len(shown) < len(rows):
                    out_txt += f"\nℹ️ [SSOT LIST] Showing {len(shown)}/{len(rows)} latest snapshots (use --all / make ssot-publish list=1 all=1 for full list, or --limit N)."
                rendered_out.append(out_txt)
        return rows

    def rebuild_ssot_index(self: Any, output_dir: Path) -> Path:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Atomically rebuilds data/ssot/INDEX.md with zero mutable active symlink."""
        eff_dir = Path(output_dir)
        rows = self.list_published_snapshots(eff_dir)
        lines: List[str] = [
            "# Geo-ETL Versioned SSOT Index",
            "",
            "Immutable versioned SSOT snapshots published from `geo-etl` (`0` mutable `active` symlink; external consumers must pin an explicit snapshot via `.ssot-pin.json`).",
            "",
            "| Build ID | Lot | Scope | Git Commit | Files | Bytes | Bundle SHA-256 | Published At |",
            "| :--- | :--- | :--- | :--- | ---: | ---: | :--- | :--- |",
        ]
        for r in rows:
            lines.append(
                f"| {r['build_id']} | {r['lot_id']} | {r['source_scope']} | {r['git_commit_short']} | "
                f"{r['file_count']} | {r['total_bytes']} | `{r['bundle_sha256']}` | {r['published_at_utc']} |"
            )
        index_path = eff_dir / SSOT_INDEX_FILENAME
        self.atomic_write_text(index_path, "\n".join(lines) + "\n", rule_tag="[TOOL-DEVEX-17]")
        return index_path

    def verify_snapshot(
        self: Any, snapshot_dir: Path, expected_sha256: Optional[str] = None, pin_file: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Verifies manifest schema, file hashes, bundle_sha256, zero orphans/symlinks, and optional pin."""
        snap = Path(snapshot_dir)
        if not snap.exists() or snap.is_symlink() or not snap.is_dir():
            raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Snapshot directory missing or invalid: '{snap}'.")
        mf_path = snap / SSOT_MANIFEST_FILENAME
        if not mf_path.is_file() or mf_path.is_symlink():
            raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Missing or symlinked {SSOT_MANIFEST_FILENAME} in '{snap}'.")
        try:
            mf = json.loads(mf_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Corrupt {SSOT_MANIFEST_FILENAME} in '{snap}': {exc}") from exc
        if (
            not isinstance(mf, dict) or set(mf.keys()) != REQUIRED_MANIFEST_KEYS or mf["schema_version"] != "1.0"
            or not isinstance(mf["files"], list) or isinstance(mf["file_count"], bool) or not isinstance(mf["file_count"], int)
            or isinstance(mf["total_bytes"], bool) or not isinstance(mf["total_bytes"], int)
            or mf["file_count"] <= 0 or len(mf["files"]) != mf["file_count"]
        ):
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid manifest schema or counts in '{snap}'.")

        expected_paths: Set[str] = set()
        total_bytes_actual = 0
        bundle_lines: List[str] = []
        for item in mf["files"]:
            if not isinstance(item, dict) or any(k not in item for k in ("path", "sha256", "size_bytes", "scope_class")):
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Malformed file entry in manifest '{mf_path}'.")
            rel_p = str(item["path"])
            p_obj = Path(rel_p)
            if not rel_p or "\\" in rel_p or p_obj.is_absolute() or ".." in p_obj.parts or rel_p == SSOT_MANIFEST_FILENAME or rel_p in expected_paths:
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Unsafe or duplicate manifest path '{rel_p}' in '{snap}'.")
            expected_paths.add(rel_p)
            target_f = snap / rel_p
            if target_f.is_symlink() or not target_f.is_file():
                raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Missing or symlinked snapshot file '{rel_p}' in '{snap}'.")
            f_size = target_f.stat().st_size
            if f_size != int(item["size_bytes"]):
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Size mismatch for '{rel_p}': actual={f_size} != manifest={item['size_bytes']}.")
            f_sha = self.sha256_file(target_f)
            if f_sha != str(item["sha256"]):
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] SHA-256 mismatch for '{rel_p}': actual={f_sha} != manifest={item['sha256']}.")
            total_bytes_actual += f_size
            bundle_lines.append(f"{rel_p}:{f_sha}")

        if total_bytes_actual != mf["total_bytes"]:
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Total bytes mismatch in '{snap}': actual={total_bytes_actual} != manifest={mf['total_bytes']}.")
        calc_bundle = hashlib.sha256("\n".join(bundle_lines).encode("utf-8")).hexdigest()
        if calc_bundle != str(mf["bundle_sha256"]):
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Bundle SHA-256 mismatch in '{snap}': computed={calc_bundle} != manifest={mf['bundle_sha256']}.")

        for dirpath, dirnames, filenames in os.walk(snap, followlinks=False):
            cur = Path(dirpath)
            for name in dirnames + filenames:
                child = cur / name
                if child.is_symlink():
                    raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Unexpected symlink inside snapshot '{snap}': '{child.relative_to(snap).as_posix()}'.")
            for fname in filenames:
                rel_f = (cur / fname).relative_to(snap).as_posix()
                if rel_f != SSOT_MANIFEST_FILENAME and rel_f not in expected_paths:
                    raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Unexpected orphan file inside snapshot '{snap}': '{rel_f}'.")

        if expected_sha256 is not None:
            clean_exp = expected_sha256.strip().lower()
            if not clean_exp or clean_exp != str(mf["bundle_sha256"]).lower():
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Expected bundle_sha256 mismatch: expected={clean_exp!r} != actual={mf['bundle_sha256']!r}.")

        if pin_file is not None:
            pf = Path(pin_file)
            if not pf.is_file():
                raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Consumer pin file does not exist: '{pf}'.")
            try:
                pin_doc = json.loads(pf.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Corrupt consumer pin '{pf}': {exc}") from exc
            if not isinstance(pin_doc, dict) or not REQUIRED_CONSUMER_PIN_KEYS.issubset(pin_doc.keys()) or pin_doc["schema_version"] != CONSUMER_PIN_SCHEMA_VERSION:
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid consumer pin schema in '{pf}'.")
            for k in ("build_id", "source_scope", "bundle_sha256", "git_commit"):
                if str(pin_doc[k]) != str(mf[k]):
                    raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Consumer pin mismatch on '{k}': pin={pin_doc[k]!r} != snapshot={mf[k]!r}.")

        return {
            "status": "verified", "snapshot_dir": snap.as_posix(), "build_id": str(mf["build_id"]),
            "source_scope": str(mf["source_scope"]), "git_commit": str(mf["git_commit"]),
            "file_count": int(mf["file_count"]), "total_bytes": int(mf["total_bytes"]),
            "bundle_sha256": str(mf["bundle_sha256"]), "pin_verified": pin_file is not None,
        }

    def write_consumer_pin(
        self: Any, snapshot_dir: Path, pin_path: Path, consumer_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Verifies snapshot integrity and atomically writes a consumer .ssot-pin.json."""
        verified = self.verify_snapshot(snapshot_dir)
        snap_res, pin_target = Path(snapshot_dir).resolve(), Path(pin_path)
        base_dir = Path(consumer_root).resolve() if consumer_root is not None else pin_target.resolve().parent
        try:
            snap_rel = snap_res.relative_to(base_dir).as_posix()
        except ValueError:
            snap_rel = snap_res.as_posix()
        pin_payload: Dict[str, Any] = {
            "schema_version": CONSUMER_PIN_SCHEMA_VERSION, "source_repo": "geo-etl",
            "build_id": verified["build_id"], "source_scope": verified["source_scope"],
            "bundle_sha256": verified["bundle_sha256"], "git_commit": verified["git_commit"],
            "snapshot_rel_path": snap_rel, "pinned_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self.atomic_write_json(pin_target, pin_payload, rule_tag="[TOOL-DEVEX-17]")
        return pin_payload
