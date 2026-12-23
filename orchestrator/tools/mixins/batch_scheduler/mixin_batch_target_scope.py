# tools/mixins/batch_scheduler/mixin_batch_target_scope.py
"""[ORCH-BATCH-01] Orthogonal multi-target workspace contract loader and Git scope confinement mixin."""

from pathlib import Path
import re, subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple
import yaml

DEFAULT_TARGET_NAME = "geo-etl"
HARNESS_CONTRACT_REL_PATH = "config/agent_harness_contract.yaml"
_DEFAULT_BATCH_DIR_PREFIXES: Tuple[str, ...] = ("ISO", "INFRA", "OVERTURE", "EXP")
_REQUIRED_TARGET_KEYS: Tuple[str, ...] = (
    "root_rel", "missions_rel", "allowed_git_prefixes", "forbidden_git_prefixes",
    "docker_container", "supports_etl_replay", "qa_command", "qa_stamp_command",
    "smoke_command", "tree_command", "sync_headers_command", "ssot_publish_command",
    "pythonpath_rel", "prompts_rel",
)
_REL_PATH_KEYS: Tuple[str, ...] = ("root_rel", "missions_rel", "pythonpath_rel", "prompts_rel")
_PREFIX_LIST_KEYS: Tuple[str, ...] = ("allowed_git_prefixes", "forbidden_git_prefixes")
_OPT_STR_KEYS: Tuple[str, ...] = ("docker_container", "qa_stamp_command", "smoke_command", "sync_headers_command", "ssot_publish_command")
_REQ_STR_KEYS: Tuple[str, ...] = ("qa_command", "tree_command")
_REPLAY_POLICY_KEYS: Tuple[str, ...] = (
    "dual_sentinels", "corridor_full_toi", "excluded_nano_sentinels",
    "devex_path_prefixes", "devex_exact_files", "dags", "run_discovery_paths",
)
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
            "default_target": DEFAULT_TARGET_NAME, "batch_dir_prefixes": list(_DEFAULT_BATCH_DIR_PREFIXES),
            "targets": {DEFAULT_TARGET_NAME: {**_NATIVE_GEO_ETL_SPEC, "allowed_git_prefixes": [], "forbidden_git_prefixes": ["modules/", "orchestrator/"]}},
        }
        if contract_path is not None:
            cp = Path(contract_path); c_path = cp if cp.is_absolute() else (root_p / cp)
            if not c_path.is_file(): raise FileNotFoundError(f"[ORCH-BATCH-01] Missing harness contract file: '{c_path.as_posix()}'.")
        elif orchestrator_root is not None:
            c_path = Path(orchestrator_root) / HARNESS_CONTRACT_REL_PATH
            if not c_path.is_file(): return native_fb
        else:
            cand = next((p for p in (root_p / "orchestrator" / HARNESS_CONTRACT_REL_PATH, root_p / HARNESS_CONTRACT_REL_PATH) if p.is_file()), None)
            if cand is None: return native_fb
            c_path = cand
        try: loaded_doc = yaml.safe_load(c_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc: raise ValueError(f"[ORCH-BATCH-01] Failed to parse harness contract '{c_path.as_posix()}': {exc}") from exc
        if not isinstance(loaded_doc, dict): raise ValueError(f"[ORCH-BATCH-01] Invalid harness contract root mapping in '{c_path.as_posix()}'.")
        if "workspace_targets" not in loaded_doc:
            if contract_path is None: return native_fb
            raise ValueError(f"[ORCH-BATCH-01] Missing 'workspace_targets' section in '{c_path.as_posix()}'.")
        wt = loaded_doc["workspace_targets"]
        if not isinstance(wt, dict): raise ValueError("[ORCH-BATCH-01] 'workspace_targets' must be a YAML mapping.")
        if "default_target" not in wt or not isinstance(wt["default_target"], str) or not wt["default_target"].strip():
            raise ValueError("[ORCH-BATCH-01] 'workspace_targets.default_target' must be a non-empty string.")
        if "targets" not in wt or not isinstance(wt["targets"], dict) or not wt["targets"]:
            raise ValueError("[ORCH-BATCH-01] 'workspace_targets.targets' must be a non-empty mapping.")
        raw_bdp = wt.get("batch_dir_prefixes")
        if raw_bdp is None: batch_dir_prefixes = list(_DEFAULT_BATCH_DIR_PREFIXES)
        elif isinstance(raw_bdp, list) and raw_bdp and all(isinstance(p, str) and p.strip() for p in raw_bdp): batch_dir_prefixes = [p.strip() for p in raw_bdp]
        else: raise ValueError("[ORCH-BATCH-01] 'workspace_targets.batch_dir_prefixes' must be a non-empty list of non-empty strings.")
        default_target, validated = wt["default_target"].strip(), {}
        for t_name, raw_entry in wt["targets"].items():
            if not isinstance(t_name, str) or not t_name.strip() or not isinstance(raw_entry, dict):
                raise ValueError(f"[ORCH-BATCH-01] Invalid target entry for '{t_name!r}' in workspace_targets.")
            clean_name = t_name.strip()
            for req_k in _REQUIRED_TARGET_KEYS:
                if req_k not in raw_entry: raise ValueError(f"[ORCH-BATCH-01] Missing required key '{req_k}' for target '{clean_name}'.")
            entry: Dict[str, Any] = {}
            for rel_k in _REL_PATH_KEYS:
                raw_rel = raw_entry[rel_k]
                if not isinstance(raw_rel, str) or not raw_rel.strip(): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{rel_k}' must be a non-empty string.")
                norm_rel = raw_rel.strip().replace("\\", "/")
                if "\x00" in norm_rel or norm_rel.startswith(("/", "~")) or (len(norm_rel) >= 2 and norm_rel[1] == ":") or ".." in norm_rel.split("/"):
                    raise ValueError(f"[ORCH-BATCH-01] Unsafe path '{raw_rel}' in target '{clean_name}.{rel_k}'.")
                while norm_rel.startswith("./") and norm_rel != "./": norm_rel = norm_rel[2:]
                entry[rel_k] = "." if norm_rel in (".", "./") else norm_rel.rstrip("/")
            for pref_k in _PREFIX_LIST_KEYS:
                raw_prefs = raw_entry[pref_k]
                if not isinstance(raw_prefs, list): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{pref_k}' must be a list of strings.")
                clean_prefs: List[str] = []
                for pref in raw_prefs:
                    if not isinstance(pref, str) or not pref.strip(): raise ValueError(f"[ORCH-BATCH-01] Empty prefix in target '{clean_name}.{pref_k}'.")
                    norm_p = pref.strip().replace("\\", "/")
                    if "\x00" in norm_p or norm_p.startswith(("/", "~")) or (len(norm_p) >= 2 and norm_p[1] == ":") or ".." in norm_p.split("/"):
                        raise ValueError(f"[ORCH-BATCH-01] Unsafe prefix '{pref}' in target '{clean_name}.{pref_k}'.")
                    while norm_p.startswith("./"): norm_p = norm_p[2:]
                    if not norm_p or norm_p == ".": raise ValueError(f"[ORCH-BATCH-01] Invalid prefix '{pref}' in target '{clean_name}.{pref_k}'.")
                    clean_prefs.append(norm_p)
                entry[pref_k] = clean_prefs
            for opt_k in _OPT_STR_KEYS:
                opt_val = raw_entry[opt_k]
                if opt_val is not None and (not isinstance(opt_val, str) or not opt_val.strip()):
                    raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{opt_k}' must be null or a non-empty string.")
                entry[opt_k] = None if opt_val is None else opt_val.strip()
            if not isinstance(raw_entry["supports_etl_replay"], bool): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.supports_etl_replay' must be a boolean.")
            entry["supports_etl_replay"] = raw_entry["supports_etl_replay"]
            for req_str_k in _REQ_STR_KEYS:
                s_val = raw_entry[req_str_k]
                if not isinstance(s_val, str) or not s_val.strip(): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{req_str_k}' must be a non-empty string.")
                entry[req_str_k] = s_val.strip()
            raw_rp = raw_entry.get("replay_policy")
            if raw_rp is not None:
                if not isinstance(raw_rp, dict): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy' must be a mapping.")
                for rp_k in _REPLAY_POLICY_KEYS:
                    if rp_k not in raw_rp: raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy' missing key '{rp_k}'.")
                dags_map = raw_rp["dags"]
                if not isinstance(dags_map, dict) or not dags_map: raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy.dags' must be a non-empty mapping.")
                for d_name, d_cfg in dags_map.items():
                    if not isinstance(d_cfg, dict): raise ValueError(f"[ORCH-BATCH-01] Invalid replay_policy.dags['{d_name}'] in target '{clean_name}'.")
                    p_rx = d_cfg.get("path_regex")
                    if p_rx is not None:
                        if not isinstance(p_rx, str) or not p_rx.strip(): raise ValueError(f"[ORCH-BATCH-01] Invalid path_regex in '{clean_name}.replay_policy.dags.{d_name}'.")
                        try: re.compile(p_rx)
                        except re.error as exc: raise ValueError(f"[ORCH-BATCH-01] Uncompilable path_regex in '{clean_name}.replay_policy.dags.{d_name}': {exc}") from exc
                rdp_map = raw_rp["run_discovery_paths"]
                if not isinstance(rdp_map, dict): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy.run_discovery_paths' must be a mapping.")
                for r_k, r_v in rdp_map.items():
                    if not isinstance(r_v, str) or not r_v.strip(): raise ValueError(f"[ORCH-BATCH-01] Invalid run_discovery_paths['{r_k}'] in target '{clean_name}'.")
                    nr = r_v.strip().replace("\\", "/")
                    if "\x00" in nr or nr.startswith(("/", "~")) or (len(nr) >= 2 and nr[1] == ":") or ".." in nr.split("/"):
                        raise ValueError(f"[ORCH-BATCH-01] Unsafe run_discovery_paths['{r_k}'] '{r_v}' in target '{clean_name}'.")
            entry["replay_policy"] = raw_rp
            validated[clean_name] = entry
        if default_target not in validated: raise ValueError(f"[ORCH-BATCH-01] default_target '{default_target}' is not declared in workspace_targets.targets.")
        return {"default_target": default_target, "batch_dir_prefixes": batch_dir_prefixes, "targets": validated}

    @staticmethod
    def resolve_target_spec(root_dir: Path, target_ref: Optional[str] = None, contract_path: Optional[Path] = None, orchestrator_root: Optional[Path] = None) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Resolve a single workspace target spec with confined root_dir and canonical keys."""
        root_resolved = Path(root_dir).resolve()
        catalog = BatchTargetScopeMixin.load_workspace_targets(root_resolved, contract_path=contract_path, orchestrator_root=orchestrator_root)
        default_name = str(catalog["default_target"])
        eff_name = default_name if (target_ref is None or not str(target_ref).strip()) else str(target_ref).strip()
        targets: Dict[str, Dict[str, Any]] = catalog["targets"]
        if eff_name not in targets: raise ValueError(f"[ORCH-BATCH-01] Unknown workspace target '{eff_name}'. Declared targets: {sorted(targets.keys())}.")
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
        for req_k in ("name", "allowed_git_prefixes", "forbidden_git_prefixes"):
            if req_k not in target_spec: raise ValueError(f"[ORCH-BATCH-01] Invalid target_spec: missing '{req_k}'.")
        t_name = str(target_spec["name"])
        allowed = [str(p).strip().replace("\\", "/") for p in target_spec["allowed_git_prefixes"]]
        forbidden = [str(p).strip().replace("\\", "/") for p in target_spec["forbidden_git_prefixes"]]
        normalized: List[str] = []
        for raw in files:
            if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
                raise ValueError(f"[ORCH-BATCH-01] Invalid empty or null-byte file path for target '{t_name}': {raw!r}.")
            norm = raw.strip().replace("\\", "/")
            if norm.startswith(("/", "~")) or (len(norm) >= 2 and norm[1] == ":"):
                raise ValueError(f"[ORCH-BATCH-01] Absolute or home-relative path forbidden for target '{t_name}': '{raw}'.")
            while norm.startswith("./"): norm = norm[2:]
            if not norm or norm == "." or norm.startswith(("/", "~")) or ".." in norm.split("/"):
                raise ValueError(f"[ORCH-BATCH-01] Path traversal or invalid relative path forbidden for target '{t_name}': '{raw}'.")
            for fp in forbidden:
                fp_base = fp.rstrip("/")
                if norm == fp_base or norm.startswith(f"{fp_base}/"):
                    raise ValueError(f"[ORCH-BATCH-01] Path '{norm}' violates forbidden prefix '{fp}' for target '{t_name}'.")
            if allowed and not any(norm == ap.rstrip("/") or norm.startswith(f"{ap.rstrip('/')}/") for ap in allowed):
                raise ValueError(f"[ORCH-BATCH-01] Path '{norm}' is outside allowed prefixes {allowed} for target '{t_name}'.")
            normalized.append(norm)
        return normalized

    @staticmethod
    def assert_git_scope_confinement(root_dir: Path, target_spec: Dict[str, Any], dirty_paths: Optional[Sequence[str]] = None, from_head: Optional[str] = None, to_head: str = "HEAD") -> List[str]:
        """[ORCH-BATCH-01] Enforce Git working-tree and optional commit-range (from_head..to_head) scope confinement."""
        candidates: List[str] = []
        if dirty_paths is not None: candidates.extend(dirty_paths)
        else:
            try: proc = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=str(root_dir), capture_output=True, text=True, check=False)
            except OSError as exc: raise RuntimeError(f"[ORCH-BATCH-01] Failed to invoke git status in '{Path(root_dir).as_posix()}': {exc}") from exc
            if proc.returncode != 0: raise RuntimeError(f"[ORCH-BATCH-01] git status failed in '{Path(root_dir).as_posix()}' (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
            for raw_ln in proc.stdout.splitlines():
                line = raw_ln.rstrip("\r\n")
                if len(line) < 4: continue
                status_xy, payload = line[:2], line[3:]
                parts = payload.split(" -> ", 1) if (("R" in status_xy or "C" in status_xy) and " -> " in payload) else [payload]
                for item in parts:
                    tok = item.strip()
                    if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"': tok = tok[1:-1].encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
                    candidates.append(tok)
            if from_head is not None and from_head != "":
                for lbl, ref in (("from_head", from_head), ("to_head", to_head)):
                    if not isinstance(ref, str) or not ref.strip() or any(c.isspace() for c in ref) or ref.startswith("-") or "\x00" in ref:
                        raise ValueError(f"[ORCH-BATCH-01] Invalid git ref '{lbl}': {ref!r}.")
                try: d_proc = subprocess.run(["git", "diff", "--name-status", "-M", f"{from_head}..{to_head}"], cwd=str(root_dir), capture_output=True, text=True, check=False)
                except OSError as exc: raise RuntimeError(f"[ORCH-BATCH-01] Failed to invoke git diff in '{Path(root_dir).as_posix()}': {exc}") from exc
                if d_proc.returncode != 0: raise RuntimeError(f"[ORCH-BATCH-01] git diff '{from_head}..{to_head}' failed in '{Path(root_dir).as_posix()}' (rc={d_proc.returncode}): {(d_proc.stderr or d_proc.stdout).strip()}")
                for raw_ln in d_proc.stdout.splitlines():
                    cols = raw_ln.rstrip("\r\n").split("\t")
                    if len(cols) < 2: continue
                    for item in ([cols[1], cols[2]] if (cols[0].strip().startswith(("R", "C")) and len(cols) >= 3) else [cols[1]]):
                        tok = item.strip()
                        if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"': tok = tok[1:-1].encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
                        candidates.append(tok)
        return [] if not candidates else sorted(set(BatchTargetScopeMixin.validate_target_file_paths(target_spec, candidates)))
