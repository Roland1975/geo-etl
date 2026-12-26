# tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py
"""[ORCH-BATCH-01] Deterministic READ_ONLY_PLAN -> WRITE_COMMIT auto-spawn mixin with NO_OP_CLEAN and declarative replay_policy."""

import fcntl, os, re, subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import pyarrow.parquet as pq, yaml

from tools.batch_spawn_contract_helpers import (
    AUTO_PLAN_END_MARKER,
    AUTO_PLAN_START_MARKER,
    NO_OP_CLEAN_STATUS,
    extract_manifest_raw_block,
    parse_manifest_envelope,
    validate_manifest_mission_fields,
    validate_replay_and_validation_cmd,
)
from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import (
    _MODE_RO_ANY_RE,
    _MODE_RO_PLAN_RE,
    _MODE_RO_PURE_RE,
    _MODE_WRITE_RE,
)
from tools.mixins.batch_scheduler.mixin_batch_spawn_guards import MAX_SPAWN_DEPTH
from tools.mixins.batch_scheduler.mixin_batch_target_scope import (
    DEFAULT_TARGET_NAME,
    HARNESS_CONTRACT_REL_PATH,
    BatchTargetScopeMixin,
)
from tools.mixins.om_manager.mixin_om_linter import _ALLOWED_CLI_ANGLES, _ANGLE_PLACEHOLDER_RE

MAX_NON_DOC_TARGET_FILES = 15
REQUIRED_VALIDATION_CMD_TOKENS = ("make iso-activate", "make etl", "make capsule-inspect", "compare=")
_MISSION_ID_PREFIX_RE = re.compile(r"^(\d{1,3})_")


class BatchAutoSpawnMixin:
    """[ORCH-BATCH-01] Orthogonal mixin chaining READ_ONLY_PLAN reports to WRITE_COMMIT child batches or NO_OP_CLEAN."""

    @staticmethod
    def extract_auto_plan_manifest(report_text: str, root_dir: Optional[Path] = None, default_target: Optional[str] = None, orchestrator_root: Optional[Path] = None) -> Optional[Dict[str, Any]]:
        """[ORCH-BATCH-01] Extracts and validates AUTO_PLAN_MANIFEST (missions list or status: NO_OP_CLEAN)."""
        raw_block = extract_manifest_raw_block(report_text)
        if raw_block is None:
            return None
        parsed, is_no_op = parse_manifest_envelope(raw_block)
        if is_no_op:
            return parsed
        pkg_orch = Path(__file__).resolve().parents[3]
        eff_orch = Path(orchestrator_root) if orchestrator_root is not None else (Path(root_dir) if (root_dir is not None and (Path(root_dir) / HARNESS_CONTRACT_REL_PATH).is_file()) else pkg_orch)
        eff_root = Path(root_dir) if root_dir is not None else (eff_orch.parent if (eff_orch / "config/ini/orchestrator.ini").is_file() else eff_orch)
        def_t = (default_target or "").strip() or DEFAULT_TARGET_NAME
        seen_slugs: Set[str] = set()
        for idx, item in enumerate(parsed["missions"], start=1):
            validate_manifest_mission_fields(idx, item, seen_slugs, _ANGLE_PLACEHOLDER_RE, _ALLOWED_CLI_ANGLES)
            t_ref = item["target"].strip() if "target" in item else def_t
            t_spec = BatchTargetScopeMixin.resolve_target_spec(eff_root, target_ref=t_ref, orchestrator_root=eff_orch)
            norm_files = BatchTargetScopeMixin.validate_target_file_paths(t_spec, item["target_files"])
            t_pref = "" if t_spec["root_rel"] == "." else f"{t_spec['root_rel']}/"
            non_doc_files = [f for f in norm_files if not (f[len(t_pref):] if t_pref and f.startswith(t_pref) else f).startswith("docs/")]
            if len(non_doc_files) > MAX_NON_DOC_TARGET_FILES:
                raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} targets {len(non_doc_files)} non-docs/ files (max {MAX_NON_DOC_TARGET_FILES}); split 1-to-N.")
            BatchAutoSpawnMixin._validate_replay_and_validation_cmd(idx, item, target_spec=t_spec)
        return parsed

    @staticmethod
    def _validate_replay_and_validation_cmd(idx: int, item: Dict[str, Any], target_spec: Optional[Dict[str, Any]] = None) -> None:
        """[ORCH-BATCH-01] Validates requires_etl_replay and validation_cmd declaratively from target_spec.replay_policy."""
        validate_replay_and_validation_cmd(idx, item, target_spec=target_spec)

    def allocate_next_mission_ids(self: Any, count: int, target_root: Optional[Path] = None) -> List[str]:
        """[ORCH-BATCH-01] Allocates sequential 3-digit one-shot mission IDs starting at 050 within target_root."""
        if count < 1:
            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission ID allocation count must be >= 1, got {count}.")
        t_base = Path(target_root) if target_root is not None else getattr(self, "repo_root", self.root_dir)
        found: List[int] = [49, *(int(m.group(1)) for d in (t_base / "docs/missions", t_base / "docs/missions/_archive") if d.is_dir() for p in d.glob("*.md") if (m := _MISSION_ID_PREFIX_RE.match(p.name)) is not None)]
        start, end = max(found) + 1, max(found) + count
        if end > 999:
            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Allocated mission ID range {start:03d}..{end:03d} exceeds 999.")
        return [f"{i:03d}" for i in range(start, end + 1)]

    def spawn_plan_from_report(self: Any, batch_dir: Path, seq: str, report_path: Optional[Path] = None, auto_start: bool = False, dry_run: bool = False) -> Optional[Dict[str, Any]]:
        """[ORCH-BATCH-01] Spawns child WRITE_COMMIT batches from a READ_ONLY_PLAN report or returns NO_OP_CLEAN cleanly."""
        from tools.agy_run import build_isolated_agy_env
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        plan_p, state_p = bdir / "batch_plan.yaml", bdir / "batch_state.parquet"
        loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8")) if plan_p.is_file() else None
        plan: Dict[str, Any] = loaded if isinstance(loaded, dict) else {}
        parent_batch_id, parent_target = str(plan.get("batch_id") or bdir.name), str(plan.get("target") or DEFAULT_TARGET_NAME).strip() or DEFAULT_TARGET_NAME
        rep_p: Optional[Path] = (report_path if report_path.is_absolute() else (repo_root / report_path)) if report_path is not None else None
        step_dir: Optional[Path] = rep_p.parent if rep_p is not None else None
        if rep_p is None:
            for m_item in (plan.get("missions") or []):
                if isinstance(m_item, dict) and str(m_item.get("seq") or "") == seq and m_item.get("report_file"):
                    rep_p = repo_root / str(m_item["report_file"])
                    step_dir = rep_p.parent
                    break
            if rep_p is None and bdir.is_dir() and (matched_steps := sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())):
                step_dir = matched_steps[0]
                rep_p = step_dir / "final_report.md"
        state_commit = ""
        if state_p.is_file():
            s_row = next((r for r in pq.read_table(state_p).to_pylist() if str(r.get("seq") or "") == seq), None)
            state_commit = str(s_row.get("commit_sha") or "") if s_row is not None else ""
        d_txt = (step_dir / "draft.md").read_text(encoding="utf-8", errors="replace") if (step_dir is not None and (step_dir / "draft.md").is_file()) else ""
        p_txt = (step_dir / "prompt_initio.txt").read_text(encoding="utf-8", errors="replace") if (step_dir is not None and (step_dir / "prompt_initio.txt").is_file()) else ""
        draft_is_write = bool(_MODE_WRITE_RE.search(d_txt))
        is_ro_plan = (state_commit == "READ_ONLY_PLAN") or ((not draft_is_write) and bool(_MODE_RO_PLAN_RE.search(d_txt) or (not _MODE_RO_PURE_RE.search(d_txt) and _MODE_RO_PLAN_RE.search(p_txt))))
        is_ro_any = (state_commit in ("READ_ONLY", "READ_ONLY_PLAN")) or ((not draft_is_write) and bool(_MODE_RO_ANY_RE.search(d_txt) or _MODE_RO_ANY_RE.search(p_txt)))
        if rep_p is None or not rep_p.is_file():
            if is_ro_plan: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' missing report file for mandatory AUTO_PLAN_MANIFEST.")
            return None
        manifest = self.extract_auto_plan_manifest(rep_p.read_text(encoding="utf-8", errors="replace"), root_dir=repo_root, default_target=parent_target, orchestrator_root=orch_root)
        if manifest is None:
            if is_ro_plan: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' completed without mandatory AUTO_PLAN_MANIFEST_START block in '{rep_p.name}'.")
            return None
        q_rows = self.read_queue_rows(ensure_exists=False)
        q_row = next((r for r in q_rows if str(r.get("batch_id") or "") == parent_batch_id), None)
        parent_depth = max(int(plan.get("spawn_depth") or 0), int(q_row.get("spawn_depth") or 0) if q_row is not None else 0)
        if parent_depth >= MAX_SPAWN_DEPTH: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded (parent_batch_id='{parent_batch_id}', spawn_depth={parent_depth}).")
        if not is_ro_any: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn refused — parent step '{seq}' in '{parent_batch_id}' is not READ_ONLY or READ_ONLY_PLAN.")
        if str(manifest.get("status") or "").strip().upper() == NO_OP_CLEAN_STATUS:
            return {"dry_run": bool(dry_run), "status": NO_OP_CLEAN_STATUS, "no_op_clean": True, "reason": str(manifest["reason"]).strip(), "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth, "fail_fast_lot": True, "mission_ids": [], "mission_files": [], "child_batch_dirs": [], "child_batch_ids": [], "child_batch_dir": None, "child_batch_id": "", "parent_commit_sha": ""}
        missions: List[Dict[str, Any]] = manifest["missions"]
        child_specs = [self.resolve_target_spec(repo_root, target_ref=str(m.get("target") or parent_target).strip(), orchestrator_root=orch_root) for m in missions]
        root_abs, rep_abs = repo_root.resolve(), rep_p.resolve()
        parent_report_rel = rep_abs.relative_to(root_abs).as_posix() if rep_abs.is_relative_to(root_abs) else rep_p.as_posix()
        raw_tr = plan.get("target_runs")
        runs_str = ",".join(str(r["run_id"]) for r in raw_tr if isinstance(r, dict) and r.get("run_id")) if isinstance(raw_tr, list) else None
        if dry_run:
            next_id_by_target: Dict[str, int] = {}; allocated_ids: List[str] = []; m_files: List[str] = []
            for m, c_spec in zip(missions, child_specs):
                t_key, c_root = str(c_spec["name"]), Path(c_spec["root_dir"])
                if t_key not in next_id_by_target: next_id_by_target[t_key] = int(self.allocate_next_mission_ids(1, target_root=c_root)[0])
                mid_n = next_id_by_target[t_key]; next_id_by_target[t_key] = mid_n + 1
                if mid_n > 999: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Allocated mission ID {mid_n:03d} exceeds 999.")
                allocated_ids.append(f"{mid_n:03d}"); m_files.append(f"{str(c_spec['missions_rel']).rstrip('/')}/{mid_n:03d}_{m['slug']}.md")
            return {"dry_run": True, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": m_files, "child_batch_dirs": [], "child_batch_ids": [], "child_batch_dir": None, "child_batch_id": "", "parent_commit_sha": ""}
        batches_dir = repo_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        written_paths: List[Path] = []; created_child_dirs: List[Path] = []; mission_files: List[str] = []; child_dirs: List[str] = []; child_ids: List[str] = []; allocated_ids = []
        uniq_specs = list({str(cs["name"]): cs for cs in child_specs}.values())
        run_hook: Any = lambda cs, cmd: (AgyDockerExecMixin.run_container_command(str(cs["docker_container"]), cmd, workdir="/app", timeout_s=120.0) if str(cs.get("docker_container") or "").strip() else subprocess.run(["sh", "-c", cmd], cwd=str(Path(cs["root_dir"])), env=build_isolated_agy_env(root_dir=(repo_root / cs["pythonpath_rel"]).resolve()), capture_output=True, text=True, timeout=120.0, check=False))
        with open(batches_dir / "batch_spawn.lock", "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                live_q = self.read_queue_rows(ensure_exists=False)
                if (existing := self.find_existing_spawned_children(parent_batch_id, seq, parent_report_rel, live_q, parent_depth + 1)) is not None:
                    print(f"⏭️ [BATCH AUTO-SPAWN SKIPPED] parent={parent_batch_id} seq={seq} already spawned -> children={','.join(existing['child_batch_ids'])}"); return existing
                try:
                    next_id_by_target = {}
                    for spec, c_spec in zip(missions, child_specs):
                        t_key, c_root = str(c_spec["name"]), Path(c_spec["root_dir"])
                        if t_key not in next_id_by_target: next_id_by_target[t_key] = int(self.allocate_next_mission_ids(1, target_root=c_root)[0])
                        mid_n = next_id_by_target[t_key]; next_id_by_target[t_key] = mid_n + 1
                        if mid_n > 999: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Allocated mission ID {mid_n:03d} exceeds 999.")
                        mid, fname = f"{mid_n:03d}", f"{mid_n:03d}_{spec['slug']}.md"; c_mdir = c_root / "docs/missions"; c_mdir.mkdir(parents=True, exist_ok=True)
                        dst_p, tmp_p = c_mdir / fname, c_mdir / f".{fname}.tmp.{os.getpid()}"
                        tmp_p.write_text(self.render_spawned_mission_markdown(mid, spec, parent_batch_id, parent_report_rel, target_name=c_spec["name"]), encoding="utf-8")
                        os.replace(tmp_p, dst_p); written_paths.append(dst_p); allocated_ids.append(mid)
                        dst_res = dst_p.resolve(); mission_files.append(dst_res.relative_to(root_abs).as_posix() if dst_res.is_relative_to(root_abs) else f"{str(c_spec['missions_rel']).rstrip('/')}/{fname}")
                    for cs in uniq_specs:
                        for hk in ("sync_headers_command", "tree_command"):
                            if (h_cmd := str(cs.get(hk) or "").strip()):
                                h_res = run_hook(cs, h_cmd)
                                if h_res.returncode != 0: raise RuntimeError(f"[ORCH-BATCH-01] Target hook '{hk}' failed for '{cs['name']}' (rc={h_res.returncode}): {(h_res.stderr or h_res.stdout).strip()}")
                    for idx, (mid, spec, c_spec) in enumerate(zip(allocated_ids, missions, child_specs)):
                        inv_model, run_model, prop_effort, prop_to, prop_ito = self.resolve_spawn_parent_settings(plan, manifest, q_row=q_row, mission_spec=spec)
                        c_dir = self.plan_batch(mid, runs_str=(runs_str or None) if c_spec["supports_etl_replay"] else None, effort=prop_effort, inv_model=inv_model, run_model=run_model, auto_start=bool(auto_start and idx == len(allocated_ids) - 1), spawn_depth=parent_depth + 1, fail_fast_lot=True, parent_batch_id=parent_batch_id, parent_report_rel=parent_report_rel, parent_seq=seq, timeout=prop_to, idle_timeout=prop_ito, target=c_spec["name"])
                        created_child_dirs.append(c_dir); child_dirs.append(c_dir.as_posix()); child_ids.append(c_dir.name)
                    parent_slug = next((str(m.get("slug") or "").strip() for m in (plan.get("missions") or []) if isinstance(m, dict) and str(m.get("seq") or "") == str(seq)), "") or (step_dir.name if step_dir is not None else "")
                    parent_commit_sha = self.commit_parent_plan_missions(bdir, seq, written_paths, parent_slug=parent_slug)
                except Exception as exc:
                    self.rollback_partial_spawn(written_paths, created_child_dirs)
                    for cs in uniq_specs:
                        if (t_cmd := str(cs.get("tree_command") or "").strip()):
                            try: run_hook(cs, t_cmd)
                            except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired): pass
                    if isinstance(exc, ValueError): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn rollback ({parent_batch_id}/{seq}): {exc}") from exc
                    raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn rollback ({parent_batch_id}/{seq}): {exc}") from exc
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        print(f"🌱 [BATCH AUTO-SPAWNED] parent={parent_batch_id} -> children={','.join(child_ids)} (depth={parent_depth + 1}, ids={','.join(allocated_ids)}{f', commit={parent_commit_sha}' if parent_commit_sha else ''})")
        return {"dry_run": False, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": mission_files, "child_batch_dirs": child_dirs, "child_batch_ids": child_ids, "child_batch_dir": child_dirs[0], "child_batch_id": child_ids[0], "parent_commit_sha": parent_commit_sha}
