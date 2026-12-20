# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_build_id_sync_and_spawn_om.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates dynamic QUEUED build_id sync, worker lock, resolve_lot_build_id precedence, 6-section auto-spawn OM, duplicate slug guard, git reset rollback & clean CLI errors."""

import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, AgyPromptContractMixin
from tools.mixins.om_manager import OM_CANONICAL_SECTIONS
from tools.om_manager import OmManagerTool

_VCMD = 'python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-11-18.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_ref'


class TestToolDevex07BuildIdSyncAndSpawnOm(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] End-to-end verification of build_id rank synchronization, worker locking, and 6-section auto-spawn alignment."""

    def test_TOOL_DEVEX_07_build_id_sync_and_spawn_om(self) -> None:
        sim_root = self.tmp_path / "build_id_spawn_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        (sim_root / "docs/missions/009_audit_plan.md").write_text(render_canonical_om("docs/missions/009_audit_plan.md", "009", mode="READ_ONLY_PLAN", title="Audit Plan"), encoding="utf-8")
        (sim_root / "docs/missions/001_write_task.md").write_text(render_canonical_om("docs/missions/001_write_task.md", "001", mode="WRITE_COMMIT", title="Write Task"), encoding="utf-8")

        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d200_0 = tool.plan_batch("009", lot_override=200, auto_start=False, materialize=True)
            tool.mutate_queue_row(d200_0.name, updates={"status": "DONE"})
            tool.update_step_state(d200_0, "01", "DONE", exit_code=0, commit_sha="READ_ONLY_PLAN")
            d201_0 = tool.plan_batch("001", lot_override=201, auto_start=False, materialize=True)
        assert [(r["batch_id"], r["build_id"]) for r in tool.read_queue_rows()] == [(d200_0.name, "b1-lot200.0"), (d201_0.name, "b2-lot201.0")]

        # 1. Collision lot200.1/lot201.0 fixed by dynamic QUEUED build_id recalc + --head / --after shifts (non-QUEUED immutable)
        rep_200 = d200_0 / "01__009_audit_plan/final_report.md"
        rep_200.write_text(
            f"<!-- final_report.md -->\n# Audit 009\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n"
            f"  - slug: fix_rank_drift\n    title: Fix Rank Drift\n    context_source: Audit 009 Axe 3\n"
            f"    objectives: [Recalculate build_id on QUEUED rows]\n    target_files: [tools/mixins/batch_scheduler/mixin_batch_hierarchy.py]\n"
            f"    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n```\n{AUTO_PLAN_END_MARKER}\n",
            encoding="utf-8",
        )
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_repo_tree"):
            sp = tool.spawn_plan_from_report(d200_0, "01", report_path=rep_200, auto_start=False)
        assert sp is not None and len(sp["child_batch_dirs"]) == 1
        d200_1 = tool.materialize_batch(Path(sp["child_batch_dirs"][0]).name)
        q_after_spawn = tool.read_queue_rows()
        assert [(r["batch_id"], r["build_id"], r["status"]) for r in q_after_spawn] == [
            (d200_0.name, "b1-lot200.0", "DONE"), (d200_1.name, "b2-lot200.1", "QUEUED"), (d201_0.name, "b3-lot201.0", "QUEUED"),
        ]
        assert len({r["build_id"].split("-")[0] for r in q_after_spawn}) == 3
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d202_0 = tool.plan_batch("001", lot_override=202, head=True, auto_start=False, materialize=True)
            d203_0 = tool.plan_batch("001", lot_override=203, after="200.1", auto_start=False, materialize=True)
        q_after_prio = tool.read_queue_rows()
        assert [(r["batch_id"], r["build_id"]) for r in q_after_prio] == [
            (d200_0.name, "b1-lot200.0"), (d202_0.name, "b2-lot202.0"), (d200_1.name, "b3-lot200.1"), (d203_0.name, "b4-lot203.0"), (d201_0.name, "b5-lot201.0"),
        ]

        # 2. Auto-spawned mission matches L1..L4 + 6 canonical sections and passes OmManagerTool.lint_mission_file == []
        spawned_md = sim_root / "docs/missions/050_fix_rank_drift.md"
        assert spawned_md.is_file()
        sp_txt = spawned_md.read_text(encoding="utf-8")
        assert sp_txt.splitlines()[:4] == [
            "# docs/missions/050_fix_rank_drift.md",
            "# Mission 050 [WRITE_COMMIT] — Fix Rank Drift",
            "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->",
            "<!-- OM_TEMPLATE: om_write -->",
        ]
        h2_secs = [ln[3:].strip() for ln in sp_txt.splitlines() if ln.startswith("## ")]
        assert h2_secs == list(OM_CANONICAL_SECTIONS)
        om_linter = OmManagerTool(root_dir=sim_root)
        assert om_linter.lint_mission_file(spawned_md, preflight=False) == []
        assert om_linter.lint_mission_file(spawned_md, preflight=True) == []

        # 3. Real bash check of render_run_batch_script() L154 with & without BATCH_BUILD_ID + worker atomic lock & FAILED preservation
        sh_201 = (d201_0 / "run_batch.sh").read_text(encoding="utf-8")
        subprocess.run(["bash", "-n", (d201_0 / "run_batch.sh").as_posix()], check=True)
        env_line = next(ln for ln in sh_201.splitlines() if ln.startswith('ROOT_DIR="'))
        base_sh_env = {k: v for k, v in os.environ.items() if k not in ("BATCH_BUILD_ID", "GEO_ETL_BUILD_ID")}
        out_default = subprocess.run(["bash", "-c", f'{env_line}; printf "%s|%s" "$BUILD_ID" "$GEO_ETL_BUILD_ID"'], env=base_sh_env, capture_output=True, text=True, check=True).stdout
        out_override = subprocess.run(["bash", "-c", f'{env_line}; printf "%s|%s" "$BUILD_ID" "$GEO_ETL_BUILD_ID"'], env={**base_sh_env, "BATCH_BUILD_ID": "b5-lot201.0"}, capture_output=True, text=True, check=True).stdout
        assert out_default == "b2-lot201.0|b2-lot201.0" and out_override == "b5-lot201.0|b5-lot201.0"

        for bdir, rc_code in ((d202_0, 0), (d200_1, 0), (d203_0, 1), (d201_0, 0)):
            sp_sh = bdir / "run_batch.sh"
            sp_sh.write_text(f'#!/usr/bin/env bash\necho "B=${{BATCH_BUILD_ID:-}}|G=${{GEO_ETL_BUILD_ID:-}}"\nexit {rc_code}\n', encoding="utf-8")
            os.chmod(sp_sh, 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.run_worker_loop() == 1
        assert "B=b3-lot200.1|G=b3-lot200.1" in (d200_1 / "batch_master.log").read_text(encoding="utf-8")
        assert yaml.safe_load((d200_1 / "batch_plan.yaml").read_text(encoding="utf-8"))["build_id"] == "b3-lot200.1"
        ctx_200_1 = (d200_1 / "LOT_CONTEXT.md").read_text(encoding="utf-8")
        assert "**build_id**: `b3-lot200.1`" in ctx_200_1 and f"data/batches/{d200_0.name}/01__009_audit_plan/final_report.md" in ctx_200_1
        assert not list(d200_1.glob("batch_plan.yaml.tmp.*"))
        q_mid = {r["batch_id"]: r for r in tool.read_queue_rows()}
        assert q_mid[d200_1.name]["build_id"] == "b3-lot200.1" and q_mid[d203_0.name]["status"] == "FAILED" and q_mid[d203_0.name]["build_id"] == "b4-lot203.0"

        # Prepend a DONE row (rank 50) shifting d203_0 to rank 5 and d201_0 (QUEUED) to rank 6: FAILED resume preserves b4-lot203.0 while QUEUED d201_0 locks b6-lot201.0
        extra_done = {**q_mid[d200_0.name], "batch_id": "ISO_20261212_000001_lot199.0", "lot": 199, "lot_minor": 0, "status": "DONE", "queue_rank": 50.0, "build_id": "b1-lot199.0"}
        tool.write_queue_parquet_atomic([extra_done, *tool.read_queue_rows()])
        (d203_0 / "run_batch.sh").write_text('#!/usr/bin/env bash\necho "RESUME_B=${BATCH_BUILD_ID:-}|G=${GEO_ETL_BUILD_ID:-}"\nexit 0\n', encoding="utf-8")
        os.chmod(d203_0 / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(d203_0.name, bg=False) == 0
        assert "RESUME_B=b4-lot203.0|G=b4-lot203.0" in (d203_0 / "batch_master.log").read_text(encoding="utf-8")
        assert "B=b6-lot201.0|G=b6-lot201.0" in (d201_0 / "batch_master.log").read_text(encoding="utf-8")
        assert yaml.safe_load((d201_0 / "batch_plan.yaml").read_text(encoding="utf-8"))["build_id"] == "b6-lot201.0"
        assert "**build_id**: `b6-lot201.0`" in (d201_0 / "LOT_CONTEXT.md").read_text(encoding="utf-8")

        # 4. Precedence of resolve_lot_build_id(): matching GEO_ETL_BUILD_ID > batch_queue.parquet > stale batch_plan.yaml
        stale_plan = yaml.safe_load((d201_0 / "batch_plan.yaml").read_text(encoding="utf-8"))
        stale_plan["build_id"] = "b2-lot201.0"
        (d201_0 / "batch_plan.yaml").write_text(yaml.safe_dump(stale_plan, sort_keys=False), encoding="utf-8")
        with patch.dict(os.environ, base_sh_env, clear=True):
            assert tool.resolve_lot_build_id(d201_0) == "b6-lot201.0"
        with patch.dict(os.environ, {**base_sh_env, "GEO_ETL_BUILD_ID": "b99-lot200.0"}, clear=True):
            assert tool.resolve_lot_build_id(d201_0) == "b6-lot201.0"
        with patch.dict(os.environ, {**base_sh_env, "GEO_ETL_BUILD_ID": "b88-lot201.0"}, clear=True):
            assert tool.resolve_lot_build_id(d201_0) == "b88-lot201.0"
        (sim_root / "data/batches/batch_queue.parquet").unlink()
        with patch.dict(os.environ, base_sh_env, clear=True):
            assert tool.resolve_lot_build_id(d201_0) == "b2-lot201.0"

        # 5. Fail-Fast rejection on duplicate slug inside AUTO_PLAN_MANIFEST
        dup_manifest = (
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n"
            f"  - slug: dup_slug\n    title: A\n    context_source: C\n    objectives: [O]\n    target_files: [tools/a.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n"
            f"  - slug: dup_slug\n    title: B\n    context_source: C\n    objectives: [O]\n    target_files: [tools/b.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n"
            f"{AUTO_PLAN_END_MARKER}\n"
        )
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Duplicate mission slug 'dup_slug'"):
            tool.extract_auto_plan_manifest(dup_manifest)

        # 6. Real Git index rollback (git reset -q HEAD --) when git commit fails (pre-commit hook exit 1)
        git_root = self.tmp_path / "git_hook_fail_repo"
        (git_root / "docs/missions").mkdir(parents=True, exist_ok=True)
        m09 = git_root / "docs/missions/009_audit_plan.md"
        m09.write_text(render_canonical_om("docs/missions/009_audit_plan.md", "009", mode="READ_ONLY_PLAN", title="Audit Plan"), encoding="utf-8")
        for gcmd in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["add", "."], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", *gcmd], cwd=str(git_root), check=True, capture_output=True)
        hook_p = git_root / ".git/hooks/pre-commit"
        hook_p.write_text("#!/bin/sh\necho 'hook_rejected' >&2\nexit 1\n", encoding="utf-8")
        os.chmod(hook_p, 0o755)
        m09.write_text(render_canonical_om("docs/missions/009_audit_plan.md", "009", mode="READ_ONLY_PLAN", title="Audit Plan", note="Edited"), encoding="utf-8")
        g_bdir = git_root / "data/batches/ISO_20261212_120000_lot30.0"
        g_bdir.mkdir(parents=True, exist_ok=True)
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*Parent plan commit failed"):
            BatchSchedulerTool(root_dir=git_root).commit_parent_plan_missions(g_bdir, "01", [m09], parent_slug="audit_plan")
        staged_after = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(git_root), capture_output=True, text=True, check=True).stdout.strip()
        assert staged_after == ""

        # 7. Clean CLI error handling in tools/batch_spawn_plan.py (exit 1, "❌ ", [TOOL-DEVEX-07], no Traceback)
        repo_root = Path(__file__).resolve().parents[3]
        cli_env = _isolated_batch_env(sim_root)
        cli_env.pop("PYTHONPATH", None)
        bad_rep = d200_0 / "01__009_audit_plan/bad_report.md"
        bad_rep.write_text("<!-- bad_report.md -->\n# Missing manifest\n", encoding="utf-8")
        err_proc = subprocess.run(
            [sys.executable, (repo_root / "tools/batch_spawn_plan.py").as_posix(), "--batch-dir", d200_0.as_posix(), "--seq", "01", "--report-file", bad_rep.as_posix()],
            cwd=str(self.tmp_path), env=cli_env, capture_output=True, text=True,
        )
        assert err_proc.returncode == 1 and err_proc.stderr.startswith("❌ ") and "[TOOL-DEVEX-07]" in err_proc.stderr and "Traceback" not in err_proc.stderr

        # 8. Pre-spawn anti-angle-placeholder guard (title/context_source/validation_cmd/objectives), {stage}/allowed CLI acceptance & SSOT meta_prompt injection
        q_snap, m_snap = tool.read_queue_rows(ensure_exists=False), sorted((sim_root / "docs/missions").glob("*.md"))
        bad_obj_txt = (
            f"<!-- rep.md -->\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n"
            f"  - slug: m_one\n    title: Valid First\n    context_source: C\n    objectives: [Keep clean]\n    target_files: [tools/a.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n"
            f"  - slug: m_two\n    title: Align CSV\n    context_source: C\n    objectives: ['Verify executor=exec_<stage> vs core/logic_<stage>.py']\n    target_files: [tools/b.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n```\n{AUTO_PLAN_END_MARKER}\n"
        )
        bad_title_txt = bad_obj_txt.replace("title: Valid First", "title: Align <stage> contracts").replace("exec_<stage>", "exec_{stage}").replace("logic_<stage>", "logic_{stage}")
        ok_angles_txt = bad_obj_txt.replace("exec_<stage>", "exec_{stage} for <stage_id>").replace("logic_<stage>", "logic_{stage}")
        bad_ctx_txt = ok_angles_txt.replace("context_source: C", "context_source: 'Audit <lot_src>'", 1)
        bad_vcmd_txt = ok_angles_txt.replace("release=2026-11-18.0", "release=<r>", 1)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Mission #2.*<stage>"):
            tool.extract_auto_plan_manifest(bad_obj_txt)
        for rep_name, payload, pat in (("bad_obj.md", bad_obj_txt, r"\[TOOL-DEVEX-07\].*Mission #2.*<stage>"), ("bad_title.md", bad_title_txt, r"\[TOOL-DEVEX-07\].*Mission #1.*<stage>"), ("bad_ctx.md", bad_ctx_txt, r"\[TOOL-DEVEX-07\].*Mission #1.*<lot_src>"), ("bad_vcmd.md", bad_vcmd_txt, r"\[TOOL-DEVEX-07\].*Mission #1.*<r>")):
            rep_bad = d200_0 / "01__009_audit_plan" / rep_name
            rep_bad.write_text(payload, encoding="utf-8")
            with patch.object(tool, "plan_batch") as m_plan, pytest.raises(ValueError, match=pat):
                tool.spawn_plan_from_report(d200_0, "01", report_path=rep_bad, auto_start=False)
            assert m_plan.call_count == 0 and tool.read_queue_rows(ensure_exists=False) == q_snap and sorted((sim_root / "docs/missions").glob("*.md")) == m_snap
        parsed_ok = tool.extract_auto_plan_manifest(ok_angles_txt)
        assert parsed_ok is not None and len(parsed_ok["missions"]) == 2
        ok_rep = d200_0 / "01__009_audit_plan/ok_angles.md"
        ok_rep.write_text(ok_angles_txt, encoding="utf-8")
        sp_dry = tool.spawn_plan_from_report(d200_0, "01", report_path=ok_rep, auto_start=False, dry_run=True)
        assert sp_dry is not None and len(sp_dry["mission_ids"]) == 2
        for mid, spec in zip(sp_dry["mission_ids"], parsed_ok["missions"]):
            md_txt = tool.render_spawned_mission_markdown(mid, spec, d200_0.name, f"data/batches/{d200_0.name}/01__009_audit_plan/final_report.md")
            assert om_linter.lint_mission_text(f"docs/missions/{mid}_{spec['slug']}.md", md_txt, preflight=True) == []
        asc = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))["auto_spawn_read_only_contract"]
        assert "placeholder_hygiene_rule" in asc and "{stage}" in asc["placeholder_hygiene_rule"] and "{stage}" in asc["split_1_to_n_rule"] and "{slug}" in asc["split_1_to_n_rule"]
        rop_prompt = AgyPromptContractMixin.build_consolidated_prompt("run", "ssot", "audit_plan", f"data/batches/{d200_0.name}/01__009_audit_plan/run_thinking.log", draft_file=d200_0 / "01__009_audit_plan/draft.md", prompts_dir=repo_root / "docs/prompts", prompt_file_rel=f"data/batches/{d200_0.name}/01__009_audit_plan/prompt_initio.txt")
        assert "{stage}" in rop_prompt and "{slug}" in rop_prompt and "chevrons" in rop_prompt
