# tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py
"""[ORCH-BATCH-01] Deterministic READ_ONLY_PLAN -> WRITE_COMMIT auto-spawn mixin with NO_OP_CLEAN and declarative replay_policy."""

import fcntl, os, re, subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import pyarrow.parquet as pq, yaml

from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_ANY_RE, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_batch_spawn_guards import MAX_SPAWN_DEPTH
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME, HARNESS_CONTRACT_REL_PATH, BatchTargetScopeMixin
from tools.mixins.om_manager.mixin_om_linter import _ALLOWED_CLI_ANGLES, _ANGLE_PLACEHOLDER_RE

AUTO_PLAN_START_MARKER = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
AUTO_PLAN_END_MARKER = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
MAX_NON_DOC_TARGET_FILES = 15
REQUIRED_VALIDATION_CMD_TOKENS = ("make iso-activate", "make etl", "make capsule-inspect", "compare=")
NO_OP_CLEAN_STATUS = "NO_OP_CLEAN"
_REQUIRED_MANIFEST_KEYS = ("slug", "title", "context_source", "objectives", "target_files", "ssot_specs", "requires_etl_replay", "validation_cmd")
_SPAWN_SLUG_RE, _MISSION_ID_PREFIX_RE = re.compile(r"^[a-z0-9_]+$"), re.compile(r"^(\d{1,3})_")
_FENCED_YAML_RE = re.compile(r"^```(?:ya?ml)?\s*\n([\s\S]*?)\n```\s*$", re.IGNORECASE)
_MANIFEST_RO_FORBIDDEN_RE = re.compile(r"MODE:\s*READ_ONLY(?:_PLAN)?\b", re.IGNORECASE)
_OUTER_FENCE_RE = re.compile(r"^([`~]{3,})(.*)$")


class BatchAutoSpawnMixin:
    """[ORCH-BATCH-01] Orthogonal mixin chaining READ_ONLY_PLAN reports to WRITE_COMMIT child batches or NO_OP_CLEAN."""

    @staticmethod
    def extract_auto_plan_manifest(report_text: str, root_dir: Optional[Path] = None, default_target: Optional[str] = None, orchestrator_root: Optional[Path] = None) -> Optional[Dict[str, Any]]:
        """[ORCH-BATCH-01] Extracts and validates AUTO_PLAN_MANIFEST (missions list or status: NO_OP_CLEAN)."""
        blocks: List[str] = []; buf: List[str] = []; fence_char: Optional[str] = None; fence_len, in_block = 0, False
        for line in report_text.splitlines():
            s = line.strip()
            if not in_block:
                if (mf := _OUTER_FENCE_RE.match(s)) is not None:
                    ch, ln, tail = mf.group(1)[0], len(mf.group(1)), mf.group(2).strip()
                    if fence_char is None: fence_char, fence_len = ch, ln
                    elif ch == fence_char and ln >= fence_len and not tail: fence_char, fence_len = None, 0
                elif fence_char is None and s == AUTO_PLAN_START_MARKER: in_block, buf = True, []
            elif s == AUTO_PLAN_START_MARKER: raise ValueError("[ORCH-BATCH-01] Fail-Fast: Nested AUTO_PLAN_MANIFEST_START marker inside open block.")
            elif s == AUTO_PLAN_END_MARKER: blocks.append("\n".join(buf).strip()); in_block, buf = False, []
            else: buf.append(line)
        if in_block: raise ValueError("[ORCH-BATCH-01] Fail-Fast: Unclosed AUTO_PLAN_MANIFEST_START block in report.")
        if not blocks: return None
        if len(blocks) > 1: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Multiple ({len(blocks)}) AUTO_PLAN_MANIFEST blocks found in report; expected exactly 1.")
        raw_block = blocks[0]
        if _MANIFEST_RO_FORBIDDEN_RE.search(raw_block): raise ValueError("[ORCH-BATCH-01] Fail-Fast: Auto-spawn manifest must not declare MODE: READ_ONLY or MODE: READ_ONLY_PLAN.")
        if (m_fence := _FENCED_YAML_RE.match(raw_block)) is not None: raw_block = m_fence.group(1).strip()
        try: parsed = yaml.safe_load(raw_block)
        except yaml.YAMLError as exc: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Invalid YAML in AUTO_PLAN_MANIFEST: {exc}") from exc
        if not isinstance(parsed, dict): raise ValueError("[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST root must be a YAML mapping.")
        top_mode = parsed.get("mode")
        if top_mode is None or str(top_mode).strip().upper() != "WRITE_COMMIT": raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST requires top-level mode: WRITE_COMMIT, got '{top_mode}'.")
        raw_status, missions = str(parsed.get("status") or "").strip().upper(), parsed.get("missions")
        if raw_status == NO_OP_CLEAN_STATUS:
            if not isinstance(missions, list) or len(missions) != 0: raise ValueError("[ORCH-BATCH-01] Fail-Fast: NO_OP_CLEAN manifest must declare strictly empty 'missions: []'.")
            if not isinstance(parsed.get("reason"), str) or not str(parsed["reason"]).strip(): raise ValueError("[ORCH-BATCH-01] Fail-Fast: NO_OP_CLEAN manifest requires a non-empty 'reason' string.")
            return parsed
        if raw_status: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Unsupported AUTO_PLAN_MANIFEST status '{raw_status}' (expected '{NO_OP_CLEAN_STATUS}' or omitted).")
        if not isinstance(missions, list) or not missions: raise ValueError("[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST must contain a non-empty 'missions' list.")
        pkg_orch = Path(__file__).resolve().parents[3]
        eff_orch = Path(orchestrator_root) if orchestrator_root is not None else (Path(root_dir) if (root_dir is not None and (Path(root_dir) / HARNESS_CONTRACT_REL_PATH).is_file()) else pkg_orch)
        eff_root = Path(root_dir) if root_dir is not None else (eff_orch.parent if (eff_orch / "config/ini/orchestrator.ini").is_file() else eff_orch)
        def_t, seen_slugs = (default_target or "").strip() or DEFAULT_TARGET_NAME, set()
        for idx, item in enumerate(missions, start=1):
            if not isinstance(item, dict): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} in AUTO_PLAN_MANIFEST must be a mapping.")
            if (m_mode := item.get("mode")) is not None and str(m_mode).strip().upper() != "WRITE_COMMIT": raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} mode must be WRITE_COMMIT, got '{m_mode}'.")
            if (missing := [k for k in _REQUIRED_MANIFEST_KEYS if k not in item]): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} missing required keys: {missing}.")
            slug = item["slug"]
            if not isinstance(slug, str) or not _SPAWN_SLUG_RE.match(slug): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} invalid slug '{slug}' (expected ^[a-z0-9_]+$).")
            if slug in seen_slugs: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Duplicate mission slug '{slug}' in AUTO_PLAN_MANIFEST (mission #{idx}).")
            seen_slugs.add(slug)
            if "target" in item and (not isinstance(item["target"], str) or not item["target"].strip()): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key 'target' must be a non-empty string.")
            t_spec = BatchTargetScopeMixin.resolve_target_spec(eff_root, target_ref=(item["target"].strip() if "target" in item else def_t), orchestrator_root=eff_orch)
            for str_k in ("title", "context_source", "validation_cmd"):
                if not isinstance(item[str_k], str) or not item[str_k].strip(): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{str_k}' must be a non-empty string.")
            for list_k in ("objectives", "target_files", "ssot_specs"):
                val = item[list_k]
                if not isinstance(val, list) or not val or any(not isinstance(x, str) or not x.strip() for x in val): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{list_k}' must be a non-empty list of non-empty strings.")
            bad_angles = sorted({f"<{m.group(1)}>" for txt in (item["title"], item["context_source"], item["validation_cmd"], *item["objectives"]) for m in _ANGLE_PLACEHOLDER_RE.finditer(txt) if f"<{m.group(1)}>" not in _ALLOWED_CLI_ANGLES})
            if bad_angles: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} unresolved angle placeholder(s) in title/context_source/validation_cmd/objectives: {bad_angles[:5]} (use {{var}} or explicit names).")
            norm_files = BatchTargetScopeMixin.validate_target_file_paths(t_spec, item["target_files"])
            t_pref = "" if t_spec["root_rel"] == "." else f"{t_spec['root_rel']}/"
            non_doc_files = [f for f in norm_files if not (f[len(t_pref):] if t_pref and f.startswith(t_pref) else f).startswith("docs/")]
            if len(non_doc_files) > MAX_NON_DOC_TARGET_FILES: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} targets {len(non_doc_files)} non-docs/ files (max {MAX_NON_DOC_TARGET_FILES}); split 1-to-N.")
            BatchAutoSpawnMixin._validate_replay_and_validation_cmd(idx, item, target_spec=t_spec)
        return parsed

    @staticmethod
    def _validate_replay_and_validation_cmd(idx: int, item: Dict[str, Any], target_spec: Optional[Dict[str, Any]] = None) -> None:
        """[ORCH-BATCH-01] Validates requires_etl_replay and validation_cmd declaratively from target_spec.replay_policy."""
        rep_flag, vcmd = item["requires_etl_replay"], item["validation_cmd"]
        if not isinstance(rep_flag, bool): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key 'requires_etl_replay' must be a boolean.")
        has_cmd: Any = lambda tok: bool(re.search(rf"(?<![a-z0-9_-]){re.escape(tok)}(?![a-z0-9_-])", vcmd))
        has_tok: Any = lambda tok: (tok in vcmd) if tok.endswith("=") else has_cmd(tok)
        if target_spec is not None and (not target_spec["is_default"] or not target_spec["supports_etl_replay"]):
            if rep_flag is True: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} on module target '{target_spec['name']}' (MODULE_ONLY) must set requires_etl_replay: false.")
            t_qa = str(target_spec["qa_command"]).strip()
            if not (has_cmd(t_qa) or has_cmd("make check-q")): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} on module target '{target_spec['name']}' (MODULE_ONLY) must include '{t_qa}' or 'make check-q' in validation_cmd.")
            return
        rp: Dict[str, Any] = target_spec["replay_policy"] if (isinstance(target_spec, dict) and isinstance(target_spec.get("replay_policy"), dict)) else {}
        if not rp: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} target '{(target_spec or {}).get('name', DEFAULT_TARGET_NAME)}' requires declarative replay_policy.")
        excl_nanos = [str(s).strip() for s in (rp.get("excluded_nano_sentinels") or []) if str(s).strip()]
        if excl_nanos:
            nano_re = re.compile(rf"(?<![a-z0-9])({'|'.join(re.escape(s) for s in excl_nanos)})(?![a-z0-9])", re.IGNORECASE)
            if (nano_hits := sorted({m.group(1).lower() for m in nano_re.finditer(vcmd)})): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} validation_cmd uses excluded nano-sentinel(s): {nano_hits}.")
        devex_pref = tuple(str(p).strip() for p in (rp.get("devex_path_prefixes") or []))
        devex_exact = frozenset(str(f).strip() for f in (rp.get("devex_exact_files") or []))
        non_devex = list(dict.fromkeys(p for f in item["target_files"] if not ((p := re.sub(r"^(?:\./)+", "", f.strip())).startswith(devex_pref) or p in devex_exact)))
        raw_dc, raw_rc = rp.get("docker_compose_module_exemption"), rp.get("release_closure_exemption")
        dc_ex: Dict[str, Any] = raw_dc if isinstance(raw_dc, dict) else {}
        rc_ex: Dict[str, Any] = raw_rc if isinstance(raw_rc, dict) else {}
        dc_flag_raw = str(dc_ex.get("required_manifest_flag") or "")
        dc_key, dc_val = ([part.strip() for part in dc_flag_raw.split(":", 1)] if ":" in dc_flag_raw else ("docker_compose_scope", "module_service_only"))
        dc_allowed = [str(f).strip() for f in (dc_ex.get("allowed_non_devex_files") or [])]
        dc_req_toks = [str(t).strip() for t in (dc_ex.get("required_validation_tokens") or []) if str(t).strip()]
        dc_given = item[dc_key] if dc_key in item else None
        if dc_key in item:
            if not isinstance(dc_given, str) or dc_given.strip() != dc_val: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} invalid '{dc_key}'={dc_given!r} (expected '{dc_val}').")
            if not dc_allowed or not any(f in non_devex for f in dc_allowed): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{dc_key}' requires {dc_allowed} in target_files.")
        if rep_flag is False:
            rc_allowed = [str(f).strip() for f in (rc_ex.get("allowed_non_devex_files") or [])]
            rc_toks = [str(t).strip() for t in (rc_ex.get("required_validation_tokens") or []) if str(t).strip()]
            is_rc = bool(rc_allowed) and set(non_devex) <= set(rc_allowed) and all(has_tok(t) for t in rc_toks)
            is_dc = bool(dc_allowed) and set(non_devex) <= set(dc_allowed) and isinstance(dc_given, str) and dc_given.strip() == dc_val and all(has_tok(t) for t in dc_req_toks)
            if non_devex and not (is_rc or is_dc): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} cannot set requires_etl_replay: false with pipeline/non-DevEx target_files {non_devex[:5]}.")
            if not has_cmd("make check-q"): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} with requires_etl_replay: false must include 'make check-q' in validation_cmd.")
            return
        dags_map: Dict[str, Dict[str, Any]] = rp["dags"]
        compiled_dags = [(d_name, re.compile(str(d_spec["path_regex"]))) for d_name, d_spec in dags_map.items() if d_spec.get("path_regex")]
        fallback_dag = next((d_name for d_name, d_spec in dags_map.items() if d_spec.get("path_regex") is None), next(iter(dags_map.keys())))
        impacted_dags: Set[str] = {next((d_name for d_name, rx in compiled_dags if rx.match(p)), fallback_dag) for p in non_devex} or {fallback_dag}
        for dag in sorted(impacted_dags):
            d_spec = dags_map[dag]
            req_t = [str(t) for t in (d_spec.get("required_validation_tokens") or []) if str(t)]
            alt_t = [str(t) for t in (d_spec.get("alt_validation_tokens") or []) if str(t)]
            if not (all(has_tok(t) for t in req_t) or (bool(alt_t) and any(has_tok(t) for t in alt_t))):
                raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} targeting {dag.upper()} violates replay_policy validation_cmd (missing {[t for t in req_t if not has_tok(t)]}).")

    def allocate_next_mission_ids(self: Any, count: int, target_root: Optional[Path] = None) -> List[str]:
        """[ORCH-BATCH-01] Allocates sequential 3-digit one-shot mission IDs starting at 050 within target_root."""
        if count < 1: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission ID allocation count must be >= 1, got {count}.")
        t_base = Path(target_root) if target_root is not None else getattr(self, "repo_root", self.root_dir)
        found: List[int] = [49, *(int(m.group(1)) for d in (t_base / "docs/missions", t_base / "docs/missions/_archive") if d.is_dir() for p in d.glob("*.md") if (m := _MISSION_ID_PREFIX_RE.match(p.name)) is not None)]
        start, end = max(found) + 1, max(found) + count
        if end > 999: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Allocated mission ID range {start:03d}..{end:03d} exceeds 999.")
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
                if isinstance(m_item, dict) and str(m_item.get("seq") or "") == seq and m_item.get("report_file"): rep_p = repo_root / str(m_item["report_file"]); step_dir = rep_p.parent; break
            if rep_p is None and bdir.is_dir() and (matched_steps := sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())): step_dir = matched_steps[0]; rep_p = step_dir / "final_report.md"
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
        inv_model, run_model, prop_effort, prop_to, prop_ito = self.resolve_spawn_parent_settings(plan, manifest, q_row=q_row)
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
                    for idx, (mid, c_spec) in enumerate(zip(allocated_ids, child_specs)):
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
