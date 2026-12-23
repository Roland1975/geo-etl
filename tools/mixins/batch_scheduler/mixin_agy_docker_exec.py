# tools/mixins/batch_scheduler/mixin_agy_docker_exec.py
"""[TOOL-DEVEX-07] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Orthogonal Docker exec runner with AWS isolation and session-scoped cleanup."""

import os, re, subprocess, uuid
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple, Union

AGY_DOCKER_SESSION_ENV = "AGY_DOCKER_SESSION_ID"
DOCKER_EXEC_BASE_ENV: Tuple[Tuple[str, str], ...] = (
    ("AWS_SHARED_CREDENTIALS_FILE", "/dev/null"),
    ("AWS_CONFIG_FILE", "/dev/null"),
    ("AWS_EC2_METADATA_DISABLED", "true"),
    ("TZ", "Europe/Brussels"),
    ("AGY_CLI_DISABLE_LATEX", "1"),
    ("AGY_CLI_HIDE_ACCOUNT_INFO", "1"),
    ("AGY_CLI_DISABLE_AUTO_UPDATE", "1"),
)
_BASE_ENV_KEYS: FrozenSet[str] = frozenset(k for k, _ in DOCKER_EXEC_BASE_ENV)
_CONTAINER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
_SESSION_TOKEN_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CLEANUP_METRICS_RE = re.compile(r"MATCHED=(\d+)\s+KILLED=(\d+)")
_CLEANUP_SH_SCRIPT = (
    'tok="AGY_DOCKER_SESSION_ID=$1"; pids=""\n'
    'for e in /proc/[0-9]*/environ; do\n'
    '  p="${e#/proc/}"; p="${p%/environ}"\n'
    '  [ "$p" = "$$" ] && continue\n'
    '  if tr "\\0" "\\n" < "$e" 2>/dev/null | grep -Fx -- "$tok" >/dev/null 2>&1; then pids="$pids $p"; fi\n'
    "done\n"
    "matched=0; killed=0\n"
    'for p in $pids; do matched=$((matched + 1)); kill -TERM "$p" 2>/dev/null || true; done\n'
    'if [ "$matched" -gt 0 ]; then\n'
    "  sleep 0.5\n"
    '  for p in $pids; do if kill -0 "$p" 2>/dev/null; then kill -KILL "$p" 2>/dev/null || true; killed=$((killed + 1)); fi; done\n'
    "fi\n"
    'printf "MATCHED=%s KILLED=%s\\n" "$matched" "$killed"\n'
)


class AgyDockerExecMixin:
    """[TOOL-DEVEX-07] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Isolates and executes AGY and QA commands inside target Docker containers."""

    @staticmethod
    def assert_container_running(container_name: str, timeout_s: float = 10.0) -> str:
        """[TOOL-DEVEX-07] Verify Fail-Fast that a target Docker container exists and State.Running is true."""
        if not isinstance(container_name, str) or not _CONTAINER_NAME_RE.fullmatch(container_name):
            raise ValueError(f"[TOOL-DEVEX-07] Invalid Docker container name: {container_name!r}.")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or timeout_s <= 0:
            raise ValueError(f"[TOOL-DEVEX-07] timeout_s must be > 0, got {timeout_s!r}.")
        host_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")}
        try:
            proc = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", container_name], env=host_env, capture_output=True, text=True, timeout=float(timeout_s), check=False)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"[TOOL-DEVEX-07] Timed out inspecting Docker container '{container_name}' after {timeout_s}s.") from exc
        except OSError as exc:
            raise RuntimeError(f"[TOOL-DEVEX-07] Docker CLI error inspecting container '{container_name}': {exc}") from exc
        if proc.returncode != 0:
            raise RuntimeError(f"[TOOL-DEVEX-07] Docker inspect failed for '{container_name}' (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
        if proc.stdout.strip().lower() != "true":
            raise RuntimeError(f"[TOOL-DEVEX-07] Docker container '{container_name}' is not running (State.Running={proc.stdout.strip()!r}).")
        return container_name

    @staticmethod
    def build_docker_exec_agy_cmd(
        container_name: str,
        agy_args: Sequence[str],
        workdir: str = "/app",
        interactive_tty: bool = True,
        extra_env: Optional[Mapping[str, str]] = None,
        session_token: Optional[str] = None,
    ) -> Tuple[List[str], str]:
        """[TOOL-DEVEX-07] Build an AWS-isolated docker exec command for AGY with a unique session marker token."""
        if not isinstance(container_name, str) or not _CONTAINER_NAME_RE.fullmatch(container_name):
            raise ValueError(f"[TOOL-DEVEX-07] Invalid Docker container name: {container_name!r}.")
        if isinstance(agy_args, (str, bytes, bytearray)) or not agy_args or not all(isinstance(a, str) and a != "" for a in agy_args):
            raise ValueError("[TOOL-DEVEX-07] agy_args must be a non-empty sequence of non-empty strings.")
        if not isinstance(workdir, str) or not workdir.startswith("/") or "\x00" in workdir or "\n" in workdir or "\r" in workdir:
            raise ValueError(f"[TOOL-DEVEX-07] workdir must be an absolute path inside container, got {workdir!r}.")
        if session_token is None:
            token = f"agy_{uuid.uuid4().hex[:16]}"
        elif isinstance(session_token, str) and _SESSION_TOKEN_RE.fullmatch(session_token):
            token = session_token
        else:
            raise ValueError(f"[TOOL-DEVEX-07] Invalid session_token: {session_token!r}.")
        cmd: List[str] = ["docker", "exec", "-it" if interactive_tty else "-i", "-w", workdir]
        for env_k, env_v in DOCKER_EXEC_BASE_ENV:
            cmd.extend(["-e", f"{env_k}={env_v}"])
        cmd.extend(["-e", f"{AGY_DOCKER_SESSION_ENV}={token}"])
        if extra_env is not None:
            for raw_k, raw_v in sorted(extra_env.items()):
                if not isinstance(raw_k, str) or not _ENV_KEY_RE.fullmatch(raw_k):
                    raise ValueError(f"[TOOL-DEVEX-07] Invalid extra_env variable name: {raw_k!r}.")
                if raw_k.upper().startswith("AWS_") or raw_k == AGY_DOCKER_SESSION_ENV or raw_k in _BASE_ENV_KEYS:
                    continue
                val_str = str(raw_v)
                if "\x00" in val_str:
                    raise ValueError(f"[TOOL-DEVEX-07] Null byte forbidden in extra_env value for '{raw_k}'.")
                cmd.extend(["-e", f"{raw_k}={val_str}"])
        cmd.append(container_name)
        cmd.extend(list(agy_args))
        return cmd, token

    @staticmethod
    def cleanup_container_agy_process(container_name: str, session_token: str, timeout_s: float = 10.0) -> Dict[str, Any]:
        """[TOOL-DEVEX-07] Terminate container processes tagged with AGY_DOCKER_SESSION_ID=<token> (TERM -> KILL)."""
        if not isinstance(container_name, str) or not _CONTAINER_NAME_RE.fullmatch(container_name):
            raise ValueError(f"[TOOL-DEVEX-07] Invalid Docker container name: {container_name!r}.")
        if not isinstance(session_token, str) or not _SESSION_TOKEN_RE.fullmatch(session_token):
            raise ValueError(f"[TOOL-DEVEX-07] Invalid session_token: {session_token!r}.")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or timeout_s <= 0:
            raise ValueError(f"[TOOL-DEVEX-07] timeout_s must be > 0, got {timeout_s!r}.")
        host_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")}
        cmd = ["docker", "exec", "-i", container_name, "sh", "-c", _CLEANUP_SH_SCRIPT, "_", session_token]
        try:
            proc = subprocess.run(cmd, env=host_env, capture_output=True, text=True, timeout=float(timeout_s), check=False)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {
                "container_name": container_name, "session_token": session_token, "ok": False, "returncode": -1,
                "matched_pids": 0, "sigkilled_pids": 0, "stdout": "", "stderr": "", "error": str(exc),
            }
        out_str = proc.stdout.strip()
        m_stats = _CLEANUP_METRICS_RE.search(out_str)
        return {
            "container_name": container_name, "session_token": session_token, "ok": proc.returncode == 0,
            "returncode": proc.returncode, "matched_pids": int(m_stats.group(1)) if m_stats else 0,
            "sigkilled_pids": int(m_stats.group(2)) if m_stats else 0, "stdout": out_str, "stderr": proc.stderr.strip(), "error": None,
        }

    @staticmethod
    def run_container_command(
        container_name: str,
        command: Union[str, Sequence[str]],
        workdir: str = "/app",
        extra_env: Optional[Mapping[str, str]] = None,
        timeout_s: Optional[float] = None,
    ) -> subprocess.CompletedProcess[str]:
        """[TOOL-DEVEX-07] Run a non-interactive AWS-isolated command inside a target Docker container."""
        if not isinstance(container_name, str) or not _CONTAINER_NAME_RE.fullmatch(container_name):
            raise ValueError(f"[TOOL-DEVEX-07] Invalid Docker container name: {container_name!r}.")
        if not isinstance(workdir, str) or not workdir.startswith("/") or "\x00" in workdir or "\n" in workdir or "\r" in workdir:
            raise ValueError(f"[TOOL-DEVEX-07] workdir must be an absolute path inside container, got {workdir!r}.")
        if timeout_s is not None and (isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or timeout_s <= 0):
            raise ValueError(f"[TOOL-DEVEX-07] timeout_s must be > 0 when provided, got {timeout_s!r}.")
        if isinstance(command, str):
            if not command.strip():
                raise ValueError("[TOOL-DEVEX-07] Container command string must not be empty.")
            cmd_args: List[str] = ["sh", "-c", command]
        elif isinstance(command, (bytes, bytearray)) or not command or not all(isinstance(a, str) and a != "" for a in command):
            raise ValueError("[TOOL-DEVEX-07] Container command sequence must contain non-empty strings.")
        else:
            cmd_args = list(command)
        docker_cmd: List[str] = ["docker", "exec", "-i", "-w", workdir]
        for env_k, env_v in DOCKER_EXEC_BASE_ENV:
            docker_cmd.extend(["-e", f"{env_k}={env_v}"])
        if extra_env is not None:
            for raw_k, raw_v in sorted(extra_env.items()):
                if not isinstance(raw_k, str) or not _ENV_KEY_RE.fullmatch(raw_k):
                    raise ValueError(f"[TOOL-DEVEX-07] Invalid extra_env variable name: {raw_k!r}.")
                if raw_k.upper().startswith("AWS_") or raw_k in _BASE_ENV_KEYS:
                    continue
                val_str = str(raw_v)
                if "\x00" in val_str:
                    raise ValueError(f"[TOOL-DEVEX-07] Null byte forbidden in extra_env value for '{raw_k}'.")
                docker_cmd.extend(["-e", f"{raw_k}={val_str}"])
        docker_cmd.append(container_name)
        docker_cmd.extend(cmd_args)
        host_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")}
        try:
            return subprocess.run(docker_cmd, env=host_env, capture_output=True, text=True, timeout=float(timeout_s) if timeout_s is not None else None, check=False)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"[TOOL-DEVEX-07] Container command in '{container_name}' timed out after {timeout_s}s.") from exc
        except OSError as exc:
            raise RuntimeError(f"[TOOL-DEVEX-07] Failed to execute container command in '{container_name}': {exc}") from exc
