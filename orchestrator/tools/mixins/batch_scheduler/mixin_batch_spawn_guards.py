# tools/mixins/batch_scheduler/mixin_batch_spawn_guards.py
"""[ORCH-BATCH-01] Auto-spawn guards mixin: markdown rendering, parent settings propagation, idempotence, and atomic rollback."""

import fcntl
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq
import yaml

from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

MAX_SPAWN_DEPTH = 1
_LAUNCH_EFFORT_RE = re.compile(r'\beffort="([^"]+)"')


class BatchSpawnGuardsMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing auto-spawn markdown rendering, settings resolution, idempotence, and rollback."""

    @staticmethod
    def render_spawned_mission_markdown(
        mission_id: str,
        spec: Dict[str, Any],
        parent_batch_id: str,
        parent_report_rel: str,
        target_name: Optional[str] = None,
    ) -> str:
        """[ORCH-BATCH-01] Renders a canonical 6-section WRITE_COMMIT spawned mission file."""
        rel_path = f"docs/missions/{mission_id}_{str(spec['slug']).strip()}.md"
        objectives_md = "\n".join(f"- {obj.strip()}" for obj in spec["objectives"])
        files_md = "\n".join(f"- `{fp.strip()}`" for fp in spec["target_files"])
        specs_md = ", ".join(f"`{s.strip()}`" for s in spec["ssot_specs"])
        replay_flag = "true" if spec["requires_etl_replay"] else "false"
        raw_t = target_name if target_name is not None else (spec["target"] if "target" in spec and spec["target"] is not None else "")
        clean_t = str(raw_t).strip()
        target_line = f"\n- **Target** : `{clean_t}`" if clean_t and clean_t != DEFAULT_TARGET_NAME else ""
        raw_dc_scope = spec["docker_compose_scope"] if "docker_compose_scope" in spec and spec["docker_compose_scope"] is not None else ""
        dc_scope = str(raw_dc_scope).strip()
        dc_scope_line = f"\n- **Docker Compose Scope** : `{dc_scope}` (0 modification sur services `valhalla`/`valhalla-2`)" if dc_scope else ""
        rep_clean = str(parent_report_rel or "").strip()
        rep_md = f"- `{rep_clean}`" if rep_clean else "- N/A"
        return (
            f"# {rel_path}\n# Mission {mission_id} [WRITE_COMMIT] — {str(spec['title']).strip()}\n"
            "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n"
            "<!-- OM_TEMPLATE: om_write -->\n\n"
            f"## Contexte\n- **Parent Batch** : `{parent_batch_id}` (depth `{MAX_SPAWN_DEPTH}`){target_line}\n"
            f"- **Spécifications SSOT** : {specs_md}\n- **Requires ETL Replay** : `{replay_flag}`{dc_scope_line}\n\n"
            f"## Faits & Mesures\n- **Source** : {str(spec['context_source']).strip()}\n\n"
            f"## Rapports Sources\n{rep_md}\n\n"
            f"## Objectif & Invariants\n{objectives_md}\n\n"
            f"## Pistes d'Exploration\n{files_md}\n\n"
            f"## Validation\n- `{str(spec['validation_cmd']).strip()}`\n"
        )

    @staticmethod
    def resolve_spawn_parent_settings(
        plan: Dict[str, Any],
        manifest: Dict[str, Any],
        q_row: Optional[Dict[str, Any]] = None,
        mission_spec: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Any, Any]:
        """[ORCH-BATCH-01] Resolves child model/effort/timeout with strict precedence: CLI > mission/manifest > INI."""
        q_src = q_row if isinstance(q_row, dict) else {}
        m_src = mission_spec if isinstance(mission_spec, dict) else {}
        ini_inv, _, ini_run, _ = AgySettingsMixin.resolve_phase_models()
        norm_m: Any = lambda raw, default_m: AgySettingsMixin.resolve_model_and_effort(raw, None, default_m)[0] if raw else ""
        resolved: Dict[str, Optional[str]] = {}
        explicit_flags: List[bool] = []
        for field, exp_key, ini_def in (("inv_model", "explicit_inv_model", ini_inv), ("run_model", "explicit_run_model", ini_run)):
            q_val = norm_m(str(q_src.get(field) or "").strip(), ini_def)
            p_val = norm_m(str(plan.get(field) or "").strip(), ini_def)
            if exp_key in plan:
                cli_val = norm_m(str(plan.get(exp_key) or "").strip(), ini_def)
                if not cli_val and q_val and q_val != p_val:
                    cli_val = q_val
            else:
                parent_val = q_val or p_val
                cli_val = parent_val if (parent_val and parent_val != ini_def) else ""
            raw_man = str(m_src.get(field) or manifest.get(field) or "").strip()
            man_val = norm_m(raw_man, ini_def)
            if cli_val and man_val and man_val != cli_val:
                print(f"⚠️ [AUTO-SPAWN] Ignoring manifest model override {field}={man_val}; inheriting parent {field}={cli_val}")
            resolved[field] = cli_val or man_val or None
            explicit_flags.append(bool(cli_val))
        inv_model, run_model = resolved["inv_model"], resolved["run_model"]
        manifest_eff = str(manifest.get("effort") or "").strip().lower()
        has_parent_models = bool(inv_model or run_model or plan.get("inv_model") or plan.get("run_model"))
        effort: Optional[str] = None
        if "explicit_effort" in plan:
            raw_exp = str(plan.get("explicit_effort") or "").strip().lower()
            effort = raw_exp or (None if any(explicit_flags) else (manifest_eff or None))
        else:
            m_eff = _LAUNCH_EFFORT_RE.search(str(plan.get("launch_command") or ""))
            if m_eff is not None:
                effort = m_eff.group(1).strip().lower() or None
            elif has_parent_models:
                chk_inv, chk_run = inv_model or str(plan.get("inv_model") or "").strip(), run_model or str(plan.get("run_model") or "").strip()
                inv_suf = chk_inv.rsplit("-", 1)[-1].lower() if (chk_inv and "-" in chk_inv) else ""
                run_suf = chk_run.rsplit("-", 1)[-1].lower() if (chk_run and "-" in chk_run) else ""
                if (chk_inv and inv_suf not in VALID_EFFORT_LEVELS) or (chk_run and run_suf not in VALID_EFFORT_LEVELS):
                    effort = str(plan.get("effort") or manifest_eff or "").strip().lower() or None
            else:
                effort = str(plan.get("effort") or manifest_eff or "").strip().lower() or None
        timeout = manifest.get("timeout") if manifest.get("timeout") is not None else plan.get("timeout")
        idle_timeout = manifest.get("idle_timeout") if manifest.get("idle_timeout") is not None else plan.get("idle_timeout")
        return inv_model, run_model, effort, timeout, idle_timeout

    def find_existing_spawned_children(
        self: Any,
        parent_batch_id: str,
        seq: str,
        parent_report_rel: str,
        q_rows: List[Dict[str, Any]],
        spawn_depth: int,
    ) -> Optional[Dict[str, Any]]:
        """[ORCH-BATCH-01] Idempotency guard returning already-spawned non-cancelled children for (parent_batch_id, seq)."""
        matched: List[Tuple[Dict[str, Any], Path, Dict[str, Any]]] = []
        for r in q_rows:
            if str(r.get("parent_batch_id") or "") != parent_batch_id or str(r.get("status") or "") == "CANCELLED":
                continue
            c_dir = self.resolve_batch_dir(r)
            c_plan: Dict[str, Any] = {}
            plan_p = c_dir / "batch_plan.yaml"
            if plan_p.is_file():
                loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    c_plan = loaded
            c_seq = str(c_plan.get("parent_seq") or r.get("parent_seq") or "").strip()
            c_rep = str(c_plan.get("parent_report") or r.get("parent_report") or "").strip()
            is_match = (c_seq == seq) if c_seq else ((bool(parent_report_rel) and c_rep == parent_report_rel) or (f"/{seq}__" in c_rep))
            if is_match:
                matched.append((r, c_dir, c_plan))
        if not matched:
            return None
        matched.sort(key=lambda item: (float(item[0].get("queue_rank") or 0.0), int(item[0]["lot"]), int(item[0].get("lot_minor") or 0), str(item[0]["batch_id"])))
        child_ids = [str(r["batch_id"]) for r, _, _ in matched]
        child_dirs = [c_dir.as_posix() for _, c_dir, _ in matched]
        m_ids: List[str] = []
        m_files: List[str] = []
        for r, _, c_plan in matched:
            raw_ms = c_plan.get("missions")
            if isinstance(raw_ms, list) and raw_ms:
                for m_item in raw_ms:
                    if isinstance(m_item, dict):
                        if m_item.get("source_id"):
                            m_ids.append(str(m_item["source_id"]))
                        if m_item.get("source_file"):
                            m_files.append(str(m_item["source_file"]))
            else:
                m_ids.extend(tok.strip() for tok in str(r.get("mission_ids") or "").split(",") if tok.strip())
                m_files.extend(tok.strip() for tok in str(r.get("enqueued_paths") or "").split(",") if tok.strip())
        return {
            "dry_run": False, "already_spawned": True, "parent_batch_id": parent_batch_id,
            "spawn_depth": spawn_depth, "fail_fast_lot": True, "mission_ids": m_ids,
            "mission_files": m_files, "child_batch_dirs": child_dirs, "child_batch_ids": child_ids,
            "child_batch_dir": child_dirs[0], "child_batch_id": child_ids[0],
        }

    def rollback_partial_spawn(self: Any, written_paths: List[Path], created_child_dirs: List[Path]) -> None:
        """[ORCH-BATCH-01] Atomically cleans up partial spawned mission files, queue entries, and child batch dirs."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        if created_child_dirs:
            created_ids = {d.name for d in created_child_dirs}
            batches_dir = repo_root / "data/batches"
            lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
            if q_path.is_file():
                batches_dir.mkdir(parents=True, exist_ok=True)
                with open(lock_path, "a+", encoding="utf-8") as lock_f:
                    fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
                    try:
                        cur_rows = pq.read_table(q_path).to_pylist()
                        remaining = [r for r in cur_rows if str(r.get("batch_id") or "") not in created_ids]
                        self.write_queue_parquet_atomic(remaining)
                    finally:
                        fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            for c_dir in created_child_dirs:
                shutil.rmtree(c_dir, ignore_errors=True)
        for mp in written_paths:
            mp.unlink(missing_ok=True)
