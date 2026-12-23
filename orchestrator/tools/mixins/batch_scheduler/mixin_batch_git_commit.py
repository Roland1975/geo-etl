# tools/mixins/batch_scheduler/mixin_batch_git_commit.py
"""[ORCH-BATCH-01] Orthogonal Git commit formatting (5B Option 1), parent plan commit (5A guard), and queue SHA sync."""

import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List, Optional, Set
import pyarrow.parquet as pq
import yaml

from tools.base_tool import format_build_id, parse_lot_from_name, resolve_current_build_id
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

_BUILD_ID_FMT_RE = re.compile(r"^b\d{1,5}-lot\d+\.\d+$")
_OPT1_TARGET_RE = re.compile(r"__([a-z0-9_-]+)__\d{8}[_T]\d{6}$")


class BatchGitCommitMixin:
    """[ORCH-BATCH-01] Formats bXXXX-lotY.Z: [target] slug commits, commits parent plans with HEAD_BEFORE guard, and syncs SHA."""

    def resolve_lot_build_id(self: Any, batch_dir: Path) -> str:
        """[ORCH-BATCH-01] Resolves canonical build_id for a batch directory (env > queue > batch_plan > fallback)."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        parsed = parse_lot_from_name(bdir.name)
        lot_suffix = f"-lot{parsed[0]}.{parsed[1]}" if parsed is not None else ""
        env_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
        if env_bid and _BUILD_ID_FMT_RE.match(env_bid) and (not lot_suffix or env_bid.endswith(lot_suffix)):
            return env_bid
        q_path = repo_root / "data/batches/batch_queue.parquet"
        if q_path.is_file():
            try:
                rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist()
                rows.sort(
                    key=lambda r: (
                        float(r.get("queue_rank") or 0.0),
                        int(r.get("lot") or 0),
                        int(r.get("lot_minor") or 0),
                        str(r.get("queued_at") or ""),
                        str(r.get("batch_id") or ""),
                    )
                )
                for rank, row in enumerate(rows, start=1):
                    if str(row.get("batch_id") or "") == bdir.name:
                        row_bid = str(row.get("build_id") or "").strip()
                        if row_bid:
                            return row_bid
                        return format_build_id(rank, int(row.get("lot") or 0), int(row.get("lot_minor") or 0))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        plan_p = bdir / "batch_plan.yaml"
        if plan_p.is_file():
            try:
                loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    plan_bid = str(loaded.get("build_id") or "").strip()
                    if plan_bid:
                        return plan_bid
            except (OSError, yaml.YAMLError):
                pass
        if parsed is not None:
            return format_build_id(0, parsed[0], parsed[1])
        return resolve_current_build_id(root_dir=repo_root, batch_dir=bdir)

    def format_lot_commit_message(
        self: Any,
        batch_dir: Path,
        slug: str,
        commit_type: Optional[str] = None,
        scope: Optional[str] = None,
        target: Optional[str] = None,
    ) -> str:
        """[ORCH-BATCH-01] Formats Option-1 commit message '<build_id>: [<target>] <slug>'."""
        _ = (commit_type, scope)
        clean_slug = str(slug or "").strip()
        if not clean_slug:
            raise ValueError("[ORCH-BATCH-01] Commit slug must be non-empty.")
        repo_root = getattr(self, "repo_root", self.root_dir)
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        build_id = self.resolve_lot_build_id(bdir)
        target_name = str(target or "").strip()
        if not target_name and (plan_p := bdir / "batch_plan.yaml").is_file():
            try:
                loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    target_name = str(loaded.get("target") or "").strip()
            except (OSError, yaml.YAMLError):
                target_name = ""
        if not target_name and (m_t := _OPT1_TARGET_RE.search(bdir.name)) is not None:
            target_name = m_t.group(1).strip()
        target_name = target_name or DEFAULT_TARGET_NAME
        return f"{build_id}: [{target_name}] {clean_slug}"

    def commit_parent_plan_missions(
        self: Any,
        batch_dir: Path,
        seq: str,
        mission_paths: List[Path],
        parent_slug: str = "",
    ) -> str:
        """[ORCH-BATCH-01] Commits non-ignored spawned missions with HEAD_BEFORE..HEAD_AFTER 5A confinement check."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        if not mission_paths or not (repo_root / ".git").exists():
            return ""
        root_res = repo_root.resolve()
        allowed_roots: List[Path] = [(root_res / "docs/missions").resolve()]
        allowed_prefixes_set: Set[str] = {"docs/missions/"}
        target_by_prefix: Dict[str, str] = {}
        catalog = self.load_workspace_targets(root_res, orchestrator_root=orch_root)
        for t_name, entry in catalog["targets"].items():
            cand_root = (root_res / str(entry["missions_rel"])).resolve()
            if cand_root.is_relative_to(root_res):
                if cand_root not in allowed_roots:
                    allowed_roots.append(cand_root)
                pref = cand_root.relative_to(root_res).as_posix().rstrip("/") + "/"
                allowed_prefixes_set.add(pref)
                target_by_prefix[pref] = str(t_name)
        allowed_prefixes = tuple(sorted(allowed_prefixes_set))
        rel_paths: List[str] = []
        for mp in mission_paths:
            cand = (mp if mp.is_absolute() else (repo_root / mp)).resolve()
            if not any(cand.is_relative_to(ar) for ar in allowed_roots) or cand.suffix.lower() != ".md":
                raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Refusing parent plan commit outside docs/missions/*.md: '{mp.as_posix()}'.")
            rel_paths.append(cand.relative_to(root_res).as_posix())
        pre_idx = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(root_res), capture_output=True, text=True, check=False)
        if pre_idx.returncode != 0:
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Unable to inspect Git index: {pre_idx.stderr.strip()}")
        unrelated = [p.strip() for p in pre_idx.stdout.splitlines() if p.strip() and not p.strip().startswith(allowed_prefixes)]
        if unrelated:
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Refusing parent plan commit with unrelated staged files: {', '.join(unrelated)}")
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        ign_res = subprocess.run(["git", "check-ignore", "-v", "--no-index", "--stdin", "-z"], cwd=str(root_res), input="\0".join(rel_paths) + "\0", capture_output=True, text=True, check=False)
        if ign_res.returncode not in (0, 1):
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Unable to evaluate .gitignore for missions: {ign_res.stderr.strip()}")
        ign_toks = ign_res.stdout.split("\0") if ign_res.returncode == 0 else []
        ignored_paths: Set[str] = {ign_toks[i + 3] for i in range(0, len(ign_toks) - 3, 4) if ign_toks[i + 3] and not ign_toks[i + 2].startswith("!")}
        trackable_paths = [p for p in rel_paths if p not in ignored_paths]
        if not trackable_paths:
            self.sync_queue_commit_sha(bdir.name, bdir)
            return ""
        hb_proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root_res), capture_output=True, text=True, check=False)
        head_before = hb_proc.stdout.strip() if hb_proc.returncode == 0 else ""
        add_res = subprocess.run(["git", "add", "--", *trackable_paths], cwd=str(root_res), capture_output=True, text=True, check=False)
        if add_res.returncode != 0:
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: git add failed on missions: {add_res.stderr.strip()}")
        post_idx = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(root_res), capture_output=True, text=True, check=False)
        if post_idx.returncode != 0:
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Unable to verify Git index: {post_idx.stderr.strip()}")
        staged = [p.strip() for p in post_idx.stdout.splitlines() if p.strip()]
        if not staged:
            self.sync_queue_commit_sha(bdir.name, bdir)
            return ""
        bad_staged = [p for p in staged if not (p.startswith(allowed_prefixes) and p.endswith(".md"))]
        if bad_staged:
            subprocess.run(["git", "reset", "-q", "HEAD", "--"], cwd=str(root_res), capture_output=True, text=True, check=False)
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Aborted parent plan commit with non-mission staged files: {', '.join(bad_staged)}")
        slug = str(parent_slug or "").strip()
        if not slug and (plan_p := bdir / "batch_plan.yaml").is_file():
            loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                slug = next((str(m.get("slug") or "").strip() for m in (loaded.get("missions") or []) if isinstance(m, dict) and str(m.get("seq") or "") == str(seq)), "")
        matched_targets = {next((tn for pref, tn in sorted(target_by_prefix.items(), key=lambda kv: len(kv[0]), reverse=True) if p.startswith(pref)), DEFAULT_TARGET_NAME) for p in staged}
        single_t_name = next(iter(matched_targets)) if len(matched_targets) == 1 else None
        msg = self.format_lot_commit_message(bdir, slug or bdir.name, target=single_t_name)
        ci_res = subprocess.run(["git", "commit", "-m", msg], cwd=str(root_res), capture_output=True, text=True, check=False)
        if ci_res.returncode != 0:
            subprocess.run(["git", "reset", "-q", "HEAD", "--"], cwd=str(root_res), capture_output=True, text=True, check=False)
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Parent plan commit failed: {ci_res.stderr.strip() or ci_res.stdout.strip()}")
        if head_before:
            diff_res = subprocess.run(["git", "diff", "--name-only", f"{head_before}..HEAD"], cwd=str(root_res), capture_output=True, text=True, check=False)
            if diff_res.returncode != 0:
                raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Unable to verify committed range {head_before}..HEAD: {diff_res.stderr.strip()}")
            committed = [p.strip() for p in diff_res.stdout.splitlines() if p.strip()]
            bad_committed = [p for p in committed if not (p.startswith(allowed_prefixes) and p.endswith(".md"))]
            if bad_committed:
                raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Parent plan commit modified non-mission paths: {', '.join(bad_committed)}")
            if single_t_name is not None:
                single_t_spec = self.resolve_target_spec(root_res, target_ref=single_t_name, orchestrator_root=orch_root)
                self.assert_git_scope_confinement(root_res, single_t_spec, from_head=head_before)
        sha_res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root_res), capture_output=True, text=True, check=False)
        if sha_res.returncode != 0 or not sha_res.stdout.strip():
            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Unable to resolve short HEAD SHA: {sha_res.stderr.strip()}")
        sha = sha_res.stdout.strip()
        if (bdir / "batch_state.parquet").is_file():
            self.update_step_state(bdir, seq, "DONE", exit_code=0, commit_sha=sha)
        self.sync_queue_commit_sha(bdir.name, bdir, commit_sha=sha)
        return sha

    def sync_queue_commit_sha(self: Any, batch_id: str, batch_dir: Path, commit_sha: Optional[str] = None) -> str:
        """[ORCH-BATCH-01] Propagates committed short SHA from batch_state.parquet to batch_queue.parquet."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        sha = str(commit_sha or "").strip()
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        if not sha and (state_p := bdir / "batch_state.parquet").is_file():
            s_rows: List[Dict[str, Any]] = pq.read_table(state_p).to_pylist()
            c_shas = [str(r.get("commit_sha") or "").strip() for r in s_rows if str(r.get("commit_sha") or "").strip()]
            if c_shas:
                sha = c_shas[-1]
        if sha and (repo_root / "data/batches/batch_queue.parquet").is_file():
            q_rows = self.read_queue_rows(ensure_exists=False)
            if any(str(r.get("batch_id") or "") == batch_id for r in q_rows):
                self.mutate_queue_row(batch_id, updates={"commit_sha": sha})
        return sha
