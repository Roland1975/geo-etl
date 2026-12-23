# tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Deterministic READ_ONLY_PLAN (and legacy READ_ONLY) -> WRITE_COMMIT auto-spawn mixin (max_spawn_depth = 1)."""

import fcntl, os, re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import pyarrow.parquet as pq, yaml

from tools.export_codebase import sync_repo_tree
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_ANY_RE, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_batch_spawn_guards import MAX_SPAWN_DEPTH
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME, BatchTargetScopeMixin
from tools.mixins.om_manager.mixin_om_linter import _ALLOWED_CLI_ANGLES, _ANGLE_PLACEHOLDER_RE, _NANO_SENTINEL_RE
from tools.sync_headers import sync_all_headers

AUTO_PLAN_START_MARKER = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
AUTO_PLAN_END_MARKER = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
MAX_NON_DOC_TARGET_FILES = 15
REQUIRED_VALIDATION_CMD_TOKENS = ("make iso-activate", "make etl", "make capsule-inspect", "compare=")
_REQUIRED_MANIFEST_KEYS = ("slug", "title", "context_source", "objectives", "target_files", "ssot_specs", "requires_etl_replay", "validation_cmd")
_SPAWN_SLUG_RE, _MISSION_ID_PREFIX_RE = re.compile(r"^[a-z0-9_]+$"), re.compile(r"^(\d{1,3})_")
_FENCED_YAML_RE, _MANIFEST_RO_FORBIDDEN_RE = re.compile(r"^```(?:ya?ml)?\s*\n([\s\S]*?)\n```\s*$", re.IGNORECASE), re.compile(r"MODE:\s*READ_ONLY(?:_PLAN)?\b", re.IGNORECASE)
_OUTER_FENCE_RE = re.compile(r"^([`~]{3,})(.*)$")
_DEVEX_PREFIXES = ("tools/", "tests/", "docs/", "makefiles/")
_DEVEX_EXACT_FILES = frozenset({"meta_prompt.yaml", "AGENTS.md", "config/agent_harness_contract.yaml", "config/audit_rules.yaml", ".gitignore", "mypy.ini"})
_RELEASE_CLOSURE_INI = "config/ini/exp_build_canonical_packs.ini"
_DOCKER_COMPOSE_FILE, _DOCKER_COMPOSE_MODULE_SCOPE = "docker-compose.yml", "module_service_only"
_EXPORTS_PATH_RE = re.compile(r"^(?:core/(?:logic_exp_|mixins/exp_|sql/exp_|utils/(?:config|dag)/exports_)|executors/exec_exp_|config/(?:ini/(?:exp_|exports_dag\.ini)|csv/commercial_|contracts/contract_exp_|templates/exports/))")
_INFRA_PATH_RE = re.compile(r"^(?:docker-compose\.yml$|core/(?:logic_infra_|mixins/infra_|sql/infra_|utils/(?:config/infra_|dag/infra_|geometry/infra_|execution/(?:exec_infra_|exec_valhalla_|exec_gtfs_)))|executors/exec_infra_|config/(?:ini/infra_|contracts/contract_(?:infra_|valhalla_)|csv/(?:gtfs_|osm_|valhalla_)))")
_OVERTURE_PATH_RE = re.compile(r"^(?:core/(?:logic_overture_|mixins/overture_|sql/overture_|utils/(?:dag/overture_|execution/exec_overture_))|executors/exec_overture_|config/(?:ini/overture_|contracts/(?:contract_overture_|ingest_overture_)|csv/(?:ingest_overture_|division_levels_|building_3d_|street_lexical_|poi_to_building_|filter_entity_)))")


class BatchAutoSpawnMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin chaining READ_ONLY_PLAN (and legacy READ_ONLY) reports to WRITE_COMMIT child batches."""

    @staticmethod
    def extract_auto_plan_manifest(report_text: str, root_dir: Optional[Path] = None, default_target: Optional[str] = None) -> Optional[Dict[str, Any]]:
        blocks: List[str] = []; buf: List[str] = []; fence_char: Optional[str] = None; fence_len, in_block = 0, False
        for line in report_text.splitlines():
            s = line.strip()
            if not in_block:
                if (mf := _OUTER_FENCE_RE.match(s)) is not None:
                    ch, ln, tail = mf.group(1)[0], len(mf.group(1)), mf.group(2).strip()
                    if fence_char is None: fence_char, fence_len = ch, ln
                    elif ch == fence_char and ln >= fence_len and not tail: fence_char, fence_len = None, 0
                elif fence_char is None and s == AUTO_PLAN_START_MARKER: in_block, buf = True, []
            elif s == AUTO_PLAN_START_MARKER: raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Nested AUTO_PLAN_MANIFEST_START marker inside open block.")
            elif s == AUTO_PLAN_END_MARKER: blocks.append("\n".join(buf).strip()); in_block, buf = False, []
            else: buf.append(line)
        if in_block: raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Unclosed AUTO_PLAN_MANIFEST_START block in report.")
        if not blocks: return None
        if len(blocks) > 1: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Multiple ({len(blocks)}) AUTO_PLAN_MANIFEST blocks found in report; expected exactly 1.")
        raw_block = blocks[0]
        if _MANIFEST_RO_FORBIDDEN_RE.search(raw_block): raise ValueError("[TOOL-DEVEX-07] Fail-Fast: Auto-spawn manifest must not declare MODE: READ_ONLY or MODE: READ_ONLY_PLAN.")
        if (m_fence := _FENCED_YAML_RE.match(raw_block)) is not None: raw_block = m_fence.group(1).strip()
        try: parsed = yaml.safe_load(raw_block)
        except yaml.YAMLError as exc: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Invalid YAML in AUTO_PLAN_MANIFEST: {exc}") from exc
        if not isinstance(parsed, dict): raise ValueError("[TOOL-DEVEX-07] Fail-Fast: AUTO_PLAN_MANIFEST root must be a YAML mapping.")
        top_mode = parsed.get("mode")
        if top_mode is None or str(top_mode).strip().upper() != "WRITE_COMMIT": raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: AUTO_PLAN_MANIFEST requires top-level mode: WRITE_COMMIT, got '{top_mode}'.")
        missions = parsed.get("missions")
        if not isinstance(missions, list) or not missions: raise ValueError("[TOOL-DEVEX-07] Fail-Fast: AUTO_PLAN_MANIFEST must contain a non-empty 'missions' list.")
        eff_root, def_t, seen_slugs = (root_dir if root_dir is not None else Path(__file__).resolve().parents[3]), (default_target or "").strip() or DEFAULT_TARGET_NAME, set()
        for idx, item in enumerate(missions, start=1):
            if not isinstance(item, dict): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} in AUTO_PLAN_MANIFEST must be a mapping.")
            if (m_mode := item.get("mode")) is not None and str(m_mode).strip().upper() != "WRITE_COMMIT": raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} mode must be WRITE_COMMIT, got '{m_mode}'.")
            if (missing := [k for k in _REQUIRED_MANIFEST_KEYS if k not in item]): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} missing required keys: {missing}.")
            slug = item["slug"]
            if not isinstance(slug, str) or not _SPAWN_SLUG_RE.match(slug): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} invalid slug '{slug}' (expected ^[a-z0-9_]+$).")
            if slug in seen_slugs: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Duplicate mission slug '{slug}' in AUTO_PLAN_MANIFEST (mission #{idx}).")
            seen_slugs.add(slug)
            if "target" in item and (not isinstance(item["target"], str) or not item["target"].strip()): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'target' must be a non-empty string.")
            t_spec = BatchTargetScopeMixin.resolve_target_spec(eff_root, target_ref=(item["target"].strip() if "target" in item else def_t))
            for str_k in ("title", "context_source", "validation_cmd"):
                if not isinstance(item[str_k], str) or not item[str_k].strip(): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key '{str_k}' must be a non-empty string.")
            for list_k in ("objectives", "target_files", "ssot_specs"):
                val = item[list_k]
                if not isinstance(val, list) or not val or any(not isinstance(x, str) or not x.strip() for x in val): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key '{list_k}' must be a non-empty list of non-empty strings.")
            bad_angles = sorted({f"<{m.group(1)}>" for txt in (item["title"], item["context_source"], item["validation_cmd"], *item["objectives"]) for m in _ANGLE_PLACEHOLDER_RE.finditer(txt) if f"<{m.group(1)}>" not in _ALLOWED_CLI_ANGLES})
            if bad_angles: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} unresolved angle placeholder(s) in title/context_source/validation_cmd/objectives: {bad_angles[:5]} (use {{var}} or explicit names).")
            norm_files = BatchTargetScopeMixin.validate_target_file_paths(t_spec, item["target_files"])
            t_pref = "" if t_spec["root_rel"] == "." else f"{t_spec['root_rel']}/"
            non_doc_files = [f for f in norm_files if not (f[len(t_pref):] if t_pref and f.startswith(t_pref) else f).startswith("docs/")]
            if len(non_doc_files) > MAX_NON_DOC_TARGET_FILES: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} targets {len(non_doc_files)} non-docs/ files (max {MAX_NON_DOC_TARGET_FILES}); split 1-to-N.")
            BatchAutoSpawnMixin._validate_replay_and_validation_cmd(idx, item, target_spec=t_spec)
        return parsed

    @staticmethod
    def _validate_replay_and_validation_cmd(idx: int, item: Dict[str, Any], target_spec: Optional[Dict[str, Any]] = None) -> None:
        rep_flag, vcmd = item["requires_etl_replay"], item["validation_cmd"]
        if not isinstance(rep_flag, bool): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'requires_etl_replay' must be a boolean.")
        has_cmd = lambda tok: bool(re.search(rf"(?<![a-z0-9_-]){re.escape(tok)}(?![a-z0-9_-])", vcmd))
        if target_spec is not None and (not target_spec["is_default"] or not target_spec["supports_etl_replay"]):
            if rep_flag is True: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} on module target '{target_spec['name']}' (MODULE_ONLY) must set requires_etl_replay: false.")
            t_qa = str(target_spec["qa_command"]).strip()
            if not (has_cmd(t_qa) or has_cmd("make check-q")): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} on module target '{target_spec['name']}' (MODULE_ONLY) must include '{t_qa}' or 'make check-q' in validation_cmd.")
            return
        dc_scope = item["docker_compose_scope"] if "docker_compose_scope" in item else None
        if "docker_compose_scope" in item and (not isinstance(dc_scope, str) or dc_scope.strip() != _DOCKER_COMPOSE_MODULE_SCOPE):
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} invalid 'docker_compose_scope'={dc_scope!r} (expected '{_DOCKER_COMPOSE_MODULE_SCOPE}').")
        if (nano_hits := sorted({m.group(1).lower() for m in _NANO_SENTINEL_RE.finditer(vcmd)})): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} validation_cmd uses excluded nano-sentinel(s): {nano_hits} (use brussels_ring2_res6 / westhoek_rural_ring1_res6).")
        non_devex = list(dict.fromkeys(p for f in item["target_files"] if not ((p := re.sub(r"^(?:\./)+", "", f.strip())).startswith(_DEVEX_PREFIXES) or p in _DEVEX_EXACT_FILES)))
        if "docker_compose_scope" in item and _DOCKER_COMPOSE_FILE not in non_devex:
            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'docker_compose_scope' requires '{_DOCKER_COMPOSE_FILE}' in target_files.")
        if rep_flag is False:
            is_release_closure = non_devex == [_RELEASE_CLOSURE_INI] and has_cmd("make pin")
            dc_scope_norm = dc_scope.strip() if isinstance(dc_scope, str) else ""
            is_compose_module = non_devex == [_DOCKER_COMPOSE_FILE] and dc_scope_norm == _DOCKER_COMPOSE_MODULE_SCOPE and has_cmd("docker compose config")
            if non_devex and not (is_release_closure or is_compose_module): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} cannot set requires_etl_replay: false with pipeline/non-DevEx target_files {non_devex[:5]}.")
            if not has_cmd("make check-q"): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} with requires_etl_replay: false must include 'make check-q' in validation_cmd.")
            return
        impacted_dags: Set[str] = {("exports" if _EXPORTS_PATH_RE.match(p) else "infra" if _INFRA_PATH_RE.match(p) else "overture" if _OVERTURE_PATH_RE.match(p) else "iso") for p in non_devex} or {"iso"}
        for dag in sorted(impacted_dags):
            if dag == "exports" and not ((has_cmd("make exp-activate") and has_cmd("make exports")) or has_cmd("make exp-docs")): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} targeting EXPORTS requires ('make exp-activate' + 'make exports') or 'make exp-docs' in validation_cmd.")
            elif dag == "infra" and (miss := [t for t in ("make infra-activate", "make infra") if not has_cmd(t)]): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} targeting INFRA missing {miss} in validation_cmd.")
            elif dag == "overture" and (miss := [t for t in ("make overture-activate", "make overture") if not has_cmd(t)]): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} targeting OVERTURE missing {miss} in validation_cmd.")
            elif dag == "iso" and (miss := [t for t in REQUIRED_VALIDATION_CMD_TOKENS if (t not in vcmd if t.endswith("=") else not has_cmd(t))]): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission #{idx} key 'validation_cmd' violates iso_replay_rule (missing {miss}).")

    def allocate_next_mission_ids(self: Any, count: int, target_root: Optional[Path] = None) -> List[str]:
        if count < 1: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Mission ID allocation count must be >= 1, got {count}.")
        t_base = Path(target_root) if target_root is not None else self.root_dir
        found: List[int] = [49, *(int(m.group(1)) for d in (t_base / "docs/missions", t_base / "docs/missions/_archive") if d.is_dir() for p in d.glob("*.md") if (m := _MISSION_ID_PREFIX_RE.match(p.name)) is not None)]
        start, end = max(found) + 1, max(found) + count
        if end > 999: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Allocated mission ID range {start:03d}..{end:03d} exceeds 999.")
        return [f"{i:03d}" for i in range(start, end + 1)]

    def spawn_plan_from_report(self: Any, batch_dir: Path, seq: str, report_path: Optional[Path] = None, auto_start: bool = False, dry_run: bool = False) -> Optional[Dict[str, Any]]:
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        plan_p, state_p = bdir / "batch_plan.yaml", bdir / "batch_state.parquet"
        loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8")) if plan_p.is_file() else None
        plan: Dict[str, Any] = loaded if isinstance(loaded, dict) else {}
        parent_batch_id, parent_target = str(plan.get("batch_id") or bdir.name), str(plan.get("target") or DEFAULT_TARGET_NAME).strip() or DEFAULT_TARGET_NAME
        rep_p: Optional[Path] = (report_path if report_path.is_absolute() else (self.root_dir / report_path)) if report_path is not None else None
        step_dir: Optional[Path] = rep_p.parent if rep_p is not None else None
        if rep_p is None:
            for m_item in (plan.get("missions") or []):
                if isinstance(m_item, dict) and str(m_item.get("seq") or "") == seq and m_item.get("report_file"): rep_p = self.root_dir / str(m_item["report_file"]); step_dir = rep_p.parent; break
            if rep_p is None and bdir.is_dir() and (matched_steps := sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())): step_dir = matched_steps[0]; rep_p = step_dir / "final_report.md"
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
            if is_ro_plan: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' missing report file for mandatory AUTO_PLAN_MANIFEST.")
            return None
        manifest = self.extract_auto_plan_manifest(rep_p.read_text(encoding="utf-8", errors="replace"), root_dir=self.root_dir, default_target=parent_target)
        if manifest is None:
            if is_ro_plan: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: READ_ONLY_PLAN step '{seq}' in '{parent_batch_id}' completed without mandatory AUTO_PLAN_MANIFEST_START block in '{rep_p.name}'.")
            return None
        q_rows = self.read_queue_rows(ensure_exists=False)
        q_row = next((r for r in q_rows if str(r.get("batch_id") or "") == parent_batch_id), None)
        parent_depth = max(int(plan.get("spawn_depth") or 0), int(q_row.get("spawn_depth") or 0) if q_row is not None else 0)
        if parent_depth >= MAX_SPAWN_DEPTH: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded (parent_batch_id='{parent_batch_id}', spawn_depth={parent_depth}).")
        if not is_ro_any: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn refused — parent step '{seq}' in '{parent_batch_id}' is not READ_ONLY or READ_ONLY_PLAN.")
        missions: List[Dict[str, Any]] = manifest["missions"]
        child_specs = [self.resolve_target_spec(self.root_dir, target_ref=str(m.get("target") or parent_target).strip()) for m in missions]
        root_abs, rep_abs = self.root_dir.resolve(), rep_p.resolve()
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
                if mid_n > 999: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Allocated mission ID {mid_n:03d} exceeds 999.")
                allocated_ids.append(f"{mid_n:03d}"); m_files.append(f"{str(c_spec['missions_rel']).rstrip('/')}/{mid_n:03d}_{m['slug']}.md")
            return {"dry_run": True, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": m_files, "child_batch_dirs": [], "child_batch_ids": [], "child_batch_dir": None, "child_batch_id": "", "parent_commit_sha": ""}
        batches_dir = self.root_dir / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        written_paths: List[Path] = []; created_child_dirs: List[Path] = []; mission_files: List[str] = []; child_dirs: List[str] = []; child_ids: List[str] = []; allocated_ids = []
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
                        if mid_n > 999: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Allocated mission ID {mid_n:03d} exceeds 999.")
                        mid, fname = f"{mid_n:03d}", f"{mid_n:03d}_{spec['slug']}.md"; c_mdir = c_root / "docs/missions"; c_mdir.mkdir(parents=True, exist_ok=True)
                        dst_p, tmp_p = c_mdir / fname, c_mdir / f".{fname}.tmp.{os.getpid()}"
                        tmp_p.write_text(self.render_spawned_mission_markdown(mid, spec, parent_batch_id, parent_report_rel, target_name=c_spec["name"]), encoding="utf-8")
                        os.replace(tmp_p, dst_p); written_paths.append(dst_p); allocated_ids.append(mid)
                        dst_res = dst_p.resolve(); mission_files.append(dst_res.relative_to(root_abs).as_posix() if dst_res.is_relative_to(root_abs) else f"{str(c_spec['missions_rel']).rstrip('/')}/{fname}")
                    sync_all_headers(self.root_dir); sync_repo_tree(self.root_dir)
                    for idx, (mid, c_spec) in enumerate(zip(allocated_ids, child_specs)):
                        c_dir = self.plan_batch(mid, runs_str=(runs_str or None) if c_spec["supports_etl_replay"] else None, effort=prop_effort, inv_model=inv_model, run_model=run_model, auto_start=bool(auto_start and idx == len(allocated_ids) - 1), spawn_depth=parent_depth + 1, fail_fast_lot=True, parent_batch_id=parent_batch_id, parent_report_rel=parent_report_rel, parent_seq=seq, timeout=prop_to, idle_timeout=prop_ito, target=c_spec["name"])
                        created_child_dirs.append(c_dir); child_dirs.append(c_dir.as_posix()); child_ids.append(c_dir.name)
                    parent_slug = next((str(m.get("slug") or "").strip() for m in (plan.get("missions") or []) if isinstance(m, dict) and str(m.get("seq") or "") == str(seq)), "") or (step_dir.name if step_dir is not None else "")
                    parent_commit_sha = self.commit_parent_plan_missions(bdir, seq, written_paths, parent_slug=parent_slug)
                except Exception as exc:
                    self.rollback_partial_spawn(written_paths, created_child_dirs); sync_repo_tree(self.root_dir)
                    if isinstance(exc, ValueError): raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn rollback ({parent_batch_id}/{seq}): {exc}") from exc
                    raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Auto-spawn rollback ({parent_batch_id}/{seq}): {exc}") from exc
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        print(f"🌱 [BATCH AUTO-SPAWNED] parent={parent_batch_id} -> children={','.join(child_ids)} (depth={parent_depth + 1}, ids={','.join(allocated_ids)}{f', commit={parent_commit_sha}' if parent_commit_sha else ''})")
        return {"dry_run": False, "parent_batch_id": parent_batch_id, "spawn_depth": parent_depth + 1, "fail_fast_lot": True, "mission_ids": allocated_ids, "mission_files": mission_files, "child_batch_dirs": child_dirs, "child_batch_ids": child_ids, "child_batch_dir": child_dirs[0], "child_batch_id": child_ids[0], "parent_commit_sha": parent_commit_sha}
