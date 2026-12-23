# tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py
"""[ORCH-BATCH-01] Declarative post-lot SSOT auto-publish CLI hook mixin (zero import of tools.publish_ssot)."""

import json, os, shlex, subprocess, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
import pyarrow.parquet as pq
import yaml

from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin

BATCH_AUTO_PUBLISH_SSOT_ENV = "BATCH_AUTO_PUBLISH_SSOT"
SSOT_CONTRACT_REL_PATH = "config/agent_harness_contract.yaml"
_REQUIRED_SSOT_CONTRACT_KEYS: Tuple[str, ...] = (
    "spec_id", "master_repo", "output_rel_dir", "index_filename", "manifest_filename",
    "auto_publish_on_lot_done", "default_scope", "pin_symlink_active",
    "trigger_path_prefixes", "trigger_exact_files", "consumer_pin_schema",
)
_NON_COMMIT_MARKERS: FrozenSet[str] = frozenset({"", "READ_ONLY", "READ_ONLY_PLAN", "NO_CHANGES"})


class BatchSsotPublishMixin:
    """[ORCH-BATCH-01] Evaluates ssot_publication_contract and invokes target ssot_publish_command via CLI hook."""

    def load_ssot_publish_contract(self: Any) -> Optional[Dict[str, Any]]:
        """[ORCH-BATCH-01] Loads ssot_publication_contract Fail-Fast from orchestrator contract YAML."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        contract_p = (orch_root / SSOT_CONTRACT_REL_PATH) if (orch_root / SSOT_CONTRACT_REL_PATH).is_file() else (repo_root / SSOT_CONTRACT_REL_PATH)
        if not contract_p.is_file():
            return None
        try:
            loaded_doc = yaml.safe_load(contract_p.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(f"[ORCH-BATCH-01] Failed to parse '{contract_p}': {exc}") from exc
        if not isinstance(loaded_doc, dict) or "ssot_publication_contract" not in loaded_doc or not isinstance(loaded_doc["ssot_publication_contract"], dict):
            raise ValueError("[ORCH-BATCH-01] Missing or invalid 'ssot_publication_contract' mapping in agent_harness_contract.yaml.")
        spc = loaded_doc["ssot_publication_contract"]
        for req_k in _REQUIRED_SSOT_CONTRACT_KEYS:
            if req_k not in spc:
                raise ValueError(f"[ORCH-BATCH-01] Missing required key '{req_k}' in ssot_publication_contract.")
        auto_pub = spc["auto_publish_on_lot_done"]
        if not isinstance(auto_pub, bool):
            raise ValueError("[ORCH-BATCH-01] 'auto_publish_on_lot_done' must be a boolean.")
        default_scope, output_rel_dir = spc["default_scope"], spc["output_rel_dir"]
        if not isinstance(default_scope, str) or not default_scope.strip():
            raise ValueError("[ORCH-BATCH-01] 'default_scope' must be a non-empty string.")
        if not isinstance(output_rel_dir, str) or not output_rel_dir.strip():
            raise ValueError("[ORCH-BATCH-01] 'output_rel_dir' must be a non-empty string.")
        prefixes, exact_files = spc["trigger_path_prefixes"], spc["trigger_exact_files"]
        if not isinstance(prefixes, list) or not prefixes or not all(isinstance(p, str) and p.strip() for p in prefixes):
            raise ValueError("[ORCH-BATCH-01] 'trigger_path_prefixes' must be a non-empty list of non-empty strings.")
        if not isinstance(exact_files, list) or not exact_files or not all(isinstance(f, str) and f.strip() for f in exact_files):
            raise ValueError("[ORCH-BATCH-01] 'trigger_exact_files' must be a non-empty list of non-empty strings.")
        hook_key = str(spc.get("publish_hook_key") or "ssot_publish_command").strip() or "ssot_publish_command"
        env_raw = os.environ.get(BATCH_AUTO_PUBLISH_SSOT_ENV, "").strip()
        if env_raw not in ("", "0", "1"):
            raise ValueError(f"[ORCH-BATCH-01] Invalid {BATCH_AUTO_PUBLISH_SSOT_ENV}={env_raw!r} (expected '', '0', or '1').")
        enabled = auto_pub if env_raw == "" else (env_raw == "1")
        return {
            "enabled": enabled, "default_scope": default_scope.strip(), "output_rel_dir": output_rel_dir.strip(),
            "publish_hook_key": hook_key,
            "trigger_path_prefixes": [p.strip() for p in prefixes], "trigger_exact_files": [f.strip() for f in exact_files],
        }

    def compute_lot_changed_files(self: Any, pre_lot_head: Optional[str], post_lot_head: Optional[str] = None) -> List[str]:
        """[ORCH-BATCH-01] Computes sorted unique repository-relative paths changed across pre_lot_head..HEAD."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        pre_head = (pre_lot_head or "").strip()
        if not (repo_root / ".git").exists() or not pre_head:
            return []
        if post_lot_head is not None:
            post_head = post_lot_head.strip()
        else:
            rev_proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
            if rev_proc.returncode != 0:
                raise RuntimeError(f"[ORCH-BATCH-01] Failed to resolve HEAD in '{repo_root}': {(rev_proc.stderr or rev_proc.stdout).strip()}")
            post_head = rev_proc.stdout.strip()
        if not post_head or post_head == pre_head:
            return []
        diff_proc = subprocess.run(["git", "diff", "--name-only", f"{pre_head}..{post_head}"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
        if diff_proc.returncode != 0:
            raise RuntimeError(f"[ORCH-BATCH-01] Failed to diff '{pre_head}..{post_head}' in '{repo_root}': {(diff_proc.stderr or diff_proc.stdout).strip()}")
        return sorted({ln.strip() for ln in diff_proc.stdout.splitlines() if ln.strip()})

    def maybe_auto_publish_ssot(
        self: Any,
        batch_id: str,
        batch_dir: Path,
        pre_lot_head: Optional[str],
        build_id: str = "",
        master_log: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Evaluates SSOT trigger contract on a completed lot and executes target CLI publish hook."""
        repo_root = getattr(self, "repo_root", self.root_dir)
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        contract = self.load_ssot_publish_contract()
        if contract is None:
            return {"status": "skipped", "reason": "no_contract"}
        skip_reason: Optional[str] = None
        skip_extra: Dict[str, Any] = {}
        lot_target: Optional[str] = None
        if (plan_p := batch_dir / "batch_plan.yaml").is_file():
            try:
                p_doc = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                p_doc = None
            if isinstance(p_doc, dict) and str(p_doc.get("target") or "").strip():
                lot_target = str(p_doc["target"]).strip()
        t_spec = self.resolve_target_spec(repo_root, target_ref=lot_target, orchestrator_root=orch_root)
        hook_key = str(contract["publish_hook_key"])
        pub_cmd = str(t_spec.get(hook_key) or "").strip()
        if not pub_cmd:
            skip_reason = "module_target" if not bool(t_spec["is_default"]) else "no_publish_hook"
        if skip_reason is None:
            if not contract["enabled"]:
                skip_reason = "disabled"
            elif not (repo_root / ".git").exists() or not (pre_lot_head or "").strip():
                skip_reason = "no_git_head"
            elif (state_path := batch_dir / "batch_state.parquet").is_file():
                s_rows: List[Dict[str, Any]] = pq.read_table(state_path).to_pylist()
                if any(str(r["status"] or "") != "DONE" for r in s_rows):
                    return {"status": "skipped", "reason": "incomplete_lot"}
                if all(str(r["commit_sha"] or "").strip() in _NON_COMMIT_MARKERS for r in s_rows):
                    skip_reason = "no_write_commit"
                elif hasattr(self, "resolve_om_type") and not any(self.resolve_om_type(batch_dir, step_row=r) == "om-write" for r in s_rows):
                    skip_reason = "read_only_lot"
        if skip_reason is None:
            st_proc = subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
            if st_proc.returncode != 0 or st_proc.stdout.strip():
                skip_reason = "git_dirty"
        changed: List[str] = []
        matched: List[str] = []
        if skip_reason is None:
            changed = self.compute_lot_changed_files(pre_lot_head)
            if not changed:
                skip_reason = "no_changes"
            else:
                trigger_exact, trigger_prefixes = set(contract["trigger_exact_files"]), tuple(contract["trigger_path_prefixes"])
                matched = [p for p in changed if p in trigger_exact or p.startswith(trigger_prefixes)]
                if not matched:
                    skip_reason, skip_extra = "non_ssot_diff", {"changed_files": changed}
        if skip_reason is not None:
            log_line = f"⏭️ [SSOT AUTO-PUBLISH] Skipped for {batch_id} ({skip_reason}).\n"
            if master_log is not None:
                with open(master_log, "a", encoding="utf-8") as log_f:
                    log_f.write(log_line)
            return {"status": "skipped", "reason": skip_reason, **skip_extra}
        out_rel = Path(contract["output_rel_dir"])
        eff_out_dir = out_rel if out_rel.is_absolute() else (repo_root / out_rel)
        from tools.agy_run import build_isolated_agy_env
        t_root = Path(t_spec["root_dir"]).resolve()
        t_pypath = (repo_root / t_spec["pythonpath_rel"]).resolve()
        bid = build_id.strip()
        cmd = [*shlex.split(pub_cmd), "--root-dir", t_root.as_posix(), "--scope", contract["default_scope"], "--output-dir", eff_out_dir.as_posix(), "--batch-id", batch_id, "--json"]
        if bid:
            cmd.extend(["--build-id", bid])
        try:
            t_container = str(t_spec.get("docker_container") or "").strip()
            proc = AgyDockerExecMixin.run_container_command(t_container, cmd, workdir="/app", timeout_s=120.0) if t_container else subprocess.run(cmd, cwd=str(t_root), env=build_isolated_agy_env(root_dir=t_pypath), capture_output=True, text=True, timeout=120.0, check=False)
            if proc.returncode != 0:
                raise RuntimeError(f"[ORCH-BATCH-01] Publish hook failed (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
            res = json.loads(proc.stdout)
            if not isinstance(res, dict) or not isinstance(res.get("manifest"), dict):
                raise ValueError("[ORCH-BATCH-01] Publish hook returned invalid JSON payload without 'manifest'.")
        except (ValueError, RuntimeError, TimeoutError, subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
            err_line = f"⚠️ [SSOT AUTO-PUBLISH] Failed for {batch_id}: {exc}\n"
            print(err_line.rstrip(), file=sys.stderr)
            if master_log is not None:
                with open(master_log, "a", encoding="utf-8") as log_f:
                    log_f.write(err_line)
            return {"status": "error", "reason": "publish_failed", "error": str(exc)}
        mf = res["manifest"]
        prefix = "✅ [SSOT AUTO-PUBLISH] Published" if res.get("status") == "published" else "⏭️ [SSOT AUTO-PUBLISH] Already published"
        ok_line = f"{prefix} {mf['build_id']} ({mf['source_scope']}, {len(matched)} SSOT file(s), sha256={mf['bundle_sha256'][:12]}) -> {res.get('target_dir', eff_out_dir.as_posix())}\n"
        if master_log is not None:
            with open(master_log, "a", encoding="utf-8") as log_f:
                log_f.write(ok_line)
        return {**res, "matched_files": matched, "changed_files": changed}
