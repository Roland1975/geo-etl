# tests/test_ORCH_AGY_01_pty_aws_and_trust_guards.py
"""[ORCH-AGY-01] Hermetic tests for AGY AWS isolation, trustedWorkspaces, PTY guards, hooks, and Docker exec."""

import io, json, os, pty, subprocess, time
from pathlib import Path
from typing import Any, Dict, List, Optional
import pytest

from tools.agy_run import PTY_WORKSPACE_TRUST_MARKER, _emit_dual, _read_until_prompt_ready, _sync_target_repo_tree, build_isolated_agy_env, redact_aws_secrets, verify_workspace_trusted
from tools.mixins.batch_scheduler import AGY_DOCKER_SESSION_ENV, DOCKER_EXEC_BASE_ENV, PTY_STARTUP_STALL_MARKER, AgyDockerExecMixin, BatchPtyHealingMixin


class _DummyProc:
    """Minimal Popen-compatible stub for controlled PTY stream tests."""

    def __init__(self, pid: int = 999999, rc: Optional[int] = None) -> None:
        self.pid, self._rc = pid, rc

    def poll(self) -> Optional[int]:
        return self._rc


def test_aws_env_isolation_and_secret_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """[ORCH-AGY-01] Verifies case-insensitive AWS_* stripping, zero os.environ mutation, and dual redaction."""
    fake_akia, fake_asia = "AKIA" + "0123456789ABCDEF", "ASIA" + "FEDCBA9876543210"
    fake_secret, fake_token = "SyntheticSecretValue987654321", "SyntheticSessionTokenXYZ123"
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", fake_akia)
    monkeypatch.setenv("SAFE_SENTINEL", "keep_me")
    base_env: Dict[str, str] = {
        "AWS_ACCESS_KEY_ID": fake_akia, "aws_secret_access_key": fake_secret,
        "Aws_Session_Token": fake_token, "KEEP_VAR": "preserved",
    }
    base_snapshot = dict(base_env)
    isolated = build_isolated_agy_env(base_env=base_env, root_dir=tmp_path)
    assert base_env == base_snapshot and os.environ["AWS_ACCESS_KEY_ID"] == fake_akia
    assert isolated["KEEP_VAR"] == "preserved" and isolated["TZ"] == "Europe/Brussels"
    assert isolated["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null" and isolated["AWS_CONFIG_FILE"] == "/dev/null"
    assert isolated["AWS_EC2_METADATA_DISABLED"] == "true" and isolated["PYTHONPATH"] == str(tmp_path.resolve())
    assert {k for k in isolated if k.upper().startswith("AWS_")} == {
        "AWS_SHARED_CREDENTIALS_FILE", "AWS_CONFIG_FILE", "AWS_EC2_METADATA_DISABLED",
    }
    sample = f"k1={fake_akia} k2={fake_asia} aws_secret_access_key={fake_secret} aws_session_token: '{fake_token}'"
    redacted = redact_aws_secrets(sample)
    assert all(tok not in redacted for tok in (fake_akia, fake_asia, fake_secret, fake_token))
    assert redacted.count("[REDACTED_AWS_ACCESS_KEY_ID]") == 2 and redacted.count("[REDACTED_AWS_SECRET]") == 2
    log_buf, raw_buf = io.StringIO(), io.StringIO()
    _emit_dual(log_buf, sample + "\n", raw_f=raw_buf)
    for stream_txt in (log_buf.getvalue(), raw_buf.getvalue(), capsys.readouterr().out):
        assert all(tok not in stream_txt for tok in (fake_akia, fake_asia, fake_secret, fake_token))
        assert "[REDACTED_AWS_ACCESS_KEY_ID]" in stream_txt and "[REDACTED_AWS_SECRET]" in stream_txt


def test_verify_workspace_trusted_preflight_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies trustedWorkspaces acceptance and Fail-Fast rejections via explicit path and env var."""
    ws, settings = tmp_path / "workspace", tmp_path / "settings.json"
    ws.mkdir()

    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[TRUSTED_WORKSPACE_MISSING\]"):
        verify_workspace_trusted(ws, settings_path=settings)

    settings.write_text("{not-valid-json", encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[TRUSTED_WORKSPACE_MISSING\]"):
        verify_workspace_trusted(ws, settings_path=settings)

    settings.write_text(json.dumps({"trustedWorkspaces": "not_a_list"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[TRUSTED_WORKSPACE_MISSING\]"):
        verify_workspace_trusted(ws, settings_path=settings)

    other = tmp_path / "other"
    other.mkdir()
    settings.write_text(json.dumps({"trustedWorkspaces": [other.as_posix()]}), encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[TRUSTED_WORKSPACE_MISSING\]"):
        verify_workspace_trusted(ws, settings_path=settings)

    settings.write_text(json.dumps({"trustedWorkspaces": [ws.as_posix()]}), encoding="utf-8")
    assert verify_workspace_trusted(ws, settings_path=settings) == ws.resolve()

    monkeypatch.setenv("AGY_SETTINGS_FILE", settings.as_posix())
    assert verify_workspace_trusted(ws / ".") == ws.resolve()


def test_pty_trust_guard_redaction_and_self_healing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies PTY trust modal rejection, raw secret redaction, payload sanitization, and stall retries."""
    assert BatchPtyHealingMixin.has_useful_pty_activity("Do you trust the files in this folder?") is False
    assert BatchPtyHealingMixin.has_useful_pty_activity("Thought for 1s: checking files") is True
    assert BatchPtyHealingMixin.sanitize_pty_prompt_payload("/help") == " /help"
    assert BatchPtyHealingMixin.sanitize_pty_prompt_payload("\n/usage") == " /usage"
    assert BatchPtyHealingMixin.sanitize_pty_prompt_payload("normal prompt") == "normal prompt"

    m_fd, s_fd = pty.openpty()
    try:
        with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[PTY_WORKSPACE_TRUST_PROMPT\]"):
            BatchPtyHealingMixin.attempt_pty_tui_unstall(
                m_fd, "Do you trust this workspace?", elapsed_s=20.0, fired_steps=set()
            )
    finally:
        os.close(m_fd)
        os.close(s_fd)

    # _read_until_prompt_ready raises on trust modal and redacts secrets in raw_handle
    m_fd, s_fd = pty.openpty()
    try:
        os.write(s_fd, b"Please confirm: Do you trust this workspace?\n")
        with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[PTY_WORKSPACE_TRUST_PROMPT\]"):
            _read_until_prompt_ready(m_fd, _DummyProc(), idle_timeout=2.0, max_timeout=2.0, raw_handle=io.StringIO(), settle_silence=0.1)  # type: ignore[arg-type]
        assert PTY_WORKSPACE_TRUST_MARKER == "[PTY_WORKSPACE_TRUST_PROMPT]"
    finally:
        os.close(m_fd); os.close(s_fd)

    m_fd, s_fd = pty.openpty()
    raw_secret_buf, fake_key, fake_sec = io.StringIO(), "AKIA" + "ABCDEF0123456789", "TopSecretPtyVal42"
    try:
        os.write(s_fd, f"leak {fake_key} aws_secret_access_key={fake_sec}\n".encode("utf-8"))
        os.close(s_fd); s_fd = -1
        _read_until_prompt_ready(m_fd, _DummyProc(rc=0), idle_timeout=2.0, max_timeout=2.0, raw_handle=raw_secret_buf, settle_silence=0.05)  # type: ignore[arg-type]
        raw_logged = raw_secret_buf.getvalue()
        assert fake_key not in raw_logged and fake_sec not in raw_logged
        assert "[REDACTED_AWS_ACCESS_KEY_ID]" in raw_logged and "[REDACTED_AWS_SECRET]" in raw_logged
    finally:
        os.close(m_fd)
        if s_fd >= 0:
            os.close(s_fd)

    # run_phase_with_self_healing retries on PTY_STARTUP_STALL_MARKER without resetting global budget
    now_clock = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now_clock[0])
    seen_rem: List[float] = []
    log_p, raw_p = tmp_path / "run_thinking.log", tmp_path / "run_raw.log"
    log_p.write_text("", encoding="utf-8"); raw_p.write_text("startup stall output", encoding="utf-8")

    def _attempt(attempt: int, _max_att: int, rem_max: float) -> str:
        seen_rem.append(rem_max); now_clock[0] += 10.0
        if attempt == 1:
            raise TimeoutError(f"[ORCH-AGY-01] {PTY_STARTUP_STALL_MARKER} stalled")
        return "recovered"

    result = BatchPtyHealingMixin.run_phase_with_self_healing(
        _attempt, max_timeout=60.0, max_startup_retries=3, log_path=log_p, raw_log_path=raw_p, start_wall=100.0
    )
    assert result == "recovered" and seen_rem == [60.0, 50.0] and (tmp_path / "run_raw.aborted_attempt1.log").is_file()


def test_sync_target_repo_tree_hooks_and_docker_exec_cmd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies declarative _sync_target_repo_tree hooks and AWS-isolated build_docker_exec_agy_cmd."""
    subproc_calls: List[Dict[str, Any]] = []

    def _fake_run(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        subproc_calls.append({"cmd": cmd, "kwargs": kwargs})
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "9999888877776666")

    # Empty string disables hook completely
    _sync_target_repo_tree(tmp_path, tree_cmd="")
    assert subproc_calls == []

    # Host subprocess uses isolated AWS env
    _sync_target_repo_tree(tmp_path, tree_cmd="echo ok")
    assert len(subproc_calls) == 1
    call_env = subproc_calls[0]["kwargs"]["env"]
    assert "AWS_ACCESS_KEY_ID" not in call_env
    assert call_env["AWS_EC2_METADATA_DISABLED"] == "true"
    assert call_env["PYTHONPATH"] == str(tmp_path.resolve())

    # Non-zero exit raises tagged RuntimeError
    def _fail_run(cmd: List[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="tree boom")

    monkeypatch.setattr(subprocess, "run", _fail_run)
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*rc=2"):
        _sync_target_repo_tree(tmp_path, tree_cmd="make tree")

    # Docker container branch routes through AgyDockerExecMixin.run_container_command
    docker_calls: List[Dict[str, Any]] = []

    def _fake_container(container_name: str, command: Any, workdir: str = "/app", extra_env: Any = None, timeout_s: Optional[float] = None) -> subprocess.CompletedProcess[str]:
        docker_calls.append({"container": container_name, "command": command, "workdir": workdir, "timeout_s": timeout_s})
        return subprocess.CompletedProcess(["docker"], 0, stdout="done", stderr="")

    monkeypatch.setattr(AgyDockerExecMixin, "run_container_command", staticmethod(_fake_container))
    _sync_target_repo_tree(tmp_path, tree_cmd="make tree", docker_container="isfyou-builder")
    assert docker_calls == [{"container": "isfyou-builder", "command": "make tree", "workdir": "/app", "timeout_s": 120.0}]

    # build_docker_exec_agy_cmd strips AWS_* from extra_env and injects base env + session token
    cmd, token = AgyDockerExecMixin.build_docker_exec_agy_cmd(
        "isfyou-builder", ["agy", "--dangerously-skip-permissions"], workdir="/app", interactive_tty=True,
        extra_env={"AWS_SECRET_ACCESS_KEY": "must_be_dropped", "aws_profile": "must_be_dropped", "CUSTOM_FLAG": "1"}, session_token="sess_01234567",
    )
    assert token == "sess_01234567" and cmd[:5] == ["docker", "exec", "-it", "-w", "/app"]
    for base_k, base_v in DOCKER_EXEC_BASE_ENV:
        assert f"{base_k}={base_v}" in cmd
    assert f"{AGY_DOCKER_SESSION_ENV}=sess_01234567" in cmd and "CUSTOM_FLAG=1" in cmd
    assert not any("must_be_dropped" in item for item in cmd) and cmd[-3:] == ["isfyou-builder", "agy", "--dangerously-skip-permissions"]


def test_docker_exec_host_env_and_extra_env_aws_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies build_isolated_agy_env() pinning across assert, cleanup, and run_container_command."""
    expected_aws = {"AWS_SHARED_CREDENTIALS_FILE": "/dev/null", "AWS_CONFIG_FILE": "/dev/null", "AWS_EC2_METADATA_DISABLED": "true"}
    for k, v in (("AWS_ACCESS_KEY_ID", "AKIA" + "4444555566667777"), ("aws_secret_access_key", "DropSec"), ("Aws_Session_Token", "DropTok")):
        monkeypatch.setenv(k, v)
    calls: List[Dict[str, Any]] = []

    def _stub_run(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append({"cmd": cmd, "env": kwargs["env"]})
        out = "true\n" if cmd[:2] == ["docker", "inspect"] else ("MATCHED=1 KILLED=0\n" if "AGY_DOCKER_SESSION_ID" in " ".join(cmd) else "ok\n")
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", _stub_run)
    assert AgyDockerExecMixin.assert_container_running("isfyou-builder") == "isfyou-builder"
    cln = AgyDockerExecMixin.cleanup_container_agy_process("isfyou-builder", "sess_01234567")
    assert cln["ok"] is True and cln["matched_pids"] == 1
    res = AgyDockerExecMixin.run_container_command(
        "isfyou-builder", "echo ok",
        extra_env={"AWS_SECRET_ACCESS_KEY": "drop1", "aws_profile": "drop2", "AWS_CONFIG_FILE": "/bad", "APP_ENV": "prod"},
    )
    assert res.returncode == 0 and len(calls) == 3
    for call in calls:
        assert {k: v for k, v in call["env"].items() if k.upper().startswith("AWS_")} == expected_aws
    run_cmd = calls[2]["cmd"]
    for base_k, base_v in DOCKER_EXEC_BASE_ENV:
        assert f"{base_k}={base_v}" in run_cmd
    assert "APP_ENV=prod" in run_cmd and not any(tok in item for item in run_cmd for tok in ("drop1", "drop2", "/bad"))
