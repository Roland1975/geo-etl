#!/usr/bin/env python3
# tools/publish_ssot.py

import argparse, hashlib, json, os, re, shutil, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool, now_brussels
from tools.mixins.publish_ssot import SSOT_INDEX_FILENAME, SSOT_MANIFEST_FILENAME, SsotIndexAndVerifyMixin

INVALID_PROVENANCE_TOKENS: FrozenSet[str] = frozenset({"unknown", "external_raw", "n/a", "none", "null", "-"})
VALID_SCOPES: FrozenSet[str] = frozenset({"full", "portable"})
PORTABLE_SCOPE_CLASSES: FrozenSet[str] = frozenset({"portable_contract", "harness_template_mixed"})
PORTABLE_PROMPT_FILES: FrozenSet[str] = frozenset({"docs/prompts/om_write.txt", "docs/prompts/run_plan.txt", "docs/prompts/run_read.txt"})
_GIT_BUILD_ID_RE = re.compile(r"^(?:\[[a-z0-9_-]+\]\s+)?(?:\[)?(b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?)(?:\])?(?:\s+\[[a-z0-9_-]+\])?(?::|\s|$)")
_LOT_FROM_BUILD_RE = re.compile(r"^b\d{1,5}-(lot\d+\.\d+)(?:__[a-z0-9_-]+__\d{8}T\d{6})?$")


class PublishSsotTool(SsotIndexAndVerifyMixin, BaseCLITool):
    """[TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Publishes, indexes, verifies, and pins immutable SSOT snapshots."""

    @staticmethod
    def _validate_token(field_name: str, raw_value: Optional[str], forbid_path_chars: bool = False) -> str:
        val = (raw_value or "").strip()
        if not val or val.lower() in INVALID_PROVENANCE_TOKENS:
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid {field_name}: {raw_value!r} (empty or forbidden token).")
        if forbid_path_chars and (val.lower() == "b0-lot0.0" or "/" in val or "\\" in val or ".." in val):
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid {field_name}: {raw_value!r} (forbidden placeholder or path traversal).")
        return val

    @staticmethod
    def _run_git(root_dir: Path, git_args: List[str]) -> str:
        proc = subprocess.run(["git", *git_args], cwd=str(root_dir), capture_output=True, text=True, timeout=15, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Git command 'git {' '.join(git_args)}' failed in '{root_dir}': {(proc.stderr or proc.stdout).strip()}")
        return proc.stdout

    def resolve_git_provenance(self, build_id: Optional[str] = None, batch_id: Optional[str] = None) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Enforces clean Git tree and resolves build_id (--build-id > HEAD > env)."""
        if not self.root_dir.is_dir():
            raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Root directory does not exist: '{self.root_dir}'.")
        if self._run_git(self.root_dir, ["status", "--porcelain"]).strip():
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Refusing to publish SSOT from dirty Git working tree in '{self.root_dir}'.")
        git_commit = self._validate_token("git_commit", self._run_git(self.root_dir, ["rev-parse", "HEAD"]))
        git_branch = self._validate_token("git_branch", self._run_git(self.root_dir, ["rev-parse", "--abbrev-ref", "HEAD"]))
        head_subject = self._run_git(self.root_dir, ["log", "-1", "--format=%s"]).strip()
        env_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
        m_git = _GIT_BUILD_ID_RE.match(head_subject)
        raw_bid = build_id.strip() if build_id is not None else (m_git.group(1) if m_git else env_bid)
        resolved_bid = self._validate_token("build_id", raw_bid, forbid_path_chars=True)
        lot_match = _LOT_FROM_BUILD_RE.match(resolved_bid)
        raw_batch = batch_id if batch_id is not None else (os.environ.get("GEO_ETL_BATCH_ID", "") if (not env_bid or env_bid == resolved_bid) else "")
        resolved_batch: Optional[str] = self._validate_token("batch_id", raw_batch, forbid_path_chars=True) if raw_batch.strip() else None
        return {
            "build_id": resolved_bid, "lot_id": lot_match.group(1) if lot_match else resolved_bid, "batch_id": resolved_batch,
            "git_commit": git_commit, "git_commit_short": git_commit[:8], "git_branch": git_branch, "git_dirty": False,
        }

    def collect_ssot_files(self, scope: str = "full") -> List[Tuple[str, Path, str]]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Collects and classifies SSOT files preserving repository relative paths."""
        clean_scope = scope.strip().lower()
        if clean_scope not in VALID_SCOPES:
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid SSOT publish scope '{scope}' (expected one of {sorted(VALID_SCOPES)}).")
        candidates: Dict[str, Tuple[Path, str]] = {}
        fixed = [
            ("config/agent_harness_contract.yaml", "portable_contract"), ("meta_prompt.yaml", "harness_template_mixed"),
            ("AGENTS.md", "harness_template_mixed"), ("docs/ssot/prompt_initio.txt", "harness_template_mixed"),
        ] + ([("config/audit_rules.yaml", "geo_etl_schema_example")] if clean_scope == "full" else [])
        for rel_fixed, s_cls in fixed:
            if (abs_p := self.root_dir / rel_fixed).is_file():
                candidates[rel_fixed] = (abs_p, s_cls)
        if (prompts_dir := self.root_dir / "docs/prompts").is_dir():
            for p_file in sorted(f for f in prompts_dir.glob("*.txt") if f.is_file()):
                rel_p = p_file.relative_to(self.root_dir).as_posix()
                candidates[rel_p] = (p_file, "portable_contract" if rel_p in PORTABLE_PROMPT_FILES else "harness_template_mixed")
        if clean_scope == "full":
            for base_rel, rec in (("docs/ssot/yaml/specs", True), ("docs/ssot/yaml/pipeline", False)):
                if (base_dir := self.root_dir / base_rel).is_dir():
                    for y_file in sorted(f for f in (base_dir.rglob("*.yaml") if rec else base_dir.glob("*.yaml")) if f.is_file()):
                        candidates[y_file.relative_to(self.root_dir).as_posix()] = (y_file, "geo_etl_domain")
        filtered = [(rp, ap, sc) for rp, (ap, sc) in sorted(candidates.items()) if clean_scope == "full" or sc in PORTABLE_SCOPE_CLASSES]
        if not filtered:
            raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Zero SSOT files collected for scope='{clean_scope}' under '{self.root_dir}'.")
        return filtered

    def publish(
        self, build_id: Optional[str] = None, scope: str = "full", output_dir: Optional[Path] = None,
        batch_id: Optional[str] = None, dry_run: bool = False,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Materializes or validates an immutable versioned SSOT snapshot and INDEX.md."""
        clean_scope = scope.strip().lower()
        prov = self.resolve_git_provenance(build_id=build_id, batch_id=batch_id)
        collected = self.collect_ssot_files(scope=clean_scope)
        files_meta: List[Dict[str, Any]] = [{"path": rp, "sha256": self.sha256_file(ap), "size_bytes": ap.stat().st_size, "scope_class": sc} for rp, ap, sc in collected]
        bundle_sha256 = hashlib.sha256("\n".join(f"{f['path']}:{f['sha256']}" for f in files_meta).encode("utf-8")).hexdigest()
        manifest: Dict[str, Any] = {
            "schema_version": "1.0", "source_repo": "geo-etl", "source_scope": clean_scope, "build_id": prov["build_id"],
            "lot_id": prov["lot_id"], "batch_id": prov["batch_id"], "git_commit": prov["git_commit"], "git_commit_short": prov["git_commit_short"],
            "git_branch": prov["git_branch"], "git_dirty": prov["git_dirty"], "published_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "published_at_brussels": now_brussels().isoformat(timespec="seconds"), "file_count": len(files_meta),
            "total_bytes": sum(int(f["size_bytes"]) for f in files_meta), "bundle_sha256": bundle_sha256, "files": files_meta,
        }
        eff_out_dir = Path(output_dir) if output_dir is not None else (self.root_dir / "data/ssot")
        target_dir = eff_out_dir / prov["build_id"]
        if target_dir.exists():
            try:
                existing = json.loads((target_dir / SSOT_MANIFEST_FILENAME).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise FileExistsError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Snapshot '{target_dir}' exists with missing/unreadable {SSOT_MANIFEST_FILENAME}: {exc}") from exc
            if not isinstance(existing, dict) or any(k not in existing for k in ("git_commit", "bundle_sha256", "source_scope")):
                raise FileExistsError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Snapshot '{target_dir}' exists with invalid {SSOT_MANIFEST_FILENAME} schema.")
            if (existing["git_commit"], existing["bundle_sha256"], existing["source_scope"]) != (prov["git_commit"], bundle_sha256, clean_scope):
                raise FileExistsError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Refusing to overwrite immutable SSOT snapshot '{target_dir}' (provenance mismatch).")
            idx_path = (eff_out_dir / SSOT_INDEX_FILENAME) if (eff_out_dir / SSOT_INDEX_FILENAME).is_file() else self.rebuild_ssot_index(eff_out_dir)
            return {"status": "already_published", "target_dir": target_dir.as_posix(), "index_path": idx_path.as_posix(), "manifest": existing}
        if dry_run:
            return {"status": "dry_run", "target_dir": target_dir.as_posix(), "manifest": manifest}

        eff_out_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = eff_out_dir / f".{prov['build_id']}.tmp.{os.getpid()}"
        shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            tmp_dir.mkdir(parents=True, exist_ok=False)
            for rel_p, abs_p, _sc in collected:
                dst = tmp_dir / rel_p
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(abs_p, dst)
            self.atomic_write_json(tmp_dir / SSOT_MANIFEST_FILENAME, manifest, rule_tag="[TOOL-DEVEX-17]")
            os.replace(tmp_dir, target_dir)
        except Exception as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Atomic SSOT publish failed for '{target_dir}': {exc}") from exc
        idx_path = self.rebuild_ssot_index(eff_out_dir)
        return {"status": "published", "target_dir": target_dir.as_posix(), "index_path": idx_path.as_posix(), "manifest": manifest}

    def execute(
        self, build_id: Optional[str] = None, scope: str = "full", output_dir: Optional[Path] = None,
        batch_id: Optional[str] = None, dry_run: bool = False, as_json: bool = False, list_snapshots: bool = False,
        verify_target: Optional[str] = None, expected_sha256: Optional[str] = None, pin_file: Optional[Path] = None, write_pin: Optional[Path] = None,
        limit: Optional[int] = None, show_all: bool = False,
    ) -> int:
        """[TOOL-DEVEX-17] Dispatches publish, list, verify, and consumer-pin operations with concise or JSON output."""
        if (expected_sha256 is not None or pin_file is not None) and verify_target is None:
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-27] --expected-sha256 and --pin-file require --verify.")
        if (limit is not None or show_all) and not list_snapshots:
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-27] --limit and --all require --list.")
        if list_snapshots and (verify_target is not None or write_pin is not None or dry_run):
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-27] --list cannot be combined with --verify, --write-pin, or --dry-run.")
        if dry_run and (verify_target is not None or write_pin is not None):
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-27] --dry-run cannot be combined with --verify or --write-pin.")
        eff_out = Path(output_dir) if output_dir is not None else (self.root_dir / "data/ssot")
        if list_snapshots:
            txt_buf: Optional[List[str]] = None if as_json else []
            rows = self.list_published_snapshots(eff_out, limit=limit, show_all=show_all, rendered_out=txt_buf)
            print(json.dumps({"status": "listed", "output_dir": eff_out.as_posix(), "count": len(rows), "snapshots": rows}, indent=2, sort_keys=True) if as_json else (txt_buf[0] if txt_buf else ""))
            return 0
        if verify_target is not None:
            snap_dir = Path(verify_target) if Path(verify_target).is_dir() else (eff_out / verify_target)
            res: Dict[str, Any] = self.verify_snapshot(snap_dir, expected_sha256=expected_sha256, pin_file=pin_file)
            if write_pin is not None:
                res["pin_path"], res["pin"] = Path(write_pin).as_posix(), self.write_consumer_pin(snap_dir, Path(write_pin))
            print(json.dumps(res, indent=2, sort_keys=True) if as_json else f"✅ [SSOT VERIFIED] {res['build_id']} ({res['source_scope']}, {res['file_count']} files, sha256={res['bundle_sha256'][:12]}) -> {res['snapshot_dir']}")
            return 0
        if write_pin is not None and build_id is not None and (eff_out / build_id).is_dir():
            snap_dir = eff_out / build_id
            pin_doc = self.write_consumer_pin(snap_dir, Path(write_pin))
            res = {"status": "pinned", "target_dir": snap_dir.as_posix(), "pin_path": Path(write_pin).as_posix(), "pin": pin_doc}
            print(json.dumps(res, indent=2, sort_keys=True) if as_json else f"📌 [SSOT PINNED] {pin_doc['build_id']} ({pin_doc['source_scope']}, sha256={pin_doc['bundle_sha256'][:12]}) -> {res['pin_path']}")
            return 0
        res = self.publish(build_id=build_id, scope=scope, output_dir=eff_out, batch_id=batch_id, dry_run=dry_run)
        if write_pin is not None:
            res["pin_path"], res["pin"] = Path(write_pin).as_posix(), self.write_consumer_pin(Path(res["target_dir"]), Path(write_pin))
        m = res["manifest"]
        tag = {"published": "✅ [SSOT PUBLISHED]", "already_published": "⏭️ [SSOT ALREADY PUBLISHED]", "dry_run": "🧪 [SSOT DRY-RUN]"}[res["status"]]
        print(json.dumps(res, indent=2, sort_keys=True) if as_json else f"{tag} {m['build_id']} ({m['source_scope']}, {m['file_count']} files, {m['total_bytes']} B, sha256={m['bundle_sha256'][:12]}) -> {res['target_dir']}")
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="[TOOL-DEVEX-17] Publish, list, verify, or pin immutable SSOT snapshots.")
    for opt, hlp in (
        ("--build-id", "Explicit build_id (overrides HEAD subject and GEO_ETL_BUILD_ID)."), ("--output-dir", "Output base directory (default: <root-dir>/data/ssot)."),
        ("--root-dir", "Repository root directory (default: geo-etl repo root)."), ("--batch-id", "Optional batch_id provenance (overrides GEO_ETL_BATCH_ID)."),
        ("--verify", "Verify snapshot directory or build_id."), ("--expected-sha256", "Expected bundle_sha256 (requires --verify)."),
        ("--pin-file", "Consumer .ssot-pin.json path to verify against (requires --verify)."), ("--write-pin", "Write verified consumer .ssot-pin.json to path."),
    ):
        p.add_argument(opt, type=str, default=None, help=hlp)
    p.add_argument("--scope", type=str, default="full", help="SSOT scope to publish: full (default) or portable.")
    p.add_argument("--list", dest="list_snapshots", action="store_true", help="List published SSOT snapshots.")
    p.add_argument("--limit", type=int, default=None, help="Maximum snapshots to display in text --list mode (default: 10).")
    p.add_argument("--all", dest="show_all", action="store_true", help="Display all published snapshots in text --list mode (disable default 10-row cap).")
    p.add_argument("--dry-run", action="store_true", help="Validate provenance and compute manifest without writing to disk.")
    p.add_argument("--json", dest="as_json", action="store_true", help="Emit deterministic sorted-key JSON summary.")
    a = p.parse_args(argv)
    try:
        return PublishSsotTool(root_dir=Path(a.root_dir) if a.root_dir else Path(__file__).resolve().parent.parent).execute(
            build_id=a.build_id, scope=a.scope, output_dir=Path(a.output_dir) if a.output_dir else None, batch_id=a.batch_id,
            dry_run=a.dry_run, as_json=a.as_json, list_snapshots=a.list_snapshots, verify_target=a.verify,
            expected_sha256=a.expected_sha256, pin_file=Path(a.pin_file) if a.pin_file else None, write_pin=Path(a.write_pin) if a.write_pin else None,
            limit=a.limit, show_all=a.show_all,
        )
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
