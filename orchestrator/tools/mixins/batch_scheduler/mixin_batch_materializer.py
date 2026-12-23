# tools/mixins/batch_scheduler/mixin_batch_materializer.py
"""[ORCH-BATCH-01] Just-In-Time (JIT) batch capsule materializer, om_targets injection, and dequeue guards."""

import hashlib, os, re, shutil, yaml
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tools.base_tool import now_brussels
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import (
    AgyPromptContractMixin,
    _MODE_PROMPT_SUFFIX,
    _MODE_RO_PLAN_RE,
    _MODE_RO_PURE_RE,
    _MODE_WRITE_RE,
)
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.om_manager import OmManagerTool

STEP_LOG_FILES = ("inv_raw.log", "inv_thinking.log", "run_raw.log", "run_thinking.log")
DEQUEUE_GUARD_ERROR_CODES = ("missing_mission_at_dequeue", "mission_path_drift_at_dequeue", "om_lint_failed_at_dequeue")
OM_TARGETS_START_MARKER = "<!-- >>> [OM_TARGETS_START] -->"
OM_TARGETS_END_MARKER = "<!-- <<< [OM_TARGETS_END] -->"
_LAUNCH_KV_RE = re.compile(r'\b(runs|effort|timeout|idle_timeout|target|om_targets)="([^"]*)"')
_OM_FILE_RE = re.compile(r"^(\d{3})_([a-z0-9_]+)\.md$")


class BatchMaterializerMixin:
    """[ORCH-BATCH-01] Orthogonal mixin materializing batch capsules JIT with Fail-Fast dequeue and om_targets guards."""

    def snapshot_enqueued_missions(self: Any, queue: List[Tuple[str, str, str, Path]]) -> Tuple[str, str]:
        """[ORCH-BATCH-01] Snapshots repo-relative mission paths and SHA-256 digests at enqueue time."""
        repo_root = getattr(self, "repo_root", self.root_dir).resolve()
        rel_paths: List[str] = []
        for _, _, _, p in queue:
            p_res = p.resolve()
            rel_paths.append(p_res.relative_to(repo_root).as_posix() if p_res.is_relative_to(repo_root) else f"docs/missions/{p.name}")
        shas = ",".join(hashlib.sha256(p.read_bytes()).hexdigest() for _, _, _, p in queue)
        return ",".join(rel_paths), shas

    def validate_and_resolve_dequeue_missions(self: Any, q_row: Dict[str, Any]) -> List[Tuple[str, str, str, Path]]:
        """[ORCH-BATCH-01] Validates mission paths, pre-flight lint, and optional om_targets at dequeue time."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        ids_str = str(q_row.get("mission_ids") or "").strip()
        spawn_depth = int(q_row.get("spawn_depth") or 0)
        enq_paths = [p.strip() for p in str(q_row.get("enqueued_paths") or "").split(",") if p.strip()]
        enq_shas = [h.strip() for h in str(q_row.get("enqueued_sha256") or "").split(",") if h.strip()]
        if not ids_str:
            raise FileNotFoundError("[ORCH-BATCH-01] missing_mission_at_dequeue: empty mission_ids in queue row.")
        ov = self._parse_launch_overrides(str(q_row.get("launch_command") or ""))
        t_spec = self.resolve_target_spec(repo_root, target_ref=ov["target"], orchestrator_root=orch_root)
        t_root = Path(t_spec["root_dir"])
        if ov["om_targets"] is not None:
            if hasattr(self, "resolve_om_targets"):
                self.resolve_om_targets(ov["om_targets"], target_root=t_root)
            else:
                raw_parts = str(ov["om_targets"]).split(",")
                seen_omt: set[str] = set()
                m_dir = t_root / "docs/missions"
                for raw_t in raw_parts:
                    tok = raw_t.strip()
                    if not tok or not tok.isdigit() or not (1 <= int(tok) <= 49):
                        raise ValueError(f"[ORCH-BATCH-01] Invalid om_targets token '{raw_t}' (expected 001..049 digits).")
                    sid = f"{int(tok):03d}"
                    if sid in seen_omt:
                        raise ValueError(f"[ORCH-BATCH-01] Duplicate om_targets ID '{sid}'.")
                    seen_omt.add(sid)
                    hits = [p for p in sorted(m_dir.glob(f"{sid}_*.md")) if p.is_file() and _OM_FILE_RE.match(p.name)] if m_dir.is_dir() else []
                    if len(hits) != 1:
                        raise ValueError(f"[ORCH-BATCH-01] Expected exactly 1 generic OM for '{sid}' in {m_dir.as_posix()}, found {len(hits)}.")
        try:
            queue: List[Tuple[str, str, str, Path]] = self.resolve_mission_queue(ids_str, target_root=t_root)
        except (FileNotFoundError, ValueError) as exc:
            if isinstance(exc, FileNotFoundError) or "found 0" in str(exc):
                raise FileNotFoundError(f"[ORCH-BATCH-01] missing_mission_at_dequeue: {exc}") from exc
            raise ValueError(f"[ORCH-BATCH-01] mission_path_drift_at_dequeue: {exc}") from exc
        if enq_paths and len(enq_paths) != len(queue):
            raise ValueError(f"[ORCH-BATCH-01] mission_path_drift_at_dequeue: expected {len(enq_paths)} mission(s), resolved {len(queue)}.")
        om_linter = OmManagerTool(root_dir=t_root, ssot_dir=self.ssot_dir, orchestrator_root=orch_root, repo_root=repo_root)
        root_res = repo_root.resolve()
        for idx, (_, src_id, _, src_path) in enumerate(queue):
            p_res = src_path.resolve()
            cur_rel = p_res.relative_to(root_res).as_posix() if p_res.is_relative_to(root_res) else f"docs/missions/{src_path.name}"
            if idx < len(enq_paths) and enq_paths[idx] != cur_rel:
                raise ValueError(f"[ORCH-BATCH-01] mission_path_drift_at_dequeue: mission {src_id} drifted from '{enq_paths[idx]}' to '{cur_rel}'.")
            try:
                om_linter.lint_mission_file(src_path, preflight=True, spawn_depth=spawn_depth)
            except (ValueError, FileNotFoundError) as exc:
                raise ValueError(f"[ORCH-BATCH-01] om_lint_failed_at_dequeue: {exc}") from exc
            cur_sha = hashlib.sha256(src_path.read_bytes()).hexdigest()
            if idx < len(enq_shas) and enq_shas[idx] and cur_sha != enq_shas[idx]:
                print(f"🔄 [JIT REFRESH] Mission {src_id} reloaded from current HEAD ({enq_shas[idx][:8]} -> {cur_sha[:8]})")
        return queue

    @staticmethod
    def _parse_launch_overrides(launch_command: str) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Extracts runs, effort, target, om_targets, and timeout overrides from launch_command."""
        kv = {k: v.strip() for k, v in _LAUNCH_KV_RE.findall(str(launch_command or ""))}
        runs_str = kv.get("runs") or None
        effort = (kv.get("effort") or "").lower() or None
        target = (kv.get("target") or "").strip() or None
        om_targets = kv["om_targets"] if "om_targets" in kv else None
        to_raw, ito_raw = kv.get("timeout"), kv.get("idle_timeout")
        eff_to = AgySettingsMixin.resolve_batch_timeout("max", override=float(to_raw)) if to_raw else None
        eff_ito = AgySettingsMixin.resolve_batch_timeout("idle", override=float(ito_raw)) if ito_raw else None
        return {"runs_str": runs_str, "effort": effort, "target": target, "om_targets": om_targets, "timeout": eff_to, "idle_timeout": eff_ito}

    def materialize_batch(
        self: Any,
        batch_ref: Any,
        live_build_id: Optional[str] = None,
        validate_dequeue: bool = True,
        update_queue: bool = True,
    ) -> Path:
        """[ORCH-BATCH-01] Materializes batch capsule artifacts, draft hydration, om_targets block, and run_batch.sh."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        if isinstance(batch_ref, dict):
            q_row = dict(batch_ref)
        else:
            rows = self.read_queue_rows(ensure_exists=True)
            ref_s = str(batch_ref or "").strip()
            matched = next((r for r in rows if str(r.get("batch_id") or "") == ref_s), None)
            q_row = dict(matched) if matched is not None else dict(self.resolve_batch_target(ref_s, rows=rows))
        batch_id = str(q_row["batch_id"])
        batch_dir = repo_root / "data/batches" / batch_id
        batch_path = str(q_row.get("batch_path") or f"data/batches/{batch_id}")
        if (batch_dir / "run_batch.sh").is_file() and (batch_dir / "batch_plan.yaml").is_file() and (batch_dir / "batch_state.parquet").is_file():
            if update_queue and not bool(q_row.get("materialized", False)):
                self.mutate_queue_row(batch_id, updates={"materialized": True})
            return batch_dir
        launch_cmd = str(q_row.get("launch_command") or "")
        ov = self._parse_launch_overrides(launch_cmd)
        t_spec = self.resolve_target_spec(repo_root, target_ref=ov["target"], orchestrator_root=orch_root)
        t_root = Path(t_spec["root_dir"])
        resolved_om_targets: List[Tuple[str, str, Path]] = []
        if ov["om_targets"] is not None:
            if hasattr(self, "resolve_om_targets"):
                resolved_om_targets = self.resolve_om_targets(ov["om_targets"], target_root=t_root)
            else:
                seen_omt: set[str] = set()
                m_dir = t_root / "docs/missions"
                for raw_t in str(ov["om_targets"]).split(","):
                    tok = raw_t.strip()
                    if not tok or not tok.isdigit() or not (1 <= int(tok) <= 49):
                        raise ValueError(f"[ORCH-BATCH-01] Invalid om_targets token '{raw_t}' (expected 001..049 digits).")
                    sid = f"{int(tok):03d}"
                    if sid in seen_omt:
                        raise ValueError(f"[ORCH-BATCH-01] Duplicate om_targets ID '{sid}'.")
                    seen_omt.add(sid)
                    hits = [p for p in sorted(m_dir.glob(f"{sid}_*.md")) if p.is_file() and _OM_FILE_RE.match(p.name)] if m_dir.is_dir() else []
                    if len(hits) != 1 or (mm := _OM_FILE_RE.match(hits[0].name)) is None:
                        raise ValueError(f"[ORCH-BATCH-01] Expected exactly 1 generic OM for '{sid}' in {m_dir.as_posix()}, found {len(hits)}.")
                    resolved_om_targets.append((sid, mm.group(2), hits[0]))
        queue = self.validate_and_resolve_dequeue_missions(q_row) if validate_dequeue else self.resolve_mission_queue(str(q_row["mission_ids"]), target_root=t_root)
        c_inv_m, c_inv_e, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(None, str(q_row.get("inv_model") or ""), str(q_row.get("run_model") or ""), ov["effort"])
        target_runs = self.resolve_target_runs(ov["runs_str"], target_spec=t_spec) if t_spec["supports_etl_replay"] else []
        ssot_base, resolved_ssot = getattr(self, "ssot_dir", None), self.resolve_ssot_dir()
        t_p_root: Optional[Path] = None
        if ssot_base is not None:
            ssot_root = ssot_base.parent.parent if (ssot_base == resolved_ssot and ssot_base.name == "ssot" and ssot_base.parent.name == "docs") else ssot_base
            version = "ssot" if resolved_ssot.name == "ssot" else (resolved_ssot.name.lstrip("v") if re.match(r"^v\d+\.\d+$", resolved_ssot.name) else "ssot")
            p_root = (ssot_root / "docs/prompts") if (ssot_root / "docs/prompts").is_dir() else ((ssot_base / "prompts") if (ssot_base / "prompts").is_dir() else (ssot_root / "docs/prompts"))
            meta_src = (ssot_root / "meta_prompt.yaml") if (ssot_root / "meta_prompt.yaml").is_file() else (ssot_base / "meta_prompt.yaml")
            tpl_prompt = resolved_ssot / "prompt_initio.txt"
            if not tpl_prompt.is_file():
                raise FileNotFoundError(f"[ORCH-BATCH-01] Missing prompt_initio.txt in explicit ssot_dir: '{tpl_prompt}'.")
        else:
            from tools.agy_run import detect_latest_version
            try: version = detect_latest_version(t_root / "docs")
            except FileNotFoundError:
                try: version = detect_latest_version(orch_root / "docs")
                except FileNotFoundError: version = "ssot"
            p_root, t_p_root = orch_root / "docs/prompts", t_root / "docs/prompts"
            meta_src = (t_root / "meta_prompt.yaml") if (t_root / "meta_prompt.yaml").is_file() else (orch_root / "meta_prompt.yaml")
            tpl_prompt = next((c for c in (t_root / "docs/ssot/prompt_initio.txt", resolved_ssot / "prompt_initio.txt", orch_root / "docs/ssot/prompt_initio.txt") if c.is_file()), resolved_ssot / "prompt_initio.txt")
        build_id = str(live_build_id or q_row.get("build_id") or "").strip()
        lot_num, lot_minor = int(q_row["lot"]), int(q_row.get("lot_minor") or 0)
        parent_lot, spawn_depth = int(q_row.get("parent_lot") or 0), int(q_row.get("spawn_depth") or 0)
        parent_batch_id, parent_report, parent_seq = str(q_row.get("parent_batch_id") or ""), str(q_row.get("parent_report") or ""), str(q_row.get("parent_seq") or "")
        fail_fast_lot = bool(True if q_row.get("fail_fast_lot") is None else q_row.get("fail_fast_lot"))
        now_iso = str(q_row.get("queued_at") or now_brussels().strftime("%Y-%m-%d %H:%M:%S"))
        batch_dir.mkdir(parents=True, exist_ok=True)
        tmp_cmd = batch_dir / f"batch_plan_command.txt.tmp.{os.getpid()}"
        tmp_cmd.write_text(launch_cmd + "\n", encoding="utf-8"); os.replace(tmp_cmd, batch_dir / "batch_plan_command.txt")
        root_res = repo_root.resolve()
        om_targets_ids = [mid for mid, _, _ in resolved_om_targets]
        om_block = ""
        if resolved_om_targets:
            om_lines = [OM_TARGETS_START_MARKER, f"- Generic OM targets (`om_targets`): {', '.join(f'`{m}`' for m in om_targets_ids)}"]
            for mid, mslug, mpath in resolved_om_targets:
                m_res = mpath.resolve()
                m_rel = m_res.relative_to(root_res).as_posix() if m_res.is_relative_to(root_res) else f"{str(t_spec['missions_rel']).rstrip('/')}/{mpath.name}"
                om_lines.append(f"- `{m_rel}` (ID `{mid}`, slug `{mslug}`)")
            om_lines.append(OM_TARGETS_END_MARKER)
            om_block = "\n".join(om_lines)
        plan_missions: List[Dict[str, Any]] = []; state_rows: List[Dict[str, Any]] = []
        for seq, src_id, slug, src_path in queue:
            step_name = f"{seq}__{src_id}_{slug}"; step_dir = batch_dir / step_name; step_dir.mkdir(parents=True, exist_ok=True)
            hydrated = self.hydrate_draft_target_runs(src_path.read_text(encoding="utf-8"), target_runs, root_dir=t_root, target_spec=t_spec)
            if om_block:
                if OM_TARGETS_START_MARKER in hydrated and OM_TARGETS_END_MARKER in hydrated:
                    si = hydrated.index(OM_TARGETS_START_MARKER)
                    hydrated = hydrated[:si] + om_block + hydrated[hydrated.index(OM_TARGETS_END_MARKER, si) + len(OM_TARGETS_END_MARKER):]
                else:
                    hydrated = hydrated.rstrip() + "\n\n## Generic OM Targets (`[ORCH-BATCH-01]`)\n" + om_block + "\n"
            (step_dir / "draft.md").write_text(hydrated, encoding="utf-8")
            draft_sha = hashlib.sha256(hydrated.encode("utf-8")).hexdigest()
            m_mode = next((mn for rx, mn in ((_MODE_WRITE_RE, "WRITE_COMMIT"), (_MODE_RO_PLAN_RE, "READ_ONLY_PLAN"), (_MODE_RO_PURE_RE, "READ_ONLY")) if rx.search(hydrated)), "WRITE_COMMIT")
            m_sfx = _MODE_PROMPT_SUFFIX[m_mode]
            if t_p_root is not None:
                inv_src = next((c for c in (t_p_root / f"inv_{m_sfx}.txt", t_p_root / "inv.txt", p_root / f"inv_{m_sfx}.txt", p_root / "inv.txt") if c.is_file()), p_root / "inv.txt")
                run_src = next((c for c in (t_p_root / f"run_{m_sfx}.txt", t_p_root / "run.txt", p_root / f"run_{m_sfx}.txt", p_root / "run.txt") if c.is_file()), p_root / "run.txt")
            else:
                inv_src = (p_root / f"inv_{m_sfx}.txt") if (p_root / f"inv_{m_sfx}.txt").is_file() else (p_root / "inv.txt")
                run_src = (p_root / f"run_{m_sfx}.txt") if (p_root / f"run_{m_sfx}.txt").is_file() else (p_root / "run.txt")
            for src_f, dst_n in ((inv_src, "inv.txt"), (run_src, "run.txt"), (meta_src, "meta_prompt.yaml")):
                if not src_f.is_file():
                    raise FileNotFoundError(f"[ORCH-BATCH-01] Missing required SSOT asset '{dst_n}': '{src_f}'.")
                shutil.copy2(src_f, step_dir / dst_n)
            AgyPromptContractMixin.prepare_isolated_prompt_initio(tpl_prompt, step_dir / "prompt_initio.txt")
            for log_n in STEP_LOG_FILES:
                (step_dir / log_n).write_text("", encoding="utf-8")
            src_res = src_path.resolve()
            src_rel = src_res.relative_to(root_res).as_posix() if src_res.is_relative_to(root_res) else f"docs/missions/{src_path.name}"
            plan_missions.append({"seq": seq, "source_id": src_id, "slug": slug, "om_type": f"om-{m_sfx}", "step_dir": step_name, "source_file": src_rel, "prompt_file": f"{batch_path}/{step_name}/prompt_initio.txt", "report_file": f"{batch_path}/{step_name}/final_report.md", "draft_sha256": draft_sha})
            state_rows.append({"seq": seq, "source_id": src_id, "slug": slug, "status": "PENDING", "inv_model": c_inv_m, "run_model": c_run_m, "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0, "batch_path": batch_path, "launch_command": launch_cmd})
        plan_payload: Dict[str, Any] = {
            "batch_id": batch_id, "build_id": build_id, "version": version, "lot": lot_num, "lot_minor": lot_minor,
            "target": t_spec["name"], "target_root_rel": t_spec["root_rel"], "docker_container": t_spec["docker_container"],
            "om_targets": om_targets_ids, "om_type": (",".join(dict.fromkeys(str(m["om_type"]) for m in plan_missions)) or "om-write"),
            "batch_path": batch_path, "launch_command": launch_cmd, "model": c_inv_m, "inv_model": c_inv_m, "run_model": c_run_m,
            "effort": c_inv_e, "explicit_effort": ov["effort"], "inv_effort": c_inv_e, "run_effort": c_run_e,
            "timeout": ov["timeout"], "idle_timeout": ov["idle_timeout"], "created_at": now_iso, "spawn_depth": spawn_depth,
            "fail_fast_lot": fail_fast_lot, "parent_batch_id": parent_batch_id, "parent_lot": parent_lot,
            "parent_report": parent_report, "parent_seq": parent_seq, "target_runs": target_runs, "missions": plan_missions,
        }
        tmp_plan = batch_dir / f"batch_plan.yaml.tmp.{os.getpid()}"
        tmp_plan.write_text(yaml.safe_dump(plan_payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(tmp_plan, batch_dir / "batch_plan.yaml")
        (batch_dir / "batch_master.log").write_text("", encoding="utf-8")
        self.write_state_parquet_atomic(batch_dir, state_rows)
        self.render_run_batch_script(batch_dir, version, queue, model=None, effort=ov["effort"], inv_model=c_inv_m, run_model=c_run_m, timeout=ov["timeout"], idle_timeout=ov["idle_timeout"], target_spec=t_spec)
        self.write_lot_context_md(batch_dir, plan_payload, parent_report_rel=parent_report)
        if update_queue:
            upd: Dict[str, Any] = {"materialized": True}
            if build_id:
                upd["build_id"] = build_id
            self.mutate_queue_row(batch_id, updates=upd)
        return batch_dir
