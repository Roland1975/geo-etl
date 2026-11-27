# tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Deterministic READ_ONLY_PLAN (and legacy READ_ONLY) -> WRITE_COMMIT auto-spawn mixin (max_spawn_depth = 1)."""

import fcntl, os, re
from pathlib import Path
from typing import Any, Dict, List, Optional
import pyarrow.parquet as pq, yaml

from tools.export_codebase import sync_repo_tree
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_ANY_RE, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.sync_headers import sync_all_headers

AUTO_PLAN_START_MARKER = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
AUTO_PLAN_END_MARKER = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
MAX_SPAWN_DEPTH = 1
MAX_NON_DOC_TARGET_FILES = 15
_REQUIRED_MANIFEST_KEYS = ("slug", "title", "context_source", "objectives", "target_files", "ssot_specs", "requires_etl_replay", "validation_cmd")
_SPAWN_SLUG_RE, _MISSION_ID_PREFIX_RE = re.compile(r"^[a-z0-9_]+$"), re.compile(r"^(\d{1,3})_")
_FENCED_YAML_RE, _MANIFEST_RO_FORBIDDEN_RE = re.compile(r"^```(?:ya?ml)?\s*\n([\s\S]*?)\n```\s*$", re.IGNORECASE), re.compile(r"MODE:\s*READ_ONLY(?:_PLAN)?\b", re.IGNORECASE)


class BatchAutoSpawnMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin chaining READ_ONLY_PLAN (and legacy READ_ONLY) reports to WRITE_COMMIT child batches."""

    @staticmethod
    def extract_auto_plan_manifest(report_text: str) -> Optional[Dict[str, Any]]:
        if AUTO_PLAN_START_MARKER not in report_text:
            return None
        start_idx = report_text.index(AUTO_PLAN_START_MARKER) + len(AUTO_PLAN_START_MARKER)
        end_idx = report_text.find(AUTO_PLAN_END_MARKER, start_idx)
        if end_idx < 0:
            raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Unclosed AUTO_PLAN_MANIFEST_START block in report.")
        raw_block = report_text[start_idx:end_idx].strip()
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
        for idx, item in enumerate(missions, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} in AUTO_PLAN_MANIFEST must be a mapping.")
            if (m_mode := item.get("mode")) is not None and str(m_mode).strip().upper() != "WRITE_COMMIT":
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} mode must be WRITE_COMMIT, got '{m_mode}'.")
            missing = [k for k in _REQUIRED_MANIFEST_KEYS if k not in item]
            if missing:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} missing required keys: {missing}.")
            slug = item["slug"]
            if not isinstance(slug, str) or not _SPAWN_SLUG_RE.match(slug):
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} invalid slug '{slug}' (expected ^[a-z0-9_]+$).")
            for str_k in ("title", "context_source", "validation_cmd"):
                if not isinstance(item[str_k], str) or not item[str_k].strip():
                    raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key '{str_k}' must be a non-empty string.")
            for list_k in ("objectives", "target_files", "ssot_specs"):
                val = item[list_k]
                if not isinstance(val, list) or not val or any(not isinstance(x, str) or not x.strip() for x in val):
                    raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key '{list_k}' must be a non-empty list of non-empty strings.")
            non_doc_files = [f for f in item["target_files"] if not f.strip().startswith("docs/")]
            if len(non_doc_files) > MAX_NON_DOC_TARGET_FILES:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} targets {len(non_doc_files)} non-docs/ files (max {MAX_NON_DOC_TARGET_FILES}); split 1-to-N.")
            if item["requires_etl_replay"] is not True:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'requires_etl_replay' must be strictly true (ISO replay mandatory).")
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
        start = max(found) + 1
        end = start + count - 1
        if end > 999:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Allocated mission ID range {start:03d}..{end:03d} exceeds 999.")
        return [f"{i:03d}" for i in range(start, end + 1)]

    @staticmethod
    def render_spawned_mission_markdown(mission_id: str, spec: Dict[str, Any], parent_batch_id: str, parent_report_rel: str) -> str:
        rel_path = f"docs/missions/{mission_id}_{str(spec['slug']).strip()}.md"
        objectives_md = "\n".join(f"- {obj.strip()}" for obj in spec["objectives"])
        files_md = "\n".join(f"- `{fp.strip()}`" for fp in spec["target_files"])
        specs_md = ", ".join(f"`{s.strip()}`" for s in spec["ssot_specs"])
        replay_flag = "true" if spec["requires_etl_replay"] else "false"
        return (
            f"# {rel_path}\n# Mission {mission_id} [WRITE_COMMIT] — {str(spec['title']).strip()}\n"
            "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n\n"
            f"## Contexte & Filiation\n- **Parent Batch** : `{parent_batch_id}` (depth `{MAX_SPAWN_DEPTH}`)\n- **Parent Report** : `{parent_report_rel}`\n"
            f"- **Source** : {str(spec['context_source']).strip()}\n- **SSOT Specs** : {specs_md}\n- **Requires ETL Replay** : `{replay_flag}`\n\n"
            f"## Objectifs\n{objectives_md}\n\n## Fichiers Cibles\n{files_md}\n\n## Validation\n- `{str(spec['validation_cmd']).strip()}`\n"
        )

    def spawn_plan_from_report(self: Any, batch_dir: Path, seq: str, report_path: Optional[Path] = None, auto_start: bool = False, dry_run: bool = False) -> Optional[Dict[str, Any]]:
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        plan_p, state_p = bdir / "batch_plan.yaml", bdir / "batch_state.parquet"
        plan: Dict[str, Any] = {}
        if plan_p.is_file():
            loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                plan = loaded
        parent_batch_id = str(plan.get("batch_id") or bdir.name)
        rep_p: Optional[Path] = (report_path if report_path.is_absolute() else (self.root_dir / report_path)) if report_path is not None else None
        step_dir: Optional[Path] = rep_p.parent if rep_p is not None else None
        if rep_p is None:
            for m_item in (plan.get("missions") or []):
                if isinstance(m_item, dict) and str(m_item.get("seq") or "") == seq and m_item.get("report_file"):
                    rep_p = self.root_dir / str(m_item["report_file"])
                    step_dir = rep_p.parent
                    break
            if rep_p is None and bdir.is_dir():
                matched_steps = sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())
                if matched_steps:
                    step_dir = matched_steps[0]
                    rep_p = step_dir / "final_report.md"
        state_commit = ""
        if state_p.is_file():
            s_rows = pq.read_table(state_p).to_pylist()
            s_row = next((r for r in s_rows if str(r.get("seq") or "") == seq), None)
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
        report_text = rep_p.read_text(encoding="utf-8", errors="replace")
        if AUTO_PLAN_START_MARKER not in report_text:
            if is_ro_plan:
                raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' completed without mandatory AUTO_PLAN_MANIFEST_START block in '{rep_p.name}'.")
            return None
        manifest = self.extract_auto_plan_manifest(report_text)
        if manifest is None:
            return None
        plan_depth = int(plan.get("spawn_depth") or 0)
        q_rows = self.read_queue_rows(ensure_exists=False)
        q_row = next((r for r in q_rows if str(r.get("batch_id") or "") == parent_batch_id), None)
        queue_depth = int(q_row.get("spawn_depth") or 0) if q_row is not None else 0
        parent_depth = max(plan_depth, queue_depth)
        if parent_depth >= MAX_SPAWN_DEPTH:
            raise ValueError(
                f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded "
                f"(parent_batch_id='{parent_batch_id}', spawn_depth={parent_depth})."
            )
        if not is_ro_any:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn refused — parent step '{seq}' in '{parent_batch_id}' is not READ_ONLY or READ_ONLY_PLAN.")
        missions: List[Dict[str, Any]] = manifest["missions"]
        root_abs, rep_abs = self.root_dir.resolve(), rep_p.resolve()
        parent_report_rel = rep_abs.relative_to(root_abs).as_posix() if rep_abs.is_relative_to(root_abs) else rep_p.as_posix()
        raw_tr = plan.get("target_runs")
        runs_str = ",".join(str(r["run_id"]) for r in raw_tr if isinstance(r, dict) and r.get("run_id")) if isinstance(raw_tr, list) else None
        inv_model = str(manifest.get("inv_model") or plan.get("inv_model") or "") or None
        run_model = str(manifest.get("run_model") or plan.get("run_model") or "") or None
        if dry_run:
            allocated_ids = self.allocate_next_mission_ids(len(missions))
            m_files = [f"docs/missions/{mid}_{m['slug']}.md" for mid, m in zip(allocated_ids, missions)]
            return {"dry_run": True, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": m_files, "child_batch_dirs": [], "child_batch_ids": [], "child_batch_dir": None, "child_batch_id": ""}
        batches_dir = self.root_dir / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        missions_dir = self.root_dir / "docs/missions"
        missions_dir.mkdir(parents=True, exist_ok=True)
        spawn_lock_path = batches_dir / "batch_spawn.lock"
        mission_files: List[str] = []
        with open(spawn_lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                allocated_ids = self.allocate_next_mission_ids(len(missions))
                for mid, spec in zip(allocated_ids, missions):
                    fname = f"{mid}_{spec['slug']}.md"
                    dst_p = missions_dir / fname
                    tmp_p = missions_dir / f".{fname}.tmp.{os.getpid()}"
                    tmp_p.write_text(self.render_spawned_mission_markdown(mid, spec, parent_batch_id, parent_report_rel), encoding="utf-8")
                    os.replace(tmp_p, dst_p)
                    mission_files.append(f"docs/missions/{fname}")
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        sync_all_headers(self.root_dir)
        sync_repo_tree(self.root_dir)
        child_dirs: List[str] = []
        child_ids: List[str] = []
        for mid in allocated_ids:
            c_dir = self.plan_batch(
                mid,
                runs_str=runs_str or None,
                inv_model=inv_model,
                run_model=run_model,
                auto_start=auto_start,
                spawn_depth=parent_depth + 1,
                fail_fast_lot=True,
                parent_batch_id=parent_batch_id,
                parent_report_rel=parent_report_rel,
            )
            child_dirs.append(c_dir.as_posix())
            child_ids.append(c_dir.name)
        print(f"🌱 [BATCH AUTO-SPAWNED] parent={parent_batch_id} -> children={','.join(child_ids)} (depth={parent_depth + 1}, ids={','.join(allocated_ids)})")
        return {"dry_run": False, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": mission_files, "child_batch_dirs": child_dirs, "child_batch_ids": child_ids, "child_batch_dir": child_dirs[0], "child_batch_id": child_ids[0]}
