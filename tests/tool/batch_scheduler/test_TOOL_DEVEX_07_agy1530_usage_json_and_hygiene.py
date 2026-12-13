# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_agy1530_usage_json_and_hygiene.py

import ast, json, subprocess
from pathlib import Path
from typing import Any, List
from unittest.mock import MagicMock, patch
import pytest, yaml

from tests.base_test import BaseGeoETLTest
import tools.agy_run as agy_run_mod
from tools.mixins.batch_scheduler import AgyUsageHygieneMixin, DEFAULT_CONVERSATIONS_KEEP_RECENT


class TestToolDevex07Agy1530UsageJsonAndHygiene(BaseGeoETLTest):
    """[TOOL-DEVEX-07] Validates Dockerfile agy 1.5.30 pinning, docker-compose AGY_CLI_* env, AgyUsageHygieneMixin, and agy_run JSON /usage wiring."""

    def test_TOOL_DEVEX_07_agy1530_usage_json_and_hygiene(self) -> None:
        # 1) Dockerfile agy 1.5.30 SHA-512 pinning post-pip & pre-COPY
        df_txt = Path("Dockerfile").read_text(encoding="utf-8")
        assert "ARG AGY_VERSION=1.5.30" in df_txt
        assert "ARG AGY_TARBALL_URL=https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.30-6546581994995712/linux-x64/cli_linux_x64.tar.gz" in df_txt
        assert "ARG AGY_SHA512=de52a594377781005cf96e28736e15f9e198abec6c473a366ada3c96072798d37a6327c8af4e6297e9bada5f3a1419c686588d85d09ac59a38335525d99dc868" in df_txt
        assert all(tok in df_txt for tok in ("sha512sum -c", "/usr/local/bin/agy", "chmod 0755 /usr/local/bin/agy"))
        assert "antigravity.google/cli/install.sh" not in df_txt
        assert df_txt.index("RUN pip install --no-cache-dir -r requirements.txt") < df_txt.index("ARG AGY_VERSION=1.5.30") < df_txt.index("COPY . .")

        # 2) docker-compose.yml AGY_CLI_* headless hygiene env vars
        geo_env = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))["services"]["geo-etl"]["environment"]
        assert all(v in geo_env for v in ("AGY_CLI_DISABLE_LATEX=1", "AGY_CLI_HIDE_ACCOUNT_INFO=1", "AGY_CLI_DISABLE_AUTO_UPDATE=1"))

        # 3) AgyUsageHygieneMixin AST & export contract + format_usage_summary
        assert DEFAULT_CONVERSATIONS_KEEP_RECENT == 100
        mixin_path = Path("tools/mixins/batch_scheduler/mixin_agy_usage_hygiene.py")
        mixin_src = mixin_path.read_text(encoding="utf-8")
        assert len(mixin_src.splitlines()) <= 160
        tree = ast.parse(mixin_src, filename=mixin_path.as_posix())
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "AgyUsageHygieneMixin" and cls_nodes[0].bases == []
        defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(defs) == 3 and [c for fn in defs for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))] == []

        payload_147 = {
            "status": "SUCCESS",
            "command": {
                "data": {
                    "groups": [{
                        "name": "Gemini 4",
                        "buckets": [
                            {"name": "Weekly", "window": "7d", "remaining_fraction": 0.89, "reset_time": "2026-12-20T00:00:00Z"},
                            {"name": "Five Hour", "window": "5h", "remaining_fraction": 1.0, "reset_time": "1970-01-01T00:00:00Z"},
                        ],
                    }]
                }
            },
        }
        s_147 = AgyUsageHygieneMixin.format_usage_summary(payload_147)
        assert "Gemini 4 | Weekly: 89% (remaining_fraction=0.8900) | reset=2026-12-20T00:00:00Z" in s_147
        assert "Gemini 4 | Five Hour: 100% (remaining_fraction=1.0000)" in s_147
        assert "1970-01-01T00:00:00Z" not in s_147 and "Models & Quota" not in s_147

        payload_1530 = {"groups": [{"name": "Claude", "buckets": [{"name": "Weekly", "remaining_fraction": None, "reset_time": "2026-12-21T00:00:00Z"}]}]}
        s_1530 = AgyUsageHygieneMixin.format_usage_summary(payload_1530)
        assert "Claude | Weekly: N/A | reset=2026-12-21T00:00:00Z" in s_1530 and "Models & Quota" not in s_1530

        payload_resp = {"status": "SUCCESS", "response": "Models & Quota\nAccount: user@example.com (Google AI Ultra)\nEmail: leak@corp.eu\nWeekly Limit Remaining: 91%\n"}
        s_resp = AgyUsageHygieneMixin.format_usage_summary(payload_resp)
        assert s_resp == "Weekly Limit Remaining: 91%" and all(x not in s_resp for x in ("Account:", "user@example.com", "leak@corp.eu", "Models & Quota"))
        assert AgyUsageHygieneMixin.format_usage_summary({}) == "" and AgyUsageHygieneMixin.format_usage_summary("bad") == ""

        # 4) capture_usage_json (mocked subprocess.run, 0 live agy call)
        assert AgyUsageHygieneMixin.capture_usage_json("   ") is None
        seen_cmds: List[List[str]] = []
        sub_mod = "tools.mixins.batch_scheduler.mixin_agy_usage_hygiene.subprocess.run"

        def _fake_1530(cmd: List[str], **_kw: Any) -> MagicMock:
            seen_cmds.append(cmd)
            return MagicMock(returncode=0, stdout=json.dumps(payload_1530), stderr="")

        with patch(sub_mod, side_effect=_fake_1530):
            res_1530 = AgyUsageHygieneMixin.capture_usage_json("/usr/local/bin/agy", timeout_s=10.0)
        assert res_1530 is not None and "Claude | Weekly: N/A" in res_1530 and seen_cmds == [["/usr/local/bin/agy", "usage", "--output-format", "json"]]

        seen_cmds.clear()

        def _fake_fb(cmd: List[str], **_kw: Any) -> MagicMock:
            seen_cmds.append(cmd)
            return MagicMock(returncode=2, stdout="", stderr='Error: unexpected argument "usage".') if cmd[1] == "usage" else MagicMock(returncode=0, stdout=json.dumps(payload_147), stderr="")

        with patch(sub_mod, side_effect=_fake_fb):
            res_147 = AgyUsageHygieneMixin.capture_usage_json("/usr/local/bin/agy", timeout_s=10.0)
        assert res_147 is not None and "Gemini 4 | Weekly: 89%" in res_147 and len(seen_cmds) == 2 and seen_cmds[1][1:3] == ["-p", "/usage"]

        with patch(sub_mod, return_value=MagicMock(returncode=0, stdout="{invalid", stderr="")):
            assert AgyUsageHygieneMixin.capture_usage_json("/usr/local/bin/agy") is None
        with patch(sub_mod, side_effect=subprocess.TimeoutExpired("agy", 5.0)):
            assert AgyUsageHygieneMixin.capture_usage_json("/usr/local/bin/agy") is None

        # 5) run_conversations_hygiene (Fail-Fast, dry_run, nominal 1.5.30, 1.4.7 degradation, rc=1 error)
        for bad_kr in (0, -5, True):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                AgyUsageHygieneMixin.run_conversations_hygiene(keep_recent=bad_kr)  # type: ignore[arg-type]
        for bad_to in (0.0, -1.0, True, float("inf")):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                AgyUsageHygieneMixin.run_conversations_hygiene(timeout_s=bad_to)  # type: ignore[arg-type]

        with patch(sub_mod) as m_dry:
            dry = AgyUsageHygieneMixin.run_conversations_hygiene(agy_bin="/usr/local/bin/agy", compact=True, dry_run=True)
        assert m_dry.call_count == 0 and dry["status"] == "DRY_RUN" and dry["supported"] is True
        assert dry["commands"] == [["/usr/local/bin/agy", "conversations", "clean", "--keep-recent", "100"], ["/usr/local/bin/agy", "conversations", "compact", "--yes", "--delete-backups"]]

        with patch(sub_mod, return_value=MagicMock(returncode=0, stdout="cleaned 12", stderr="")) as m_ok:
            ok = AgyUsageHygieneMixin.run_conversations_hygiene(agy_bin="/usr/local/bin/agy", keep_recent=50, compact=True)
        assert m_ok.call_count == 2 and ok["status"] == "OK" and ok["supported"] is True and ok["returncode"] == 0

        with patch(sub_mod, return_value=MagicMock(returncode=2, stdout="", stderr='Error: unexpected argument "conversations".')):
            deg = AgyUsageHygieneMixin.run_conversations_hygiene(agy_bin="/usr/local/bin/agy")
        assert deg["status"] == "UNSUPPORTED_AGY_VERSION" and deg["supported"] is False and "docker compose up -d --build geo-etl" in deg["message"]

        with patch(sub_mod, return_value=MagicMock(returncode=1, stdout="", stderr="disk full")):
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*disk full"):
                AgyUsageHygieneMixin.run_conversations_hygiene(agy_bin="/usr/local/bin/agy")

        # 6) tools/agy_run.py::_capture_and_close_usage integration
        dead_proc = MagicMock(); dead_proc.poll.return_value = 0
        with patch.object(AgyUsageHygieneMixin, "capture_usage_json") as m_cap, patch.object(agy_run_mod, "_write_all") as m_wr:
            assert agy_run_mod._capture_and_close_usage(99, dead_proc, 5.0, 10.0, agy_bin="/usr/local/bin/agy") == "N/A"
        assert m_cap.call_count == 0 and m_wr.call_count == 0

        live_proc = MagicMock(); live_proc.poll.return_value = None
        with patch.object(AgyUsageHygieneMixin, "capture_usage_json", return_value="Quota Summary (JSON)\nGemini 4 | Weekly: 95%"), patch.object(agy_run_mod, "_write_all") as m_wr2:
            assert "Gemini 4 | Weekly: 95%" in agy_run_mod._capture_and_close_usage(99, live_proc, 5.0, 10.0, agy_bin="/usr/local/bin/agy")
        assert m_wr2.call_count == 0

        with patch.object(AgyUsageHygieneMixin, "capture_usage_json", return_value=None), patch.object(agy_run_mod, "_write_all") as m_wr3, patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=["Models & Quota\nWeekly 88%", ""]):
            out_fb = agy_run_mod._capture_and_close_usage(99, live_proc, 5.0, 10.0, agy_bin="/usr/local/bin/agy")
        assert out_fb == "Models & Quota\nWeekly 88%" and [c.args[1] for c in m_wr3.call_args_list] == [b"/usage\r", b"\x1b"]

        with patch.object(AgyUsageHygieneMixin, "capture_usage_json") as m_cap2, patch.object(agy_run_mod, "_write_all") as m_wr4, patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=["Models & Quota\nWeekly 77%", ""]):
            out_pty = agy_run_mod._capture_and_close_usage(99, live_proc, 5.0, 10.0, agy_bin=None)
        assert out_pty == "Models & Quota\nWeekly 77%" and m_cap2.call_count == 0 and [c.args[1] for c in m_wr4.call_args_list] == [b"/usage\r", b"\x1b"]

        # 7) SSOT & fractal ceilings
        spec_txt, meta_txt = Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml").read_text(encoding="utf-8"), Path("meta_prompt.yaml").read_text(encoding="utf-8")
        assert len(spec_txt.splitlines()) <= 45 and "make batch-agy-clean" not in spec_txt
        assert len(meta_txt.splitlines()) <= 220 and len(meta_txt.encode("utf-8")) <= 32000 and "make batch-agy-clean" not in meta_txt
        assert len(Path("tools/agy_run.py").read_text(encoding="utf-8").splitlines()) <= 212
