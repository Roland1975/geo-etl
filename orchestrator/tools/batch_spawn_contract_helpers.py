# tools/batch_spawn_contract_helpers.py
"""[ORCH-BATCH-01] Pure contract helpers for workspace_targets, path safety, AUTO_PLAN_MANIFEST, and replay_policy."""

import re
from typing import AbstractSet, Any, Dict, List, Optional, Pattern, Sequence, Set, Tuple
import yaml

AUTO_PLAN_START_MARKER = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
AUTO_PLAN_END_MARKER = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
NO_OP_CLEAN_STATUS = "NO_OP_CLEAN"
_DEFAULT_TARGET_NAME = "geo-etl"
_REQUIRED_TARGET_KEYS: Tuple[str, ...] = ("root_rel", "missions_rel", "allowed_git_prefixes", "forbidden_git_prefixes", "docker_container", "supports_etl_replay", "qa_command", "qa_stamp_command", "smoke_command", "tree_command", "sync_headers_command", "ssot_publish_command", "pythonpath_rel", "prompts_rel")
_REL_PATH_KEYS: Tuple[str, ...] = ("root_rel", "missions_rel", "pythonpath_rel", "prompts_rel")
_PREFIX_LIST_KEYS: Tuple[str, ...] = ("allowed_git_prefixes", "forbidden_git_prefixes")
_OPT_STR_KEYS: Tuple[str, ...] = ("docker_container", "qa_stamp_command", "smoke_command", "sync_headers_command", "ssot_publish_command")
_REQ_STR_KEYS: Tuple[str, ...] = ("qa_command", "tree_command")
_REPLAY_POLICY_KEYS: Tuple[str, ...] = ("dual_sentinels", "corridor_full_toi", "excluded_nano_sentinels", "devex_path_prefixes", "devex_exact_files", "dags", "run_discovery_paths")
_REQUIRED_MANIFEST_KEYS: Tuple[str, ...] = ("slug", "title", "context_source", "objectives", "target_files", "ssot_specs", "requires_etl_replay", "validation_cmd")
_SPAWN_SLUG_RE, _OUTER_FENCE_RE = re.compile(r"^[a-z0-9_]+$"), re.compile(r"^([`~]{3,})(.*)$")
_FENCED_YAML_RE = re.compile(r"^```(?:ya?ml)?\s*\n([\s\S]*?)\n```\s*$", re.IGNORECASE)
_MANIFEST_RO_FORBIDDEN_RE = re.compile(r"MODE:\s*READ_ONLY(?:_PLAN)?\b", re.IGNORECASE)

__all__ = [
    "AUTO_PLAN_END_MARKER", "AUTO_PLAN_START_MARKER", "NO_OP_CLEAN_STATUS", "extract_manifest_raw_block",
    "normalize_safe_rel_path", "parse_manifest_envelope", "unquote_git_path", "validate_manifest_mission_fields",
    "validate_replay_and_validation_cmd", "validate_target_file_paths", "validate_workspace_target_entry",
]


def normalize_safe_rel_path(raw: Any, context_label: str, *, allow_dot: bool = False, strip_trailing_slash: bool = False) -> str:
    """[ORCH-BATCH-01] Normalizes and Fail-Fast validates a repository-relative path without traversal or absolutes."""
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw: raise ValueError(f"[ORCH-BATCH-01] Invalid empty or null-byte path for {context_label}: {raw!r}.")
    norm = raw.strip().replace("\\", "/")
    if norm.startswith(("/", "~")) or (len(norm) >= 2 and norm[1] == ":") or ".." in norm.split("/"): raise ValueError(f"[ORCH-BATCH-01] Unsafe or absolute path '{raw}' for {context_label}.")
    while norm.startswith("./") and (not allow_dot or norm != "./"): norm = norm[2:]
    if allow_dot and norm in (".", "./"): return "."
    if not norm or norm == "." or norm.startswith(("/", "~")) or ".." in norm.split("/"): raise ValueError(f"[ORCH-BATCH-01] Path traversal or invalid relative path '{raw}' for {context_label}.")
    return norm.rstrip("/") if strip_trailing_slash else norm


def unquote_git_path(token: str) -> str:
    """[ORCH-BATCH-01] Unquotes C-escaped Git porcelain/diff path tokens."""
    tok = token.strip()
    if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"': return tok[1:-1].encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
    return tok


def validate_workspace_target_entry(clean_name: str, raw_entry: Dict[str, Any]) -> Dict[str, Any]:
    """[ORCH-BATCH-01] Validates a single workspace_targets entry and optional replay_policy schema."""
    if (missing := [k for k in _REQUIRED_TARGET_KEYS if k not in raw_entry]): raise ValueError(f"[ORCH-BATCH-01] Missing required key '{missing[0]}' for target '{clean_name}'.")
    entry: Dict[str, Any] = {k: normalize_safe_rel_path(raw_entry[k], f"target '{clean_name}.{k}'", allow_dot=True, strip_trailing_slash=True) for k in _REL_PATH_KEYS}
    for pref_k in _PREFIX_LIST_KEYS:
        raw_prefs = raw_entry[pref_k]
        if not isinstance(raw_prefs, list): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{pref_k}' must be a list of strings.")
        entry[pref_k] = [normalize_safe_rel_path(p, f"target '{clean_name}.{pref_k}'") for p in raw_prefs]
    for opt_k in _OPT_STR_KEYS:
        opt_val = raw_entry[opt_k]
        if opt_val is not None and (not isinstance(opt_val, str) or not opt_val.strip()): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{opt_k}' must be null or a non-empty string.")
        entry[opt_k] = None if opt_val is None else opt_val.strip()
    if not isinstance(raw_entry["supports_etl_replay"], bool): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.supports_etl_replay' must be a boolean.")
    entry["supports_etl_replay"] = raw_entry["supports_etl_replay"]
    for req_k in _REQ_STR_KEYS:
        s_val = raw_entry[req_k]
        if not isinstance(s_val, str) or not s_val.strip(): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.{req_k}' must be a non-empty string.")
        entry[req_k] = s_val.strip()
    raw_rp = raw_entry.get("replay_policy")
    if raw_rp is not None:
        if not isinstance(raw_rp, dict): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy' must be a mapping.")
        if (rp_miss := [k for k in _REPLAY_POLICY_KEYS if k not in raw_rp]): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy' missing key '{rp_miss[0]}'.")
        dags_map = raw_rp["dags"]
        if not isinstance(dags_map, dict) or not dags_map: raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy.dags' must be a non-empty mapping.")
        for d_name, d_spec in dags_map.items():
            if not isinstance(d_spec, dict): raise ValueError(f"[ORCH-BATCH-01] Invalid replay_policy.dags['{d_name}'] in target '{clean_name}'.")
            if (p_rx := d_spec.get("path_regex")) is not None:
                if not isinstance(p_rx, str) or not p_rx.strip(): raise ValueError(f"[ORCH-BATCH-01] Invalid path_regex in '{clean_name}.replay_policy.dags.{d_name}'.")
                try: re.compile(p_rx)
                except re.error as exc: raise ValueError(f"[ORCH-BATCH-01] Uncompilable path_regex in '{clean_name}.replay_policy.dags.{d_name}': {exc}") from exc
        rdp_map = raw_rp["run_discovery_paths"]
        if not isinstance(rdp_map, dict): raise ValueError(f"[ORCH-BATCH-01] Target '{clean_name}.replay_policy.run_discovery_paths' must be a mapping.")
        for r_k, r_v in rdp_map.items(): normalize_safe_rel_path(r_v, f"run_discovery_paths['{r_k}'] in target '{clean_name}'")
    entry["replay_policy"] = raw_rp
    return entry


def validate_target_file_paths(target_spec: Dict[str, Any], files: Sequence[str]) -> List[str]:
    """[ORCH-BATCH-01] Normalizes and Fail-Fast validates repository-relative paths against target prefix rules."""
    if (missing := [k for k in ("name", "allowed_git_prefixes", "forbidden_git_prefixes") if k not in target_spec]): raise ValueError(f"[ORCH-BATCH-01] Invalid target_spec: missing '{missing[0]}'.")
    t_name, allowed, forbidden = str(target_spec["name"]), [str(p).strip().replace("\\", "/") for p in target_spec["allowed_git_prefixes"]], [str(p).strip().replace("\\", "/") for p in target_spec["forbidden_git_prefixes"]]
    normalized: List[str] = []
    for raw in files:
        norm = normalize_safe_rel_path(raw, f"target '{t_name}'")
        for fp in forbidden:
            fp_base = fp.rstrip("/")
            if norm == fp_base or norm.startswith(f"{fp_base}/"): raise ValueError(f"[ORCH-BATCH-01] Path '{norm}' violates forbidden prefix '{fp}' for target '{t_name}'.")
        if allowed and not any(norm == ap.rstrip("/") or norm.startswith(f"{ap.rstrip('/')}/") for ap in allowed): raise ValueError(f"[ORCH-BATCH-01] Path '{norm}' is outside allowed prefixes {allowed} for target '{t_name}'.")
        normalized.append(norm)
    return normalized


def extract_manifest_raw_block(report_text: str) -> Optional[str]:
    """[ORCH-BATCH-01] Extracts the single top-level AUTO_PLAN_MANIFEST YAML payload outside code fences."""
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
    return raw_block


def parse_manifest_envelope(raw_block: str) -> Tuple[Dict[str, Any], bool]:
    """[ORCH-BATCH-01] Parses AUTO_PLAN_MANIFEST YAML envelope and returns (parsed, is_no_op_clean)."""
    try: parsed = yaml.safe_load(raw_block)
    except yaml.YAMLError as exc: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Invalid YAML in AUTO_PLAN_MANIFEST: {exc}") from exc
    if not isinstance(parsed, dict): raise ValueError("[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST root must be a YAML mapping.")
    top_mode = parsed.get("mode")
    if top_mode is None or str(top_mode).strip().upper() != "WRITE_COMMIT": raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST requires top-level mode: WRITE_COMMIT, got '{top_mode}'.")
    for opt_m in ("inv_model", "run_model"):
        if opt_m in parsed and (not isinstance(parsed[opt_m], str) or not parsed[opt_m].strip()): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST key '{opt_m}' must be a non-empty string.")
    raw_status, missions = str(parsed.get("status") or "").strip().upper(), parsed.get("missions")
    if raw_status == NO_OP_CLEAN_STATUS:
        if not isinstance(missions, list) or len(missions) != 0: raise ValueError("[ORCH-BATCH-01] Fail-Fast: NO_OP_CLEAN manifest must declare strictly empty 'missions: []'.")
        if not isinstance(parsed.get("reason"), str) or not str(parsed["reason"]).strip(): raise ValueError("[ORCH-BATCH-01] Fail-Fast: NO_OP_CLEAN manifest requires a non-empty 'reason' string.")
        return parsed, True
    if raw_status: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Unsupported AUTO_PLAN_MANIFEST status '{raw_status}' (expected '{NO_OP_CLEAN_STATUS}' or omitted).")
    if not isinstance(missions, list) or not missions: raise ValueError("[ORCH-BATCH-01] Fail-Fast: AUTO_PLAN_MANIFEST must contain a non-empty 'missions' list.")
    return parsed, False


def validate_manifest_mission_fields(idx: int, item: Any, seen_slugs: Set[str], angle_re: Pattern[str], allowed_angles: AbstractSet[str]) -> None:
    """[ORCH-BATCH-01] Validates static fields, slug uniqueness, and placeholder hygiene of one manifest mission."""
    if not isinstance(item, dict): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} in AUTO_PLAN_MANIFEST must be a mapping.")
    if (m_mode := item.get("mode")) is not None and str(m_mode).strip().upper() != "WRITE_COMMIT": raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} mode must be WRITE_COMMIT, got '{m_mode}'.")
    if (missing := [k for k in _REQUIRED_MANIFEST_KEYS if k not in item]): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} missing required keys: {missing}.")
    slug = item["slug"]
    if not isinstance(slug, str) or not _SPAWN_SLUG_RE.match(slug): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} invalid slug '{slug}' (expected ^[a-z0-9_]+$).")
    if slug in seen_slugs: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Duplicate mission slug '{slug}' in AUTO_PLAN_MANIFEST (mission #{idx}).")
    seen_slugs.add(slug)
    for opt_k in ("target", "inv_model", "run_model"):
        if opt_k in item and (not isinstance(item[opt_k], str) or not item[opt_k].strip()): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{opt_k}' must be a non-empty string.")
    for str_k in ("title", "context_source", "validation_cmd"):
        if not isinstance(item[str_k], str) or not item[str_k].strip(): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{str_k}' must be a non-empty string.")
    for list_k in ("objectives", "target_files", "ssot_specs"):
        val = item[list_k]
        if not isinstance(val, list) or not val or any(not isinstance(x, str) or not x.strip() for x in val): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{list_k}' must be a non-empty list of non-empty strings.")
    bad_angles = sorted({f"<{m.group(1)}>" for txt in (item["title"], item["context_source"], item["validation_cmd"], *item["objectives"]) for m in angle_re.finditer(txt) if f"<{m.group(1)}>" not in allowed_angles})
    if bad_angles: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} unresolved angle placeholder(s) in title/context_source/validation_cmd/objectives: {bad_angles[:5]} (use {{var}} or explicit names).")


def validate_replay_and_validation_cmd(idx: int, item: Dict[str, Any], target_spec: Optional[Dict[str, Any]] = None) -> None:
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
    if not rp: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} target '{(target_spec or {}).get('name', _DEFAULT_TARGET_NAME)}' requires declarative replay_policy.")
    if (excl_nanos := [str(s).strip() for s in (rp.get("excluded_nano_sentinels") or []) if str(s).strip()]):
        nano_re = re.compile(rf"(?<![a-z0-9])({'|'.join(re.escape(s) for s in excl_nanos)})(?![a-z0-9])", re.IGNORECASE)
        if (nano_hits := sorted({m.group(1).lower() for m in nano_re.finditer(vcmd)})): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} validation_cmd uses excluded nano-sentinel(s): {nano_hits}.")
    devex_pref, devex_exact = tuple(str(p).strip() for p in (rp.get("devex_path_prefixes") or [])), frozenset(str(f).strip() for f in (rp.get("devex_exact_files") or []))
    non_devex = list(dict.fromkeys(p for f in item["target_files"] if not ((p := re.sub(r"^(?:\./)+", "", f.strip())).startswith(devex_pref) or p in devex_exact)))
    dc_ex: Dict[str, Any] = rp["docker_compose_module_exemption"] if isinstance(rp.get("docker_compose_module_exemption"), dict) else {}
    rc_ex: Dict[str, Any] = rp["release_closure_exemption"] if isinstance(rp.get("release_closure_exemption"), dict) else {}
    dc_flag_raw = str(dc_ex.get("required_manifest_flag") or "")
    dc_key, dc_val = ([part.strip() for part in dc_flag_raw.split(":", 1)] if ":" in dc_flag_raw else ("docker_compose_scope", "module_service_only"))
    dc_allowed, dc_req_toks = [str(f).strip() for f in (dc_ex.get("allowed_non_devex_files") or [])], [str(t).strip() for t in (dc_ex.get("required_validation_tokens") or []) if str(t).strip()]
    dc_given = item[dc_key] if dc_key in item else None
    if dc_key in item:
        if not isinstance(dc_given, str) or dc_given.strip() != dc_val: raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} invalid '{dc_key}'={dc_given!r} (expected '{dc_val}').")
        if not dc_allowed or not any(f in non_devex for f in dc_allowed): raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} key '{dc_key}' requires {dc_allowed} in target_files.")
    if rep_flag is False:
        rc_allowed, rc_toks = [str(f).strip() for f in (rc_ex.get("allowed_non_devex_files") or [])], [str(t).strip() for t in (rc_ex.get("required_validation_tokens") or []) if str(t).strip()]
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
        req_t, alt_t = [str(t) for t in (d_spec.get("required_validation_tokens") or []) if str(t)], [str(t) for t in (d_spec.get("alt_validation_tokens") or []) if str(t)]
        if not (all(has_tok(t) for t in req_t) or (bool(alt_t) and any(has_tok(t) for t in alt_t))):
            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Mission #{idx} targeting {dag.upper()} violates replay_policy validation_cmd (missing {[t for t in req_t if not has_tok(t)]}).")
