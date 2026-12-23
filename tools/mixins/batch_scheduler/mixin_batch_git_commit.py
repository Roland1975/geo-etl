# tools/mixins/batch_scheduler/mixin_batch_git_commit.py
"""[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal Git commit formatting, parent plan commit & queue SHA sync mixin."""

import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List, Optional, Set
import pyarrow.parquet as pq
import yaml

from tools.base_tool import resolve_current_build_id
from tools.mixins.batch_scheduler.mixin_batch_hierarchy import _LOT_SUFFIX_RE

_BUILD_ID_FMT_RE = re.compile(r"^b\d+-lot\d+\.\d+$")


class BatchGitCommitMixin:
    """[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Formats b<RANK>-lot<N>.<M>: <slug> commits, commits .gitignore-compliant parent plans, and syncs queue SHA."""

    def resolve_lot_build_id(self: Any, batch_dir: Path) -> str:
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        m_lot = _LOT_SUFFIX_RE.search(bdir.name)
        lot_suffix = f"-lot{int(m_lot.group(1))}.{int(m_lot.group(2) or 0)}" if m_lot is not None else ""
        env_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
        if env_bid and _BUILD_ID_FMT_RE.match(env_bid) and (not lot_suffix or env_bid.endswith(lot_suffix)):
            return env_bid
        q_path = self.root_dir / "data/batches/batch_queue.parquet"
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
                        return f"b{rank}-lot{int(row.get('lot') or 0)}.{int(row.get('lot_minor') or 0)}"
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
        if m_lot is not None:
            return f"b0-lot{int(m_lot.group(1))}.{int(m_lot.group(2) or 0)}"
        return resolve_current_build_id(root_dir=self.root_dir, batch_dir=bdir)

    def format_lot_commit_message(
        self: Any,
        batch_dir: Path,
        slug: str,
        commit_type: Optional[str] = None,
        scope: Optional[str] = None,
    ) -> str:
        _ = (commit_type, scope)
        clean_slug = str(slug or "").strip()
        if not clean_slug:
            raise ValueError("[TOOL-DEVEX-04] Commit slug must be non-empty.")
        build_id = self.resolve_lot_build_id(batch_dir)
        return f"{build_id}: {clean_slug}"

    def commit_parent_plan_missions(
        self: Any,
        batch_dir: Path,
        seq: str,
        mission_paths: List[Path],
        parent_slug: str = "",
    ) -> str:
        if not mission_paths or not (self.root_dir / ".git").exists():
            return ""
        root_res = self.root_dir.resolve()
        allowed_roots: List[Path] = [(root_res / "docs/missions").resolve()]
        allowed_prefixes_set: Set[str] = {"docs/missions/"}
        for entry in self.load_workspace_targets(root_res)["targets"].values():
            cand_root = (root_res / str(entry["missions_rel"])).resolve()
            if cand_root.is_relative_to(root_res):
                if cand_root not in allowed_roots:
                    allowed_roots.append(cand_root)
                allowed_prefixes_set.add(cand_root.relative_to(root_res).as_posix().rstrip("/") + "/")
        allowed_prefixes = tuple(sorted(allowed_prefixes_set))
        rel_paths: List[str] = []
        for mp in mission_paths:
            cand = (mp if mp.is_absolute() else (self.root_dir / mp)).resolve()
            if not any(cand.is_relative_to(ar) for ar in allowed_roots) or cand.suffix.lower() != ".md":
                raise ValueError(
                    f"[TOOL-DEVEX-07] Fail-Fast: Refusing parent plan commit outside docs/missions/*.md: '{mp.as_posix()}'."
                )
            rel_paths.append(cand.relative_to(root_res).as_posix())
        pre_idx = subprocess.run(
            ["git", "diff", "--cached", "--name-only"], cwd=str(root_res), capture_output=True, text=True, check=False
        )
        if pre_idx.returncode != 0:
            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Unable to inspect Git index: {pre_idx.stderr.strip()}")
        unrelated = [p.strip() for p in pre_idx.stdout.splitlines() if p.strip() and not p.strip().startswith(allowed_prefixes)]
        if unrelated:
            raise RuntimeError(
                f"[TOOL-DEVEX-07] Fail-Fast: Refusing parent plan commit with unrelated staged files: {', '.join(unrelated)}"
            )
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        ign_res = subprocess.run(
            ["git", "check-ignore", "-v", "--no-index", "--stdin", "-z"],
            cwd=str(root_res),
            input="\0".join(rel_paths) + "\0",
            capture_output=True,
            text=True,
            check=False,
        )
        if ign_res.returncode not in (0, 1):
            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Unable to evaluate .gitignore for missions: {ign_res.stderr.strip()}")
        ign_toks = ign_res.stdout.split("\0") if ign_res.returncode == 0 else []
        ignored_paths: Set[str] = {
            ign_toks[i + 3] for i in range(0, len(ign_toks) - 3, 4) if ign_toks[i + 3] and not ign_toks[i + 2].startswith("!")
        }
        trackable_paths = [p for p in rel_paths if p not in ignored_paths]
        if not trackable_paths:
            self.sync_queue_commit_sha(bdir.name, bdir)
            return ""
        add_res = subprocess.run(
            ["git", "add", "--", *trackable_paths], cwd=str(root_res), capture_output=True, text=True, check=False
        )
        if add_res.returncode != 0:
            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: git add failed on missions: {add_res.stderr.strip()}")
        post_idx = subprocess.run(
            ["git", "diff", "--cached", "--name-only"], cwd=str(root_res), capture_output=True, text=True, check=False
        )
        if post_idx.returncode != 0:
            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Unable to verify Git index: {post_idx.stderr.strip()}")
        staged = [p.strip() for p in post_idx.stdout.splitlines() if p.strip()]
        if not staged:
            self.sync_queue_commit_sha(bdir.name, bdir)
            return ""
        bad_staged = [p for p in staged if not (p.startswith(allowed_prefixes) and p.endswith(".md"))]
        if bad_staged:
            subprocess.run(["git", "reset", "-q", "HEAD", "--"], cwd=str(root_res), capture_output=True, text=True, check=False)
            raise RuntimeError(
                f"[TOOL-DEVEX-07] Fail-Fast: Aborted parent plan commit with non-mission staged files: {', '.join(bad_staged)}"
            )
        slug = str(parent_slug or "").strip()
        if not slug and (plan_p := bdir / "batch_plan.yaml").is_file():
            loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                slug = next(
                    (str(m.get("slug") or "").strip() for m in (loaded.get("missions") or []) if isinstance(m, dict) and str(m.get("seq") or "") == str(seq)),
                    "",
                )
        msg = self.format_lot_commit_message(bdir, slug or bdir.name)
        ci_res = subprocess.run(["git", "commit", "-m", msg], cwd=str(root_res), capture_output=True, text=True, check=False)
        if ci_res.returncode != 0:
            subprocess.run(["git", "reset", "-q", "HEAD", "--"], cwd=str(root_res), capture_output=True, text=True, check=False)
            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Parent plan commit failed: {ci_res.stderr.strip() or ci_res.stdout.strip()}")
        sha_res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root_res), capture_output=True, text=True, check=False)
        if sha_res.returncode != 0 or not sha_res.stdout.strip():
            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Unable to resolve short HEAD SHA: {sha_res.stderr.strip()}")
        sha = sha_res.stdout.strip()
        if (bdir / "batch_state.parquet").is_file():
            self.update_step_state(bdir, seq, "DONE", exit_code=0, commit_sha=sha)
            self.sync_queue_commit_sha(bdir.name, bdir, commit_sha=sha)
        else:
            self.sync_queue_commit_sha(bdir.name, bdir, commit_sha=sha)
        return sha

    def sync_queue_commit_sha(self: Any, batch_id: str, batch_dir: Path, commit_sha: Optional[str] = None) -> str:
        sha = str(commit_sha or "").strip()
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        if not sha and (state_p := bdir / "batch_state.parquet").is_file():
            s_rows: List[Dict[str, Any]] = pq.read_table(state_p).to_pylist()
            c_shas = [str(r.get("commit_sha") or "").strip() for r in s_rows if str(r.get("commit_sha") or "").strip()]
            if c_shas:
                sha = c_shas[-1]
        if sha and (self.root_dir / "data/batches/batch_queue.parquet").is_file():
            q_rows = self.read_queue_rows(ensure_exists=False)
            if any(str(r.get("batch_id") or "") == batch_id for r in q_rows):
                self.mutate_queue_row(batch_id, updates={"commit_sha": sha})
        return sha
