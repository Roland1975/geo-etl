# tools/mixins/batch_scheduler/mixin_batch_target_scope.py
"""[ORCH-BATCH-01] Orthogonal multi-target workspace contract loader and Git scope confinement mixin."""

from pathlib import Path
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple
import yaml

from tools.batch_spawn_contract_helpers import (
    unquote_git_path,
    validate_target_file_paths as _validate_target_file_paths,
    validate_workspace_target_entry,
)

DEFAULT_TARGET_NAME = "geo-etl"
HARNESS_CONTRACT_REL_PATH = "config/agent_harness_contract.yaml"
_DEFAULT_BATCH_DIR_PREFIXES: Tuple[str, ...] = ("ISO", "INFRA", "OVERTURE", "EXP")
_NATIVE_GEO_ETL_SPEC: Dict[str, Any] = {
    "root_rel": ".", "missions_rel": "docs/missions", "allowed_git_prefixes": [],
    "forbidden_git_prefixes": ["modules/", "orchestrator/"], "docker_container": None,
    "supports_etl_replay": True, "qa_command": "make check-q",
    "qa_stamp_command": "python3 tools/check_qa.py --check-stamp", "smoke_command": None,
    "tree_command": "make tree", "sync_headers_command": "python3 tools/sync_headers.py",
    "ssot_publish_command": "python3 tools/publish_ssot.py", "pythonpath_rel": ".",
    "prompts_rel": "docs/prompts", "replay_policy": None,
}


class BatchTargetScopeMixin:
    """[ORCH-BATCH-01] Resolves workspace_targets and enforces 1-lot-1-target Git scope confinement."""

    @staticmethod
    def load_workspace_targets(root_dir: Path, contract_path: Optional[Path] = None, orchestrator_root: Optional[Path] = None) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Load and Fail-Fast validate workspace_targets from agent_harness_contract.yaml."""
        root_p = Path(root_dir)
        native_fb: Dict[str, Any] = {
            "default_target": DEFAULT_TARGET_NAME,
            "batch_dir_prefixes": list(_DEFAULT_BATCH_DIR_PREFIXES),
            "targets": {DEFAULT_TARGET_NAME: {**_NATIVE_GEO_ETL_SPEC, "allowed_git_prefixes": [], "forbidden_git_prefixes": ["modules/", "orchestrator/"]}},
        }
        if contract_path is not None:
            cp = Path(contract_path)
            c_path = cp if cp.is_absolute() else (root_p / cp)
            if not c_path.is_file():
                raise FileNotFoundError(f"[ORCH-BATCH-01] Missing harness contract file: '{c_path.as_posix()}'.")
        elif orchestrator_root is not None:
            c_path = Path(orchestrator_root) / HARNESS_CONTRACT_REL_PATH
            if not c_path.is_file():
                return native_fb
        else:
            cand = next((p for p in (root_p / "orchestrator" / HARNESS_CONTRACT_REL_PATH, root_p / HARNESS_CONTRACT_REL_PATH) if p.is_file()), None)
            if cand is None:
                return native_fb
            c_path = cand
        try: loaded_doc = yaml.safe_load(c_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc: raise ValueError(f"[ORCH-BATCH-01] Failed to parse harness contract '{c_path.as_posix()}': {exc}") from exc
        if not isinstance(loaded_doc, dict):
            raise ValueError(f"[ORCH-BATCH-01] Invalid harness contract root mapping in '{c_path.as_posix()}'.")
        if "workspace_targets" not in loaded_doc:
            if contract_path is None:
                return native_fb
            raise ValueError(f"[ORCH-BATCH-01] Missing 'workspace_targets' section in '{c_path.as_posix()}'.")
        wt = loaded_doc["workspace_targets"]
        if not isinstance(wt, dict):
            raise ValueError("[ORCH-BATCH-01] 'workspace_targets' must be a YAML mapping.")
        if "default_target" not in wt or not isinstance(wt["default_target"], str) or not wt["default_target"].strip():
            raise ValueError("[ORCH-BATCH-01] 'workspace_targets.default_target' must be a non-empty string.")
        if "targets" not in wt or not isinstance(wt["targets"], dict) or not wt["targets"]:
            raise ValueError("[ORCH-BATCH-01] 'workspace_targets.targets' must be a non-empty mapping.")
        raw_bdp = wt.get("batch_dir_prefixes")
        if raw_bdp is None:
            batch_dir_prefixes = list(_DEFAULT_BATCH_DIR_PREFIXES)
        elif isinstance(raw_bdp, list) and raw_bdp and all(isinstance(p, str) and p.strip() for p in raw_bdp):
            batch_dir_prefixes = [p.strip() for p in raw_bdp]
        else:
            raise ValueError("[ORCH-BATCH-01] 'workspace_targets.batch_dir_prefixes' must be a non-empty list of non-empty strings.")
        default_target, validated = wt["default_target"].strip(), {}
        for t_name, raw_entry in wt["targets"].items():
            if not isinstance(t_name, str) or not t_name.strip() or not isinstance(raw_entry, dict):
                raise ValueError(f"[ORCH-BATCH-01] Invalid target entry for '{t_name!r}' in workspace_targets.")
            clean_name = t_name.strip()
            validated[clean_name] = validate_workspace_target_entry(clean_name, raw_entry)
        if default_target not in validated:
            raise ValueError(f"[ORCH-BATCH-01] default_target '{default_target}' is not declared in workspace_targets.targets.")
        return {"default_target": default_target, "batch_dir_prefixes": batch_dir_prefixes, "targets": validated}

    @staticmethod
    def resolve_target_spec(root_dir: Path, target_ref: Optional[str] = None, contract_path: Optional[Path] = None, orchestrator_root: Optional[Path] = None) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Resolve a single workspace target spec with confined root_dir and canonical keys."""
        root_resolved = Path(root_dir).resolve()
        catalog = BatchTargetScopeMixin.load_workspace_targets(root_resolved, contract_path=contract_path, orchestrator_root=orchestrator_root)
        default_name = str(catalog["default_target"])
        eff_name = default_name if (target_ref is None or not str(target_ref).strip()) else str(target_ref).strip()
        targets: Dict[str, Dict[str, Any]] = catalog["targets"]
        if eff_name not in targets:
            raise ValueError(f"[ORCH-BATCH-01] Unknown workspace target '{eff_name}'. Declared targets: {sorted(targets.keys())}.")
        entry = targets[eff_name]
        target_root_dir = (root_resolved / entry["root_rel"]).resolve()
        if not target_root_dir.is_relative_to(root_resolved):
            raise ValueError(f"[ORCH-BATCH-01] Target '{eff_name}' root_rel '{entry['root_rel']}' escapes root_dir '{root_resolved.as_posix()}'.")
        return {
            "name": eff_name, "is_default": eff_name == default_name, "root_rel": entry["root_rel"], "root_dir": target_root_dir,
            "missions_rel": entry["missions_rel"], "allowed_git_prefixes": list(entry["allowed_git_prefixes"]),
            "forbidden_git_prefixes": list(entry["forbidden_git_prefixes"]), "docker_container": entry["docker_container"],
            "supports_etl_replay": entry["supports_etl_replay"], "qa_command": entry["qa_command"],
            "qa_stamp_command": entry["qa_stamp_command"], "smoke_command": entry["smoke_command"],
            "tree_command": entry["tree_command"], "sync_headers_command": entry["sync_headers_command"],
            "ssot_publish_command": entry["ssot_publish_command"], "pythonpath_rel": entry["pythonpath_rel"],
            "prompts_rel": entry["prompts_rel"], "replay_policy": entry["replay_policy"],
        }

    @staticmethod
    def validate_target_file_paths(target_spec: Dict[str, Any], files: Sequence[str]) -> List[str]:
        """[ORCH-BATCH-01] Normalize and Fail-Fast validate repository-relative paths against target prefix rules."""
        return _validate_target_file_paths(target_spec, files)

    @staticmethod
    def assert_git_scope_confinement(root_dir: Path, target_spec: Dict[str, Any], dirty_paths: Optional[Sequence[str]] = None, from_head: Optional[str] = None, to_head: str = "HEAD") -> List[str]:
        """[ORCH-BATCH-01] Enforce Git working-tree and optional commit-range (from_head..to_head) scope confinement."""
        candidates: List[str] = []
        if dirty_paths is not None:
            candidates.extend(dirty_paths)
        else:
            try: proc = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=str(root_dir), capture_output=True, text=True, check=False)
            except OSError as exc: raise RuntimeError(f"[ORCH-BATCH-01] Failed to invoke git status in '{Path(root_dir).as_posix()}': {exc}") from exc
            if proc.returncode != 0:
                raise RuntimeError(f"[ORCH-BATCH-01] git status failed in '{Path(root_dir).as_posix()}' (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
            for raw_ln in proc.stdout.splitlines():
                line = raw_ln.rstrip("\r\n")
                if len(line) < 4:
                    continue
                status_xy, payload = line[:2], line[3:]
                parts = payload.split(" -> ", 1) if (("R" in status_xy or "C" in status_xy) and " -> " in payload) else [payload]
                candidates.extend(unquote_git_path(item) for item in parts)
            if from_head is not None and from_head != "":
                for lbl, ref in (("from_head", from_head), ("to_head", to_head)):
                    if not isinstance(ref, str) or not ref.strip() or any(c.isspace() for c in ref) or ref.startswith("-") or "\x00" in ref:
                        raise ValueError(f"[ORCH-BATCH-01] Invalid git ref '{lbl}': {ref!r}.")
                try: d_proc = subprocess.run(["git", "diff", "--name-status", "-M", f"{from_head}..{to_head}"], cwd=str(root_dir), capture_output=True, text=True, check=False)
                except OSError as exc: raise RuntimeError(f"[ORCH-BATCH-01] Failed to invoke git diff in '{Path(root_dir).as_posix()}': {exc}") from exc
                if d_proc.returncode != 0:
                    raise RuntimeError(f"[ORCH-BATCH-01] git diff '{from_head}..{to_head}' failed in '{Path(root_dir).as_posix()}' (rc={d_proc.returncode}): {(d_proc.stderr or d_proc.stdout).strip()}")
                for raw_ln in d_proc.stdout.splitlines():
                    cols = raw_ln.rstrip("\r\n").split("\t")
                    if len(cols) < 2:
                        continue
                    items = [cols[1], cols[2]] if (cols[0].strip().startswith(("R", "C")) and len(cols) >= 3) else [cols[1]]
                    candidates.extend(unquote_git_path(item) for item in items)
        return [] if not candidates else sorted(set(BatchTargetScopeMixin.validate_target_file_paths(target_spec, candidates)))
