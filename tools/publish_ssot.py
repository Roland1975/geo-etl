#!/usr/bin/env python3
# tools/publish_ssot.py

import argparse
from datetime import datetime, timezone
import hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool, now_brussels

INVALID_PROVENANCE_TOKENS: FrozenSet[str] = frozenset({"unknown", "external_raw", "n/a", "none", "null", "-"})
VALID_SCOPES: FrozenSet[str] = frozenset({"full", "portable"})
PORTABLE_SCOPE_CLASSES: FrozenSet[str] = frozenset({"portable_contract", "harness_template_mixed"})
PORTABLE_PROMPT_FILES: FrozenSet[str] = frozenset({
    "docs/prompts/om_write.txt", "docs/prompts/run_plan.txt", "docs/prompts/run_read.txt",
})
_GIT_BUILD_ID_RE = re.compile(r"^(?:\[)?(b\d+-lot\d+\.\d+)(?:\])?(?::|\s|$)")
_LOT_FROM_BUILD_RE = re.compile(r"^b\d+-(lot\d+\.\d+)$")


class PublishSsotTool(BaseCLITool):
    """[TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Publishes immutable versioned SSOT snapshots to data/ssot/{build_id}/."""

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
            err = (proc.stderr or proc.stdout).strip()
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Git command 'git {' '.join(git_args)}' failed in '{root_dir}': {err}")
        return proc.stdout

    def resolve_git_provenance(self, build_id: Optional[str] = None, batch_id: Optional[str] = None) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Enforces clean Git tree and resolves build_id, lot_id, batch_id, and Git metadata."""
        if not self.root_dir.is_dir():
            raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Root directory does not exist: '{self.root_dir}'.")
        if self._run_git(self.root_dir, ["status", "--porcelain"]).strip():
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Refusing to publish SSOT from dirty Git working tree in '{self.root_dir}'.")
        git_commit = self._validate_token("git_commit", self._run_git(self.root_dir, ["rev-parse", "HEAD"]))
        git_branch = self._validate_token("git_branch", self._run_git(self.root_dir, ["rev-parse", "--abbrev-ref", "HEAD"]))
        head_subject = self._run_git(self.root_dir, ["log", "-1", "--format=%s"]).strip()

        raw_bid = (build_id or "").strip() if build_id is not None else ""
        if build_id is None:
            raw_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
            if not raw_bid and (m_git := _GIT_BUILD_ID_RE.match(head_subject)):
                raw_bid = m_git.group(1)
        resolved_bid = self._validate_token("build_id", raw_bid, forbid_path_chars=True)
        lot_match = _LOT_FROM_BUILD_RE.match(resolved_bid)
        lot_id = lot_match.group(1) if lot_match else resolved_bid
        raw_batch = batch_id if batch_id is not None else os.environ.get("GEO_ETL_BATCH_ID", "")
        resolved_batch: Optional[str] = self._validate_token("batch_id", raw_batch, forbid_path_chars=True) if raw_batch.strip() else None
        return {
            "build_id": resolved_bid, "lot_id": lot_id, "batch_id": resolved_batch,
            "git_commit": git_commit, "git_commit_short": git_commit[:8], "git_branch": git_branch, "git_dirty": False,
        }

    def collect_ssot_files(self, scope: str = "full") -> List[Tuple[str, Path, str]]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Collects and classifies SSOT files preserving repository relative paths."""
        clean_scope = scope.strip().lower()
        if clean_scope not in VALID_SCOPES:
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Invalid SSOT publish scope '{scope}' (expected one of {sorted(VALID_SCOPES)}).")
        candidates: Dict[str, Tuple[Path, str]] = {}

        def _add(rel_posix: str, scope_class: str) -> None:
            abs_p = self.root_dir / rel_posix
            if abs_p.is_file():
                candidates[rel_posix] = (abs_p, scope_class)

        _add("config/agent_harness_contract.yaml", "portable_contract")
        for rel_fixed in ("meta_prompt.yaml", "AGENTS.md", "docs/ssot/prompt_initio.txt"):
            _add(rel_fixed, "harness_template_mixed")
        prompts_dir = self.root_dir / "docs/prompts"
        if prompts_dir.is_dir():
            for p_file in sorted(prompts_dir.glob("*.txt")):
                if p_file.is_file():
                    rel_p = p_file.relative_to(self.root_dir).as_posix()
                    candidates[rel_p] = (p_file, "portable_contract" if rel_p in PORTABLE_PROMPT_FILES else "harness_template_mixed")
        if clean_scope == "full":
            _add("config/audit_rules.yaml", "geo_etl_schema_example")
            for base_rel, recursive in (("docs/ssot/yaml/specs", True), ("docs/ssot/yaml/pipeline", False)):
                base_dir = self.root_dir / base_rel
                if base_dir.is_dir():
                    for y_file in sorted(base_dir.rglob("*.yaml") if recursive else base_dir.glob("*.yaml")):
                        if y_file.is_file():
                            candidates[y_file.relative_to(self.root_dir).as_posix()] = (y_file, "geo_etl_domain")

        filtered = [
            (rel_p, abs_p, s_cls) for rel_p, (abs_p, s_cls) in sorted(candidates.items(), key=lambda kv: kv[0])
            if clean_scope == "full" or s_cls in PORTABLE_SCOPE_CLASSES
        ]
        if not filtered:
            raise FileNotFoundError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Zero SSOT files collected for scope='{clean_scope}' under '{self.root_dir}'.")
        return filtered

    def publish(
        self, build_id: Optional[str] = None, scope: str = "full", output_dir: Optional[Path] = None,
        batch_id: Optional[str] = None, dry_run: bool = False,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Materializes or validates an immutable versioned SSOT snapshot."""
        clean_scope = scope.strip().lower()
        prov = self.resolve_git_provenance(build_id=build_id, batch_id=batch_id)
        collected = self.collect_ssot_files(scope=clean_scope)
        files_meta: List[Dict[str, Any]] = [
            {"path": rel_p, "sha256": self.sha256_file(abs_p), "size_bytes": abs_p.stat().st_size, "scope_class": s_cls}
            for rel_p, abs_p, s_cls in collected
        ]
        bundle_sha256 = hashlib.sha256("\n".join(f"{f['path']}:{f['sha256']}" for f in files_meta).encode("utf-8")).hexdigest()
        manifest: Dict[str, Any] = {
            "schema_version": "1.0", "source_repo": "geo-etl", "source_scope": clean_scope,
            "build_id": prov["build_id"], "lot_id": prov["lot_id"], "batch_id": prov["batch_id"],
            "git_commit": prov["git_commit"], "git_commit_short": prov["git_commit_short"],
            "git_branch": prov["git_branch"], "git_dirty": prov["git_dirty"],
            "published_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "published_at_brussels": now_brussels().isoformat(timespec="seconds"),
            "file_count": len(files_meta), "total_bytes": sum(int(f["size_bytes"]) for f in files_meta),
            "bundle_sha256": bundle_sha256, "files": files_meta,
        }

        eff_out_dir = Path(output_dir) if output_dir is not None else (self.root_dir / "data/ssot")
        target_dir = eff_out_dir / prov["build_id"]
        if target_dir.exists():
            try:
                existing = json.loads((target_dir / "ssot_manifest.json").read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise FileExistsError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Snapshot '{target_dir}' exists with missing/unreadable ssot_manifest.json: {exc}") from exc
            if not isinstance(existing, dict) or any(k not in existing for k in ("git_commit", "bundle_sha256", "source_scope")):
                raise FileExistsError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Snapshot '{target_dir}' exists with invalid ssot_manifest.json schema.")
            existing_key = (existing["git_commit"], existing["bundle_sha256"], existing["source_scope"])
            incoming_key = (prov["git_commit"], bundle_sha256, clean_scope)
            if existing_key != incoming_key:
                raise FileExistsError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Refusing to overwrite immutable SSOT snapshot '{target_dir}': existing={existing_key} != incoming={incoming_key}.")
            return {"status": "already_published", "target_dir": target_dir.as_posix(), "manifest": existing}
        if dry_run:
            return {"status": "dry_run", "target_dir": target_dir.as_posix(), "manifest": manifest}

        eff_out_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = eff_out_dir / f".{prov['build_id']}.tmp.{os.getpid()}"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            tmp_dir.mkdir(parents=True, exist_ok=False)
            for rel_p, abs_p, _s_cls in collected:
                dst = tmp_dir / rel_p
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(abs_p, dst)
            self.atomic_write_json(tmp_dir / "ssot_manifest.json", manifest, rule_tag="[TOOL-DEVEX-17]")
            os.replace(tmp_dir, target_dir)
        except Exception as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Atomic SSOT publish failed for '{target_dir}': {exc}") from exc
        return {"status": "published", "target_dir": target_dir.as_posix(), "manifest": manifest}

    def execute(
        self, build_id: Optional[str] = None, scope: str = "full", output_dir: Optional[Path] = None,
        batch_id: Optional[str] = None, dry_run: bool = False, as_json: bool = False,
    ) -> int:
        """[TOOL-DEVEX-17] Runs publish() and formats concise human or deterministic JSON output."""
        res = self.publish(build_id=build_id, scope=scope, output_dir=output_dir, batch_id=batch_id, dry_run=dry_run)
        if as_json:
            print(json.dumps(res, indent=2, sort_keys=True))
            return 0
        m = res["manifest"]
        tag = {"published": "✅ [SSOT PUBLISHED]", "already_published": "⏭️ [SSOT ALREADY PUBLISHED]", "dry_run": "🧪 [SSOT DRY-RUN]"}[res["status"]]
        print(f"{tag} {m['build_id']} ({m['source_scope']}, {m['file_count']} files, {m['total_bytes']} B, sha256={m['bundle_sha256'][:12]}) -> {res['target_dir']}")
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-17] Publish immutable versioned SSOT snapshot to data/ssot/{build_id}/.")
    parser.add_argument("--build-id", type=str, default=None, help="Explicit build_id (overrides GEO_ETL_BUILD_ID and HEAD subject).")
    parser.add_argument("--scope", type=str, default="full", help="SSOT scope to publish: full (default) or portable.")
    parser.add_argument("--output-dir", type=str, default=None, help="Output base directory (default: <root-dir>/data/ssot).")
    parser.add_argument("--root-dir", type=str, default=None, help="Repository root directory (default: geo-etl repo root).")
    parser.add_argument("--batch-id", type=str, default=None, help="Optional batch_id provenance (overrides GEO_ETL_BATCH_ID).")
    parser.add_argument("--dry-run", action="store_true", help="Validate provenance and compute manifest without writing to disk.")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Emit deterministic sorted-key JSON summary.")
    args = parser.parse_args(argv)
    root = Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent
    out = Path(args.output_dir) if args.output_dir else None
    try:
        return PublishSsotTool(root_dir=root).execute(
            build_id=args.build_id, scope=args.scope, output_dir=out, batch_id=args.batch_id, dry_run=args.dry_run, as_json=args.as_json
        )
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
