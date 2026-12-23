# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_multitarget_scope_and_docker_exec.py
"""[TOOL-DEVEX-07] [TOOL-DEVEX-17] [GLOBAL-ARC-31] Validates workspace_targets contract, BatchTargetScopeMixin, and AgyDockerExecMixin."""

import ast, os, subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple
from unittest.mock import patch
import pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import git_run
import tools.mixins.batch_scheduler as batch_mixins_pkg
from tools.mixins.batch_scheduler import (
    AGY_DOCKER_SESSION_ENV, DEFAULT_TARGET_NAME, DOCKER_EXEC_BASE_ENV,
    HARNESS_CONTRACT_REL_PATH, AgyDockerExecMixin, BatchTargetScopeMixin,
)


class TestToolDevex07MultitargetScopeAndDockerExec(BaseGeoETLTest):
    """[TOOL-DEVEX-07] Hermetic unit tests for workspace_targets contract, Git scope confinement, and Docker exec isolation."""

    def test_TOOL_DEVEX_07_multitarget_scope_and_docker_exec(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1. AST & fractal budget invariants on both new orthogonal micro-mixins + __init__ exports
        expected_exports = {"BatchTargetScopeMixin", "DEFAULT_TARGET_NAME", "HARNESS_CONTRACT_REL_PATH", "AgyDockerExecMixin", "AGY_DOCKER_SESSION_ENV", "DOCKER_EXEC_BASE_ENV"}
        assert expected_exports.issubset(set(batch_mixins_pkg.__all__))
        for rel_p, cls_name in (("tools/mixins/batch_scheduler/mixin_batch_target_scope.py", "BatchTargetScopeMixin"), ("tools/mixins/batch_scheduler/mixin_agy_docker_exec.py", "AgyDockerExecMixin")):
            src = (repo_root / rel_p).read_text(encoding="utf-8")
            assert src.startswith(f"# {rel_p}\n") and len(src.splitlines()) <= 200, f"{rel_p} exceeds 200 L ({len(src.splitlines())} L)"
            tree = ast.parse(src, filename=rel_p)
            top_defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            assert top_defs == [] and len(classes) == 1 and classes[0].name == cls_name and classes[0].bases == []
            all_defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            cls_methods = [n for n in classes[0].body if isinstance(n, ast.FunctionDef)]
            assert len(cls_methods) == 4 and len(all_defs) == 4, f"{rel_p} must define exactly 4 flat methods"
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for al in node.names:
                        assert not al.name.startswith(("core", "config", "modules"))
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert not node.module.startswith(("core", "config", "modules"))
            if cls_name == "BatchTargetScopeMixin":
                assert ".get(" not in src, "[TOOL-DEVEX-07] BatchTargetScopeMixin must not use permissive .get() on YAML contract"

        # 2. Live parity on config/agent_harness_contract.yaml (workspace_targets, MODULE_ONLY, yaml_template, TOOL_DEVEX_07.yaml <= 24 KB)
        contract_doc = yaml.safe_load((repo_root / HARNESS_CONTRACT_REL_PATH).read_text(encoding="utf-8"))
        assert '# target: "geo-etl"  # opt' in str(contract_doc["auto_spawn_read_only_contract"]["yaml_template"])
        mod_scope = contract_doc["dag_replay_matrix"]["scopes"]["MODULE_ONLY"]
        assert mod_scope["requires_etl_replay"] is False and mod_scope["cross_dag_replay"] is False
        assert mod_scope["path_prefixes"] == ["modules/"] and mod_scope["required_validation_tokens"] == ["make check-q"]
        assert "core/" in mod_scope["forbid_pipeline_paths"] and "config/ini/" in mod_scope["forbid_pipeline_paths"]
        wt = contract_doc["workspace_targets"]
        assert wt["spec_id"] == "TOOL-DEVEX-07" and wt["default_target"] == DEFAULT_TARGET_NAME == "geo-etl"
        assert {"geo-etl", "isfyou-builder", "orchestrator"} <= set(wt["targets"])
        assert (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml").stat().st_size <= 24_576

        # 3. BatchTargetScopeMixin positive/negative matrix (load, fallback, resolve, path validation, real git init confinement)
        loaded_live = BatchTargetScopeMixin.load_workspace_targets(repo_root)
        assert loaded_live["default_target"] == "geo-etl" and {"isfyou-builder", "orchestrator"} <= set(loaded_live["targets"])
        geo_spec = BatchTargetScopeMixin.resolve_target_spec(repo_root)
        mod_spec = BatchTargetScopeMixin.resolve_target_spec(repo_root, "isfyou-builder")
        orch_spec = BatchTargetScopeMixin.resolve_target_spec(repo_root, "orchestrator")
        req_13 = {"name", "is_default", "root_rel", "root_dir", "missions_rel", "allowed_git_prefixes", "forbidden_git_prefixes", "docker_container", "supports_etl_replay", "qa_command", "smoke_command", "tree_command", "pythonpath_rel"}
        assert set(geo_spec.keys()) == req_13 and set(mod_spec.keys()) == req_13 and set(orch_spec.keys()) == req_13
        assert geo_spec["is_default"] is True and geo_spec["root_dir"] == repo_root.resolve() and geo_spec["supports_etl_replay"] is True and geo_spec["forbidden_git_prefixes"] == ["modules/", "orchestrator/"]
        assert mod_spec["is_default"] is False and mod_spec["root_rel"] == "modules/isfyou-builder" and mod_spec["root_dir"] == (repo_root / "modules/isfyou-builder").resolve()
        assert mod_spec["docker_container"] == "isfyou-builder" and mod_spec["supports_etl_replay"] is False
        assert mod_spec["allowed_git_prefixes"] == ["modules/isfyou-builder/"] and mod_spec["forbidden_git_prefixes"] == []
        assert orch_spec["is_default"] is False and orch_spec["root_rel"] == "orchestrator" and orch_spec["root_dir"] == (repo_root / "orchestrator").resolve()
        assert orch_spec["missions_rel"] == "orchestrator/docs/missions" and orch_spec["allowed_git_prefixes"] == ["orchestrator/"] and orch_spec["forbidden_git_prefixes"] == []
        assert orch_spec["docker_container"] is None and orch_spec["supports_etl_replay"] is False and orch_spec["qa_command"] == "make check-q"
        assert orch_spec["smoke_command"] is None and orch_spec["tree_command"] == "make tree" and orch_spec["pythonpath_rel"] == "orchestrator"
        ib_svc = yaml.safe_load((repo_root / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["isfyou-builder"]
        assert ib_svc["container_name"] == mod_spec["docker_container"] == "isfyou-builder"
        assert "profiles" not in ib_svc and "depends_on" not in ib_svc and ib_svc["user"] == "1000:1000"
        assert not any(".aws" in str(v) for v in ib_svc["volumes"]) and not any("docker.sock" in str(v) for v in ib_svc["volumes"])

        # Minimal sandbox fallback (no file or no workspace_targets key) vs explicit contract_path Fail-Fast
        empty_sb = self.tmp_path / "empty_sandbox"
        empty_sb.mkdir(parents=True)
        fb_spec = BatchTargetScopeMixin.resolve_target_spec(empty_sb, "")
        assert fb_spec["name"] == "geo-etl" and fb_spec["is_default"] is True and fb_spec["forbidden_git_prefixes"] == ["modules/", "orchestrator/"]
        for missing_t in ("isfyou-builder", "orchestrator"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Unknown workspace target"):
                BatchTargetScopeMixin.resolve_target_spec(empty_sb, missing_t)
        min_c = empty_sb / HARNESS_CONTRACT_REL_PATH
        min_c.parent.mkdir(parents=True)
        min_c.write_text("auto_spawn_read_only_contract:\n  max_spawn_depth: 1\n", encoding="utf-8")
        assert BatchTargetScopeMixin.load_workspace_targets(empty_sb)["default_target"] == "geo-etl"
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\].*Missing harness contract file"):
            BatchTargetScopeMixin.load_workspace_targets(empty_sb, contract_path=Path("config/nope.yaml"))
        bad_wt_c, missing_k_c = empty_sb / "bad_wt.yaml", empty_sb / "missing_key.yaml"
        bad_wt_c.write_text("workspace_targets:\n  default_target: geo-etl\n  targets:\n    geo-etl:\n      root_rel: '../escape'\n      missions_rel: 'docs/missions'\n      allowed_git_prefixes: []\n      forbidden_git_prefixes: []\n      docker_container: null\n      supports_etl_replay: true\n      qa_command: 'make check-q'\n      smoke_command: null\n      tree_command: 'make tree'\n      pythonpath_rel: '.'\n", encoding="utf-8")
        missing_k_c.write_text("workspace_targets:\n  default_target: geo-etl\n  targets:\n    geo-etl:\n      root_rel: '.'\n", encoding="utf-8")
        for c_path, rx in ((min_c, r"\[TOOL-DEVEX-07\].*workspace_targets"), (bad_wt_c, r"\[TOOL-DEVEX-07\].*Unsafe path"), (missing_k_c, r"\[TOOL-DEVEX-07\].*Missing required key")):
            with pytest.raises(ValueError, match=rx):
                BatchTargetScopeMixin.load_workspace_targets(empty_sb, contract_path=c_path)

        # validate_target_file_paths positive/negative
        assert BatchTargetScopeMixin.validate_target_file_paths(geo_spec, ["./tools/a.py", r"docs\b.md"]) == ["tools/a.py", "docs/b.md"]
        assert BatchTargetScopeMixin.validate_target_file_paths(mod_spec, ["./modules/isfyou-builder/app.py"]) == ["modules/isfyou-builder/app.py"]
        assert BatchTargetScopeMixin.validate_target_file_paths(orch_spec, ["./orchestrator/tools/batch_scheduler.py"]) == ["orchestrator/tools/batch_scheduler.py"]
        for spec_obj, bad_paths in (
            (geo_spec, ("", " ", "a\x00b", "/etc/passwd", "~/secret", "../escape.py", "tools/../escape.py", "modules/isfyou-builder/app.py", "modules", "orchestrator/tools/batch_scheduler.py", "orchestrator")),
            (mod_spec, ("tools/a.py", "modules/other/app.py", "modules/isfyou-builder-2/app.py", "modules/isfyou-builder/../../etc/passwd")),
            (orch_spec, ("tools/a.py", "modules/isfyou-builder/app.py", "orchestrator-2/app.py", "orchestrator/../escape.py")),
        ):
            for bad_p in bad_paths:
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                    BatchTargetScopeMixin.validate_target_file_paths(spec_obj, [bad_p])

        # Real git init repository confinement (clean, modified, untracked -uall, intra-target & cross-target git mv, quoted space path)
        git_repo = self.tmp_path / "git_scope_repo"
        for rel_f, txt in (("tools/a.py", "x = 1\n"), ("modules/isfyou-builder/m1.py", "y = 1\n"), ("modules/isfyou-builder/space file.py", "z = 1\n"), ("orchestrator/o1.py", "o = 1\n")):
            dst = git_repo / rel_f; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_text(txt, encoding="utf-8")
        git_env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@e.st", "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@e.st"}
        for gcmd in (("init", "-q"), ("add", "."), ("commit", "-q", "-m", "init")):
            git_run(git_repo, *gcmd, env=git_env)
        assert all(BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, sp) == [] for sp in (geo_spec, mod_spec, orch_spec))

        (git_repo / "modules/isfyou-builder/m1.py").write_text("y = 2\n", encoding="utf-8")
        (git_repo / "modules/isfyou-builder/new_untracked.py").write_text("u = 1\n", encoding="utf-8")
        (git_repo / "modules/isfyou-builder/space file.py").write_text("z = 2\n", encoding="utf-8")
        assert BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, mod_spec) == ["modules/isfyou-builder/m1.py", "modules/isfyou-builder/new_untracked.py", "modules/isfyou-builder/space file.py"]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*forbidden prefix"):
            BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, geo_spec)

        (git_repo / "modules/isfyou-builder/new_untracked.py").unlink()
        git_run(git_repo, "checkout", "-q", "--", ".", env=git_env)
        git_run(git_repo, "mv", "modules/isfyou-builder/m1.py", "modules/isfyou-builder/m2.py", env=git_env)
        assert BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, mod_spec) == ["modules/isfyou-builder/m1.py", "modules/isfyou-builder/m2.py"]
        git_run(git_repo, "reset", "-q", "--hard", "HEAD", env=git_env)
        git_run(git_repo, "mv", "tools/a.py", "modules/isfyou-builder/a_moved.py", env=git_env)
        for rej_spec in (geo_spec, mod_spec):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, rej_spec)
        git_run(git_repo, "reset", "-q", "--hard", "HEAD", env=git_env)
        (git_repo / "orchestrator/o1.py").write_text("o = 2\n", encoding="utf-8")
        assert BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, orch_spec) == ["orchestrator/o1.py"]
        for rej_spec in (geo_spec, mod_spec):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, rej_spec)
        git_run(git_repo, "checkout", "-q", "--", ".", env=git_env)
        (git_repo / "tools/a.py").write_text("x = 2\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
            BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, orch_spec)
        assert BatchTargetScopeMixin.assert_git_scope_confinement(git_repo, geo_spec, dirty_paths=["tools/b.py", "tools/a.py"]) == ["tools/a.py", "tools/b.py"]
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*git status failed"):
            BatchTargetScopeMixin.assert_git_scope_confinement(empty_sb, geo_spec)

        # 4. AgyDockerExecMixin positive/negative matrix (100% mocked subprocess.run)
        dk_run_path = "tools.mixins.batch_scheduler.mixin_agy_docker_exec.subprocess.run"
        assert len(DOCKER_EXEC_BASE_ENV) == 7 and AGY_DOCKER_SESSION_ENV == "AGY_DOCKER_SESSION_ID"
        with patch(dk_run_path, return_value=SimpleNamespace(returncode=0, stdout="true\n", stderr="")) as m_insp:
            assert AgyDockerExecMixin.assert_container_running("isfyou-builder-dev", timeout_s=5.0) == "isfyou-builder-dev"
            assert m_insp.call_args.args[0] == ["docker", "inspect", "-f", "{{.State.Running}}", "isfyou-builder-dev"]
        for bad_res in (SimpleNamespace(returncode=0, stdout="false\n", stderr=""), SimpleNamespace(returncode=1, stdout="", stderr="No such object")):
            with patch(dk_run_path, return_value=bad_res), pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.assert_container_running("isfyou-builder-dev")
        for exc_obj in (subprocess.TimeoutExpired(cmd=["docker"], timeout=5.0), FileNotFoundError("docker missing")):
            with patch(dk_run_path, side_effect=exc_obj), pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.assert_container_running("isfyou-builder-dev")
        for bad_cname in ("", "-bad", "bad name", "a/b"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.assert_container_running(bad_cname)

        cmd_it, tok_auto = AgyDockerExecMixin.build_docker_exec_agy_cmd(
            "isfyou-builder-dev", ["agy", "--model", "gemini"], workdir="/app", interactive_tty=True,
            extra_env={"AWS_ACCESS_KEY_ID": "AKIA_LEAK", "aws_secret_access_key": "sec", "Aws_Session_Token": "tok", "PYTHONPATH": "/app", "TZ": "UTC", AGY_DOCKER_SESSION_ENV: "spoof"},
        )
        assert cmd_it[:5] == ["docker", "exec", "-it", "-w", "/app"] and tok_auto.startswith("agy_")
        env_pairs: List[str] = [cmd_it[i + 1] for i in range(len(cmd_it) - 1) if cmd_it[i] == "-e"]
        assert all(f"{k}={v}" in env_pairs for k, v in DOCKER_EXEC_BASE_ENV)
        assert f"{AGY_DOCKER_SESSION_ENV}={tok_auto}" in env_pairs and "PYTHONPATH=/app" in env_pairs
        assert not any(p.upper().startswith(("AWS_ACCESS_KEY_ID=", "AWS_SECRET_ACCESS_KEY=", "AWS_SESSION_TOKEN=")) for p in env_pairs)
        assert "TZ=UTC" not in env_pairs and f"{AGY_DOCKER_SESSION_ENV}=spoof" not in env_pairs
        cmd_ni, tok_custom = AgyDockerExecMixin.build_docker_exec_agy_cmd("c1", ["agy"], interactive_tty=False, session_token="sess_42")
        assert cmd_ni[2] == "-i" and tok_custom == "sess_42" and cmd_ni[-2:] == ["c1", "agy"]
        bad_dk_args: Tuple[Tuple[List[str], Dict[str, Any]], ...] = (([], {"workdir": "/app"}), (["agy"], {"workdir": "relative/path"}), (["agy"], {"session_token": "bad;token"}))
        for b_cmd, b_kw in bad_dk_args:
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.build_docker_exec_agy_cmd("c1", b_cmd, **b_kw)

        with patch(dk_run_path, return_value=SimpleNamespace(returncode=0, stdout="MATCHED=2 KILLED=1\n", stderr="")) as m_cln:
            cln_res = AgyDockerExecMixin.cleanup_container_agy_process("isfyou-builder-dev", "sess_42")
            cln_cmd = m_cln.call_args.args[0]
            assert cln_cmd[:6] == ["docker", "exec", "-i", "isfyou-builder-dev", "sh", "-c"] and cln_cmd[-2:] == ["_", "sess_42"]
            assert all(tok in cln_cmd[6] for tok in ("/proc/[0-9]*/environ", "AGY_DOCKER_SESSION_ID=$1", "$$", "kill -TERM", "kill -KILL"))
            assert cln_res["ok"] is True and cln_res["matched_pids"] == 2 and cln_res["sigkilled_pids"] == 1
        with patch(dk_run_path, return_value=SimpleNamespace(returncode=1, stdout="", stderr="not running")):
            stopped_res = AgyDockerExecMixin.cleanup_container_agy_process("isfyou-builder-dev", "sess_42")
            assert stopped_res["ok"] is False and stopped_res["returncode"] == 1
        with patch(dk_run_path, side_effect=OSError("docker gone")):
            err_res = AgyDockerExecMixin.cleanup_container_agy_process("isfyou-builder-dev", "sess_42")
            assert err_res["ok"] is False and "docker gone" in str(err_res["error"])

        fake_host_env: Dict[str, str] = {"PATH": "/usr/bin", "AWS_SECRET_ACCESS_KEY": "must_not_leak", "HOME": "/home/u"}
        with patch.dict(os.environ, fake_host_env, clear=True):
            with patch(dk_run_path, return_value=SimpleNamespace(returncode=0, stdout="ok", stderr="")) as m_rc:
                res_str = AgyDockerExecMixin.run_container_command("c1", "make check-q", extra_env={"AWS_PROFILE": "bad", "FOO": "bar"}, timeout_s=30.0)
                rc_cmd = m_rc.call_args.args[0]
                assert res_str.returncode == 0 and rc_cmd[:5] == ["docker", "exec", "-i", "-w", "/app"] and rc_cmd[-4:] == ["c1", "sh", "-c", "make check-q"]
                assert "FOO=bar" in rc_cmd and not any("AWS_PROFILE" in x for x in rc_cmd) and "AWS_SECRET_ACCESS_KEY" not in m_rc.call_args.kwargs["env"]
                AgyDockerExecMixin.run_container_command("c1", ["pytest", "-q"])
                assert m_rc.call_args.args[0][-3:] == ["c1", "pytest", "-q"]
            with patch(dk_run_path, side_effect=subprocess.TimeoutExpired(cmd=["docker"], timeout=5.0)), pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.run_container_command("c1", "make check-q", timeout_s=5.0)
            with patch(dk_run_path, side_effect=OSError("boom")), pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.run_container_command("c1", "make check-q")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                AgyDockerExecMixin.run_container_command("c1", "   ")
