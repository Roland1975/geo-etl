# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_agy_docker_and_om_target_cli.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates --target & Docker exec wiring across batch_scheduler, agy_run, om_manager & Makefiles."""

import os, signal, subprocess
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq, pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import LEAKED_MAKE_ENV_KEYS, _isolated_batch_env, init_batch_sandbox_repo, render_canonical_om, run_isolated_make
import tools.agy_run as agy_run_mod
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main
from tools.make_help import MakeHelpTool
from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
from tools.mixins.batch_scheduler.mixin_batch_target_scope import BatchTargetScopeMixin
from tools.mixins.batch_scheduler.mixin_batch_worker import _STRIP_MAKE_ENV_KEYS
from tools.om_manager import OmManagerTool, main as om_main


class TestToolDevex07AgyDockerAndOmTargetCli(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Hermetic verification of multi-target CLI, Docker PTY cleanup, OM scoping & Makefiles."""

    def test_TOOL_DEVEX_07_agy_docker_and_om_target_cli(self, capsys: pytest.CaptureFixture[str]) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1. MRO, hardened line ceilings, sync_repo_tree count & untouched 29c/13c schemas
        assert issubclass(BatchSchedulerTool, BatchTargetScopeMixin)
        assert len(BATCH_QUEUE_SCHEMA.names) == 29 and len(BATCH_STATE_SCHEMA.names) == 13
        bs_lines = (repo_root / "tools/batch_scheduler.py").read_text(encoding="utf-8").splitlines()
        agy_src = (repo_root / "tools/agy_run.py").read_text(encoding="utf-8")
        assert len(bs_lines) <= 210 and len(agy_src.splitlines()) <= 250 and agy_src.count("sync_repo_tree(") == 2
        assert len((repo_root / "tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py").read_text(encoding="utf-8").splitlines()) <= 208
        assert len((repo_root / "tools/mixins/batch_scheduler/mixin_batch_worker.py").read_text(encoding="utf-8").splitlines()) <= 212

        # 2. Isolated multi-target workspace (orchestrator + modules/isfyou-builder + git)
        sim_root = init_batch_sandbox_repo(
            self.tmp_path / "mt_repo",
            subdirs=("config", "docs/missions", "docs/prompts", "docs/ssot", "data/batches", "modules/isfyou-builder/docs/missions"),
            copy_from_repo=(
                repo_root,
                ("config/agent_harness_contract.yaml", "docs/prompts/om_read.txt", "docs/prompts/om_plan.txt", "docs/prompts/om_write.txt", "meta_prompt.yaml"),
            ),
            prompts={
                "inv.txt": "INV|B={BUILD_ID}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}\n{AUTO_PLAN_BLOCK}\n{DRAFT_CONTENT}",
                "run.txt": "RUN|B={BUILD_ID}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}\n{AUTO_PLAN_BLOCK}",
                "inv_plan.txt": "INV_PLAN|B={BUILD_ID}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}\n{AUTO_PLAN_BLOCK}\n{DRAFT_CONTENT}",
                "run_write.txt": "RUN_WRITE|B={BUILD_ID}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}",
            },
            write_prompt_initio=True,
            init_git=True,
        )
        mod_root = sim_root / "modules/isfyou-builder"
        rep_file = sim_root / "data/batches/ISO_20261222_100000_lot300.0/01__050_audit/final_report.md"
        rep_file.parent.mkdir(parents=True, exist_ok=True)
        rep_file.write_text("# Report lot300.0\n", encoding="utf-8")
        rep_rel = rep_file.relative_to(sim_root).as_posix()
        (sim_root / "docs/missions/050_root_demo.md").write_text(render_canonical_om("docs/missions/050_root_demo.md", "050", mode="WRITE_COMMIT", title="Root Demo"), encoding="utf-8")
        mod_om_txt = render_canonical_om("docs/missions/050_mod_demo.md", "050", mode="WRITE_COMMIT", title="Mod Demo").replace("## Rapports Sources\n- N/A", f"## Rapports Sources\n- `{rep_rel}` (lot300.0)")
        (mod_root / "docs/missions/050_mod_demo.md").write_text(mod_om_txt, encoding="utf-8")
        for gcmd in (["git", "add", "."], ["git", "commit", "-q", "-m", "add missions"]):
            subprocess.run(gcmd, cwd=str(sim_root), check=True)

        # 3. batch_scheduler.py: resolve_mission_queue, plan_batch(--target), skip target_runs, heal & check-scope
        sched = BatchSchedulerTool(root_dir=sim_root)
        q_mod = sched.resolve_mission_queue("050", target_root=mod_root)
        assert len(q_mod) == 1 and q_mod[0][2] == "mod_demo" and q_mod[0][3] == mod_root / "docs/missions/050_mod_demo.md"

        with patch.object(sched, "resolve_target_runs", wraps=sched.resolve_target_runs) as m_runs:
            b_mod = sched.plan_batch("050", lot_override=401, runs_str="IGNORED_RUN", auto_start=False, target="isfyou-builder")
            assert m_runs.call_count == 0
            b_def = sched.plan_batch("050", lot_override=402, auto_start=False, target="geo-etl")
            assert m_runs.call_count == 1
        q_rows = {str(r["batch_id"]): r for r in pq.read_table(sim_root / "data/batches/batch_queue.parquet").to_pylist()}
        assert 'target="isfyou-builder"' in q_rows[b_mod.name]["launch_command"] and "runs=" not in q_rows[b_mod.name]["launch_command"]
        assert "target=" not in q_rows[b_def.name]["launch_command"]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Unknown workspace target"):
            sched.plan_batch("050", auto_start=False, target="unknown-target")

        iso_env = _isolated_batch_env(sim_root)
        with patch.dict(os.environ, iso_env, clear=False):
            capsys.readouterr()
            assert batch_main(["check-scope", "--target", "isfyou-builder"]) == 0
            assert "[SCOPE OK] target=isfyou-builder (0 dirty file(s))" in capsys.readouterr().out
            assert batch_main(["plan", "--ids", "050", "--lot", "403", "--no-start", "--target", "isfyou-builder"]) == 0
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Unknown workspace target"):
                batch_main(["heal", "--batch-dir", b_mod.as_posix(), "--seq", "01", "--slug", "mod_demo", "--phase", "qa", "--mode", "WRITE_COMMIT", "--exit-code", "1", "--target", "unknown-target"])
            with patch.object(BatchSchedulerTool, "run_self_heal_recovery", return_value=0) as m_heal:
                assert batch_main(["heal", "--batch-dir", b_mod.as_posix(), "--seq", "01", "--slug", "mod_demo", "--phase", "qa", "--mode", "WRITE_COMMIT", "--exit-code", "1", "--target", "isfyou-builder"]) == 0
                assert m_heal.call_args.kwargs["target"] == "isfyou-builder"
                assert batch_main(["heal", "--batch-dir", b_mod.as_posix(), "--seq", "01", "--slug", "mod_demo", "--phase", "qa", "--mode", "WRITE_COMMIT", "--exit-code", "1"]) == 0
                assert m_heal.call_args.kwargs["target"] is None

        (mod_root / "app_mod.py").write_text("# app_mod.py\nX = 1\n", encoding="utf-8")
        with patch.dict(os.environ, iso_env, clear=False):
            capsys.readouterr()
            assert batch_main(["check-scope", "--target", "isfyou-builder"]) == 0
            assert "[SCOPE OK] target=isfyou-builder (1 dirty file(s))" in capsys.readouterr().out
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*forbidden prefix 'modules/'"):
                batch_main(["check-scope", "--target", "geo-etl"])
        (mod_root / "app_mod.py").unlink()
        (sim_root / "root_leak.py").write_text("# root_leak.py\nY = 1\n", encoding="utf-8")
        with patch.dict(os.environ, iso_env, clear=False):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*outside allowed prefixes"):
                batch_main(["check-scope", "--target", "isfyou-builder"])
        (sim_root / "root_leak.py").unlink()

        # 4. agy_run.py: build_isolated_agy_env PYTHONPATH, orchestrator_root I/O & fallback, qa_cmd, Docker routing & finally cleanup
        base_env_sample = {"PATH": "/usr/bin", "AWS_ACCESS_KEY_ID": "AKIA0000000000000000", "PYTHONPATH": "/legacy"}
        base_snap = dict(base_env_sample)
        iso_no_root = agy_run_mod.build_isolated_agy_env(base_env_sample)
        iso_with_root = agy_run_mod.build_isolated_agy_env(base_env_sample, root_dir=mod_root)
        assert base_env_sample == base_snap and iso_no_root["PYTHONPATH"] == "/legacy"
        assert iso_with_root["PYTHONPATH"] == str(mod_root.resolve()) and "AWS_ACCESS_KEY_ID" not in iso_with_root

        p_args = agy_run_mod.build_arg_parser().parse_args([
            "run", "--om", "mod_demo", "--prompt-file", "p.txt", "--log-file", "l.log", "--raw-log-file", "r.log",
            "--docker-container", "isfyou-builder-box", "--orchestrator-root", sim_root.as_posix(), "--qa-cmd", "pytest -q",
        ])
        assert p_args.docker_container == "isfyou-builder-box" and p_args.orchestrator_root == sim_root.as_posix() and p_args.qa_cmd == "pytest -q"

        step_rel = "data/batches/ISO_20261223_010000_lot405.0/01__050_mod_demo"
        step_dir = sim_root / step_rel
        step_dir.mkdir(parents=True, exist_ok=True)
        (step_dir / "draft.md").write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\nPlan draft.\n", encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-04\].*\[GLOBAL-ARC-27\]"):
            agy_run_mod.run_pty_session("inv", "mod_demo", root_dir=mod_root, orchestrator_root=sim_root / "missing_orch", prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/inv_thinking.log"), raw_log_file=Path(f"{step_rel}/inv_raw.log"))
        for bad_tmp in (sim_root / "tmp/x.log", mod_root / "tmp/x.log"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\].*tmp/"):
                agy_run_mod.run_pty_session("inv", "mod_demo", draft_file=Path(f"{step_rel}/draft.md"), root_dir=mod_root, orchestrator_root=sim_root, prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=bad_tmp, raw_log_file=Path(f"{step_rel}/inv_raw.log"))

        captured_popens: List[Dict[str, Any]] = []
        captured_usage_bins: List[Any] = []
        fake_proc = MagicMock(pid=55555, poll=MagicMock(return_value=None), terminate=MagicMock(), kill=MagicMock(), wait=MagicMock(return_value=0))
        def _rec_popen(cmd: List[str], **kw: Any) -> MagicMock:
            captured_popens.append({"cmd": list(cmd), "cwd": kw["cwd"], "env": dict(kw["env"])})
            return fake_proc
        def _rec_usage(*_a: Any, **kw: Any) -> str:
            captured_usage_bins.append(kw.get("agy_bin"))
            return "USAGE_OK"

        with patch.object(agy_run_mod.pty, "openpty", return_value=(701, 702)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_read_until_prompt_ready", return_value=""), patch.object(agy_run_mod, "_capture_and_close_usage", side_effect=_rec_usage), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "resolve_agy_bin", return_value="/usr/local/bin/agy"), patch.object(agy_run_mod.subprocess, "Popen", side_effect=_rec_popen), patch.object(AgyDockerExecMixin, "assert_container_running", return_value="isfyou-builder-box") as m_assert_c, patch.object(AgyDockerExecMixin, "build_docker_exec_agy_cmd", wraps=AgyDockerExecMixin.build_docker_exec_agy_cmd) as m_build_c, patch.object(AgyDockerExecMixin, "cleanup_container_agy_process", return_value={"ok": True}) as m_clean_c:
            with patch.object(agy_run_mod, "_is_mission_deliverable_ready", return_value=True):
                log_p = agy_run_mod.run_pty_session(
                    "inv", "mod_demo", draft_file=Path(f"{step_rel}/draft.md"), root_dir=mod_root, orchestrator_root=sim_root,
                    prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/inv_thinking.log"), raw_log_file=Path(f"{step_rel}/inv_raw.log"),
                    docker_container="isfyou-builder-box", max_startup_retries=1,
                )
            assert log_p == step_dir / "inv_thinking.log" and m_assert_c.call_count == 1 and m_build_c.call_count == 1 and m_clean_c.call_count == 1
            assert captured_popens[0]["cmd"][0] == "docker" and "agy" in captured_popens[0]["cmd"]
            assert captured_popens[0]["cwd"] == str(mod_root) and captured_popens[0]["env"]["PYTHONPATH"] == str(mod_root.resolve())
            assert captured_usage_bins == ["/usr/local/bin/agy", "/usr/local/bin/agy"] and "docker" not in captured_usage_bins
            inv_log_txt = log_p.read_text(encoding="utf-8")
            assert f"L={step_rel}/inv_thinking.log" in inv_log_txt and f"P={step_rel}/prompt_initio.txt" in inv_log_txt and "AUTO_PLAN_MANIFEST_START" in inv_log_txt

            # Verify qa_cmd injection on WRITE_COMMIT auto-continuation
            (step_dir / "draft.md").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nWrite draft.\n", encoding="utf-8")
            (step_dir / "prompt_initio.txt").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nBrief.\n", encoding="utf-8")
            live_proc = MagicMock(pid=55556, poll=MagicMock(return_value=None), terminate=MagicMock(), kill=MagicMock(), wait=MagicMock(return_value=0))
            with patch.object(agy_run_mod.subprocess, "Popen", return_value=live_proc), patch.object(agy_run_mod, "_is_mission_deliverable_ready", side_effect=[False, True]):
                run_log = agy_run_mod.run_pty_session(
                    "run", "mod_demo", root_dir=mod_root, orchestrator_root=sim_root,
                    prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/run_thinking.log"), raw_log_file=Path(f"{step_rel}/run_raw.log"),
                    docker_container="isfyou-builder-box", qa_cmd="make module-check-q", max_startup_retries=1,
                )
            assert "valide make module-check-q" in run_log.read_text(encoding="utf-8") and m_clean_c.call_count == 2
            assert f"L={step_rel}/run_thinking.log" in run_log.read_text(encoding="utf-8") and f"P={step_rel}/prompt_initio.txt" in run_log.read_text(encoding="utf-8")

            # Verify partial module docs/prompts fallback (inv_write.txt only) + local pre-container absolute capsule paths
            (mod_root / "docs/prompts").mkdir(parents=True, exist_ok=True)
            (mod_root / "docs/prompts/inv_write.txt").write_text("MOD_INV_W|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}", encoding="utf-8")
            with patch.object(agy_run_mod, "_is_mission_deliverable_ready", return_value=True):
                loc_run = agy_run_mod.run_pty_session(
                    "run", "mod_demo", root_dir=mod_root, orchestrator_root=sim_root,
                    prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/run_thinking.log"), raw_log_file=Path(f"{step_rel}/run_raw.log"),
                    docker_container=None, max_startup_retries=1,
                )
                loc_inv = agy_run_mod.run_pty_session(
                    "inv", "mod_demo", draft_file=Path(f"{step_rel}/draft.md"), root_dir=mod_root, orchestrator_root=sim_root,
                    prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/inv_thinking.log"), raw_log_file=Path(f"{step_rel}/inv_raw.log"),
                    docker_container=None, max_startup_retries=1,
                )
            loc_run_txt, loc_inv_txt = loc_run.read_text(encoding="utf-8"), loc_inv.read_text(encoding="utf-8")
            assert "RUN_WRITE|" in loc_run_txt and f"P={(step_dir / 'prompt_initio.txt').as_posix()}" in loc_run_txt and f"L={(step_dir / 'run_thinking.log').as_posix()}" in loc_run_txt
            assert "MOD_INV_W|" in loc_inv_txt and f"P={(step_dir / 'prompt_initio.txt').as_posix()}" in loc_inv_txt and f"L={(step_dir / 'inv_thinking.log').as_posix()}" in loc_inv_txt

            # Verify cleanup_container_agy_process on TimeoutError AND SIGTERM
            with patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=TimeoutError("[TOOL-DEVEX-04] sim timeout")):
                with pytest.raises(TimeoutError, match="sim timeout"):
                    agy_run_mod.run_pty_session("run", "mod_demo", root_dir=mod_root, orchestrator_root=sim_root, prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/run_thinking.log"), raw_log_file=Path(f"{step_rel}/run_raw.log"), docker_container="isfyou-builder-box", max_startup_retries=1)
            assert m_clean_c.call_count == 3

            def _raise_sigterm(*_a: Any, **_kw: Any) -> str:
                os.kill(os.getpid(), signal.SIGTERM); return ""
            with patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=_raise_sigterm):
                with pytest.raises(SystemExit, match=rf"^{128 + signal.SIGTERM}$") as sysexc:
                    agy_run_mod.run_pty_session("run", "mod_demo", root_dir=mod_root, orchestrator_root=sim_root, prompt_file=Path(f"{step_rel}/prompt_initio.txt"), log_file=Path(f"{step_rel}/run_thinking.log"), raw_log_file=Path(f"{step_rel}/run_raw.log"), docker_container="isfyou-builder-box", max_startup_retries=1)
            assert sysexc.value.code == 128 + signal.SIGTERM and m_clean_c.call_count == 4

        # 5. om_manager.py & mixins: --target pre/post, fallback docs/prompts & data/batches, --file target/orch, unknown target rc=1
        om_mod = OmManagerTool(root_dir=sim_root, target="isfyou-builder")
        assert om_mod.root_dir == mod_root.resolve() and om_mod.orchestrator_root == sim_root and om_mod.target_name == "isfyou-builder"
        body_p = sim_root / "body_target.md"
        body_p.write_text("## Contexte\nModule builder audit.\n\n## Faits & Mesures\nBaseline 1.\n\n## Rapports Sources\n- N/A\n\n## Objectif & Invariants\nValider la cible module.\n\n## Pistes d'Exploration\nInspecter modules/isfyou-builder.\n\n## Validation\n- `make check-q`\n", encoding="utf-8")
        assert om_main(["--root-dir", sim_root.as_posix(), "--target", "isfyou-builder", "write", "--slug", "pre_flag_mod", "--body", "body_target.md", "--from-lot", "300.0"]) == 0
        om_051 = mod_root / "docs/missions/051_pre_flag_mod.md"
        assert om_051.is_file() and om_051.read_text(encoding="utf-8").splitlines()[0] == "# docs/missions/051_pre_flag_mod.md" and rep_rel in om_051.read_text(encoding="utf-8")
        assert om_main(["read", "--root-dir", sim_root.as_posix(), "--target", "isfyou-builder", "--slug", "post_flag_skel"]) == 0
        assert (mod_root / "docs/missions/052_post_flag_skel.md").is_file()
        assert om_main(["lint", "--root-dir", sim_root.as_posix(), "--target", "isfyou-builder", "--file", "docs/missions/051_pre_flag_mod.md"]) == 0
        assert om_main(["lint", "--root-dir", sim_root.as_posix(), "--target", "isfyou-builder", "--file", "modules/isfyou-builder/docs/missions/051_pre_flag_mod.md"]) == 0
        capsys.readouterr()
        assert om_main(["--root-dir", sim_root.as_posix(), "--target", "unknown-target", "lint"]) == 1 and "❌" in capsys.readouterr().err

        # 6. Makefiles, env stripping, .PHONY counts & make_help --check
        assert "target" in _STRIP_MAKE_ENV_KEYS and "target" in LEAKED_MAKE_ENV_KEYS
        mk_bp_t = run_isolated_make(repo_root, sim_root, ("-n", "batch-plan", "ids=050", "target=isfyou-builder"))
        mk_bp_env = run_isolated_make(repo_root, sim_root, ("-n", "batch-plan", "ids=050"), env_overrides={"target": "polluted"})
        assert '--target "isfyou-builder"' in mk_bp_t.stdout and "--target" not in mk_bp_env.stdout
        for om_t, extra in (("om-read", ("slug=x",)), ("om-plan", ("slug=x",)), ("om-write", ("slug=x",)), ("om-lint", ("id=050",))):
            r_cli = run_isolated_make(repo_root, sim_root, ("-n", om_t, *extra, "target=isfyou-builder"))
            r_env = run_isolated_make(repo_root, sim_root, ("-n", om_t, *extra), env_overrides={"target": "polluted"})
            assert '--target "isfyou-builder"' in r_cli.stdout and "--target" not in r_env.stdout
        phony_05 = [t for ln in (repo_root / "makefiles/05_batch.mk").read_text(encoding="utf-8").splitlines() if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        phony_00 = [t for ln in (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines() if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert len(phony_05) == 11 and len(phony_00) == 41 and MakeHelpTool(root_dir=repo_root).execute(check=True) == 0
