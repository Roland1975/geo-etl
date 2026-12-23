# tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py
"""[TOOL-DEVEX-17] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Post-lot SSOT auto-publish hook mixin for BatchWorkerMixin."""

import os, subprocess, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
import pyarrow.parquet as pq
import yaml

from tools.publish_ssot import PublishSsotTool

BATCH_AUTO_PUBLISH_SSOT_ENV = "BATCH_AUTO_PUBLISH_SSOT"
SSOT_CONTRACT_REL_PATH = "config/agent_harness_contract.yaml"
_REQUIRED_SSOT_CONTRACT_KEYS: Tuple[str, ...] = (
    "spec_id", "master_repo", "output_rel_dir", "index_filename", "manifest_filename",
    "auto_publish_on_lot_done", "default_scope", "pin_symlink_active",
    "trigger_path_prefixes", "trigger_exact_files", "consumer_pin_schema",
)
_NON_COMMIT_MARKERS: FrozenSet[str] = frozenset({"", "READ_ONLY", "READ_ONLY_PLAN", "NO_CHANGES"})


class BatchSsotPublishMixin:
    """[TOOL-DEVEX-17] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Triggers immutable SSOT publication on DONE write lots."""

    def load_ssot_publish_contract(self: Any) -> Optional[Dict[str, Any]]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-25] Loads ssot_publication_contract Fail-Fast and resolves env opt-out/opt-in."""
        contract_p = self.root_dir / SSOT_CONTRACT_REL_PATH
        if not contract_p.is_file():
            return None
        try:
            loaded_doc = yaml.safe_load(contract_p.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Failed to parse '{contract_p}': {exc}") from exc
        if not isinstance(loaded_doc, dict) or "ssot_publication_contract" not in loaded_doc or not isinstance(loaded_doc["ssot_publication_contract"], dict):
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-25] Missing or invalid 'ssot_publication_contract' mapping in agent_harness_contract.yaml.")
        spc = loaded_doc["ssot_publication_contract"]
        for req_k in _REQUIRED_SSOT_CONTRACT_KEYS:
            if req_k not in spc:
                raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-25] Missing required key '{req_k}' in ssot_publication_contract.")
        auto_pub = spc["auto_publish_on_lot_done"]
        if not isinstance(auto_pub, bool):
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-25] 'auto_publish_on_lot_done' must be a boolean.")
        default_scope, output_rel_dir = spc["default_scope"], spc["output_rel_dir"]
        if not isinstance(default_scope, str) or not default_scope.strip():
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-25] 'default_scope' must be a non-empty string.")
        if not isinstance(output_rel_dir, str) or not output_rel_dir.strip():
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-25] 'output_rel_dir' must be a non-empty string.")
        prefixes, exact_files = spc["trigger_path_prefixes"], spc["trigger_exact_files"]
        if not isinstance(prefixes, list) or not prefixes or not all(isinstance(p, str) and p.strip() for p in prefixes):
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-25] 'trigger_path_prefixes' must be a non-empty list of non-empty strings.")
        if not isinstance(exact_files, list) or not exact_files or not all(isinstance(f, str) and f.strip() for f in exact_files):
            raise ValueError("[TOOL-DEVEX-17] [GLOBAL-ARC-25] 'trigger_exact_files' must be a non-empty list of non-empty strings.")
        env_raw = os.environ.get(BATCH_AUTO_PUBLISH_SSOT_ENV, "").strip()
        if env_raw not in ("", "0", "1"):
            raise ValueError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-25] Invalid {BATCH_AUTO_PUBLISH_SSOT_ENV}={env_raw!r} (expected '', '0', or '1').")
        enabled = auto_pub if env_raw == "" else (env_raw == "1")
        return {
            "enabled": enabled, "default_scope": default_scope.strip(), "output_rel_dir": output_rel_dir.strip(),
            "trigger_path_prefixes": [p.strip() for p in prefixes], "trigger_exact_files": [f.strip() for f in exact_files],
        }

    def compute_lot_changed_files(self: Any, pre_lot_head: Optional[str], post_lot_head: Optional[str] = None) -> List[str]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Computes sorted unique repository-relative paths changed across pre_lot_head..HEAD."""
        pre_head = (pre_lot_head or "").strip()
        if not (self.root_dir / ".git").exists() or not pre_head:
            return []
        if post_lot_head is not None:
            post_head = post_lot_head.strip()
        else:
            rev_proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(self.root_dir), capture_output=True, text=True, timeout=15, check=False)
            if rev_proc.returncode != 0:
                raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Failed to resolve HEAD in '{self.root_dir}': {(rev_proc.stderr or rev_proc.stdout).strip()}")
            post_head = rev_proc.stdout.strip()
        if not post_head or post_head == pre_head:
            return []
        diff_proc = subprocess.run(["git", "diff", "--name-only", f"{pre_head}..{post_head}"], cwd=str(self.root_dir), capture_output=True, text=True, timeout=15, check=False)
        if diff_proc.returncode != 0:
            raise RuntimeError(f"[TOOL-DEVEX-17] [GLOBAL-ARC-27] Failed to diff '{pre_head}..{post_head}' in '{self.root_dir}': {(diff_proc.stderr or diff_proc.stdout).strip()}")
        return sorted({ln.strip() for ln in diff_proc.stdout.splitlines() if ln.strip()})

    def maybe_auto_publish_ssot(
        self: Any,
        batch_id: str,
        batch_dir: Path,
        pre_lot_head: Optional[str],
        build_id: str = "",
        master_log: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-17] [GLOBAL-ARC-27] Evaluates SSOT trigger contract on a completed lot and publishes once atomically."""
        contract = self.load_ssot_publish_contract()
        if contract is None:
            return {"status": "skipped", "reason": "no_contract"}
        skip_reason: Optional[str] = None
        skip_extra: Dict[str, Any] = {}
        log_line: Optional[str] = None
        if (plan_p := batch_dir / "batch_plan.yaml").is_file():
            try:
                p_doc = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                p_doc = None
            if isinstance(p_doc, dict) and "target" in p_doc and str(p_doc["target"] or "").strip() not in ("", "geo-etl"):
                skip_reason = "module_target"
        if skip_reason is None:
            if not contract["enabled"]:
                skip_reason = "disabled"
            elif not (self.root_dir / ".git").exists() or not (pre_lot_head or "").strip():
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
            st_proc = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.root_dir), capture_output=True, text=True, timeout=15, check=False)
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
        eff_out_dir = out_rel if out_rel.is_absolute() else (self.root_dir / out_rel)
        try:
            res = PublishSsotTool(root_dir=self.root_dir).publish(build_id=build_id.strip() or None, scope=contract["default_scope"], output_dir=eff_out_dir, batch_id=batch_id, dry_run=False)
        except (ValueError, FileNotFoundError, FileExistsError, RuntimeError, OSError) as exc:
            err_line = f"⚠️ [SSOT AUTO-PUBLISH] Failed for {batch_id}: {exc}\n"
            print(err_line.rstrip(), file=sys.stderr)
            if master_log is not None:
                with open(master_log, "a", encoding="utf-8") as log_f:
                    log_f.write(err_line)
            return {"status": "error", "reason": "publish_failed", "error": str(exc)}
        mf = res["manifest"]
        prefix = "✅ [SSOT AUTO-PUBLISH] Published" if res["status"] == "published" else "⏭️ [SSOT AUTO-PUBLISH] Already published"
        ok_line = f"{prefix} {mf['build_id']} ({mf['source_scope']}, {len(matched)} SSOT file(s), sha256={mf['bundle_sha256'][:12]}) -> {res['target_dir']}\n"
        if master_log is not None:
            with open(master_log, "a", encoding="utf-8") as log_f:
                log_f.write(ok_line)
        return {**res, "matched_files": matched, "changed_files": changed}
