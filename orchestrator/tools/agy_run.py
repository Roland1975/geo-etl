#!/usr/bin/env python3
# tools/agy_run.py
"""[ORCH-AGY-01] Non-interactive PTY runner for Antigravity CLI (`agy --dangerously-skip-permissions`)."""
import argparse, codecs, fcntl, json, os, pty, re, select, signal, struct, subprocess, sys, termios, time
from pathlib import Path
from typing import Any, Dict, IO, List, Mapping, Optional, Set, Tuple
from tools.base_tool import now_brussels, resolve_current_build_id, resolve_orchestrator_root, resolve_repo_root, resolve_ssot_dir
from tools.mixins.batch_scheduler import AGY_BRAIN_DIR_ENV, DEFAULT_AGY_EFFORT, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL, DEFAULT_AGY_RUN_MODEL, DEFAULT_IDLE_TIMEOUT, DEFAULT_MAX_STARTUP_RETRIES, DEFAULT_MAX_TIMEOUT, DEFAULT_STARTUP_STALL_TIMEOUT, DEFAULT_UNSTALL_SCHEDULE, PTY_STARTUP_STALL_MARKER, PTY_WORKSPACE_TRUST_MARKER, VALID_EFFORT_LEVELS, _CUSTOM_BRIEF_RE, _IMMUTABLE_TEMPLATE_RE, _WORKSPACE_TRUST_PROMPT_RE, AgyDockerExecMixin, AgyPromptContractMixin, AgyPtyFilterMixin, AgySettingsMixin, AgyUsageHygieneMixin, BatchKvTelemetryMixin, BatchPtyHealingMixin, BatchTargetScopeMixin
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_ANY_RE, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
MAX_AUTO_CONTINUATIONS, TAIL_WINDOW_CHARS, _MODE_RO_RE = 3, 16384, _MODE_RO_ANY_RE
_VER_DIR_RE, _MODEL_ACTIVITY_RE, _INCOMPLETE_ANSI_RE = re.compile(r"^v(\d+)\.(\d+)([a-z]?)$"), re.compile(r"\b(?:Thought|Thinking|Ran|Running|Explored|Edited|Created|Wrote|Checked|Generating|Working)\b|esc to cancel"), re.compile(r"\x1b(?:\[[0-?]*[ -/]*|[\]P][^\x07\x1b]*\x1b?)?$")
_ISOLATED_AWS_ENV: Dict[str, str] = {"AWS_SHARED_CREDENTIALS_FILE": "/dev/null", "AWS_CONFIG_FILE": "/dev/null", "AWS_EC2_METADATA_DISABLED": "true"}
_AWS_ACCESS_KEY_RE, _AWS_SECRET_ASSIGN_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), re.compile(r"(?i)(\b(?:aws_secret_access_key|aws_session_token)\b[\"'`]*\s*[:=]\s*[\"'`]?)([^\s\"'`,;}{)\]]+)")
clean_ansi, extract_clean_turn_lines, resolve_model_and_effort, resolve_phase_models, resolve_agy_bin = AgyPtyFilterMixin.clean_ansi, AgyPtyFilterMixin.extract_clean_turn_lines, AgySettingsMixin.resolve_model_and_effort, AgySettingsMixin.resolve_phase_models, AgySettingsMixin._resolve_agy_binary
prepare_isolated_prompt_initio, has_custom_mission_brief, build_consolidated_prompt, _is_mission_deliverable_ready = AgyPromptContractMixin.prepare_isolated_prompt_initio, AgyPromptContractMixin.has_custom_mission_brief, AgyPromptContractMixin.build_consolidated_prompt, AgyPromptContractMixin._is_mission_deliverable_ready
def install_sighup_shield() -> None:
    if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal.SIG_IGN)
install_sighup_shield()
def detect_latest_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.is_dir(): raise FileNotFoundError(f"[ORCH-AGY-01] Documentation directory not found: {docs_dir.as_posix()}")
    if (docs_dir / "ssot").is_dir(): return "ssot"
    candidates: List[Tuple[Tuple[int, ...], str, str]] = [(tuple(int(x) for x in re.findall(r"\d+", e.name)), re.sub(r"^v\d+\.\d+", "", e.name), e.name[1:]) for e in docs_dir.iterdir() if e.is_dir() and _VER_DIR_RE.match(e.name)]
    if not candidates: raise FileNotFoundError("[ORCH-AGY-01] No docs/ssot/ or versioned directory docs/v*/ found.")
    return sorted(candidates, key=lambda item: (item[0], item[1]))[-1][2]
def resolve_max_timeout(timeout: Optional[float] = None) -> float: return AgySettingsMixin.resolve_batch_timeout("max", override=timeout)
def resolve_idle_timeout(idle_timeout: Optional[float] = None) -> float: return AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout)
def _write_all(fd: int, payload: bytes) -> None:
    view, offset = memoryview(payload), 0
    while offset < len(view):
        if (written := os.write(fd, view[offset : offset + 4096])) <= 0: raise RuntimeError("[ORCH-AGY-01] Zero bytes written to PTY master descriptor.")
        offset += written
def build_isolated_agy_env(base_env: Optional[Mapping[str, str]] = None, root_dir: Optional[Path] = None) -> Dict[str, str]:
    """[ORCH-AGY-01] Strip AWS_* vars and pin null AWS credential/config paths for headless agy sessions."""
    env = {**{k: v for k, v in (os.environ if base_env is None else base_env).items() if not k.upper().startswith("AWS_")}, **_ISOLATED_AWS_ENV, "TZ": "Europe/Brussels"}
    if root_dir is not None: env["PYTHONPATH"] = str(Path(root_dir).resolve())
    return env
def redact_aws_secrets(text: str) -> str:
    """[ORCH-AGY-01] Deterministically redact AWS access keys and secret/session assignments."""
    if not text: return text
    return _AWS_ACCESS_KEY_RE.sub("[REDACTED_AWS_ACCESS_KEY_ID]", _AWS_SECRET_ASSIGN_RE.sub(r"\1[REDACTED_AWS_SECRET]", text))
def verify_workspace_trusted(workspace_dir: Path, settings_path: Optional[Path] = None) -> Path:
    """[ORCH-AGY-01] Fail-Fast pre-flight check verifying workspace_dir is listed in AGY trustedWorkspaces."""
    cfg_path = Path(settings_path) if settings_path is not None else (Path(env_s) if (env_s := os.environ.get("AGY_SETTINGS_FILE", "").strip()) else (Path.home() / ".gemini/antigravity-cli/settings.json"))
    target_resolved = Path(workspace_dir).resolve()
    if not cfg_path.is_file(): raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Missing AGY settings file '{cfg_path.as_posix()}' for workspace '{target_resolved.as_posix()}'.")
    try: doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc: raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Failed to parse AGY settings '{cfg_path.as_posix()}': {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("trustedWorkspaces"), list): raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Missing or invalid 'trustedWorkspaces' list in '{cfg_path.as_posix()}'.")
    trusted = {Path(entry).resolve() for entry in doc["trustedWorkspaces"] if isinstance(entry, str) and entry.strip()}
    if target_resolved not in trusted: raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Workspace '{target_resolved.as_posix()}' is not in trustedWorkspaces of '{cfg_path.as_posix()}'.")
    return target_resolved
def _sync_target_repo_tree(root_dir: Path, tree_cmd: Optional[str] = None, docker_container: Optional[str] = None, orch_root: Optional[Path] = None) -> None:
    """[ORCH-AGY-01] Declaratively refresh target tmp/repo_tree.txt via subprocess without importing export_codebase."""
    if tree_cmd == "": return
    cmd = tree_cmd.strip() if tree_cmd is not None else ""
    if tree_cmd is None:
        target_abs = Path(root_dir).resolve()
        o_base = Path(orch_root).resolve() if orch_root is not None else resolve_orchestrator_root()
        repo_cand = resolve_repo_root(o_base) if (o_base / "config/ini/orchestrator.ini").is_file() else o_base
        try:
            for entry in BatchTargetScopeMixin.load_workspace_targets(repo_cand, orchestrator_root=o_base)["targets"].values():
                if (repo_cand / entry["root_rel"]).resolve() == target_abs: cmd = str(entry["tree_command"]).strip(); break
        except (OSError, ValueError, KeyError): cmd = ""
        if not cmd and (target_abs / "Makefile").is_file(): cmd = "make tree"
    if not cmd: return
    if docker_container:
        res = AgyDockerExecMixin.run_container_command(docker_container, cmd, workdir="/app", timeout_s=120.0)
        if res.returncode != 0: raise RuntimeError(f"[ORCH-AGY-01] Target tree command '{cmd}' failed in container '{docker_container}' (rc={res.returncode}): {(res.stderr or res.stdout).strip()}")
        return
    try: res = subprocess.run(["sh", "-c", cmd], cwd=str(root_dir), env=build_isolated_agy_env(root_dir=root_dir), capture_output=True, text=True, timeout=120.0, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc: raise RuntimeError(f"[ORCH-AGY-01] Failed to run target tree command '{cmd}' in '{Path(root_dir).as_posix()}': {exc}") from exc
    if res.returncode != 0: raise RuntimeError(f"[ORCH-AGY-01] Target tree command '{cmd}' failed in '{Path(root_dir).as_posix()}' (rc={res.returncode}): {(res.stderr or res.stdout).strip()}")
def _emit_dual(log_f: IO[str], text: str, raw_f: Optional[IO[str]] = None) -> None:
    safe_text = redact_aws_secrets(text)
    for h in (log_f, *([raw_f] if raw_f is not None else [])): h.write(safe_text); h.flush()
    try: sys.stdout.write(safe_text); sys.stdout.flush()
    except OSError: return
def _read_until_prompt_ready(master_fd: int, proc: subprocess.Popen[bytes], idle_timeout: float = DEFAULT_IDLE_TIMEOUT, max_timeout: float = DEFAULT_MAX_TIMEOUT, log_handle: Optional[IO[str]] = None, raw_handle: Optional[IO[str]] = None, wait_model_turn: bool = False, wait_full_silence: bool = False, wait_usage_quota: bool = False, prompt_norm: str = "", settle_silence: float = 1.5, startup_watchdog: bool = False, unstall_schedule: Tuple[float, ...] = DEFAULT_UNSTALL_SCHEDULE, startup_stall_timeout: float = DEFAULT_STARTUP_STALL_TIMEOUT) -> str:
    chunks: List[str] = []; seen_lines: Set[str] = set(); fired_unstalls: Set[int] = set(); utf8_dec = codecs.getincrementaldecoder("utf-8")("replace")
    pending_ansi = tail_buf = stream_buf = startup_buf = ""
    start_ts = last_data_ts = time.monotonic(); last_bg_active_ts = 0.0
    activity_seen, watchdog_armed, post_activity_idx, quiet_target, bg_wakeup_grace = not wait_model_turn, startup_watchdog, 0, min(settle_silence, idle_timeout * 0.5), min(8.0, idle_timeout * 0.5)
    poll_step = min(0.1, max(0.01, min(quiet_target, startup_stall_timeout * 0.25 if watchdog_armed else quiet_target) * 0.5))
    while True:
        now = time.monotonic()
        if now - start_ts > max_timeout: raise TimeoutError(f"[ORCH-AGY-01] PTY session timed out after {max_timeout}s waiting for prompt.")
        if now - last_data_ts > idle_timeout: raise TimeoutError(f"[ORCH-AGY-01] PTY session timed out after {idle_timeout}s of inactivity waiting for prompt.")
        if watchdog_armed:
            if AgyPtyFilterMixin.has_active_background_or_child_task(tail_buf, root_pid=proc.pid): watchdog_armed = False
            else:
                BatchPtyHealingMixin.attempt_pty_tui_unstall(master_fd, startup_buf, now - start_ts, fired_unstalls, schedule=unstall_schedule, prompt_norm=prompt_norm, log_handle=log_handle)
                if (now - start_ts) >= startup_stall_timeout: raise TimeoutError(f"[ORCH-AGY-01] {PTY_STARTUP_STALL_MARKER} No useful PTY activity after {now - start_ts:.1f}s (threshold={startup_stall_timeout}s).")
        if select.select([master_fd], [], [], poll_step)[0]:
            try: data = os.read(master_fd, 4096)
            except OSError: break
            if not data: break
            last_data_ts, raw_str = time.monotonic(), utf8_dec.decode(data)
            if raw_handle is not None and raw_str: raw_handle.write(redact_aws_secrets(raw_str)); raw_handle.flush()
            combined_raw = pending_ansi + raw_str; m_inc = _INCOMPLETE_ANSI_RE.search(combined_raw)
            pending_ansi, combined_raw = (combined_raw[m_inc.start() :], combined_raw[: m_inc.start()]) if (m_inc and (len(combined_raw) - m_inc.start()) <= 512) else ("", combined_raw)
            if cleaned := clean_ansi(combined_raw):
                chunks.append(cleaned); tail_buf = (tail_buf + cleaned)[-TAIL_WINDOW_CHARS:]
                if _WORKSPACE_TRUST_PROMPT_RE.search(tail_buf): raise RuntimeError(f"[ORCH-AGY-01] {PTY_WORKSPACE_TRUST_MARKER} Interactive workspace trust prompt detected in PTY stream; register target path in ~/.gemini/antigravity-cli/settings.json trustedWorkspaces.")
                if watchdog_armed:
                    startup_buf = (startup_buf + cleaned)[-TAIL_WINDOW_CHARS:]
                    if BatchPtyHealingMixin.has_useful_pty_activity(startup_buf, prompt_norm=prompt_norm): watchdog_armed = False
                if not activity_seen and _MODEL_ACTIVITY_RE.search(tail_buf): activity_seen, post_activity_idx, tail_buf, stream_buf = True, len(chunks) - 1, cleaned[-TAIL_WINDOW_CHARS:], cleaned
                elif activity_seen: stream_buf += cleaned
            if log_handle is not None and activity_seen and "\n" in stream_buf:
                live_ready, stream_buf = stream_buf.rsplit("\n", 1)
                if new_lns := extract_clean_turn_lines(live_ready + "\n", False, seen_lines, prompt_norm): _emit_dual(log_handle, "\n".join(new_lns) + "\n")
        else:
            now = time.monotonic()
            if wait_model_turn and AgyPtyFilterMixin.has_active_background_or_child_task(tail_buf, root_pid=proc.pid): last_data_ts = last_bg_active_ts = now; continue
            if not activity_seen and (now - start_ts) >= 3.0: activity_seen, post_activity_idx, tail_buf, stream_buf = True, len(chunks), "", ""
            prompt_ready = AgyPtyFilterMixin.is_turn_or_prompt_ready(tail_buf.strip() if activity_seen else "", now - start_ts, wait_usage_quota, wait_full_silence, root_pid=None, skip_proc_check=wait_model_turn)
            bg_settled = last_bg_active_ts <= 0.0 or (now - last_bg_active_ts) >= max(quiet_target, bg_wakeup_grace)
            if (not watchdog_armed and activity_seen and prompt_ready and (now - last_data_ts) >= quiet_target and bg_settled) or proc.poll() is not None: break
    if (rem_raw := utf8_dec.decode(b"", final=True) + pending_ansi) and (rem_clean := clean_ansi(rem_raw)): chunks.append(rem_clean)
    if log_handle is not None and (final_lns := extract_clean_turn_lines("".join(chunks[post_activity_idx:]), True, seen_lines, prompt_norm)): _emit_dual(log_handle, "\n".join(final_lns) + "\n")
    return "".join(chunks)
def _capture_and_close_usage(master_fd: int, proc: subprocess.Popen[bytes], idle_timeout: float, max_timeout: float, raw_handle: Optional[IO[str]] = None, agy_bin: Optional[str] = None) -> str:
    if proc.poll() is not None: return "N/A"
    if agy_bin and (json_usage := AgyUsageHygieneMixin.capture_usage_json(agy_bin, timeout_s=min(idle_timeout, max_timeout))): return json_usage
    _write_all(master_fd, b"/usage\r")
    raw_usage = _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout, raw_handle=raw_handle, wait_usage_quota=True, settle_silence=1.5)
    if "Models & Quota" in raw_usage: raw_usage = raw_usage[raw_usage.find("Models & Quota") :]
    if proc.poll() is None: _write_all(master_fd, b"\x1b"); _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout, raw_handle=raw_handle, wait_full_silence=True, settle_silence=0.8)
    return raw_usage.strip()
def run_pty_session(mode: str, om_slug: str, draft_file: Optional[Path] = None, root_dir: Path = Path("."), agy_cmd: Optional[List[str]] = None, idle_timeout: Optional[float] = None, max_timeout: Optional[float] = None, model: Optional[str] = None, effort: Optional[str] = None, log_file: Optional[Path] = None, raw_log_file: Optional[Path] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, prompt_file: Optional[Path] = None, report_file: Optional[Path] = None, max_startup_retries: int = DEFAULT_MAX_STARTUP_RETRIES, unstall_schedule: Tuple[float, ...] = DEFAULT_UNSTALL_SCHEDULE, startup_stall_timeout: float = DEFAULT_STARTUP_STALL_TIMEOUT, ssot_dir: Optional[Path] = None, docker_container: Optional[str] = None, orchestrator_root: Optional[Path] = None, qa_cmd: Optional[str] = None, tree_cmd: Optional[str] = None) -> Path:
    install_sighup_shield(); clean_slug = om_slug.strip(); root_dir = Path(root_dir)
    if not clean_slug: raise ValueError("[ORCH-AGY-01] --om slug must not be empty.")
    if not root_dir.is_dir(): raise FileNotFoundError(f"[ORCH-AGY-01] Root directory does not exist: '{root_dir}'.")
    if orchestrator_root is not None and not Path(orchestrator_root).is_dir(): raise FileNotFoundError(f"[ORCH-AGY-01] Orchestrator root directory does not exist: '{orchestrator_root}'.")
    if prompt_file is None: raise ValueError("[ORCH-AGY-01] --prompt-file is required; standalone tmp/agy_logs/ fallback is removed.")
    if log_file is None or raw_log_file is None: raise ValueError("[ORCH-AGY-01] --log-file and --raw-log-file are required; standalone tmp/agy_logs/ fallback is removed.")
    orch_root = Path(orchestrator_root) if orchestrator_root is not None else root_dir
    repo_base = resolve_repo_root(orch_root) if (orch_root / "config/ini/orchestrator.ini").is_file() else orch_root
    eff_idle, eff_max = resolve_idle_timeout(idle_timeout), resolve_max_timeout(max_timeout); contract_path: Optional[Path] = None
    c_inv_m, c_inv_e, c_run_m, c_run_e = resolve_phase_models(model=model, inv_model=inv_model, run_model=run_model, effort=effort); resolved_model, resolved_effort = (c_inv_m, c_inv_e) if mode == "inv" else (c_run_m, c_run_e)
    if ssot_dir is not None:
        ssot_base = Path(ssot_dir)
        if not ssot_base.is_dir(): raise FileNotFoundError(f"[ORCH-AGY-01] Explicit ssot_dir does not exist: '{ssot_base}'.")
        resolved_ssot = resolve_ssot_dir(root_dir, ssot_dir=ssot_base); ssot_root = ssot_base.parent.parent if (ssot_base == resolved_ssot and ssot_base.name == "ssot" and ssot_base.parent.name == "docs") else ssot_base
        version = "ssot" if resolved_ssot.name == "ssot" else (resolved_ssot.name[1:] if _VER_DIR_RE.match(resolved_ssot.name) else "ssot"); ssot_rel = "docs/ssot" if version == "ssot" else f"docs/v{version}"; tpl_prompt = resolved_ssot / "prompt_initio.txt"
        prompts_dir, contract_path = ((ssot_root / "docs/prompts") if (ssot_root / "docs/prompts").is_dir() else ((ssot_base / "prompts") if (ssot_base / "prompts").is_dir() else (ssot_root / "docs/prompts"))), Path(os.path.abspath(ssot_root / "config/agent_harness_contract.yaml"))
    else:
        try: version = detect_latest_version(root_dir / "docs")
        except FileNotFoundError as ver_err:
            if orch_root == root_dir: raise FileNotFoundError(f"[ORCH-AGY-01] {ver_err}") from ver_err
            version = detect_latest_version(orch_root / "docs")
        ssot_rel = "docs/ssot" if version == "ssot" else f"docs/v{version}"; tpl_prompt = (root_dir / f"{ssot_rel}/prompt_initio.txt") if (root_dir / f"{ssot_rel}/prompt_initio.txt").is_file() else (orch_root / f"{ssot_rel}/prompt_initio.txt")
        prompts_dir, contract_path = (orch_root / "docs/prompts"), ((orch_root / "config/agent_harness_contract.yaml") if (orch_root / "config/agent_harness_contract.yaml").is_file() else None)
    eff_draft = (draft_file if draft_file.is_absolute() else next((c for c in (orch_root / draft_file, repo_base / draft_file, root_dir / draft_file, draft_file) if c.is_file()), repo_base / draft_file)) if draft_file is not None else None
    prompt_path, log_path, raw_log_path = [p if p.is_absolute() else repo_base / p for p in (prompt_file, log_file, raw_log_file)]
    report_path = (report_file if report_file.is_absolute() else repo_base / report_file) if report_file is not None else (prompt_path.parent / "final_report.md")
    orch_abs, root_abs, repo_abs, log_abs, raw_abs, prompt_abs, report_abs = [Path(os.path.abspath(p)) for p in (orch_root, root_dir, repo_base, log_path, raw_log_path, prompt_path, report_path)]
    tmp_roots = ((orch_abs / "tmp").resolve(), (root_abs / "tmp").resolve(), (repo_abs / "tmp").resolve())
    if ssot_dir is None and (mod_pdir := root_dir / "docs/prompts").is_dir() and orch_abs != root_abs:
        d_c = eff_draft if (eff_draft is not None and eff_draft.is_file()) else (prompt_path.parent / "draft.md"); m_sfx = next((sfx for txt in (d_c.read_text(encoding="utf-8", errors="replace") if d_c.is_file() else "", prompt_path.read_text(encoding="utf-8", errors="replace") if (mode == "run" and prompt_path.is_file()) else "") for rx, sfx in ((_MODE_WRITE_RE, "write"), (_MODE_RO_PLAN_RE, "plan"), (_MODE_RO_PURE_RE, "read")) if rx.search(txt)), "write"); prompts_dir = mod_pdir if ((mod_pdir / f"{mode}_{m_sfx}.txt").is_file() or (mod_pdir / f"{mode}.txt").is_file()) else prompts_dir
    for art_p in (prompt_abs, log_abs, raw_abs, report_abs):
        if any(art_p.resolve().is_relative_to(tr) for tr in tmp_roots): raise ValueError(f"[ORCH-AGY-01] Refusing to write AGY session artifact under tmp/: '{art_p.as_posix()}'; use a batch capsule directory.")
    if mode == "inv": prepare_isolated_prompt_initio(tpl_prompt, prompt_path)
    elif prompt_path.resolve() == tpl_prompt.resolve() or _IMMUTABLE_TEMPLATE_RE.search(prompt_path.resolve().as_posix()): raise ValueError(f"[ORCH-AGY-01] Refusing to bind immutable template '{prompt_path.as_posix()}' in 'run' mode; use an isolated batch capsule path.")
    eff_container, eff_qa = ((docker_container or "").strip() or None), ((qa_cmd or "").strip() or "python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q")
    if eff_container is not None: AgyDockerExecMixin.assert_container_running(eff_container)
    if agy_cmd is None: verify_workspace_trusted(Path("/app") if eff_container is not None else root_dir)
    session_start_epoch = time.time(); _sync_target_repo_tree(root_dir, tree_cmd=tree_cmd, docker_container=eff_container, orch_root=orch_root)
    for p_out in (log_path, raw_log_path): p_out.parent.mkdir(parents=True, exist_ok=True); p_out.write_text("", encoding="utf-8")
    rel_paths, use_abs = [ap.relative_to(repo_abs).as_posix() if ap.is_relative_to(repo_abs) else rp.as_posix() for ap, rp in ((log_abs, log_path), (raw_abs, raw_log_path), (prompt_abs, prompt_path), (report_abs, report_path))], (eff_container is None and root_abs != repo_abs)
    log_rel, raw_rel, prompt_rel, report_rel = [ap.as_posix() for ap in (log_abs, raw_abs, prompt_abs, report_abs)] if use_abs else rel_paths; p_arg, r_arg = (rel_paths[2], rel_paths[3]) if (use_abs and any(p.lstrip("./").startswith("tmp/") for p in (prompt_rel, report_rel))) else (prompt_rel, report_rel)
    build_id = resolve_current_build_id(repo_base, batch_dir=prompt_abs.parent.parent if (prompt_abs.parent.parent / "batch_plan.yaml").is_file() else None); prompt_text = build_consolidated_prompt(mode, version, clean_slug, log_rel, draft_file=eff_draft, prompts_dir=prompts_dir, prompt_file_rel=p_arg, report_file_rel=r_arg, build_id=build_id, root_dir=repo_base, contract_path=contract_path)
    for old_p, new_p in (((p_arg, prompt_rel), (r_arg, report_rel)) if (p_arg, r_arg) != (prompt_rel, report_rel) else ()): prompt_text = re.sub(rf"(?<![/A-Za-z0-9_.-]){re.escape(old_p)}", new_p.replace("\\", "\\\\"), prompt_text)
    safe_prompt, start_wall, aborted_by_sigterm = BatchPtyHealingMixin.sanitize_pty_prompt_payload(prompt_text), time.monotonic(), False; has_sfx, usage_agy_bin = resolved_model.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS, (resolve_agy_bin() if agy_cmd is None else None)
    base_cmd: List[str] = list(agy_cmd) if agy_cmd is not None else [("agy" if eff_container else str(usage_agy_bin)), "--dangerously-skip-permissions", "--model", resolved_model, *(["--effort", resolved_effort] if resolved_effort and not has_sfx else [])]
    def _run_single_attempt(_attempt: int, _max_attempts: int, rem_max: float) -> Path:
        b_root = Path(env_b) if (env_b := os.environ.get(AGY_BRAIN_DIR_ENV, "").strip()) else (Path.home() / ".gemini/antigravity-cli/brain")
        try: pre_conv_ids: Set[str] = {d.name for d in b_root.iterdir() if d.is_dir()} if b_root.is_dir() else set()
        except OSError: pre_conv_ids = set()
        run_cmd, session_token = AgyDockerExecMixin.build_docker_exec_agy_cmd(eff_container, base_cmd, workdir="/app", interactive_tty=True) if eff_container is not None else (base_cmd, None)
        master_fd, slave_fd = pty.openpty(); fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 200, 220, 0, 0))
        proc = subprocess.Popen(run_cmd, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, cwd=str(root_dir), env=build_isolated_agy_env(root_dir=root_dir), close_fds=True, start_new_session=True); os.close(slave_fd); terminated = False
        def _on_sigterm(signum: int, _frame: Any) -> None:
            nonlocal aborted_by_sigterm, terminated; terminated = aborted_by_sigterm = True; sys.exit(128 + signum)
        try: prev_sigterm: Any = signal.signal(signal.SIGTERM, _on_sigterm)
        except ValueError: prev_sigterm = None
        try:
            with open(log_path, "a", encoding="utf-8") as log_f, open(raw_log_path, "a", encoding="utf-8") as raw_f:
                _emit_dual(log_f, f"=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n{prompt_text.rstrip()}\n=================================\n", raw_f)
                _read_until_prompt_ready(master_fd, proc, eff_idle, rem_max, raw_handle=raw_f, settle_silence=1.5)
                _emit_dual(log_f, f"--- [USAGE DÉBUT] ---\n{_capture_and_close_usage(master_fd, proc, eff_idle, max(1.0, eff_max - (time.monotonic() - start_wall)), raw_handle=raw_f, agy_bin=usage_agy_bin)}\n", raw_f)
                _write_all(master_fd, f"\x1b[200~{safe_prompt}\x1b[201~".encode("utf-8")); time.sleep(0.2); _write_all(master_fd, b"\r")
                _read_until_prompt_ready(master_fd, proc, eff_idle, max(1.0, eff_max - (time.monotonic() - start_wall)), log_f, raw_f, True, prompt_norm=" ".join(prompt_text.split()), settle_silence=2.0, startup_watchdog=True, unstall_schedule=unstall_schedule, startup_stall_timeout=startup_stall_timeout)
                for cont_idx in range(MAX_AUTO_CONTINUATIONS if agy_cmd is None else 0):
                    if proc.poll() is not None or _is_mission_deliverable_ready(mode, clean_slug, root_dir, version, log_path, session_start_epoch, prompt_initio_path=prompt_path, report_path=report_path) or (time.monotonic() - start_wall) >= eff_max: break
                    d_src = next((p for p in ((eff_draft,) if eff_draft is not None else ()) + (prompt_path.parent / "draft.md",) if p.is_file()), None)
                    d_txt, p_txt = (d_src.read_text(encoding="utf-8", errors="replace") if d_src is not None else ""), (prompt_path.read_text(encoding="utf-8", errors="replace") if prompt_path.is_file() else "")
                    is_ro_plan, is_ro, c_pfx = (not _MODE_WRITE_RE.search(d_txt) and bool(_MODE_RO_PLAN_RE.search(d_txt) or (not _MODE_RO_PURE_RE.search(d_txt) and _MODE_RO_PLAN_RE.search(p_txt)))), (not _MODE_WRITE_RE.search(d_txt) and bool(_MODE_RO_RE.search(d_txt) or _MODE_RO_RE.search(p_txt))), f"[AUTO-CONTINUATION #{cont_idx + 1}/{MAX_AUTO_CONTINUATIONS}]"
                    ro_plan_msg, ro_msg = f"{c_pfx} L'Ordre de Mission '{clean_slug}' (MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN) n'est pas encore clôturé (rapport {report_rel} avec bloc AUTO_PLAN_MANIFEST_START..END ou === RAPPORT DE CLÔTURE === manquant). Ne modifie AUCUN fichier suivi Git : finalise {report_rel} avec le manifeste AUTO_PLAN_MANIFEST_START..END obligatoire et affiche directement dans ta réponse finale du chat === RAPPORT DE CLÔTURE === (ne jamais écrire ni rediriger vers {log_rel}).", f"{c_pfx} L'Ordre de Mission '{clean_slug}' (MODE: READ_ONLY | MUTATIONS: FORBIDDEN) n'est pas encore clôturé (rapport {report_rel} ou bloc === RAPPORT DE CLÔTURE === manquant). Ne modifie AUCUN fichier suivi Git et n'exécute pas de make check-q post-mutation : finalise {report_rel} et affiche directement dans ta réponse finale du chat le bloc === RAPPORT DE CLÔTURE === (ne jamais écrire ni rediriger vers {log_rel})."
                    wc_msg = f"{c_pfx} L'Ordre de Mission '{clean_slug}' n'est pas encore clôturé (rapport {report_rel} ou bloc === RAPPORT DE CLÔTURE === manquant). Vérifie l'état des tâches et runs sur disque, finalise le rapport {report_rel}, valide {eff_qa} et affiche directement dans ta réponse finale du chat le bloc === RAPPORT DE CLÔTURE === (ne jamais écrire ni rediriger vers {log_rel})."
                    cont_msg = (ro_plan_msg if is_ro_plan else (ro_msg if is_ro else wc_msg)) if mode == "run" else ((ro_plan_msg if _MODE_RO_PLAN_RE.search(d_txt) else ro_msg) if (not _MODE_WRITE_RE.search(d_txt) and _MODE_RO_ANY_RE.search(d_txt)) else f"{c_pfx} Finalise la rédaction de l'Ordre de Mission dans {prompt_rel} (ne touche jamais {ssot_rel}/prompt_initio.txt) et affiche [TÉLÉMÉTRIE FIN].")
                    _emit_dual(log_f, f"\n--- [AUTO-CONTINUATION #{cont_idx + 1}/{MAX_AUTO_CONTINUATIONS}] ---\n{cont_msg}\n", raw_f)
                    _write_all(master_fd, f"\x1b[200~{BatchPtyHealingMixin.sanitize_pty_prompt_payload(cont_msg)}\x1b[201~".encode("utf-8")); time.sleep(0.2); _write_all(master_fd, b"\r")
                    try: _read_until_prompt_ready(master_fd, proc, eff_idle, max(1.0, eff_max - (time.monotonic() - start_wall)), log_f, raw_f, True, prompt_norm=" ".join(cont_msg.split()), settle_silence=2.0, startup_watchdog=True, unstall_schedule=unstall_schedule, startup_stall_timeout=startup_stall_timeout)
                    except TimeoutError as c_err:
                        if PTY_STARTUP_STALL_MARKER not in str(c_err): raise TimeoutError(f"[ORCH-AGY-01] AUTO-CONTINUATION timeout: {c_err}") from c_err
                        _emit_dual(log_f, f"\n[BATCH SELF-HEALING] [ORCH-AGY-01] Non-destructive AUTO-CONTINUATION #{cont_idx + 1}/{MAX_AUTO_CONTINUATIONS} stall ({c_err}); preserving logs and workspace without phase restart\n", raw_f); break
                rem_end = max(1.0, eff_max - (time.monotonic() - start_wall))
                try: u_end = _capture_and_close_usage(master_fd, proc, eff_idle, rem_end, raw_handle=raw_f, agy_bin=usage_agy_bin) if proc.poll() is None else "N/A"
                except TimeoutError as u_err:
                    if _is_mission_deliverable_ready(mode, clean_slug, root_dir, version, log_path, session_start_epoch, prompt_initio_path=prompt_path, report_path=report_path): u_end = f"N/A ([ORCH-AGY-01] post-deliverable /usage timeout tolerated: {u_err})"
                    else: raise TimeoutError(f"[ORCH-AGY-01] End /usage timed out without ready deliverable: {u_err}") from u_err
                _emit_dual(log_f, f"\n--- [USAGE FIN] ---\n{u_end}\n", raw_f)
                if proc.poll() is None: _write_all(master_fd, b"/exit\r")
                _emit_dual(log_f, f"=== [TÉLÉMÉTRIE FIN] END={now_brussels().strftime('%Y-%m-%d %H:%M:%S')} | DURATION={time.monotonic() - start_wall:.2f}s | LOG={log_rel} | RAW={raw_rel} ===\n", raw_f)
        finally:
            try:
                if prev_sigterm is not None: signal.signal(signal.SIGTERM, signal.SIG_IGN)
                try: os.close(master_fd)
                except OSError as close_err: sys.stderr.write(f"[ORCH-AGY-01] PTY master close notice: {close_err}\n")
                if proc.poll() is None or terminated:
                    for sig, kill_fn, wait_s in ((signal.SIGTERM, proc.terminate, 1.5), (signal.SIGKILL, proc.kill, 1.0)):
                        for act in (lambda s=sig: os.killpg(proc.pid, s), kill_fn):
                            try: act(); break
                            except OSError: continue
                        try: proc.wait(timeout=wait_s); break
                        except subprocess.TimeoutExpired: continue
                if eff_container is not None and session_token is not None: AgyDockerExecMixin.cleanup_container_agy_process(eff_container, session_token)
            finally:
                if prev_sigterm is not None:
                    try: signal.signal(signal.SIGTERM, prev_sigterm)
                    except ValueError: pass
        if not aborted_by_sigterm: BatchKvTelemetryMixin.capture_phase_kv_telemetry(prompt_abs.parent, mode, prompt_text, log_rel, build_id=build_id, model=resolved_model, session_start_epoch=session_start_epoch, pre_existing_ids=pre_conv_ids)
        return log_path
    try: return BatchPtyHealingMixin.run_phase_with_self_healing(_run_single_attempt, max_timeout=eff_max, max_startup_retries=max_startup_retries, log_path=log_path, raw_log_path=raw_log_path, start_wall=start_wall)
    finally:
        if not aborted_by_sigterm: _sync_target_repo_tree(root_dir, tree_cmd=tree_cmd, docker_container=eff_container, orch_root=orch_root)
def build_arg_parser() -> argparse.ArgumentParser:
    epilog = "Internal PTY runner invoked exclusively by run_batch.sh (user entrypoint: make batch-plan ids=\"...\").\nExamples:\n  python3 tools/agy_run.py inv --om <slug> --draft-file <step>/draft.md --prompt-file <step>/prompt_initio.txt --log-file <step>/inv_thinking.log --raw-log-file <step>/inv_raw.log\n  python3 tools/agy_run.py run --om <slug> --prompt-file <step>/prompt_initio.txt --report-file <step>/final_report.md --log-file <step>/run_thinking.log --raw-log-file <step>/run_raw.log\n"
    parser = argparse.ArgumentParser(description="[ORCH-AGY-01] Internal non-interactive PTY runner for Antigravity CLI (inv / run phases via batch_scheduler).", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=epilog); parser.add_argument("mode", choices=("inv", "run"), help="Workflow phase: 'inv' or 'run'.")
    for flag, req, hlp in (("--om", True, "Short mission identifier."), ("--prompt-file", True, "Isolated batch capsule prompt_initio.txt path."), ("--log-file", True, "Batch capsule thinking log file path."), ("--raw-log-file", True, "Batch capsule raw PTY log file path."), ("--draft-file", False, "Draft file path (required for inv)."), ("--report-file", False, "Final Markdown report path inside batch capsule."), ("--root-dir", False, "Target workspace root directory (default: current working directory)."), ("--ssot-dir", False, "Explicit SSOT snapshot directory (snapshot root or docs/ssot)."), ("--docker-container", False, "Optional target Docker container name for isolated docker exec."), ("--orchestrator-root", False, "Optional orchestrator root directory for batch I/O and fallback templates."), ("--qa-cmd", False, "Optional QA validation command for WRITE_COMMIT auto-continuation messages."), ("--tree-cmd", False, "Optional declarative repo tree refresh command (empty string disables)."), ("--model", False, "AGY model override (inv: gemini-4-neon-high, run: gemini-4-neon-medium)."), ("--inv-model", False, "AGY model override for 'inv' (default: gemini-4-neon-high)."), ("--run-model", False, "AGY model override for 'run' (default: gemini-4-neon-medium).")): parser.add_argument(flag, required=req, default=None, type=str, help=hlp)
    for flag, hlp, kw in (("--effort", "Reasoning effort override.", {"choices": list(VALID_EFFORT_LEVELS)}), ("--timeout", f"Global safety timeout in seconds (default: {DEFAULT_MAX_TIMEOUT}s from config/ini/orchestrator.ini).", {"type": float}), ("--idle-timeout", f"Inactivity timeout in seconds (default: {DEFAULT_IDLE_TIMEOUT}s from config/ini/orchestrator.ini).", {"type": float})): parser.add_argument(flag, default=None, help=hlp, **kw)  # type: ignore[arg-type]
    return parser
def main(argv: Optional[List[str]] = None) -> int:
    install_sighup_shield(); args = build_arg_parser().parse_args(argv); run_pty_session(args.mode, args.om, Path(args.draft_file) if args.draft_file else None, root_dir=Path(args.root_dir) if args.root_dir else Path("."), idle_timeout=args.idle_timeout, max_timeout=args.timeout, model=args.model, effort=args.effort, log_file=Path(args.log_file), raw_log_file=Path(args.raw_log_file), inv_model=args.inv_model, run_model=args.run_model, prompt_file=Path(args.prompt_file), report_file=Path(args.report_file) if args.report_file else None, ssot_dir=Path(args.ssot_dir) if args.ssot_dir else None, docker_container=args.docker_container, orchestrator_root=Path(args.orchestrator_root) if args.orchestrator_root else None, qa_cmd=args.qa_cmd, tree_cmd=args.tree_cmd); return 0
__all__ = ["DEFAULT_AGY_INV_MODEL", "DEFAULT_AGY_RUN_MODEL", "DEFAULT_AGY_MODEL", "DEFAULT_AGY_EFFORT", "DEFAULT_IDLE_TIMEOUT", "DEFAULT_MAX_TIMEOUT", "PTY_WORKSPACE_TRUST_MARKER", "VALID_EFFORT_LEVELS", "_CUSTOM_BRIEF_RE", "_IMMUTABLE_TEMPLATE_RE", "_emit_dual", "_is_mission_deliverable_ready", "_read_until_prompt_ready", "_sync_target_repo_tree", "build_arg_parser", "build_consolidated_prompt", "build_isolated_agy_env", "clean_ansi", "detect_latest_version", "extract_clean_turn_lines", "has_custom_mission_brief", "install_sighup_shield", "main", "prepare_isolated_prompt_initio", "redact_aws_secrets", "resolve_agy_bin", "resolve_idle_timeout", "resolve_max_timeout", "resolve_model_and_effort", "resolve_phase_models", "run_pty_session", "verify_workspace_trusted"]
if __name__ == "__main__": sys.exit(main())
