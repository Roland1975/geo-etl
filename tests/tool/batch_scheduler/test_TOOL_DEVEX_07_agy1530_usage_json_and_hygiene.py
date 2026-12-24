# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_agy1530_usage_json_and_hygiene.py

import ast, json, os, subprocess, sys
from pathlib import Path
from typing import Any, List
from unittest.mock import MagicMock, patch
import pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import LEAKED_MAKE_ENV_KEYS, _isolated_batch_env
import tools.agy_run as agy_run_mod
from tools.batch_scheduler import BatchSchedulerTool, main as batch_main
from tools.make_help import MakeHelpTool
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin
from tools.mixins.batch_scheduler import AgyUsageHygieneMixin, DEFAULT_CONVERSATIONS_KEEP_RECENT
from tools.mixins.batch_scheduler.mixin_batch_worker import _STRIP_MAKE_ENV_KEYS
from tools.mixins.export_codebase.mixin_pattern_matcher import EXCLUDED_FILES


class TestToolDevex07Agy1530UsageJsonAndHygiene(BaseGeoETLTest):
    """[TOOL-DEVEX-07] Validates Dockerfile agy 1.5.30 pinning, docker-compose AGY_CLI_* env, AgyUsageHygieneMixin, agy-clean CLI & batch-agy-clean target."""

    def test_TOOL_DEVEX_07_agy1530_usage_json_and_hygiene(self, capsys: pytest.CaptureFixture[str]) -> None:
        # 1) Dockerfile miniforge3 pin, libstdcxx-ng, ubuntu user, changeps1=false & agy 1.5.30 SHA-512 post-pip
        df_txt = Path("Dockerfile").read_text(encoding="utf-8")
        assert "FROM condaforge/miniforge3:24.11.3-0" in df_txt and "mamba update" not in df_txt
        assert all(tok in df_txt for tok in ("libstdcxx-ng", "/etc/ld.so.conf.d/conda.conf", "ldconfig", "useradd -m -u 1000 -g 1000", "RUN conda config --system --set changeps1 false"))
        assert df_txt.index('RUN echo "conda activate base" >> /etc/bash.bashrc') < df_txt.index("RUN conda config --system --set changeps1 false") < df_txt.index("COPY . .")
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
        assert len(mixin_src.splitlines()) <= 250
        tree = ast.parse(mixin_src, filename=mixin_path.as_posix())
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "AgyUsageHygieneMixin" and cls_nodes[0].bases == []
        defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(defs) == 4 and [c for fn in defs for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))] == []

        payload_147 = {"status": "SUCCESS", "command": {"data": {"groups": [{"name": "Gemini 4", "buckets": [{"name": "Weekly", "window": "7d", "remaining_fraction": 0.89, "reset_time": "2026-12-20T00:00:00Z"}, {"name": "Five Hour", "window": "5h", "remaining_fraction": 1.0, "reset_time": "1970-01-01T00:00:00Z"}]}]}}}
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
        mono_mod = "tools.mixins.batch_scheduler.mixin_agy_usage_hygiene.time.monotonic"
        seen_tos: List[float] = []
        def _fake_to(cmd: List[str], **kw: Any) -> MagicMock:
            seen_tos.append(float(kw["timeout"]))
            return MagicMock(returncode=2, stdout="", stderr="err") if cmd[1] == "usage" else MagicMock(returncode=0, stdout=json.dumps(payload_147), stderr="")
        with patch(mono_mod, side_effect=[100.0, 100.0, 104.0]), patch(sub_mod, side_effect=_fake_to):
            res_dl = AgyUsageHygieneMixin.capture_usage_json("/usr/local/bin/agy", timeout_s=10.0)
        assert res_dl is not None and "Gemini 4 | Weekly: 89%" in res_dl and seen_tos == [pytest.approx(10.0), pytest.approx(6.0)]
        with patch(mono_mod, side_effect=[200.0, 200.0, 209.7]), patch(sub_mod, return_value=MagicMock(returncode=2, stdout="", stderr="slow")) as m_exh:
            assert AgyUsageHygieneMixin.capture_usage_json("/usr/local/bin/agy", timeout_s=10.0) is None
        assert m_exh.call_count == 1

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
        assert dry["commands"] == [["/usr/local/bin/agy", "conversations", "clean", "--keep-recent", "100", "--dry-run"], ["/usr/local/bin/agy", "conversations", "compact", "--dry-run"]]
        assert all("--yes" not in c and "--delete-backups" not in c for c in dry["commands"])

        with patch(sub_mod, return_value=MagicMock(returncode=0, stdout="cleaned 12", stderr="")) as m_ok:
            ok = AgyUsageHygieneMixin.run_conversations_hygiene(agy_bin="/usr/local/bin/agy", keep_recent=50, compact=True)
        assert m_ok.call_count == 2 and ok["status"] == "OK" and ok["supported"] is True and ok["returncode"] == 0
        assert m_ok.call_args_list[0].args[0] == ["/usr/local/bin/agy", "conversations", "clean", "--keep-recent", "50", "--yes"] and m_ok.call_args_list[1].args[0] == ["/usr/local/bin/agy", "conversations", "compact", "--yes", "--delete-backups"]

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

        # 7) BatchSchedulerTool MRO, CLI 'agy-clean', make -n batch-agy-clean, make_help --check & Make env stripping
        repo_root = Path(__file__).resolve().parents[3]
        assert issubclass(BatchSchedulerTool, AgyUsageHygieneMixin)
        assert len((repo_root / "tools/batch_scheduler.py").read_text(encoding="utf-8").splitlines()) <= 210
        resolve_bin_mod = "tools.mixins.batch_scheduler.mixin_agy_usage_hygiene.AgySettingsMixin._resolve_agy_binary"
        with patch(resolve_bin_mod, return_value="/usr/local/bin/agy"):
            with patch(sub_mod, return_value=MagicMock(returncode=0, stdout="cleaned 3", stderr="")) as m_cli_ok:
                assert batch_main(["agy-clean"]) == 0
            out_def = capsys.readouterr().out
            assert m_cli_ok.call_count == 1 and m_cli_ok.call_args.args[0] == ["/usr/local/bin/agy", "conversations", "clean", "--keep-recent", "100", "--yes"]
            assert "[AGY-CLEAN] status=OK | keep_recent=100 | compact=False | dry_run=False" in out_def and "cleaned 3" in out_def

            with patch(sub_mod) as m_cli_dry:
                assert batch_main(["agy-clean", "--keep-recent", "50", "--compact", "--dry-run"]) == 0
            out_dry = capsys.readouterr().out
            assert m_cli_dry.call_count == 0 and "[AGY-CLEAN] status=DRY_RUN | keep_recent=50 | compact=True | dry_run=True" in out_dry
            assert "conversations clean --keep-recent 50 --dry-run" in out_dry and "conversations compact --dry-run" in out_dry and "--yes" not in out_dry and "--delete-backups" not in out_dry

            with patch(sub_mod, return_value=MagicMock(returncode=2, stdout="", stderr='Error: unexpected argument "conversations".')):
                assert batch_main(["agy-clean"]) == 0
            out_unsup = capsys.readouterr().out
            assert "[AGY-CLEAN] status=UNSUPPORTED_AGY_VERSION" in out_unsup and "docker compose up -d --build geo-etl" in out_unsup

            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                batch_main(["agy-clean", "--keep-recent", "0"])

        sim_root = self.tmp_path / "agy_clean_make"
        sim_root.mkdir(parents=True, exist_ok=True)
        iso_env = _isolated_batch_env(sim_root)
        agy_flags = ("--keep-recent", "--compact", "--dry-run", "--prune-orphan-brains", "--min-age-hours")
        mk_def = subprocess.run(["make", "-n", "batch-agy-clean"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert "tools/batch_scheduler.py agy-clean" in mk_def.stdout and all(f not in mk_def.stdout for f in agy_flags)
        mk_all = subprocess.run(["make", "-n", "batch-agy-clean", "keep_recent=50", "compact=1", "dry_run=1", "prune_orphans=1", "min_age_hours=24"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert all(tok in mk_all.stdout for tok in ('--keep-recent "50"', "--compact", "--dry-run", "--prune-orphan-brains", '--min-age-hours "24"'))
        mk_zero = subprocess.run(["make", "-n", "batch-agy-clean", "compact=0", "dry_run=0", "prune_orphans=0"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert all(f not in mk_zero.stdout for f in ("--compact", "--dry-run", "--prune-orphan-brains"))
        iso_polluted = _isolated_batch_env(sim_root)
        iso_polluted.update({"keep_recent": "7", "compact": "1", "dry_run": "1", "prune_orphans": "1", "min_age_hours": "12"})
        mk_env = subprocess.run(["make", "-n", "batch-agy-clean"], cwd=str(repo_root), env=iso_polluted, capture_output=True, text=True, check=True)
        assert all(f not in mk_env.stdout for f in agy_flags)

        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        help_chk = subprocess.run([sys.executable, "tools/make_help.py", "--check"], cwd=str(repo_root), env=no_pypath, capture_output=True, text=True)
        assert help_chk.returncode == 0 and "make batch-agy-clean" in MakeHelpTool(root_dir=repo_root).render_help(show_examples=True)
        assert all(k in _STRIP_MAKE_ENV_KEYS for k in ("keep_recent", "compact", "dry_run")) and all(k in LEAKED_MAKE_ENV_KEYS for k in ("keep_recent", "compact", "dry_run", "prune_orphans", "min_age_hours"))
        stripped = _isolated_batch_env(sim_root, base_env={"PATH": os.environ.get("PATH", ""), "keep_recent": "5", "compact": "1", "dry_run": "1", "prune_orphans": "1", "min_age_hours": "24"})
        assert all(k not in stripped for k in ("keep_recent", "compact", "dry_run", "prune_orphans", "min_age_hours"))

        # 8) inspect_brain_store_hygiene conversations_db scope (orphan brain dirs + .db-shm/.db-wal exclusion) & SSOT/fractal ceilings
        h_brain, h_conv = self.tmp_path / "agy_hygiene_store/brain", self.tmp_path / "agy_hygiene_store/conversations"; h_conv.mkdir(parents=True, exist_ok=True)
        for i in range(300): (h_brain / f"b-{i:03d}").mkdir(parents=True, exist_ok=True)
        for name in [*(f"c-{i:03d}.db" for i in range(50)), "c-000.db-shm", "c-000.db-wal", "extra.txt"]: (h_conv / name).write_bytes(b"")
        r_ok = AgyUsageHygieneMixin.inspect_brain_store_hygiene(brain_dir=h_brain)
        assert r_ok["count_scope"] == "conversations_db" and r_ok["conversations_dir"] == h_conv.as_posix() and r_ok["conversations_count"] == 50 and r_ok["brain_dirs_count"] == 300 and r_ok["orphan_brain_dirs"] == 250 and r_ok["needs_clean"] is False and r_ok["warning"] is None
        for i in range(50, 260): (h_conv / f"c-{i:03d}.db").write_bytes(b"")
        r_hi = AgyUsageHygieneMixin.inspect_brain_store_hygiene(brain_dir=h_brain)
        assert r_hi["count_scope"] == "conversations_db" and r_hi["conversations_count"] == 260 and r_hi["brain_dirs_count"] == 300 and r_hi["orphan_brain_dirs"] == 40 and r_hi["needs_clean"] is True and r_hi["warning"] == "🧹 [BRAIN HYGIENE] 260 AGY convs (>250); run: make batch-agy-clean"
        spec_txt, meta_txt = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml").read_text(encoding="utf-8"), (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        assert len(spec_txt.splitlines()) <= 45 and "make batch-agy-clean" in spec_txt
        assert len(meta_txt.splitlines()) <= 175 and len(meta_txt.encode("utf-8")) <= 20000 and (repo_root / "AGENTS.md").stat().st_size <= 8000 and "make batch-agy-clean" in meta_txt
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []
        assert len((repo_root / "tools/agy_run.py").read_text(encoding="utf-8").splitlines()) <= 250

        # 9) Dockerfile 4c AWS CLI v2 SHA-256 pin, docker-compose EN/isolation & .dockerignore hygiene
        assert "# 4c. [TOOL-DEVEX-07]" in df_txt
        assert "ARG AWSCLI_VERSION=2.44.5" in df_txt
        assert "ARG AWSCLI_ZIP_URL=https://awscli.amazonaws.com/awscli-exe-linux-x86_64-${AWSCLI_VERSION}.zip" in df_txt
        assert "ARG AWSCLI_SHA256=3a82acac31f98f4d89e09ac9d2ced10ec21a1092608d433f5b4949bac2688aa5" in df_txt
        df_4c = df_txt[df_txt.index("# 4c. [TOOL-DEVEX-07]"):df_txt.index("RUN conda config --system --set changeps1 false")]
        assert all(tok in df_4c for tok in ("set -eux", "sha256sum -c -", '/usr/local/bin/aws --version | grep -q "aws-cli/${AWSCLI_VERSION} "'))
        assert "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" not in df_txt
        assert df_txt.index("ARG AGY_VERSION=1.5.30") < df_txt.index("ARG AWSCLI_VERSION=2.44.5") < df_txt.index("RUN conda config --system --set changeps1 false") < df_txt.index("COPY . .")

        dc_txt = (repo_root / "docker-compose.yml").read_text(encoding="utf-8")
        dc_lines, dc_svcs = dc_txt.splitlines(), yaml.safe_load(dc_txt)["services"]
        assert "peut lire" not in dc_txt and "sans pouvoir" not in dc_txt
        aws_vol_idx = next(i for i, ln in enumerate(dc_lines) if "~/.aws:/home/ubuntu/.aws:ro" in ln)
        assert "[TOOL-DEVEX-07]" in dc_lines[aws_vol_idx - 1]
        assert dc_svcs["geo-etl"]["user"] == "1000:1000" and "HOME=/home/ubuntu" in dc_svcs["geo-etl"]["environment"]
        assert "~/.aws:/home/ubuntu/.aws:ro" in dc_svcs["geo-etl"]["volumes"]
        assert "HOME=/tmp" in dc_svcs["qgis"]["environment"] and not any(".aws" in v for v in dc_svcs["qgis"]["volumes"])
        assert all(not any(".aws" in v for v in dc_svcs[s]["volumes"]) for s in ("valhalla", "valhalla-2", "geo-sandbox"))
        assert dc_svcs["geo-sandbox"]["network_mode"] == "none" and "sandbox" in dc_svcs["geo-sandbox"]["profiles"]
        assert "boto3" not in (repo_root / "requirements.txt").read_text(encoding="utf-8").lower()

        di_path = repo_root / ".dockerignore"
        assert di_path.is_file()
        di_entries = {ln.strip().rstrip("/") for ln in di_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")}
        req_di = {".git", ".mypy_cache", ".pytest_cache", "__pycache__", "tmp", "override/*.ini", "data", "qgis_profile", ".vscode", ".env", ".env.*", ".aws", "*.pem", "*.key", "*accessKeys*.csv", "*credentials*.csv"}
        assert req_di.issubset(di_entries) and "*.csv" not in di_entries
        assert all(keep not in di_entries for keep in ("requirements.txt", "requirements-sandbox.txt", "config", "config/csv", "config/csv/*.csv"))
        assert ".dockerignore" in EXCLUDED_FILES
        rt_path = repo_root / "tmp/repo_tree.txt"
        if rt_path.is_file():
            assert ".dockerignore [" not in rt_path.read_text(encoding="utf-8")
