#!/usr/bin/env python3
# tools/agy_run.py
# VERSION ID: 15
"""Non-interactive PTY runner for Antigravity CLI (`agy --dangerously-skip-permissions`)."""

import argparse, fcntl, os, pty, re, select, shutil, signal, struct, subprocess, sys, termios, time
from datetime import datetime
from pathlib import Path
from typing import IO, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.export_codebase import sync_repo_tree
from tools.mixins.night_auditor.mixin_night_pty_filter import NightPtyFilterMixin

DEFAULT_AGY_MODEL, DEFAULT_AGY_EFFORT = "gemini-4-argon-high", "high"
DEFAULT_IDLE_TIMEOUT, DEFAULT_MAX_TIMEOUT, MAX_AUTO_CONTINUATIONS = 1800.0, 14400.0, 3
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
_VER_DIR_RE, _MODEL_ACTIVITY_RE = re.compile(r"^v(\d+)\.(\d+)([a-z]?)$"), re.compile(r"\b(?:Thought|Thinking|Ran|Running|Explored|Edited|Created|Wrote|Generating|Working)\b|esc to cancel")
_CUSTOM_BRIEF_RE = re.compile(r"(^[^\n]*DÉBUT ZONE CUSTOM : MISSION BRIEF[^\n]*\n)([\s\S]*?)(^[^\n]*FIN ZONE CUSTOM : MISSION BRIEF[^\n]*)", re.MULTILINE)
clean_ansi, extract_clean_turn_lines = NightPtyFilterMixin.clean_ansi, NightPtyFilterMixin.extract_clean_turn_lines

def purge_custom_mission_brief(prompt_initio_path: Path) -> None:
    if not prompt_initio_path.is_file(): return
    raw = prompt_initio_path.read_text(encoding="utf-8"); purged = _CUSTOM_BRIEF_RE.sub(r"\1\n\3", raw)
    if purged != raw: prompt_initio_path.write_text(purged, encoding="utf-8")

def install_sighup_shield() -> None:
    if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal.SIG_IGN)
install_sighup_shield()

def detect_latest_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.is_dir(): raise FileNotFoundError(f"[TOOL-DEVEX-04] Documentation directory not found: {docs_dir.as_posix()}")
    candidates: List[Tuple[Tuple[int, ...], str, str]] = [(tuple(int(x) for x in re.findall(r"\d+", e.name)), re.sub(r"^v\d+\.\d+", "", e.name), e.name[1:]) for e in docs_dir.iterdir() if e.is_dir() and _VER_DIR_RE.match(e.name)]
    if not candidates: raise FileNotFoundError("[TOOL-DEVEX-04] No versioned directory docs/v*/ found.")
    return sorted(candidates, key=lambda item: (item[0], item[1]))[-1][2]

def resolve_model_and_effort(model: Optional[str] = None, effort: Optional[str] = None) -> Tuple[str, str]:
    clean_model = (model or "").strip() or DEFAULT_AGY_MODEL
    suffix = clean_model.rsplit("-", 1)[-1].lower() if "-" in clean_model else ""
    clean_effort = (effort or "").strip().lower() or (suffix if suffix in VALID_EFFORT_LEVELS else DEFAULT_AGY_EFFORT)
    if clean_effort not in VALID_EFFORT_LEVELS: raise ValueError(f"[TOOL-DEVEX-04] Invalid effort level '{clean_effort}'.")
    return clean_model, clean_effort

def resolve_max_timeout(timeout: Optional[float] = None) -> float:
    env_raw = os.environ["AGY_TIMEOUT"].strip() if "AGY_TIMEOUT" in os.environ else ""
    val = float(timeout) if timeout is not None else (float(env_raw) if env_raw else DEFAULT_MAX_TIMEOUT)
    if val <= 0: raise ValueError(f"[TOOL-DEVEX-04] Timeout must be strictly positive, got {val}.")
    return val

def resolve_idle_timeout(idle_timeout: Optional[float] = None) -> float:
    env_raw = os.environ["AGY_IDLE_TIMEOUT"].strip() if "AGY_IDLE_TIMEOUT" in os.environ else ""
    val = float(idle_timeout) if idle_timeout is not None else (float(env_raw) if env_raw else DEFAULT_IDLE_TIMEOUT)
    if val <= 0: raise ValueError(f"[TOOL-DEVEX-04] Idle timeout must be strictly positive, got {val}.")
    return val

def build_consolidated_prompt(mode: str, version: str, om_slug: str, log_rel_path: str, draft_file: Optional[Path] = None, prompts_dir: Path = Path("docs/prompts")) -> str:
    if mode not in ("inv", "run"): raise ValueError(f"[TOOL-DEVEX-04] Unsupported mode '{mode}'. Expected 'inv' or 'run'.")
    tpl_path = prompts_dir / f"{mode}.txt"
    if not tpl_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-04] Prompt template not found: {tpl_path.as_posix()}")
    draft_content = ""
    if mode == "inv":
        if draft_file is None: raise ValueError("[TOOL-DEVEX-04] --draft-file is required in 'inv' mode.")
        if not draft_file.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-04] Draft file not found: {draft_file.as_posix()}")
        draft_content = draft_file.read_text(encoding="utf-8").strip()
        if not draft_content: raise ValueError(f"[TOOL-DEVEX-04] Draft file is empty: {draft_file.as_posix()}")
    return tpl_path.read_text(encoding="utf-8").replace("{VERSION}", version).replace("{OM_SLUG}", om_slug).replace("{LOG_FILE}", log_rel_path).replace("{DRAFT_CONTENT}", draft_content)

def resolve_agy_bin() -> str:
    found, fallback = shutil.which("agy"), Path.home() / ".local/bin/agy"
    return found if found else (fallback.as_posix() if fallback.is_file() else "agy")

def _write_all(fd: int, payload: bytes) -> None:
    view, offset = memoryview(payload), 0
    while offset < len(view):
        written = os.write(fd, view[offset : offset + 4096])
        if written <= 0: raise RuntimeError("[GLOBAL-ARC-27] Zero bytes written to PTY master descriptor.")
        offset += written

def _emit_dual(log_f: IO[str], text: str, raw_f: Optional[IO[str]] = None) -> None:
    for h in (log_f, *([raw_f] if raw_f is not None else [])): h.write(text); h.flush()
    try: sys.stdout.write(text); sys.stdout.flush()
    except OSError: return

def _is_mission_deliverable_ready(mode: str, om_slug: str, root_dir: Path, version: str, log_path: Path, session_start_epoch: float) -> bool:
    log_txt = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    sep_idx = log_txt.find("=================================\n")
    body_txt = log_txt[sep_idx + 34 :] if sep_idx >= 0 else log_txt
    if mode == "inv":
        p_init = root_dir / f"docs/v{version}/prompt_initio.txt"; p_txt = p_init.read_text(encoding="utf-8") if p_init.is_file() else ""
        has_brief = bool(m.group(2).strip("=\n\r\t ")) if (m := _CUSTOM_BRIEF_RE.search(p_txt)) is not None else bool(p_txt.strip())
        return (p_init.is_file() and has_brief and p_init.stat().st_mtime >= session_start_epoch - 1.0) or ("[TÉLÉMÉTRIE FIN]" in body_txt)
    rep_ok = any(p.is_file() and p.stat().st_size > 0 and p.stat().st_mtime >= session_start_epoch - 1.0 for p in (root_dir / f"tmp/audit_report_{om_slug}.md", root_dir / f"tmp/report_{om_slug}.md"))
    return rep_ok and ("=== RAPPORT DE CLÔTURE ===" in body_txt or "[TÉLÉMÉTRIE FIN]" in body_txt)

def _read_until_prompt_ready(master_fd: int, proc: subprocess.Popen[bytes], idle_timeout: float = DEFAULT_IDLE_TIMEOUT, max_timeout: float = DEFAULT_MAX_TIMEOUT, log_handle: Optional[IO[str]] = None, raw_handle: Optional[IO[str]] = None, wait_model_turn: bool = False, wait_full_silence: bool = False, wait_usage_quota: bool = False, prompt_norm: str = "", settle_silence: float = 1.5) -> str:
    chunks: List[str] = []; seen_lines: Set[str] = set()
    start_ts, last_data_ts, last_bg_active_ts = time.monotonic(), time.monotonic(), 0.0
    activity_seen, post_activity_idx, quiet_target, bg_wakeup_grace = not wait_model_turn, 0, min(settle_silence, idle_timeout * 0.5), min(8.0, idle_timeout * 0.5)
    poll_step = min(0.1, max(0.01, quiet_target * 0.5))
    while True:
        now = time.monotonic()
        if now - start_ts > max_timeout: raise TimeoutError(f"[TOOL-DEVEX-04] PTY session timed out after {max_timeout}s waiting for prompt.")
        if wait_model_turn and NightPtyFilterMixin.has_active_background_or_child_task("".join(chunks[post_activity_idx:]) if activity_seen else "".join(chunks), root_pid=proc.pid):
            last_data_ts = last_bg_active_ts = now
        if now - last_data_ts > idle_timeout: raise TimeoutError(f"[TOOL-DEVEX-04] PTY session timed out after {idle_timeout}s of inactivity waiting for prompt.")
        if select.select([master_fd], [], [], poll_step)[0]:
            try: data = os.read(master_fd, 4096)
            except OSError: break
            if not data: break
            last_data_ts, raw_str = time.monotonic(), data.decode("utf-8", errors="replace")
            if raw_handle is not None and raw_str: raw_handle.write(raw_str); raw_handle.flush()
            cleaned = clean_ansi(raw_str); chunks.append(cleaned)
            if not activity_seen and _MODEL_ACTIVITY_RE.search(cleaned): activity_seen, post_activity_idx = True, len(chunks) - 1
            if log_handle is not None and activity_seen:
                new_lns = extract_clean_turn_lines("".join(chunks[post_activity_idx:]), False, seen_lines, prompt_norm)
                if new_lns: _emit_dual(log_handle, "\n".join(new_lns) + "\n")
        else:
            now = time.monotonic()
            if not activity_seen and (now - start_ts) >= 3.0: activity_seen, post_activity_idx = True, len(chunks)
            tail = "".join(chunks[post_activity_idx:]).strip() if activity_seen else ""
            if wait_model_turn and NightPtyFilterMixin.has_active_background_or_child_task(tail, root_pid=proc.pid):
                last_data_ts = last_bg_active_ts = now; continue
            prompt_ready = NightPtyFilterMixin.is_turn_or_prompt_ready(tail, now - start_ts, wait_usage_quota, wait_full_silence, root_pid=proc.pid if wait_model_turn else None)
            bg_settled = last_bg_active_ts <= 0.0 or (now - last_bg_active_ts) >= max(quiet_target, bg_wakeup_grace)
            if (activity_seen and prompt_ready and (now - last_data_ts) >= quiet_target and bg_settled) or proc.poll() is not None: break
    if log_handle is not None:
        final_lns = extract_clean_turn_lines("".join(chunks[post_activity_idx:]), True, seen_lines, prompt_norm)
        if final_lns: _emit_dual(log_handle, "\n".join(final_lns) + "\n")
    return "".join(chunks)

def _capture_and_close_usage(master_fd: int, proc: subprocess.Popen[bytes], idle_timeout: float, max_timeout: float, raw_handle: Optional[IO[str]] = None) -> str:
    _write_all(master_fd, b"/usage\r")
    raw_usage = _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout, raw_handle=raw_handle, wait_usage_quota=True, settle_silence=1.5)
    if "Models & Quota" in raw_usage: raw_usage = raw_usage[raw_usage.find("Models & Quota") :]
    if proc.poll() is None:
        _write_all(master_fd, b"\x1b"); _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout, raw_handle=raw_handle, wait_full_silence=True, settle_silence=0.8)
    return raw_usage.strip()

def run_pty_session(mode: str, om_slug: str, draft_file: Optional[Path] = None, root_dir: Path = Path("."), agy_cmd: Optional[List[str]] = None, idle_timeout: Optional[float] = None, max_timeout: Optional[float] = None, model: str = DEFAULT_AGY_MODEL, effort: Optional[str] = None, log_file: Optional[Path] = None, raw_log_file: Optional[Path] = None) -> Path:
    install_sighup_shield(); clean_slug = om_slug.strip()
    if not clean_slug: raise ValueError("[TOOL-DEVEX-04] --om slug must not be empty.")
    eff_idle, eff_max = resolve_idle_timeout(idle_timeout), resolve_max_timeout(max_timeout)
    resolved_model, resolved_effort = resolve_model_and_effort(model, effort)
    version = detect_latest_version(root_dir / "docs")
    if mode == "inv": purge_custom_mission_brief(root_dir / f"docs/v{version}/prompt_initio.txt")
    session_start_epoch = time.time(); sync_repo_tree(root_dir=root_dir, version=version)
    if log_file is None or raw_log_file is None: (root_dir / "tmp/agy_logs").mkdir(parents=True, exist_ok=True)
    stem_rel = f"tmp/agy_logs/v{version}_{clean_slug}_{mode}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    log_path = (log_file if log_file.is_absolute() else root_dir / log_file) if log_file is not None else (root_dir / f"{stem_rel}.thinking.log")
    raw_log_path = (raw_log_file if raw_log_file.is_absolute() else root_dir / raw_log_file) if raw_log_file is not None else (root_dir / f"{stem_rel}.raw.log")
    log_path.parent.mkdir(parents=True, exist_ok=True); raw_log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("", encoding="utf-8"); raw_log_path.write_text("", encoding="utf-8")
    root_abs, log_abs, raw_abs = Path(os.path.abspath(root_dir)), Path(os.path.abspath(log_path)), Path(os.path.abspath(raw_log_path))
    log_rel = log_abs.relative_to(root_abs).as_posix() if log_abs.is_relative_to(root_abs) else log_path.as_posix()
    raw_rel = raw_abs.relative_to(root_abs).as_posix() if raw_abs.is_relative_to(root_abs) else raw_log_path.as_posix()
    prompt_text = build_consolidated_prompt(mode, version, clean_slug, log_rel, draft_file=draft_file, prompts_dir=root_dir / "docs/prompts")
    start_wall, master_fd, slave_fd = time.monotonic(), *pty.openpty()
    fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 160, 0, 0))
    cmd = agy_cmd if agy_cmd is not None else [resolve_agy_bin(), "--dangerously-skip-permissions", "--model", resolved_model, "--effort", resolved_effort]
    proc = subprocess.Popen(cmd, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, cwd=str(root_dir), close_fds=True, start_new_session=True)
    os.close(slave_fd)
    try:
        with open(log_path, "a", encoding="utf-8") as log_f, open(raw_log_path, "a", encoding="utf-8") as raw_f:
            _emit_dual(log_f, f"=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n{prompt_text.rstrip()}\n=================================\n", raw_f)
            _read_until_prompt_ready(master_fd, proc, eff_idle, eff_max, raw_handle=raw_f, settle_silence=1.5)
            _emit_dual(log_f, f"--- [USAGE DÉBUT] ---\n{_capture_and_close_usage(master_fd, proc, eff_idle, eff_max, raw_handle=raw_f)}\n", raw_f)
            _write_all(master_fd, f"\x1b[200~{prompt_text}\x1b[201~".encode("utf-8")); time.sleep(0.2); _write_all(master_fd, b"\r")
            _read_until_prompt_ready(master_fd, proc, eff_idle, eff_max, log_f, raw_f, True, prompt_norm=" ".join(prompt_text.split()), settle_silence=2.0)
            for cont_idx in range(MAX_AUTO_CONTINUATIONS if agy_cmd is None else 0):
                if proc.poll() is not None or _is_mission_deliverable_ready(mode, clean_slug, root_dir, version, log_path, session_start_epoch) or (time.monotonic() - start_wall) >= eff_max: break
                cont_msg = f"[AUTO-CONTINUATION #{cont_idx + 1}/{MAX_AUTO_CONTINUATIONS}] L'Ordre de Mission '{clean_slug}' n'est pas encore clôturé (rapport tmp/audit_report_{clean_slug}.md ou bloc === RAPPORT DE CLÔTURE === manquant). Vérifie l'état des tâches et runs sur disque, finalise le rapport tmp/audit_report_{clean_slug}.md, valide python tools/sync_headers.py && make tree && make check-q (4/4 OK) et écris le bloc === RAPPORT DE CLÔTURE === dans {log_rel}." if mode == "run" else f"[AUTO-CONTINUATION #{cont_idx + 1}/{MAX_AUTO_CONTINUATIONS}] Finalise la rédaction de l'Ordre de Mission dans docs/v{version}/prompt_initio.txt, exécute python tools/sync_headers.py && make tree et affiche [TÉLÉMÉTRIE FIN]."
                _emit_dual(log_f, f"\n--- [AUTO-CONTINUATION #{cont_idx + 1}/{MAX_AUTO_CONTINUATIONS}] ---\n{cont_msg}\n", raw_f)
                _write_all(master_fd, f"\x1b[200~{cont_msg}\x1b[201~".encode("utf-8")); time.sleep(0.2); _write_all(master_fd, b"\r")
                _read_until_prompt_ready(master_fd, proc, eff_idle, max(60.0, eff_max - (time.monotonic() - start_wall)), log_f, raw_f, True, prompt_norm=" ".join(cont_msg.split()), settle_silence=2.0)
            u_end = _capture_and_close_usage(master_fd, proc, eff_idle, eff_max, raw_handle=raw_f) if proc.poll() is None else "N/A"
            _emit_dual(log_f, f"\n--- [USAGE FIN] ---\n{u_end}\n", raw_f)
            if proc.poll() is None: _write_all(master_fd, b"/exit\r")
            _emit_dual(log_f, f"=== [TÉLÉMÉTRIE FIN] END={datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | DURATION={time.monotonic() - start_wall:.2f}s | LOG={log_rel} | RAW={raw_rel} ===\n", raw_f)
    finally:
        try: os.close(master_fd)
        except OSError as close_err: sys.stderr.write(f"[TOOL-DEVEX-04] PTY master close notice: {close_err}\n")
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired: proc.kill()
        sync_repo_tree(root_dir=root_dir, version=version)
    return log_path

def build_arg_parser() -> argparse.ArgumentParser:
    epilog = "Examples:\n  make agy-inv om=om6 draft=tmp/draft_om6.md [bg=1] [model=gemini-4-argon-high] [timeout=14400] [idle_timeout=1800]\n  make agy-run om=om6 [bg=1] [model=gemini-4-argon-high] [timeout=14400] [idle_timeout=1800]\n  make agy-tail\n  make agy-stop\n"
    parser = argparse.ArgumentParser(description="Non-interactive PTY runner for Antigravity CLI (inv / run workflows).", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=epilog)
    parser.add_argument("mode", choices=("inv", "run"), help="Workflow phase: 'inv' or 'run'.")
    parser.add_argument("--om", required=True, type=str, help="Short mission identifier (e.g. om6, om_tool_agy).")
    parser.add_argument("--draft-file", default=None, type=str, help="Path to draft file (required when mode='inv').")
    parser.add_argument("--model", default=DEFAULT_AGY_MODEL, type=str, help="AGY model (default: gemini-4-argon-high).")
    parser.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), help="Reasoning effort override.")
    parser.add_argument("--timeout", default=None, type=float, help="Global safety timeout in seconds (overrides AGY_TIMEOUT, default: 14400.0).")
    parser.add_argument("--idle-timeout", default=None, type=float, help="Inactivity timeout in seconds (overrides AGY_IDLE_TIMEOUT, default: 1800.0).")
    parser.add_argument("--log-file", default=None, type=str, help="Custom thinking log file path override.")
    parser.add_argument("--raw-log-file", default=None, type=str, help="Custom raw PTY log file path override.")
    return parser

def main(argv: Optional[List[str]] = None) -> int:
    install_sighup_shield(); args = build_arg_parser().parse_args(argv)
    run_pty_session(args.mode, args.om, Path(args.draft_file) if args.draft_file else None, idle_timeout=args.idle_timeout, max_timeout=args.timeout, model=args.model, effort=args.effort, log_file=Path(args.log_file) if args.log_file else None, raw_log_file=Path(args.raw_log_file) if args.raw_log_file else None)
    return 0

if __name__ == "__main__":
    sys.exit(main())
