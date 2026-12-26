# tests/test_ORCH_AGY_01_pty_aws_and_trust_guards.py
"""[ORCH-AGY-01] Hermetic tests for AGY AWS isolation, trustedWorkspaces, PTY guards, hooks, and Docker exec."""

import io, json, os, pty, subprocess, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pytest

from tools.agy_run import (
    PTY_WORKSPACE_TRUST_MARKER, _emit_dual, _read_until_prompt_ready, _sync_target_repo_tree,
    build_isolated_agy_env, redact_aws_secrets, run_pty_session, verify_workspace_trusted,
)
from tools.mixins.batch_scheduler import AGY_DOCKER_SESSION_ENV, DOCKER_EXEC_BASE_ENV, PTY_STARTUP_STALL_MARKER, AgyDockerExecMixin, BatchPtyHealingMixin


class _DummyProc:
    """Minimal Popen-compatible stub for controlled PTY stream tests."""

    def __init__(self, pid: int = 999999, rc: Optional[int] = None) -> None: self.pid, self._rc = pid, rc
    def poll(self) -> Optional[int]: return self._rc


def _modal_phrase(kind: int = 0) -> str:
    """Build synthetic modal trigger phrases dynamically without raw contiguous literals."""
    t_tok = "tr" + "ust"
    return " ".join((t_tok, "this", "work" + "space")) if kind == 1 else (" ".join((t_tok, "the", "files", "in", "this", "folder")) if kind == 2 else " ".join(("Do", "you", t_tok)))


def _feed_pty(payload: str, rc: Optional[int] = 0, **kwargs: Any) -> str:
    """Feed payload through a fresh PTY pair into _read_until_prompt_ready."""
    m_fd, s_fd = pty.openpty()
    try:
        os.write(s_fd, payload.encode("utf-8"))
        if rc is not None: os.close(s_fd); s_fd = -1
        return _read_until_prompt_ready(m_fd, _DummyProc(rc=rc), idle_timeout=2.0, max_timeout=2.0, settle_silence=0.05, **kwargs)  # type: ignore[arg-type]
    finally:
        os.close(m_fd)
        if s_fd >= 0: os.close(s_fd)


def test_aws_env_isolation_and_secret_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """[ORCH-AGY-01] Verifies case-insensitive AWS_* stripping, zero os.environ mutation, and dual redaction."""
    fake_akia, fake_asia = "AKIA" + "0123456789ABCDEF", "ASIA" + "FEDCBA9876543210"
    fake_secret, fake_token = "SyntheticSecretValue987654321", "SyntheticSessionTokenXYZ123"
    expected_agy = {"AGY_CLI_HIDE_ACCOUNT_INFO": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "1", "AGY_CLI_DISABLE_LATEX": "1"}
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", fake_akia); monkeypatch.setenv("SAFE_SENTINEL", "keep_me")
    for k in expected_agy: monkeypatch.setenv(k, "0")
    base_env: Dict[str, str] = {"AWS_ACCESS_KEY_ID": fake_akia, "aws_secret_access_key": fake_secret, "Aws_Session_Token": fake_token, "KEEP_VAR": "preserved", **{k: "0" for k in expected_agy}}
    base_snapshot = dict(base_env)
    isolated = build_isolated_agy_env(base_env=base_env, root_dir=tmp_path)
    assert base_env == base_snapshot and os.environ["AWS_ACCESS_KEY_ID"] == fake_akia
    assert all(os.environ[k] == "0" and isolated[k] == "1" for k in expected_agy)
    assert isolated["KEEP_VAR"] == "preserved" and isolated["TZ"] == "Europe/Brussels"
    assert isolated["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null" and isolated["AWS_CONFIG_FILE"] == "/dev/null"
    assert isolated["AWS_EC2_METADATA_DISABLED"] == "true" and isolated["PYTHONPATH"] == str(tmp_path.resolve())
    assert {k for k in isolated if k.upper().startswith("AWS_")} == {"AWS_SHARED_CREDENTIALS_FILE", "AWS_CONFIG_FILE", "AWS_EC2_METADATA_DISABLED"}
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
    """[ORCH-AGY-01] Verifies trustedWorkspaces pre-flight checks and Fail-Fast before pty.openpty in run_pty_session."""
    ws, other, settings = tmp_path / "workspace", tmp_path / "other", tmp_path / "settings.json"
    ws.mkdir(); other.mkdir()
    for content in (None, "{not-valid-json", json.dumps({"trustedWorkspaces": "not_a_list"}), json.dumps({"trustedWorkspaces": [other.as_posix()]})):
        if content is not None: settings.write_text(content, encoding="utf-8")
        with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[TRUSTED_WORKSPACE_MISSING\]"):
            verify_workspace_trusted(ws, settings_path=settings)

    # Deterministic pre-flight in run_pty_session(..., agy_cmd=None) rejects unlisted workspace BEFORE pty.openpty()
    (ws / "docs/ssot").mkdir(parents=True)
    (ws / "docs/ssot/prompt_initio.txt").write_text("template", encoding="utf-8")
    step_dir = tmp_path / "batch_step"; step_dir.mkdir()
    prompt_p, log_p, raw_p = step_dir / "prompt_initio.txt", step_dir / "run_thinking.log", step_dir / "run_raw.log"
    prompt_p.write_text("custom mission brief", encoding="utf-8")
    monkeypatch.setenv("AGY_SETTINGS_FILE", settings.as_posix())
    openpty_calls: List[int] = []

    def _forbid_openpty() -> Tuple[int, int]:
        openpty_calls.append(1)
        raise AssertionError("pty.openpty must not be invoked before verify_workspace_trusted")

    monkeypatch.setattr(pty, "openpty", _forbid_openpty)
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[TRUSTED_WORKSPACE_MISSING\]"):
        run_pty_session("run", "preflight_test", root_dir=ws, agy_cmd=None, idle_timeout=1.0, max_timeout=5.0, prompt_file=prompt_p, log_file=log_p, raw_log_file=raw_p)
    assert openpty_calls == []
    settings.write_text(json.dumps({"trustedWorkspaces": [ws.as_posix()]}), encoding="utf-8")
    assert verify_workspace_trusted(ws, settings_path=settings) == ws.resolve() and verify_workspace_trusted(ws / ".") == ws.resolve()


def test_pty_trust_guard_redaction_and_self_healing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies boot Fail-Fast, post-boot/echo/usage immunity, raw secret redaction, and stall retries."""
    m0, m1, m2 = _modal_phrase(0), _modal_phrase(1), _modal_phrase(2)
    # (a) Boot Fail-Fast preserved on real modal (including modal choice line)
    assert BatchPtyHealingMixin.has_useful_pty_activity(f"{m0} the files in this folder?\n1. Yes, proceed\n") is False
    assert BatchPtyHealingMixin.has_useful_pty_activity("Thought for 1s: checking files") is True
    assert BatchPtyHealingMixin.sanitize_pty_prompt_payload("/help") == " /help"
    assert BatchPtyHealingMixin.sanitize_pty_prompt_payload("\n/usage") == " /usage"
    assert BatchPtyHealingMixin.sanitize_pty_prompt_payload("normal prompt") == "normal prompt"
    m_fd, s_fd = pty.openpty()
    try:
        with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[PTY_WORKSPACE_TRUST_PROMPT\]"):
            BatchPtyHealingMixin.attempt_pty_tui_unstall(m_fd, f"{m1}?", elapsed_s=20.0, fired_steps=set())
    finally:
        os.close(m_fd); os.close(s_fd)
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*\[PTY_WORKSPACE_TRUST_PROMPT\]"):
        _feed_pty(f"Please confirm: {m0} this workspace?\n", rc=None, raw_handle=io.StringIO())
    assert PTY_WORKSPACE_TRUST_MARKER == "[PTY_WORKSPACE_TRUST_PROMPT]"

    # (b) Zero false positives post-boot: prompt_norm echo, model activity, git diff, pytest output, and /usage
    echo_line = f"Audit guard phrase: {m0} / {m1} / {m2} cleanly"
    prompt_norm = f"Mission brief {echo_line} end"
    prefixed_echo = f"> {echo_line}\n❯ {echo_line}\n│ {echo_line}\n"
    diff_and_pytest = f"Thought for 1s: auditing\n+  sample = '{m0}'\nFAILED test_guard - {m1} / {m2}\n"
    assert BatchPtyHealingMixin.has_useful_pty_activity(prefixed_echo, prompt_norm=prompt_norm) is False
    assert BatchPtyHealingMixin.has_useful_pty_activity(prefixed_echo + diff_and_pytest, prompt_norm=prompt_norm) is True
    m_fd, s_fd = pty.openpty()
    try:
        assert BatchPtyHealingMixin.attempt_pty_tui_unstall(m_fd, prefixed_echo, elapsed_s=1.0, fired_steps=set(), prompt_norm=prompt_norm) is False
        assert BatchPtyHealingMixin.attempt_pty_tui_unstall(m_fd, prefixed_echo + diff_and_pytest, elapsed_s=20.0, fired_steps=set(), prompt_norm=prompt_norm) is False
    finally:
        os.close(m_fd); os.close(s_fd)
    turn_out = _feed_pty(prefixed_echo + diff_and_pytest, raw_handle=io.StringIO(), wait_model_turn=True, startup_watchdog=True, prompt_norm=prompt_norm)
    assert "Thought for 1s: auditing" in turn_out and m1 in turn_out
    assert m0 in _feed_pty(f"Models & Quota\nNote: {m0}\n", raw_handle=io.StringIO(), wait_usage_quota=True)
    assert m2 in _feed_pty(f"Closing quota: {m2}\n", raw_handle=io.StringIO(), wait_full_silence=True)

    # Raw secret redaction and run_phase_with_self_healing stall retry budget
    raw_secret_buf, fake_key, fake_sec = io.StringIO(), "AKIA" + "ABCDEF0123456789", "TopSecretPtyVal42"
    _feed_pty(f"leak {fake_key} aws_secret_access_key={fake_sec}\n", raw_handle=raw_secret_buf)
    raw_logged = raw_secret_buf.getvalue()
    assert fake_key not in raw_logged and fake_sec not in raw_logged
    assert "[REDACTED_AWS_ACCESS_KEY_ID]" in raw_logged and "[REDACTED_AWS_SECRET]" in raw_logged

    now_clock = [100.0]; monkeypatch.setattr(time, "monotonic", lambda: now_clock[0])
    seen_rem: List[float] = []
    log_p, raw_p = tmp_path / "run_thinking.log", tmp_path / "run_raw.log"
    log_p.write_text("", encoding="utf-8"); raw_p.write_text("startup stall output", encoding="utf-8")

    def _attempt(attempt: int, _max_att: int, rem_max: float) -> str:
        seen_rem.append(rem_max); now_clock[0] += 10.0
        if attempt == 1: raise TimeoutError(f"[ORCH-AGY-01] {PTY_STARTUP_STALL_MARKER} stalled")
        return "recovered"

    result = BatchPtyHealingMixin.run_phase_with_self_healing(_attempt, max_timeout=60.0, max_startup_retries=3, log_path=log_p, raw_log_path=raw_p, start_wall=100.0)
    assert result == "recovered" and seen_rem == [60.0, 50.0] and (tmp_path / "run_raw.aborted_attempt1.log").is_file()


def test_sync_target_repo_tree_hooks_and_docker_exec_cmd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies declarative _sync_target_repo_tree hooks and AWS-isolated build_docker_exec_agy_cmd."""
    subproc_calls: List[Dict[str, Any]] = []

    def _fake_run(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        subproc_calls.append({"cmd": cmd, "kwargs": kwargs})
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "9999888877776666")
    _sync_target_repo_tree(tmp_path, tree_cmd="")
    assert subproc_calls == []
    _sync_target_repo_tree(tmp_path, tree_cmd="echo ok")
    assert len(subproc_calls) == 1
    call_env = subproc_calls[0]["kwargs"]["env"]
    assert "AWS_ACCESS_KEY_ID" not in call_env and call_env["AWS_EC2_METADATA_DISABLED"] == "true" and call_env["PYTHONPATH"] == str(tmp_path.resolve())

    def _fail_run(cmd: List[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="tree boom")

    monkeypatch.setattr(subprocess, "run", _fail_run)
    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\].*rc=2"): _sync_target_repo_tree(tmp_path, tree_cmd="make tree")

    docker_calls: List[Dict[str, Any]] = []

    def _fake_container(container_name: str, command: Any, workdir: str = "/app", extra_env: Any = None, timeout_s: Optional[float] = None) -> subprocess.CompletedProcess[str]:
        docker_calls.append({"container": container_name, "command": command, "workdir": workdir, "timeout_s": timeout_s})
        return subprocess.CompletedProcess(["docker"], 0, stdout="done", stderr="")

    monkeypatch.setattr(AgyDockerExecMixin, "run_container_command", staticmethod(_fake_container))
    _sync_target_repo_tree(tmp_path, tree_cmd="make tree", docker_container="isfyou-builder")
    assert docker_calls == [{"container": "isfyou-builder", "command": "make tree", "workdir": "/app", "timeout_s": 120.0}]

    cmd, token = AgyDockerExecMixin.build_docker_exec_agy_cmd(
        "isfyou-builder", ["agy", "--dangerously-skip-permissions"], workdir="/app", interactive_tty=True,
        extra_env={"AWS_SECRET_ACCESS_KEY": "must_be_dropped", "aws_profile": "must_be_dropped", "CUSTOM_FLAG": "1"}, session_token="sess_01234567",
    )
    assert token == "sess_01234567" and cmd[:5] == ["docker", "exec", "-it", "-w", "/app"]
    for base_k, base_v in DOCKER_EXEC_BASE_ENV: assert f"{base_k}={base_v}" in cmd
    assert f"{AGY_DOCKER_SESSION_ENV}=sess_01234567" in cmd and "CUSTOM_FLAG=1" in cmd
    assert not any("must_be_dropped" in item for item in cmd) and cmd[-3:] == ["isfyou-builder", "agy", "--dangerously-skip-permissions"]


def test_docker_exec_host_env_and_extra_env_aws_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-AGY-01] Verifies build_isolated_agy_env() pinning across assert, cleanup, and run_container_command."""
    expected_aws = {"AWS_SHARED_CREDENTIALS_FILE": "/dev/null", "AWS_CONFIG_FILE": "/dev/null", "AWS_EC2_METADATA_DISABLED": "true"}
    expected_agy = {"AGY_CLI_HIDE_ACCOUNT_INFO": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "1", "AGY_CLI_DISABLE_LATEX": "1"}
    for k, v in (("AWS_ACCESS_KEY_ID", "AKIA" + "4444555566667777"), ("aws_secret_access_key", "DropSec"), ("Aws_Session_Token", "DropTok"), *((ak, "0") for ak in expected_agy)):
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
    res = AgyDockerExecMixin.run_container_command("isfyou-builder", "echo ok", extra_env={"AWS_SECRET_ACCESS_KEY": "drop1", "aws_profile": "drop2", "AWS_CONFIG_FILE": "/bad", "APP_ENV": "prod"})
    assert res.returncode == 0 and len(calls) == 3
    for call in calls:
        assert {k: v for k, v in call["env"].items() if k.upper().startswith("AWS_")} == expected_aws
        assert {k: call["env"].get(k) for k in expected_agy} == expected_agy
    run_cmd = calls[2]["cmd"]
    for base_k, base_v in DOCKER_EXEC_BASE_ENV: assert f"{base_k}={base_v}" in run_cmd
    assert "APP_ENV=prod" in run_cmd and not any(tok in item for item in run_cmd for tok in ("drop1", "drop2", "/bad"))
