# tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Deterministic READ_ONLY_PLAN (and legacy READ_ONLY) -> WRITE_COMMIT auto-spawn mixin (max_spawn_depth = 1)."""

import fcntl, os, re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import pyarrow.parquet as pq, yaml

from tools.export_codebase import sync_repo_tree
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_ANY_RE, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_batch_spawn_guards import MAX_SPAWN_DEPTH
from tools.mixins.om_manager.mixin_om_linter import _ALLOWED_CLI_ANGLES, _ANGLE_PLACEHOLDER_RE
from tools.sync_headers import sync_all_headers

AUTO_PLAN_START_MARKER = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
AUTO_PLAN_END_MARKER = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
MAX_NON_DOC_TARGET_FILES = 15
REQUIRED_VALIDATION_CMD_TOKENS = ("make iso-activate", "make etl", "make capsule-inspect", "compare=")
_REQUIRED_MANIFEST_KEYS = ("slug", "title", "context_source", "objectives", "target_files", "ssot_specs", "requires_etl_replay", "validation_cmd")
_SPAWN_SLUG_RE, _MISSION_ID_PREFIX_RE = re.compile(r"^[a-z0-9_]+$"), re.compile(r"^(\d{1,3})_")
_FENCED_YAML_RE, _MANIFEST_RO_FORBIDDEN_RE = re.compile(r"^```(?:ya?ml)?\s*\n([\s\S]*?)\n```\s*$", re.IGNORECASE), re.compile(r"MODE:\s*READ_ONLY(?:_PLAN)?\b", re.IGNORECASE)
_OUTER_FENCE_RE = re.compile(r"^([`~]{3,})(.*)$")


class BatchAutoSpawnMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin chaining READ_ONLY_PLAN (and legacy READ_ONLY) reports to WRITE_COMMIT child batches."""

    @staticmethod
    def extract_auto_plan_manifest(report_text: str) -> Optional[Dict[str, Any]]:
        blocks: List[str] = []
        buf: List[str] = []
        fence_char: Optional[str] = None
        fence_len, in_block = 0, False
        for line in report_text.splitlines():
            s = line.strip()
            if not in_block:
                if (mf := _OUTER_FENCE_RE.match(s)) is not None:
                    ch, ln, tail = mf.group(1)[0], len(mf.group(1)), mf.group(2).strip()
                    if fence_char is None: fence_char, fence_len = ch, ln
                    elif ch == fence_char and ln >= fence_len and not tail: fence_char, fence_len = None, 0
                elif fence_char is None and s == AUTO_PLAN_START_MARKER: in_block, buf = True, []
            elif s == AUTO_PLAN_START_MARKER:
                raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Nested AUTO_PLAN_MANIFEST_START marker inside open block.")
            elif s == AUTO_PLAN_END_MARKER:
                blocks.append("\n".join(buf).strip()); in_block, buf = False, []
            else: buf.append(line)
        if in_block: raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Unclosed AUTO_PLAN_MANIFEST_START block in report.")
        if not blocks: return None
        if len(blocks) > 1: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Multiple ({len(blocks)}) AUTO_PLAN_MANIFEST blocks found in report; expected exactly 1.")
        raw_block = blocks[0]
        if _MANIFEST_RO_FORBIDDEN_RE.search(raw_block):
            raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Auto-spawn manifest must not declare MODE: READ_ONLY or MODE: READ_ONLY_PLAN.")
        if (m_fence := _FENCED_YAML_RE.match(raw_block)) is not None:
            raw_block = m_fence.group(1).strip()
        try:
            parsed = yaml.safe_load(raw_block)
        except yaml.YAMLError as exc:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Invalid YAML in AUTO_PLAN_MANIFEST: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("[TOOL-DEVEX-07] Fail-Fast: AUTO_PLAN_MANIFEST root must be a YAML mapping.")
        top_mode = parsed.get("mode")
        if top_mode is None or str(top_mode).strip().upper() != "WRITE_COMMIT":
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: AUTO_PLAN_MANIFEST requires top-level mode: WRITE_COMMIT, got '{top_mode}'.")
        missions = parsed.get("missions")
        if not isinstance(missions, list) or not missions:
            raise ValueError("[TOOL-DEVEX-07] Fail-Fast: AUTO_PLAN_MANIFEST must contain a non-empty 'missions' list.")
        seen_slugs: Set[str] = set()
        for idx, item in enumerate(missions, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} in AUTO_PLAN_MANIFEST must be a mapping.")
            if (m_mode := item.get("mode")) is not None and str(m_mode).strip().upper() != "WRITE_COMMIT":
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} mode must be WRITE_COMMIT, got '{m_mode}'.")
            missing = [k for k in _REQUIRED_MANIFEST_KEYS if k not in item]
            if missing:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} missing required keys: {missing}.")
            slug = item["slug"]
            if not isinstance(slug, str) or not _SPAWN_SLUG_RE.match(slug): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} invalid slug '{slug}' (expected ^[a-z0-9_]+$).")
            if slug in seen_slugs: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Duplicate mission slug '{slug}' in AUTO_PLAN_MANIFEST (mission #{idx}).")
            seen_slugs.add(slug)
            for str_k in ("title", "context_source", "validation_cmd"):
                if not isinstance(item[str_k], str) or not item[str_k].strip():
                    raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key '{str_k}' must be a non-empty string.")
            for list_k in ("objectives", "target_files", "ssot_specs"):
                val = item[list_k]
                if not isinstance(val, list) or not val or any(not isinstance(x, str) or not x.strip() for x in val):
                    raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key '{list_k}' must be a non-empty list of non-empty strings.")
            bad_angles = sorted({f"<{m.group(1)}>" for txt in (item["title"], item["context_source"], item["validation_cmd"], *item["objectives"]) for m in _ANGLE_PLACEHOLDER_RE.finditer(txt) if f"<{m.group(1)}>" not in _ALLOWED_CLI_ANGLES})
            if bad_angles:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} unresolved angle placeholder(s) in title/context_source/validation_cmd/objectives: {bad_angles[:5]} (use {{var}} or explicit names).")
            non_doc_files = [f for f in item["target_files"] if not f.strip().startswith("docs/")]
            if len(non_doc_files) > MAX_NON_DOC_TARGET_FILES:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} targets {len(non_doc_files)} non-docs/ files (max {MAX_NON_DOC_TARGET_FILES}); split 1-to-N.")
            if item["requires_etl_replay"] is not True:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'requires_etl_replay' must be strictly true (ISO replay mandatory).")
            missing_v = [tok for tok in REQUIRED_VALIDATION_CMD_TOKENS if tok not in item["validation_cmd"]]
            if missing_v:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'validation_cmd' violates iso_replay_rule (missing {missing_v}).")
        return parsed

    def allocate_next_mission_ids(self: Any, count: int) -> List[str]:
        if count < 1:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission ID allocation count must be >= 1, got {count}.")
        found: List[int] = [49]
        for scan_dir in (self.root_dir / "docs/missions", self.root_dir / "docs/missions/_archive"):
            if scan_dir.is_dir():
                for md_p in scan_dir.glob("*.md"):
                    if (m := _MISSION_ID_PREFIX_RE.match(md_p.name)) is not None:
                        found.append(int(m.group(1)))
        start, end = max(found) + 1, max(found) + count
        if end > 999:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Allocated mission ID range {start:03d}..{end:03d} exceeds 999.")
        return [f"{i:03d}" for i in range(start, end + 1)]

    def spawn_plan_from_report(self: Any, batch_dir: Path, seq: str, report_path: Optional[Path] = None, auto_start: bool = False, dry_run: bool = False) -> Optional[Dict[str, Any]]:
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        plan_p, state_p = bdir / "batch_plan.yaml", bdir / "batch_state.parquet"
        plan: Dict[str, Any] = {}
        if plan_p.is_file() and isinstance((loaded := yaml.safe_load(plan_p.read_text(encoding="utf-8"))), dict):
            plan = loaded
        parent_batch_id = str(plan.get("batch_id") or bdir.name)
        rep_p: Optional[Path] = (report_path if report_path.is_absolute() else (self.root_dir / report_path)) if report_path is not None else None
        step_dir: Optional[Path] = rep_p.parent if rep_p is not None else None
        if rep_p is None:
            for m_item in (plan.get("missions") or []):
                if isinstance(m_item, dict) and str(m_item.get("seq") or "") == seq and m_item.get("report_file"):
                    rep_p = self.root_dir / str(m_item["report_file"]); step_dir = rep_p.parent; break
            if rep_p is None and bdir.is_dir() and (matched_steps := sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())):
                step_dir = matched_steps[0]; rep_p = step_dir / "final_report.md"
        state_commit = ""
        if state_p.is_file():
            s_row = next((r for r in pq.read_table(state_p).to_pylist() if str(r.get("seq") or "") == seq), None)
            state_commit = str(s_row.get("commit_sha") or "") if s_row is not None else ""
        state_is_ro_plan, state_is_ro = state_commit == "READ_ONLY_PLAN", state_commit in ("READ_ONLY", "READ_ONLY_PLAN")
        d_txt = (step_dir / "draft.md").read_text(encoding="utf-8", errors="replace") if (step_dir is not None and (step_dir / "draft.md").is_file()) else ""
        p_txt = (step_dir / "prompt_initio.txt").read_text(encoding="utf-8", errors="replace") if (step_dir is not None and (step_dir / "prompt_initio.txt").is_file()) else ""
        draft_is_write = bool(_MODE_WRITE_RE.search(d_txt))
        draft_is_ro_plan = (not draft_is_write) and bool(_MODE_RO_PLAN_RE.search(d_txt) or (not _MODE_RO_PURE_RE.search(d_txt) and _MODE_RO_PLAN_RE.search(p_txt)))
        draft_is_ro = (not draft_is_write) and bool(_MODE_RO_ANY_RE.search(d_txt) or _MODE_RO_ANY_RE.search(p_txt))
        is_ro_plan, is_ro_any = (state_is_ro_plan or draft_is_ro_plan), (state_is_ro or draft_is_ro)
        if rep_p is None or not rep_p.is_file():
            if is_ro_plan:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' missing report file for mandatory AUTO_PLAN_MANIFEST.")
            return None
        manifest = self.extract_auto_plan_manifest(rep_p.read_text(encoding="utf-8", errors="replace"))
        if manifest is None:
            if is_ro_plan:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' completed without mandatory AUTO_PLAN_MANIFEST_START block in '{rep_p.name}'.")
            return None
        plan_depth = int(plan.get("spawn_depth") or 0)
        q_rows = self.read_queue_rows(ensure_exists=False)
        q_row = next((r for r in q_rows if str(r.get("batch_id") or "") == parent_batch_id), None)
        parent_depth = max(plan_depth, int(q_row.get("spawn_depth") or 0) if q_row is not None else 0)
        if parent_depth >= MAX_SPAWN_DEPTH:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded (parent_batch_id='{parent_batch_id}', spawn_depth={parent_depth}).")
        if not is_ro_any:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn refused — parent step '{seq}' in '{parent_batch_id}' is not READ_ONLY or READ_ONLY_PLAN.")
        missions: List[Dict[str, Any]] = manifest["missions"]
        root_abs, rep_abs = self.root_dir.resolve(), rep_p.resolve()
        parent_report_rel = rep_abs.relative_to(root_abs).as_posix() if rep_abs.is_relative_to(root_abs) else rep_p.as_posix()
        raw_tr = plan.get("target_runs")
        runs_str = ",".join(str(r["run_id"]) for r in raw_tr if isinstance(r, dict) and r.get("run_id")) if isinstance(raw_tr, list) else None
        inv_model, run_model, prop_effort, prop_to, prop_ito = self.resolve_spawn_parent_settings(plan, manifest, q_row=q_row)
        if dry_run:
            allocated_ids = self.allocate_next_mission_ids(len(missions))
            m_files = [f"docs/missions/{mid}_{m['slug']}.md" for mid, m in zip(allocated_ids, missions)]
            return {"dry_run": True, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": m_files, "child_batch_dirs": [], "child_batch_ids": [], "child_batch_dir": None, "child_batch_id": "", "parent_commit_sha": ""}
        batches_dir, missions_dir = self.root_dir / "data/batches", self.root_dir / "docs/missions"
        batches_dir.mkdir(parents=True, exist_ok=True); missions_dir.mkdir(parents=True, exist_ok=True)
        written_paths: List[Path] = []; created_child_dirs: List[Path] = []; mission_files: List[str] = []; child_dirs: List[str] = []; child_ids: List[str] = []
        with open(batches_dir / "batch_spawn.lock", "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                live_q = self.read_queue_rows(ensure_exists=False)
                if (existing := self.find_existing_spawned_children(parent_batch_id, seq, parent_report_rel, live_q, parent_depth + 1)) is not None:
                    print(f"⏭️ [BATCH AUTO-SPAWN SKIPPED] parent={parent_batch_id} seq={seq} already spawned -> children={','.join(existing['child_batch_ids'])}")
                    return existing
                try:
                    allocated_ids = self.allocate_next_mission_ids(len(missions))
                    for mid, spec in zip(allocated_ids, missions):
                        fname = f"{mid}_{spec['slug']}.md"; dst_p = missions_dir / fname; tmp_p = missions_dir / f".{fname}.tmp.{os.getpid()}"
                        tmp_p.write_text(self.render_spawned_mission_markdown(mid, spec, parent_batch_id, parent_report_rel), encoding="utf-8")
                        os.replace(tmp_p, dst_p); written_paths.append(dst_p); mission_files.append(f"docs/missions/{fname}")
                    sync_all_headers(self.root_dir); sync_repo_tree(self.root_dir)
                    for idx, mid in enumerate(allocated_ids):
                        c_dir = self.plan_batch(
                            mid, runs_str=runs_str or None, effort=prop_effort, inv_model=inv_model, run_model=run_model,
                            auto_start=bool(auto_start and idx == len(allocated_ids) - 1), spawn_depth=parent_depth + 1, fail_fast_lot=True,
                            parent_batch_id=parent_batch_id, parent_report_rel=parent_report_rel, parent_seq=seq, timeout=prop_to, idle_timeout=prop_ito,
                        )
                        created_child_dirs.append(c_dir); child_dirs.append(c_dir.as_posix()); child_ids.append(c_dir.name)
                    parent_slug = next((str(m.get("slug") or "").strip() for m in (plan.get("missions") or []) if isinstance(m, dict) and str(m.get("seq") or "") == str(seq)), "") or (step_dir.name if step_dir is not None else "")
                    parent_commit_sha = self.commit_parent_plan_missions(bdir, seq, written_paths, parent_slug=parent_slug)
                except Exception as exc:
                    self.rollback_partial_spawn(written_paths, created_child_dirs)
                    sync_repo_tree(self.root_dir)
                    raw_msg = str(exc)
                    if isinstance(exc, ValueError):
                        raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn rollback ({parent_batch_id}/{seq}): {raw_msg}") from exc
                    raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn rollback ({parent_batch_id}/{seq}): {raw_msg}") from exc
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        print(f"🌱 [BATCH AUTO-SPAWNED] parent={parent_batch_id} -> children={','.join(child_ids)} (depth={parent_depth + 1}, ids={','.join(allocated_ids)}{f', commit={parent_commit_sha}' if parent_commit_sha else ''})")
        return {"dry_run": False, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": mission_files, "child_batch_dirs": child_dirs, "child_batch_ids": child_ids, "child_batch_dir": child_dirs[0], "child_batch_id": child_ids[0], "parent_commit_sha": parent_commit_sha}
