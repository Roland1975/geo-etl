# tools/agy_run_helpers.py
"""[ORCH-AGY-01] AWS isolation, trust pre-flight, PTY I/O, repo tree sync, and CLI helpers for agy_run."""

import argparse, json, os, re, signal, subprocess, sys
from pathlib import Path
from typing import Dict, IO, Mapping, Optional, Tuple

_ISOLATED_AWS_ENV: Dict[str, str] = {"AWS_SHARED_CREDENTIALS_FILE": "/dev/null", "AWS_CONFIG_FILE": "/dev/null", "AWS_EC2_METADATA_DISABLED": "true"}
_ISOLATED_AGY_CLI_ENV: Dict[str, str] = {"AGY_CLI_HIDE_ACCOUNT_INFO": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "1", "AGY_CLI_DISABLE_LATEX": "1"}
_AWS_ACCESS_KEY_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_AWS_SECRET_ASSIGN_RE = re.compile(r"(?i)(\b(?:aws_secret_access_key|aws_session_token)\b[\"'`]*\s*[:=]\s*[\"'`]?)([^\s\"'`,;}{)\]]+)")
_VER_DIR_RE = re.compile(r"^v(\d+)\.(\d+)([a-z]?)$")


def install_sighup_shield() -> None:
    """[ORCH-AGY-01] Ignore SIGHUP so detached PTY sessions survive parent shell hangup."""
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)


def detect_latest_version(docs_dir: Path = Path("docs")) -> str:
    """[ORCH-AGY-01] Detect active docs/ssot or highest versioned docs/vX.Y directory."""
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"[ORCH-AGY-01] Documentation directory not found: {docs_dir.as_posix()}")
    if (docs_dir / "ssot").is_dir():
        return "ssot"
    candidates: list[Tuple[Tuple[int, ...], str, str]] = [
        (tuple(int(x) for x in re.findall(r"\d+", e.name)), re.sub(r"^v\d+\.\d+", "", e.name), e.name[1:])
        for e in docs_dir.iterdir()
        if e.is_dir() and _VER_DIR_RE.match(e.name)
    ]
    if not candidates:
        raise FileNotFoundError("[ORCH-AGY-01] No docs/ssot/ or versioned directory docs/v*/ found.")
    return sorted(candidates, key=lambda item: (item[0], item[1]))[-1][2]


def _write_all(fd: int, payload: bytes) -> None:
    """[ORCH-AGY-01] Reliably write all payload bytes to a PTY master file descriptor."""
    view, offset = memoryview(payload), 0
    while offset < len(view):
        written = os.write(fd, view[offset : offset + 4096])
        if written <= 0:
            raise RuntimeError("[ORCH-AGY-01] Zero bytes written to PTY master descriptor.")
        offset += written


def build_isolated_agy_env(base_env: Optional[Mapping[str, str]] = None, root_dir: Optional[Path] = None) -> Dict[str, str]:
    """[ORCH-AGY-01] Strip AWS_* vars and pin null AWS credential/config paths and AGY CLI guards for headless sessions."""
    src_env = os.environ if base_env is None else base_env
    env = {**{k: v for k, v in src_env.items() if not k.upper().startswith("AWS_")}, **_ISOLATED_AWS_ENV, **_ISOLATED_AGY_CLI_ENV, "TZ": "Europe/Brussels"}
    if root_dir is not None:
        env["PYTHONPATH"] = str(Path(root_dir).resolve())
    return env


def redact_aws_secrets(text: str) -> str:
    """[ORCH-AGY-01] Deterministically redact AWS access keys and secret/session assignments."""
    if not text:
        return text
    return _AWS_ACCESS_KEY_RE.sub("[REDACTED_AWS_ACCESS_KEY_ID]", _AWS_SECRET_ASSIGN_RE.sub(r"\1[REDACTED_AWS_SECRET]", text))


def verify_workspace_trusted(workspace_dir: Path, settings_path: Optional[Path] = None) -> Path:
    """[ORCH-AGY-01] Fail-Fast pre-flight check verifying workspace_dir is listed in AGY trustedWorkspaces."""
    cfg_path = (
        Path(settings_path) if settings_path is not None
        else (Path(env_s) if (env_s := os.environ.get("AGY_SETTINGS_FILE", "").strip()) else Path.home() / ".gemini/antigravity-cli/settings.json")
    )
    target_resolved = Path(workspace_dir).resolve()
    if not cfg_path.is_file():
        raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Missing AGY settings file '{cfg_path.as_posix()}' for workspace '{target_resolved.as_posix()}'.")
    try:
        doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Failed to parse AGY settings '{cfg_path.as_posix()}': {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("trustedWorkspaces"), list):
        raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Missing or invalid 'trustedWorkspaces' list in '{cfg_path.as_posix()}'.")
    trusted = {Path(entry).resolve() for entry in doc["trustedWorkspaces"] if isinstance(entry, str) and entry.strip()}
    if target_resolved not in trusted:
        raise RuntimeError(f"[ORCH-AGY-01] [TRUSTED_WORKSPACE_MISSING] Workspace '{target_resolved.as_posix()}' is not in trustedWorkspaces of '{cfg_path.as_posix()}'.")
    return target_resolved


def _sync_target_repo_tree(
    root_dir: Path, tree_cmd: Optional[str] = None, docker_container: Optional[str] = None, orch_root: Optional[Path] = None,
) -> None:
    """[ORCH-AGY-01] Declaratively refresh target tmp/repo_tree.txt via subprocess without importing export_codebase."""
    if tree_cmd == "":
        return
    cmd = tree_cmd.strip() if tree_cmd is not None else ""
    if tree_cmd is None:
        from tools.base_tool import resolve_orchestrator_root, resolve_repo_root
        from tools.mixins.batch_scheduler.mixin_batch_target_scope import BatchTargetScopeMixin

        target_abs = Path(root_dir).resolve()
        o_base = Path(orch_root).resolve() if orch_root is not None else resolve_orchestrator_root()
        repo_cand = resolve_repo_root(o_base) if (o_base / "config/ini/orchestrator.ini").is_file() else o_base
        try:
            for entry in BatchTargetScopeMixin.load_workspace_targets(repo_cand, orchestrator_root=o_base)["targets"].values():
                if (repo_cand / entry["root_rel"]).resolve() == target_abs:
                    cmd = str(entry["tree_command"]).strip()
                    break
        except (OSError, ValueError, KeyError):
            cmd = ""
        if not cmd and (target_abs / "Makefile").is_file():
            cmd = "make tree"
    if not cmd:
        return
    if docker_container:
        from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin

        res = AgyDockerExecMixin.run_container_command(docker_container, cmd, workdir="/app", timeout_s=120.0)
        if res.returncode != 0:
            raise RuntimeError(f"[ORCH-AGY-01] Target tree command '{cmd}' failed in container '{docker_container}' (rc={res.returncode}): {(res.stderr or res.stdout).strip()}")
        return
    try:
        res = subprocess.run(["sh", "-c", cmd], cwd=str(root_dir), env=build_isolated_agy_env(root_dir=root_dir), capture_output=True, text=True, timeout=120.0, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"[ORCH-AGY-01] Failed to run target tree command '{cmd}' in '{Path(root_dir).as_posix()}': {exc}") from exc
    if res.returncode != 0:
        raise RuntimeError(f"[ORCH-AGY-01] Target tree command '{cmd}' failed in '{Path(root_dir).as_posix()}' (rc={res.returncode}): {(res.stderr or res.stdout).strip()}")


def _emit_dual(log_f: IO[str], text: str, raw_f: Optional[IO[str]] = None) -> None:
    """[ORCH-AGY-01] Emit AWS-redacted text to thinking log, optional raw log, and stdout."""
    safe_text = redact_aws_secrets(text)
    for handle in (log_f, *([raw_f] if raw_f is not None else [])):
        handle.write(safe_text)
        handle.flush()
    try:
        sys.stdout.write(safe_text)
        sys.stdout.flush()
    except OSError:
        return


def build_auto_continuation_message(
    mode: str, clean_slug: str, cont_idx: int, max_continuations: int, eff_draft: Optional[Path],
    prompt_path: Path, report_rel: str, log_rel: str, prompt_rel: str, ssot_rel: str, eff_qa: str,
) -> str:
    """[ORCH-AGY-01] Build mode-aware auto-continuation prompt when deliverable is not yet closed."""
    from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_ANY_RE, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE

    draft_cands = ((eff_draft,) if eff_draft is not None else ()) + (prompt_path.parent / "draft.md",)
    d_src = next((p for p in draft_cands if p.is_file()), None)
    d_txt = d_src.read_text(encoding="utf-8", errors="replace") if d_src is not None else ""
    p_txt = prompt_path.read_text(encoding="utf-8", errors="replace") if prompt_path.is_file() else ""
    is_write = bool(_MODE_WRITE_RE.search(d_txt))
    is_ro_plan = not is_write and bool(_MODE_RO_PLAN_RE.search(d_txt) or (not _MODE_RO_PURE_RE.search(d_txt) and _MODE_RO_PLAN_RE.search(p_txt)))
    is_ro = not is_write and bool(_MODE_RO_ANY_RE.search(d_txt) or _MODE_RO_ANY_RE.search(p_txt))
    c_pfx = f"[AUTO-CONTINUATION #{cont_idx + 1}/{max_continuations}]"
    ro_plan_msg = f"{c_pfx} L'Ordre de Mission '{clean_slug}' (MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN) n'est pas encore clôturé (rapport {report_rel} avec bloc AUTO_PLAN_MANIFEST_START..END ou === RAPPORT DE CLÔTURE === manquant). Ne modifie AUCUN fichier suivi Git : finalise {report_rel} avec le manifeste AUTO_PLAN_MANIFEST_START..END obligatoire et affiche directement dans ta réponse finale du chat === RAPPORT DE CLÔTURE === (ne jamais écrire ni rediriger vers {log_rel})."
    ro_msg = f"{c_pfx} L'Ordre de Mission '{clean_slug}' (MODE: READ_ONLY | MUTATIONS: FORBIDDEN) n'est pas encore clôturé (rapport {report_rel} ou bloc === RAPPORT DE CLÔTURE === manquant). Ne modifie AUCUN fichier suivi Git et n'exécute pas de make check-q post-mutation : finalise {report_rel} et affiche directement dans ta réponse finale du chat le bloc === RAPPORT DE CLÔTURE === (ne jamais écrire ni rediriger vers {log_rel})."
    wc_msg = f"{c_pfx} L'Ordre de Mission '{clean_slug}' n'est pas encore clôturé (rapport {report_rel} ou bloc === RAPPORT DE CLÔTURE === manquant). Vérifie l'état des tâches et runs sur disque, finalise le rapport {report_rel}, valide {eff_qa} et affiche directement dans ta réponse finale du chat le bloc === RAPPORT DE CLÔTURE === (ne jamais écrire ni rediriger vers {log_rel})."
    if mode == "run":
        return ro_plan_msg if is_ro_plan else (ro_msg if is_ro else wc_msg)
    if not is_write and _MODE_RO_ANY_RE.search(d_txt):
        return ro_plan_msg if _MODE_RO_PLAN_RE.search(d_txt) else ro_msg
    return f"{c_pfx} Finalise la rédaction de l'Ordre de Mission dans {prompt_rel} (ne touche jamais {ssot_rel}/prompt_initio.txt) et affiche [TÉLÉMÉTRIE FIN]."


def build_arg_parser() -> argparse.ArgumentParser:
    """[ORCH-AGY-01] Build CLI argument parser for internal agy_run PTY invocations."""
    from tools.mixins.batch_scheduler import DEFAULT_IDLE_TIMEOUT, DEFAULT_MAX_TIMEOUT, VALID_EFFORT_LEVELS

    epilog = (
        "Internal PTY runner invoked exclusively by run_batch.sh (user entrypoint: make batch-plan ids=\"...\").\n"
        "Examples:\n"
        "  python3 tools/agy_run.py inv --om <slug> --draft-file <step>/draft.md --prompt-file <step>/prompt_initio.txt --log-file <step>/inv_thinking.log --raw-log-file <step>/inv_raw.log\n"
        "  python3 tools/agy_run.py run --om <slug> --prompt-file <step>/prompt_initio.txt --report-file <step>/final_report.md --log-file <step>/run_thinking.log --raw-log-file <step>/run_raw.log\n"
    )
    parser = argparse.ArgumentParser(
        description="[ORCH-AGY-01] Internal non-interactive PTY runner for Antigravity CLI (inv / run phases via batch_scheduler).",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=epilog,
    )
    parser.add_argument("mode", choices=("inv", "run"), help="Workflow phase: 'inv' or 'run'.")
    for flag, req, hlp in (
        ("--om", True, "Short mission identifier."), ("--prompt-file", True, "Isolated batch capsule prompt_initio.txt path."),
        ("--log-file", True, "Batch capsule thinking log file path."), ("--raw-log-file", True, "Batch capsule raw PTY log file path."),
        ("--draft-file", False, "Draft file path (required for inv)."), ("--report-file", False, "Final Markdown report path inside batch capsule."),
        ("--root-dir", False, "Target workspace root directory (default: current working directory)."), ("--ssot-dir", False, "Explicit SSOT snapshot directory (snapshot root or docs/ssot)."),
        ("--docker-container", False, "Optional target Docker container name for isolated docker exec."), ("--orchestrator-root", False, "Optional orchestrator root directory for batch I/O and fallback templates."),
        ("--qa-cmd", False, "Optional QA validation command for WRITE_COMMIT auto-continuation messages."), ("--tree-cmd", False, "Optional declarative repo tree refresh command (empty string disables)."),
        ("--model", False, "AGY model override (inv: gemini-4-neon-high, run: gemini-4-neon-medium)."), ("--inv-model", False, "AGY model override for 'inv' (default: gemini-4-neon-high)."),
        ("--run-model", False, "AGY model override for 'run' (default: gemini-4-neon-medium)."),
    ):
        parser.add_argument(flag, required=req, default=None, type=str, help=hlp)
    parser.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), help="Reasoning effort override.")
    parser.add_argument("--timeout", default=None, type=float, help=f"Global safety timeout in seconds (default: {DEFAULT_MAX_TIMEOUT}s from config/ini/orchestrator.ini).")
    parser.add_argument("--idle-timeout", default=None, type=float, help=f"Inactivity timeout in seconds (default: {DEFAULT_IDLE_TIMEOUT}s from config/ini/orchestrator.ini).")
    return parser


__all__ = [
    "_AWS_ACCESS_KEY_RE", "_AWS_SECRET_ASSIGN_RE", "_ISOLATED_AGY_CLI_ENV", "_ISOLATED_AWS_ENV", "_VER_DIR_RE", "_emit_dual", "_sync_target_repo_tree",
    "_write_all", "build_arg_parser", "build_auto_continuation_message", "build_isolated_agy_env", "detect_latest_version",
    "install_sighup_shield", "redact_aws_secrets", "verify_workspace_trusted",
]
