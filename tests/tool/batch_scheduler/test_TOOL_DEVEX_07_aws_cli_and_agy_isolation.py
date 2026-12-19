# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py

import io, os, sys
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest, yaml

from tests.base_test import BaseGeoETLTest
import tools.agy_run as agy_run_mod
from tools.agy_run import _emit_dual, build_isolated_agy_env, detect_latest_version, redact_aws_secrets, run_pty_session
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin
from tools.mixins.batch_scheduler.mixin_batch_kv_telemetry import AGY_BRAIN_DIR_ENV


class TestToolDevex07AwsCliAndAgyIsolation(BaseGeoETLTest):
    """[TOOL-DEVEX-07] Validates headless agy AWS env isolation, deterministic secret redaction, AGENTS.md/runbook docs & SSOT bounds."""

    def test_TOOL_DEVEX_07_aws_cli_and_agy_isolation(self, capsys: pytest.CaptureFixture[str]) -> None:
        # 1) build_isolated_agy_env: strips AWS_* (case-insensitive), pins /dev/null & IMDS off, preserves non-AWS & avoids mutation
        syn_akia = "AKIA" + "0" * 16
        syn_asia = "ASIA" + "Z" * 16
        syn_sec = "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "SYNTHETIC1"
        syn_tok = "IQoJb3JpZ2luX2Vj" + "SYNTHETICTOKEN99"
        src_env: Dict[str, str] = {
            "PATH": "/usr/local/bin:/usr/bin",
            "HOME": "/home/ubuntu",
            "AGY_CLI_HIDE_ACCOUNT_INFO": "1",
            "BATCH_SUPERVISED": "1",
            "CUSTOM_KEEP": "keep_me",
            "AWS_ACCESS_KEY_ID": syn_akia,
            "AWS_SECRET_ACCESS_KEY": syn_sec,
            "AWS_SESSION_TOKEN": syn_tok,
            "AWS_PROFILE": "geo-etl",
            "AWS_DEFAULT_REGION": "eu-central-1",
            "AWS_SHARED_CREDENTIALS_FILE": "/home/ubuntu/.aws/credentials",
            "AWS_CONFIG_FILE": "/home/ubuntu/.aws/config",
            "AWS_EC2_METADATA_DISABLED": "false",
            "aws_custom_var": "lower_leak",
        }
        src_snapshot = dict(src_env)
        iso = build_isolated_agy_env(src_env)
        assert src_env == src_snapshot
        for stripped_k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_DEFAULT_REGION", "aws_custom_var"):
            assert stripped_k not in iso
        assert iso["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null"
        assert iso["AWS_CONFIG_FILE"] == "/dev/null"
        assert iso["AWS_EC2_METADATA_DISABLED"] == "true"
        assert iso["TZ"] == "Europe/Brussels"
        for kept_k in ("PATH", "HOME", "AGY_CLI_HIDE_ACCOUNT_INFO", "BATCH_SUPERVISED", "CUSTOM_KEEP"):
            assert iso[kept_k] == src_snapshot[kept_k]

        with patch.dict(os.environ, {"AWS_ACCESS_KEY_ID": syn_akia, "AWS_PROFILE": "geo-etl", "aws_custom_var": "x", "KEEP_PARENT_VAR": "ok"}):
            iso_from_os = build_isolated_agy_env()
            assert os.environ["AWS_ACCESS_KEY_ID"] == syn_akia and os.environ["AWS_PROFILE"] == "geo-etl"
            assert "AWS_ACCESS_KEY_ID" not in iso_from_os and "AWS_PROFILE" not in iso_from_os and "aws_custom_var" not in iso_from_os
            assert iso_from_os["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null" and iso_from_os["AWS_CONFIG_FILE"] == "/dev/null"
            assert iso_from_os["AWS_EC2_METADATA_DISABLED"] == "true" and iso_from_os["KEEP_PARENT_VAR"] == "ok"

        # 2) redact_aws_secrets & _emit_dual: AKIA/ASIA + INI/shell/JSON/YAML secrets scrubbed across log_f, raw_f & stdout
        assert redact_aws_secrets("") == ""
        benign = "INFO: OGC:CRS84 export complete (2682 tiles, 0 errors)."
        assert redact_aws_secrets(benign) == benign
        multi_secret = "\n".join([
            f"key1={syn_akia} key2={syn_asia}",
            f"aws_secret_access_key = {syn_sec}",
            f'export AWS_SECRET_ACCESS_KEY="{syn_sec}"',
            f"export AWS_SESSION_TOKEN={syn_tok}",
            f'{{"aws_secret_access_key": "{syn_sec}", "aws_session_token": "{syn_tok}"}}',
            f"aws_secret_access_key: '{syn_sec}'",
            benign,
        ])
        redacted = redact_aws_secrets(multi_secret)
        for leak in (syn_akia, syn_asia, syn_sec, syn_tok):
            assert leak not in redacted
        assert redacted.count("[REDACTED_AWS_ACCESS_KEY_ID]") == 2
        assert redacted.count("[REDACTED_AWS_SECRET]") == 6
        assert benign in redacted

        capsys.readouterr()
        log_buf, raw_buf = io.StringIO(), io.StringIO()
        _emit_dual(log_buf, multi_secret + "\n", raw_buf)
        stdout_captured = capsys.readouterr().out
        for sink_out in (log_buf.getvalue(), raw_buf.getvalue(), stdout_captured):
            for leak in (syn_akia, syn_asia, syn_sec, syn_tok):
                assert leak not in sink_out
            assert "[REDACTED_AWS_ACCESS_KEY_ID]" in sink_out and "[REDACTED_AWS_SECRET]" in sink_out and benign in sink_out

        # 3) run_pty_session integration: (a) mocked Popen env isolation + (b) real local fake Python CLI PTY redaction
        sim_root = self.tmp_path / "sim_aws_iso"
        ver = detect_latest_version(Path("docs"))
        ssot_rel = "docs/ssot" if ver == "ssot" else f"docs/v{ver}"
        for sub in (ssot_rel, "docs/prompts"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / f"{ssot_rel}/prompt_initio.txt").write_text("# tpl\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "docs/prompts/inv.txt").write_text("STATIC_BODY\n- BUILD={BUILD_ID} | LOG_FILE={LOG_FILE} | DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        draft_p = sim_root / "draft_aws.md"
        draft_p.write_text("AWS isolation test draft", encoding="utf-8")
        empty_brain = self.tmp_path / "empty_brain"
        empty_brain.mkdir(parents=True, exist_ok=True)

        step_mock = sim_root / "data/batches/ISO_20261219_190000_lot99.0/01__999_mock_popen"
        step_mock.mkdir(parents=True, exist_ok=True)
        captured_envs: List[Dict[str, str]] = []
        fake_proc = MagicMock()
        fake_proc.pid = 999999
        fake_proc.poll.return_value = 0

        def _fake_popen(*_a: Any, **kw: Any) -> MagicMock:
            captured_envs.append(dict(kw["env"]))
            return fake_proc

        polluted = {"AWS_ACCESS_KEY_ID": syn_akia, "AWS_SECRET_ACCESS_KEY": syn_sec, "AWS_PROFILE": "geo-etl", "aws_custom_var": "bad", AGY_BRAIN_DIR_ENV: str(empty_brain)}
        with patch.dict(os.environ, polluted), patch.object(agy_run_mod.subprocess, "Popen", side_effect=_fake_popen), patch.object(agy_run_mod, "_read_until_prompt_ready", return_value=""), patch.object(agy_run_mod, "_capture_and_close_usage", return_value="N/A"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "sync_repo_tree"):
            run_pty_session("inv", "mock_popen", draft_file=draft_p, root_dir=sim_root, agy_cmd=["fake-agy"], idle_timeout=0.1, max_timeout=5.0, log_file=step_mock / "inv_thinking.log", raw_log_file=step_mock / "inv_raw.log", prompt_file=step_mock / "prompt_initio.txt")
            assert os.environ["AWS_ACCESS_KEY_ID"] == syn_akia and os.environ["AWS_SECRET_ACCESS_KEY"] == syn_sec and os.environ["AWS_PROFILE"] == "geo-etl"
        assert len(captured_envs) == 1
        c_env = captured_envs[0]
        assert all(k not in c_env for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE", "aws_custom_var"))
        assert c_env["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null" and c_env["AWS_CONFIG_FILE"] == "/dev/null" and c_env["AWS_EC2_METADATA_DISABLED"] == "true"

        step_pty = sim_root / "data/batches/ISO_20261219_190100_lot99.1/01__998_pty_redact"
        step_pty.mkdir(parents=True, exist_ok=True)
        fake_cli_src = (
            "import os, sys\n"
            "assert os.environ.get('AWS_SHARED_CREDENTIALS_FILE') == '/dev/null'\n"
            "assert os.environ.get('AWS_CONFIG_FILE') == '/dev/null'\n"
            "assert os.environ.get('AWS_EC2_METADATA_DISABLED') == 'true'\n"
            "assert all(k not in os.environ for k in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_PROFILE', 'aws_custom_var'))\n"
            f"k1, k2, s1, t1 = {syn_akia!r}, {syn_asia!r}, {syn_sec!r}, {syn_tok!r}\n"
            "sys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush()\n"
            "buf = ''\n"
            "while (ch := sys.stdin.read(1)):\n"
            "    if ch == '\\x1b': sys.stdout.write('\\n? for shortcuts\\n'); sys.stdout.flush(); continue\n"
            "    buf += ch\n"
            "    if ch in ('\\r', '\\n'):\n"
            "        ln, buf = buf.strip(), ''\n"
            "        if '/usage' in ln: sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 99%\\nesc Close\\n'); sys.stdout.flush()\n"
            "        elif '/exit' in ln: break\n"
            "        elif ln:\n"
            "            sys.stdout.write(f'○ Thought for 0.1s\\n- ENV_ISOLATION_OK: verified headless AWS child env\\n- Found {k1} and {k2}\\n- aws_secret_access_key={s1}\\n- aws_session_token={t1}\\n? for shortcuts\\n')\n"
            "            sys.stdout.flush()\n"
        )
        capsys.readouterr()
        with patch.dict(os.environ, polluted), patch.object(agy_run_mod, "sync_repo_tree"):
            run_pty_session("inv", "pty_redact", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", fake_cli_src], idle_timeout=0.1, max_timeout=10.0, log_file=step_pty / "inv_thinking.log", raw_log_file=step_pty / "inv_raw.log", prompt_file=step_pty / "prompt_initio.txt")
            assert os.environ["AWS_ACCESS_KEY_ID"] == syn_akia and os.environ["AWS_PROFILE"] == "geo-etl"
        pty_stdout = capsys.readouterr().out
        pty_log_txt = (step_pty / "inv_thinking.log").read_text(encoding="utf-8")
        pty_raw_txt = (step_pty / "inv_raw.log").read_text(encoding="utf-8")
        for out_txt in (pty_log_txt, pty_raw_txt, pty_stdout):
            for leak in (syn_akia, syn_asia, syn_sec, syn_tok):
                assert leak not in out_txt
            assert "ENV_ISOLATION_OK" in out_txt
            assert "[REDACTED_AWS_ACCESS_KEY_ID]" in out_txt and "[REDACTED_AWS_SECRET]" in out_txt

        # 4) Static fractal, exports, AGENTS.md, runbook & SSOT checks
        repo_root = Path(__file__).resolve().parents[3]
        agy_lines = (repo_root / "tools/agy_run.py").read_text(encoding="utf-8").splitlines()
        assert len(agy_lines) <= 250
        assert "build_isolated_agy_env" in agy_run_mod.__all__ and "redact_aws_secrets" in agy_run_mod.__all__

        agents_txt = (repo_root / "AGENTS.md").read_text(encoding="utf-8")
        assert all(tok in agents_txt for tok in ("TOOL-DEVEX-07", "/home/ubuntu/.aws/credentials", "*accessKeys*.csv", "--dryrun", '--exclude "*.txt"', "build_isolated_agy_env()", "redact_aws_secrets()", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml"))

        guide_txt = (repo_root / "docs/guides/devex_batch/agy_batch_debugging_and_recovery.md").read_text(encoding="utf-8")
        assert all(tok in guide_txt for tok in ("build_isolated_agy_env()", "redact_aws_secrets()", "raw_handle", "AGENTS.md", "[TOOL-DEVEX-07]"))

        spec_path = repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml"
        spec_txt = spec_path.read_text(encoding="utf-8")
        assert len(spec_txt.splitlines()) <= 45 and spec_path.stat().st_size <= 24_576
        spec_entry = yaml.safe_load(spec_txt)["specifications"][0]
        assert "AGENTS.md" in spec_entry["implementation"]
        assert "test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py" in spec_entry["test_binding"]
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []
