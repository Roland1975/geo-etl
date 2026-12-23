# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_multitarget_orchestrator_e2e.py
"""[TOOL-DEVEX-07] [TOOL-DEVEX-16] [TOOL-DEVEX-17] Hermetic E2E test suite for multi-target batch orchestrator & SSOT ceilings."""

import os, subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import patch
import pyarrow.parquet as pq, pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, init_batch_sandbox_repo, read_self_heal_events, render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main
from tools.export_codebase import sync_repo_tree
from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_auto_spawn import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, BatchAutoSpawnMixin
from tools.mixins.batch_scheduler.mixin_batch_kv_telemetry import BatchKvTelemetryMixin

_EXPECTED_PFX_HASHES: Dict[str, str] = {
    "inv_read": "7a0a61de", "run_read": "9d472eeb", "inv_plan": "ac7c1dad",
    "run_plan": "d4953fde", "inv_write": "1b68d1b4", "run_write": "64e76614",
}


class TestToolDevex07MultitargetOrchestratorE2e(BaseGeoETLTest):
    """[TOOL-DEVEX-07] [TOOL-DEVEX-16] [TOOL-DEVEX-17] End-to-end hermetic multi-target orchestrator verification."""

    def test_TOOL_DEVEX_07_multitarget_orchestrator_e2e(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        copy_rels = ("config/agent_harness_contract.yaml", "meta_prompt.yaml", "docs/prompts/om_read.txt", "docs/prompts/om_plan.txt", "docs/prompts/om_write.txt", "docs/prompts/inv_read.txt", "docs/prompts/run_read.txt", "docs/prompts/inv_plan.txt", "docs/prompts/run_plan.txt", "docs/prompts/inv_write.txt", "docs/prompts/run_write.txt")
        sim_root = init_batch_sandbox_repo(
            self.tmp_path / "mt_e2e_sandbox",
            subdirs=("config", "docs/missions", "docs/prompts", "docs/ssot", "tmp", "modules/isfyou-builder/docs/missions", "modules/isfyou-builder/docs/prompts", "modules/isfyou-builder/tmp", "orchestrator/docs/missions"),
            copy_from_repo=(repo_root, copy_rels), write_prompt_initio=True, init_git=True,
        )
        c_p = sim_root / "config/agent_harness_contract.yaml"
        c_doc: Dict[str, Any] = yaml.safe_load(c_p.read_text(encoding="utf-8"))
        assert c_doc["workspace_targets"]["targets"]["isfyou-builder"]["docker_container"] == "isfyou-builder"
        c_doc["workspace_targets"]["targets"]["isfyou-builder"]["docker_container"] = None
        c_p.write_text("# config/agent_harness_contract.yaml\n" + yaml.safe_dump(c_doc, sort_keys=False), encoding="utf-8")
        mod_root = sim_root / "modules/isfyou-builder"
        (mod_root / "docs/missions/050_mod_jit.md").write_text(render_canonical_om("docs/missions/050_mod_jit.md", "050", mode="WRITE_COMMIT", title="Module JIT Demo"), encoding="utf-8")
        (mod_root / "docs/prompts/inv_write.txt").write_text("CUSTOM_MODULE_INV_WRITE_PROMPT\n- BUILD={BUILD_ID}\n", encoding="utf-8")
        (sim_root / "docs/missions/060_geo_seed.md").write_text(render_canonical_om("docs/missions/060_geo_seed.md", "060", mode="WRITE_COMMIT", title="Geo Seed"), encoding="utf-8")
        (sim_root / "docs/missions/020_plan_high_cross.md").write_text(render_canonical_om("docs/missions/020_plan_high_cross.md", "020", mode="READ_ONLY_PLAN", title="Cross Plan"), encoding="utf-8")
        for gcmd in (["git", "add", "-A"], ["git", "commit", "-q", "-m", "seed multitarget"]):
            subprocess.run(gcmd, cwd=str(sim_root), check=True)
        head_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(sim_root), capture_output=True, text=True, check=True).stdout.strip()
        sched = BatchSchedulerTool(root_dir=sim_root)

        # 1. JIT planning & materialization for target=isfyou-builder
        b_mod = sched.plan_batch("050", lot_override=501, auto_start=False, target="isfyou-builder")
        assert not b_mod.exists(), "[TOOL-DEVEX-07] JIT plan_batch must create 0 capsule directory at t0"
        q_mod = next(r for r in sched.read_queue_rows() if str(r["batch_id"]) == b_mod.name)
        assert q_mod["materialized"] is False
        assert q_mod["enqueued_paths"] == "modules/isfyou-builder/docs/missions/050_mod_jit.md"
        assert 'target="isfyou-builder"' in str(q_mod["launch_command"])

        sched.materialize_batch(b_mod.name)
        plan_mod = yaml.safe_load((b_mod / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert plan_mod["target"] == "isfyou-builder" and plan_mod["target_root_rel"] == "modules/isfyou-builder"
        assert plan_mod["docker_container"] is None and plan_mod["target_runs"] == []
        lot_ctx = (b_mod / "LOT_CONTEXT.md").read_text(encoding="utf-8")
        assert "**target**: `isfyou-builder`" in lot_ctx and "**target_root**: `modules/isfyou-builder`" in lot_ctx
        step_mod = b_mod / "01__050_mod_jit"
        draft_mod = (step_mod / "draft.md").read_text(encoding="utf-8")
        assert "MODULE_ONLY" in draft_mod and "make iso-activate" not in draft_mod and "make etl" not in draft_mod
        assert 'target="isfyou-builder"' in (b_mod / "batch_plan_command.txt").read_text(encoding="utf-8")
        assert 'target="isfyou-builder"' in sched.format_batch_replay_command(b_mod)

        # 2. Module prompt resolution with orchestrator fallback
        assert "CUSTOM_MODULE_INV_WRITE_PROMPT" in (step_mod / "inv.txt").read_text(encoding="utf-8")
        assert (step_mod / "run.txt").read_text(encoding="utf-8") == (sim_root / "docs/prompts/run_write.txt").read_text(encoding="utf-8")

        # 3. run_batch.sh (bash -n on module, geo-etl & docker_container variants) + pre-commit check-scope
        b_geo = sched.plan_batch("060", lot_override=502, auto_start=False)
        sched.materialize_batch(b_geo.name)
        b_dk = sim_root / "data/batches/ISO_20261223_010000_lot503.0"
        b_dk.mkdir(parents=True, exist_ok=True)
        dk_spec: Dict[str, Any] = {**sched.resolve_target_spec(sim_root, "isfyou-builder"), "docker_container": "isfyou-builder-box", "smoke_command": "pytest -q"}
        dk_sh_p = sched.render_run_batch_script(b_dk, "ssot", [("01", "050", "mod_jit", mod_root / "docs/missions/050_mod_jit.md")], target_spec=dk_spec)
        for sh_p in (b_mod / "run_batch.sh", b_geo / "run_batch.sh", dk_sh_p):
            subprocess.run(["bash", "-n", str(sh_p)], check=True)
        mod_sh = (b_mod / "run_batch.sh").read_text(encoding="utf-8")
        dk_sh = dk_sh_p.read_text(encoding="utf-8")
        assert "unset MAKEFLAGS MFLAGS MAKEOVERRIDES MAKELEVEL lot ids timeout idle_timeout target" in mod_sh
        assert "TARGET_NAME=isfyou-builder" in mod_sh and "sync_repo_tree(Path(sys.argv[1]), version='ssot')" in mod_sh
        assert mod_sh.count('${TARGET_ARGS[@]+"${TARGET_ARGS[@]}"}') == 3
        qa_if_block = mod_sh.split('      if [ "${TARGET_NAME}" = "geo-etl" ]; then\n', 1)[1].split("      fi\n", 1)[0]
        qa_else_branch = qa_if_block.split("      else\n", 1)[1]
        assert "check_qa.py --check-stamp" not in qa_else_branch and "MOD_QA_CMD" in qa_else_branch
        cs_cmd = 'python3 tools/batch_scheduler.py check-scope --target "${TARGET_NAME}"'
        assert cs_cmd in mod_sh and mod_sh.index(cs_cmd) < mod_sh.index("git add -A && git commit")
        assert mod_sh.count('--target "${TARGET_NAME}"') >= 5
        assert "docker inspect -f '{{.State.Running}}' \"${TARGET_DOCKER_CONTAINER}\"" in mod_sh
        assert "TARGET_DOCKER_CONTAINER=isfyou-builder-box" in dk_sh and "AgyDockerExecMixin.run_container_command" in dk_sh

        mod_spec, geo_spec, orch_spec = sched.resolve_target_spec(sim_root, "isfyou-builder"), sched.resolve_target_spec(sim_root, "geo-etl"), sched.resolve_target_spec(sim_root, "orchestrator")
        assert orch_spec["root_rel"] == "orchestrator" and orch_spec["docker_container"] is None and orch_spec["supports_etl_replay"] is False
        (mod_root / "in_scope.py").write_text("X = 1\n", encoding="utf-8")
        with patch.dict(os.environ, _isolated_batch_env(sim_root), clear=False):
            assert batch_main(["check-scope", "--target", "isfyou-builder"]) == 0
            assert sched.assert_git_scope_confinement(sim_root, mod_spec) == ["modules/isfyou-builder/in_scope.py"]
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                batch_main(["check-scope", "--target", "geo-etl"])
        (mod_root / "in_scope.py").unlink()
        (sim_root / "orchestrator/orch_only.py").write_text("O = 1\n", encoding="utf-8")
        with patch.dict(os.environ, _isolated_batch_env(sim_root), clear=False):
            assert batch_main(["check-scope", "--target", "orchestrator"]) == 0 and sched.assert_git_scope_confinement(sim_root, orch_spec) == ["orchestrator/orch_only.py"]
            for bad_t in ("geo-etl", "isfyou-builder"):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                    batch_main(["check-scope", "--target", bad_t])
        (sim_root / "orchestrator/orch_only.py").unlink()
        (sim_root / "tracked.py").write_text("# root leak\n", encoding="utf-8")
        with patch.dict(os.environ, _isolated_batch_env(sim_root), clear=False):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                batch_main(["check-scope", "--target", "isfyou-builder"])
            assert sched.assert_git_scope_confinement(sim_root, geo_spec) == ["tracked.py"]
        subprocess.run(["git", "checkout", "-q", "--", "tracked.py"], cwd=str(sim_root), check=True)

        # 4. Cross-target sequential spawn geo-etl -> isfyou-builder -> geo-etl + Fail-Fast rejections + .gitignore
        orch_ok_rep = f"{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n  - slug: orch_ok\n    target: orchestrator\n    title: Orch\n    context_source: S\n    objectives: [O]\n    target_files: [orchestrator/tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: make check-q\n```\n{AUTO_PLAN_END_MARKER}\n"
        orch_ok_m = BatchAutoSpawnMixin.extract_auto_plan_manifest(orch_ok_rep, root_dir=sim_root)
        assert orch_ok_m is not None and orch_ok_m["missions"][0]["target"] == "orchestrator"
        bad_manifests = [
            "mode: WRITE_COMMIT\nmissions:\n  - slug: mix\n    target: geo-etl\n    title: Mix\n    context_source: S\n    objectives: [O]\n    target_files: [tools/a.py, modules/isfyou-builder/b.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: make check-q\n",
            "mode: WRITE_COMMIT\nmissions:\n  - slug: m_etl\n    target: isfyou-builder\n    title: Etl\n    context_source: S\n    objectives: [O]\n    target_files: [modules/isfyou-builder/a.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n",
            "mode: WRITE_COMMIT\nmissions:\n  - slug: m_noqa\n    target: isfyou-builder\n    title: NoQa\n    context_source: S\n    objectives: [O]\n    target_files: [modules/isfyou-builder/a.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: pytest -q\n",
            "mode: WRITE_COMMIT\nmissions:\n  - slug: g_orch\n    target: geo-etl\n    title: GeoOrch\n    context_source: S\n    objectives: [O]\n    target_files: [orchestrator/tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: make check-q\n",
            "mode: WRITE_COMMIT\nmissions:\n  - slug: o_etl\n    target: orchestrator\n    title: OrchEtl\n    context_source: S\n    objectives: [O]\n    target_files: [orchestrator/tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n",
            "mode: WRITE_COMMIT\nmissions:\n  - slug: o_leak\n    target: orchestrator\n    title: OrchLeak\n    context_source: S\n    objectives: [O]\n    target_files: [tools/a.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: make check-q\n",
            "mode: WRITE_COMMIT\nmissions:\n  - slug: o_noqa\n    target: orchestrator\n    title: OrchNoQa\n    context_source: S\n    objectives: [O]\n    target_files: [orchestrator/tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: pytest -q\n",
        ]
        for bad_yml in bad_manifests:
            rep_bad = f"{AUTO_PLAN_START_MARKER}\n```yaml\n{bad_yml}```\n{AUTO_PLAN_END_MARKER}\n"
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                BatchAutoSpawnMixin.extract_auto_plan_manifest(rep_bad, root_dir=sim_root)

        (sim_root / ".gitignore").write_text("data/\ntmp/\ndocs/missions/062_*.md\n", encoding="utf-8")
        for gcmd in (["git", "add", ".gitignore"], ["git", "commit", "-q", "-m", "ignore 062"]):
            subprocess.run(gcmd, cwd=str(sim_root), check=True)
        b_parent = sched.plan_batch("020", lot_override=500, auto_start=False, target="geo-etl")
        sched.materialize_batch(b_parent.name)
        cross_manifest = (
            f"# Parent Plan\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n"
            "  - slug: geo_first\n    target: geo-etl\n    title: Geo First\n    context_source: S\n"
            "    objectives: [O1]\n    target_files: [tools/a.py]\n    ssot_specs: [TOOL-DEVEX-07]\n"
            "    requires_etl_replay: false\n    validation_cmd: make check-q\n"
            "  - slug: mod_mid\n    target: isfyou-builder\n    title: Mod Mid\n    context_source: S\n"
            "    objectives: [O2]\n    target_files: [modules/isfyou-builder/core/app.py]\n    ssot_specs: [TOOL-DEVEX-07]\n"
            "    requires_etl_replay: false\n    validation_cmd: make check-q\n"
            "  - slug: geo_last\n    target: geo-etl\n    title: Geo Last\n    context_source: S\n"
            "    objectives: [O3]\n    target_files: [tools/b.py]\n    ssot_specs: [TOOL-DEVEX-07]\n"
            "    requires_etl_replay: false\n    validation_cmd: make check-q\n"
            f"```\n{AUTO_PLAN_END_MARKER}\n"
        )
        (b_parent / "01__020_plan_high_cross/final_report.md").write_text(cross_manifest, encoding="utf-8")
        with patch.object(sched, "get_active_worker_pid", return_value=os.getpid()), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_repo_tree"):
            sp_res = sched.spawn_plan_from_report(b_parent, "01", auto_start=False)
        assert sp_res is not None and sp_res["mission_ids"] == ["061", "051", "062"]
        m51_txt = (mod_root / "docs/missions/051_mod_mid.md").read_text(encoding="utf-8")
        assert m51_txt.startswith("# docs/missions/051_mod_mid.md\n") and "- **Target** : `isfyou-builder`" in m51_txt
        q_all = sched.read_queue_rows()
        p_idx = next(i for i, r in enumerate(q_all) if str(r["batch_id"]) == b_parent.name)
        df_children = q_all[p_idx + 1 : p_idx + 4]
        assert [(int(r["lot"]), int(r["lot_minor"]), str(r["mission_ids"])) for r in df_children] == [(500, 1, "061"), (500, 2, "051"), (500, 3, "062")]
        assert 'target="isfyou-builder"' not in str(df_children[0]["launch_command"]) and 'target="isfyou-builder"' in str(df_children[1]["launch_command"]) and 'target="isfyou-builder"' not in str(df_children[2]["launch_command"])
        committed = sorted(ln.strip() for ln in subprocess.run(["git", "show", "--name-only", "--pretty=", "HEAD"], cwd=str(sim_root), capture_output=True, text=True, check=True).stdout.splitlines() if ln.strip())
        assert committed == ["docs/missions/061_geo_first.md", "modules/isfyou-builder/docs/missions/051_mod_mid.md"]

        # 5. BatchSsotPublishMixin deterministic skip reason='module_target'
        with patch("tools.mixins.batch_scheduler.mixin_batch_ssot_publish.PublishSsotTool") as m_pub:
            pub_res = sched.maybe_auto_publish_ssot(b_mod.name, b_mod, pre_lot_head=head_sha, master_log=b_mod / "batch_master.log")
            assert pub_res == {"status": "skipped", "reason": "module_target"}
            assert f"⏭️ [SSOT AUTO-PUBLISH] Skipped for {b_mod.name} (module_target)." in (b_mod / "batch_master.log").read_text(encoding="utf-8")
            m_pub.assert_not_called()

        # 6. Pre-container bootstrap, Tier-1 spawn default_target, build_self_heal_prompt abs/rel, AWS redaction & resume_context.md
        for tree_v in (None, "ssot"):
            t_out = sync_repo_tree(mod_root, version=tree_v)
            assert t_out == mod_root / "tmp/repo_tree.txt" and t_out.is_file() and t_out.stat().st_size > 0
        b_t1 = sim_root / "data/batches/ISO_20261223_020000_lot504.0"
        s_t1 = b_t1 / "01__050_mod_plan"
        s_t1.mkdir(parents=True, exist_ok=True)
        (b_t1 / "batch_plan.yaml").write_text("batch_id: ISO_20261223_020000_lot504.0\ntarget: isfyou-builder\n", encoding="utf-8")
        t1_rep = s_t1 / "final_report.md"
        t1_rep.write_text(f"{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n  - slug: mod_t1\n    title: T1 <slug>\n    context_source: S\n    objectives: [O1]\n    target_files: [modules/isfyou-builder/core/app.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: make check-q\n```\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
        t1_res = sched.apply_tier1_deterministic_heal("spawn", "READ_ONLY_PLAN", b_t1, "01", target_path=t1_rep, stderr_text="Unresolved angle placeholder")
        assert t1_res["healed"] is True and t1_res["event"]["action"] == "sanitize_and_rewrite_atomic" and "{slug}" in t1_rep.read_text(encoding="utf-8")

        loc_sh_prompt = sched.build_self_heal_prompt("run", "WRITE_COMMIT", "01", "mod_jit", b_mod, 1, root_dir=sim_root, target_spec=mod_spec)
        dk_sh_prompt = sched.build_self_heal_prompt("run", "WRITE_COMMIT", "01", "mod_jit", b_mod, 1, root_dir=sim_root, target_spec=dk_spec)
        assert f"step_dir={step_mod.resolve().as_posix()}" in loc_sh_prompt and f"step_dir={step_mod.relative_to(sim_root).as_posix()}" in dk_sh_prompt

        aws_tok, aws_sec = "AKIA" + "0123456789ABCDEF", "aws_secret_access_key=SyntheticSecretToken99"
        orig_sub_run = subprocess.run
        local_sub_fx: Any = lambda *a, **kw: orig_sub_run(*a, **kw) if (a and a[0] and a[0][0] == "git") else SimpleNamespace(returncode=0, stdout=f"fixed {aws_tok}\n", stderr=aws_sec)
        with patch.object(AgySettingsMixin, "_resolve_agy_binary", return_value="agy"), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.subprocess.run", side_effect=local_sub_fx) as m_sub:
            rc_local = sched.run_self_heal_recovery(b_mod, "01", "mod_jit", "qa", "WRITE_COMMIT", 1, stderr_text="AssertionError: local qa fail", target="isfyou-builder", max_attempts=1)
        non_git_calls = [c for c in m_sub.call_args_list if c.args[0][0] != "git"]
        assert rc_local == 0 and len(non_git_calls) == 2
        c0_args, c0_kw = non_git_calls[0].args[0], non_git_calls[0].kwargs
        c1_args, c1_kw = non_git_calls[1].args[0], non_git_calls[1].kwargs
        assert c0_args[0] == "agy" and "--print" in c0_args and c1_args == ["sh", "-c", "make check-q"]
        assert c0_kw["cwd"] == str(mod_root.resolve()) and c1_kw["cwd"] == str(mod_root.resolve())
        assert c0_kw["env"]["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null"
        assert c0_kw["env"]["PYTHONPATH"] == str(mod_root.resolve()) and c0_kw["env"]["BATCH_SELF_HEAL_ACTIVE"] == "1"
        heal_log_txt = (step_mod / "heal_attempt1.log").read_text(encoding="utf-8")
        assert aws_tok not in heal_log_txt and "SyntheticSecretToken99" not in heal_log_txt and "[REDACTED_AWS_ACCESS_KEY_ID]" in heal_log_txt and "[REDACTED_AWS_SECRET]" in heal_log_txt
        assert (step_mod / "run_thinking.log").read_text(encoding="utf-8") == ""
        assert read_self_heal_events(b_mod)[-1]["verdict"] == "RECOVERED"

        c_doc["workspace_targets"]["targets"]["isfyou-builder"]["docker_container"] = "isfyou-builder-box"
        c_doc["workspace_targets"]["targets"]["isfyou-builder"]["smoke_command"] = "pytest -q"
        c_p.write_text("# config/agent_harness_contract.yaml\n" + yaml.safe_dump(c_doc, sort_keys=False), encoding="utf-8")
        for gcmd in (["git", "add", "config/agent_harness_contract.yaml"], ["git", "commit", "-q", "-m", "enable docker target"]):
            subprocess.run(gcmd, cwd=str(sim_root), check=True)
        with patch.object(AgyDockerExecMixin, "run_container_command", return_value=SimpleNamespace(returncode=0, stdout=f"ok {aws_tok}", stderr=aws_sec)) as m_dk:
            rc_dk = sched.run_self_heal_recovery(b_mod, "01", "mod_jit", "qa", "WRITE_COMMIT", 1, stderr_text="AssertionError: dk fail", target="isfyou-builder", max_attempts=1)
        assert rc_dk == 0 and m_dk.call_count == 2
        dk_heal_txt = (step_mod / "heal_attempt1.log").read_text(encoding="utf-8")
        assert aws_tok not in dk_heal_txt and "SyntheticSecretToken99" not in dk_heal_txt and "[REDACTED_AWS_ACCESS_KEY_ID]" in dk_heal_txt and "[REDACTED_AWS_SECRET]" in dk_heal_txt
        dk0_args, dk0_kw = m_dk.call_args_list[0].args, m_dk.call_args_list[0].kwargs
        dk1_args, dk1_kw = m_dk.call_args_list[1].args, m_dk.call_args_list[1].kwargs
        assert dk0_args[0] == "isfyou-builder-box" and dk0_args[1][0] == "agy" and "--print" in dk0_args[1]
        assert dk0_kw["workdir"] == "/app" and dk0_kw["extra_env"] == {"BATCH_SELF_HEAL_ACTIVE": "1"}
        assert dk1_args == ("isfyou-builder-box", "make check-q && pytest -q") and dk1_kw["workdir"] == "/app"

        breach_fn: Any = lambda **kw: ((sim_root / "tracked.py").write_text("# breach\n", encoding="utf-8"), 0)[1]
        rc_br = sched.run_self_heal_recovery(b_mod, "01", "mod_jit", "qa", "WRITE_COMMIT", 1, stderr_text="AssertionError: breach", target="isfyou-builder", max_attempts=1, tier2_runner=breach_fn)
        assert rc_br == 1
        last_ev = read_self_heal_events(b_mod)[-1]
        assert last_ev["reason"] == "target_scope_confinement_breach" and last_ev["verdict"] == "FATAL"
        subprocess.run(["git", "checkout", "-q", "--", "tracked.py"], cwd=str(sim_root), check=True)

        (mod_root / "tmp/last_error_report.txt").write_text("MOD_ERR_SENTINEL_E2E\n", encoding="utf-8")
        ctx_p = sched.prepare_resume_context(b_mod, q_mod, attempt_label="auto_resume_1", exit_code=1, error_reason="qa_failed")
        assert ctx_p is not None and ctx_p.is_file()
        ctx_txt = ctx_p.read_text(encoding="utf-8")
        assert len(ctx_txt) <= 2500 and "MOD_ERR_SENTINEL_E2E" in ctx_txt

        # 7. Global non-regression & SSOT byte/line ceilings
        assert len(BATCH_QUEUE_SCHEMA.names) == 29 and len(BATCH_STATE_SCHEMA.names) == 13
        assert len(pq.read_schema(b_mod / "batch_state.parquet").names) == 13
        for p_name, exp_h in _EXPECTED_PFX_HASHES.items():
            pfx_h, pfx_r = BatchKvTelemetryMixin.compute_prefix_fingerprint((repo_root / f"docs/prompts/{p_name}.txt").read_text(encoding="utf-8"))
            assert pfx_h == exp_h and pfx_r > 85.0
        for rel_spec in ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml"):
            sp_p = repo_root / rel_spec
            assert len(sp_p.read_text(encoding="utf-8").splitlines()) <= 45 and sp_p.stat().st_size <= 24_576
        runbook_p = repo_root / "docs/guides/devex_batch/agy_batch_debugging_and_recovery.md"
        assert len(runbook_p.read_text(encoding="utf-8").splitlines()) <= 400
