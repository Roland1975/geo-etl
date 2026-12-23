# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_auto_spawn_read_only.py

from pathlib import Path
import subprocess, sys
from typing import Any, Dict, Optional
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq, pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, build_auto_plan_manifest_md, git_run, init_batch_sandbox_repo, render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchSchedulerTool
from tools.batch_spawn_plan import BatchSpawnPlanTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, MAX_NON_DOC_TARGET_FILES, MAX_SPAWN_DEPTH, REQUIRED_VALIDATION_CMD_TOKENS

_VCMD = 'python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T010600_2026-10-21.0_brussels_brussels'
_LEGACY_INITIO = "# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n"


class TestToolDevex07AutoSpawnReadOnly(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates READ_ONLY -> WRITE_COMMIT auto-spawn (max_spawn_depth=1), extraction guards, propagation, idempotence & rollback."""

    def test_TOOL_DEVEX_07_auto_spawn_read_only_chaining_and_guards(self) -> None:
        sim_root = init_batch_sandbox_repo(self.tmp_path / "auto_spawn_repo", subdirs=("docs/v1.62", "docs/prompts", "docs/missions", "data/batches", "data/runs"), prompts={"inv.txt": "INV {OM_SLUG}", "run.txt": "RUN {OM_SLUG}"}, missions=(("007", "audit_ro", "READ_ONLY", "Audit RO"), ("008", "write_parent", "WRITE_COMMIT", "Write Parent"), ("009", "audit_rop", "READ_ONLY_PLAN", "Audit ROP")))
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text(_LEGACY_INITIO, encoding="utf-8")
        run_ref = sim_root / "data/runs/ISO_20261126T235320_2026-10-21.0_brussels_brussels"; run_ref.mkdir(parents=True, exist_ok=True)

        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            parent_dir = tool.plan_batch("007,009", lot_override=10, runs_str=run_ref.name, inv_model="gemini-4-neon-high", run_model="gemini-4-neon-medium", timeout=5400.0, idle_timeout=600.0, auto_start=False, materialize=True)
            wc_dir = tool.plan_batch("008", lot_override=11, auto_start=False, materialize=True)
            eff_dir = tool.plan_batch("009", lot_override=12, inv_model="gemini-4-neon", run_model="gemini-4-neon", effort="high", timeout=7200.0, idle_timeout=900.0, auto_start=False, materialize=True)
        assert parent_dir.name.endswith("_lot10.0") and wc_dir.name.endswith("_lot11.0") and eff_dir.name.endswith("_lot12.0")
        for bdir, seq, sha in ((parent_dir, "01", "READ_ONLY"), (parent_dir, "02", "READ_ONLY_PLAN"), (wc_dir, "01", "abc1234"), (eff_dir, "01", "READ_ONLY_PLAN")):
            tool.update_step_state(bdir, seq, "DONE", exit_code=0, commit_sha=sha)
        parent_rep, parent_rep2, eff_rep = parent_dir / "01__007_audit_ro/final_report.md", parent_dir / "02__009_audit_rop/final_report.md", eff_dir / "01__009_audit_rop/final_report.md"

        def _mk(sl: str = "ok_slug", tf: Any = None, ss: Any = None, rep: Any = True, vc: str = _VCMD, mode: Optional[str] = "WRITE_COMMIT") -> str:
            m: Dict[str, Any] = {"slug": sl, "title": "t", "context_source": "c", "objectives": ["o"], "target_files": ["f"] if tf is None else tf, "ssot_specs": ["TOOL-DEVEX-07"] if ss is None else ss, "requires_etl_replay": rep, "validation_cmd": vc}
            return build_auto_plan_manifest_md([m], mode=mode, fenced=False)

        # 1. No-op when report is missing, lacks manifest, or mentions markers only in inline prose (Fail-Fast on READ_ONLY_PLAN)
        assert tool.spawn_plan_from_report(parent_dir, "01", auto_start=False) is None
        parent_rep.write_text("<!-- final_report.md -->\n# Audit without manifest\n", encoding="utf-8")
        assert tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False) is None
        prose_only = f"<!-- final_report.md -->\nInline mention of {AUTO_PLAN_START_MARKER} and {AUTO_PLAN_END_MARKER}.\n```markdown\n{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\n{AUTO_PLAN_END_MARKER}\n```\n"
        assert tool.extract_auto_plan_manifest(prose_only) is None
        parent_rep2.write_text(prose_only, encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*without mandatory AUTO_PLAN_MANIFEST_START"):
            tool.spawn_plan_from_report(parent_dir, "02", report_path=parent_rep2, auto_start=False)

        # 2. Fail-Fast rejections on malformed manifests, multi-block, nested START, iso_replay_rule & 1-to-N non-docs/ limit
        assert MAX_NON_DOC_TARGET_FILES == 15 and len(REQUIRED_VALIDATION_CMD_TOKENS) == 4
        files_16, files_15_plus_docs = [f"tools/f_{i}.py" for i in range(16)], [*(f"tools/f_{i}.py" for i in range(15)), "docs/guides/a.md", "docs/v1.62/yaml/specs/tool/TOOL_DEVEX_07.yaml"]
        bad_payloads = [
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions: []\n", f"{AUTO_PLAN_START_MARKER}\n: invalid: [yaml\n{AUTO_PLAN_END_MARKER}\n",
            build_auto_plan_manifest_md([{"slug": "x"}], mode="READ_ONLY", fenced=False),
            f"{AUTO_PLAN_START_MARKER}\n<!-- MODE: READ_ONLY -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: x\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\n<!-- MODE: READ_ONLY_PLAN -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: x\n{AUTO_PLAN_END_MARKER}\n",
            _mk(mode=None), _mk(sl="BAD-SLUG"), build_auto_plan_manifest_md([{"slug": "ok_slug", "title": "t", "context_source": "c"}], fenced=False),
            _mk(ss=[]), _mk(rep=False), _mk(rep="true"), _mk(sl="mega_lot", tf=files_16), _mk() + "\n" + _mk(sl="second_blk"),
            f"{AUTO_PLAN_START_MARKER}\n{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\n{AUTO_PLAN_END_MARKER}\n",
            _mk(vc="make etl && make capsule-inspect compare=ISO_ref"), _mk(vc="make iso-activate && make capsule-inspect compare=ISO_ref"),
            _mk(vc="make iso-activate && make etl && compare=ISO_ref"), _mk(vc="make iso-activate && make etl && make capsule-inspect"),
        ]
        for bad in bad_payloads:
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"): tool.extract_auto_plan_manifest(bad)
        parsed_b = tool.extract_auto_plan_manifest(_mk(sl="ok_boundary", tf=files_15_plus_docs))
        assert parsed_b is not None and len(parsed_b["missions"][0]["target_files"]) == 17

        # 3. Valid fenced YAML manifest preceded by inline prose & example markdown fence + dry_run=True
        valid_manifest = build_auto_plan_manifest_md([
            {"slug": "fix_alpha_gap", "title": "Fix Alpha Gap", "context_source": "Audit 007 Section 1", "objectives": ["Patch alpha handler"], "target_files": ["tools/batch_scheduler.py"], "ssot_specs": ["TOOL-DEVEX-07"], "requires_etl_replay": True, "validation_cmd": _VCMD},
            {"slug": "fix_beta_gap", "title": "Fix Beta Gap", "context_source": "Audit 007 Section 2", "objectives": ["Patch beta handler"], "target_files": ["tools/agy_run.py"], "ssot_specs": ["TOOL-DEVEX-04"], "requires_etl_replay": True, "validation_cmd": _VCMD},
        ], prefix=f"<!-- final_report.md -->\n# Audit Findings\nInline {AUTO_PLAN_START_MARKER} prose.\n```markdown\n{AUTO_PLAN_START_MARKER}\nmode: READ_ONLY\n{AUTO_PLAN_END_MARKER}\n```\n\n")
        parent_rep.write_text(valid_manifest, encoding="utf-8")
        dry_res = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, dry_run=True)
        assert dry_res is not None and dry_res["dry_run"] is True and dry_res["spawn_depth"] == 1 == MAX_SPAWN_DEPTH
        assert dry_res["mission_ids"] == ["050", "051"] and dry_res["child_batch_ids"] == [] and not (sim_root / "docs/missions/050_fix_alpha_gap.md").exists()

        # 4. Fail-Fast rejection when parent step is WRITE_COMMIT (not READ_ONLY)
        wc_rep = wc_dir / "01__008_write_parent/final_report.md"; wc_rep.write_text(valid_manifest, encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*not READ_ONLY"): tool.spawn_plan_from_report(wc_dir, "01", report_path=wc_rep, auto_start=False)

        # 5. Atomic rollback when plan_batch() fails on 2nd child (0 orphan mission .md, 0 partial child dir, 0 partial queue row)
        q_before_rb = [r["batch_id"] for r in tool.read_queue_rows()]
        orig_plan_batch, call_n = tool.plan_batch, {"i": 0}
        def _fail_on_second(*a: Any, **kw: Any) -> Path:
            call_n["i"] += 1
            if call_n["i"] == 2: raise RuntimeError("boom_on_second_child")
            return orig_plan_batch(*a, **kw)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch.object(tool, "plan_batch", side_effect=_fail_on_second):
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*boom_on_second_child"):
                tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False)
        assert not (sim_root / "docs/missions/050_fix_alpha_gap.md").exists() and not (sim_root / "docs/missions/051_fix_beta_gap.md").exists()
        assert not list((sim_root / "data/batches").glob("*_lot10.1")) and [r["batch_id"] for r in tool.read_queue_rows()] == q_before_rb

        # 6. Nominal auto-spawn + timeout/idle_timeout propagation (explicit_effort=None non-pollution) + explicit effort propagation
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            res = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False)
        assert res is not None and res["dry_run"] is False and res["spawn_depth"] == 1 and res["fail_fast_lot"] is True and res["mission_ids"] == ["050", "051"]
        m50 = sim_root / "docs/missions/050_fix_alpha_gap.md"
        assert m50.is_file() and (sim_root / "docs/missions/051_fix_beta_gap.md").is_file() and (sim_root / "tmp/repo_tree.txt").is_file()
        assert m50.read_text(encoding="utf-8").splitlines()[:3] == ["# docs/missions/050_fix_alpha_gap.md", "# Mission 050 [WRITE_COMMIT] — Fix Alpha Gap", "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->"]
        child1_dir, child2_dir = Path(res["child_batch_dirs"][0]), Path(res["child_batch_dirs"][1])
        assert child1_dir.name.endswith("_lot10.1") and child2_dir.name.endswith("_lot10.2") and res["child_batch_id"] == child1_dir.name
        for c_dir, exp_min in ((child1_dir, 1), (child2_dir, 2)):
            tool.materialize_batch(c_dir.name); c_plan = yaml.safe_load((c_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
            assert c_plan["lot"] == 10 and c_plan["lot_minor"] == exp_min and c_plan["parent_lot"] == 10 and c_plan["spawn_depth"] == 1 and c_plan["parent_batch_id"] == parent_dir.name and c_plan["parent_seq"] == "01"
            assert c_plan["build_id"].endswith(f"-lot10.{exp_min}") and f"**build_id**: `{c_plan['build_id']}`" in (c_dir / "LOT_CONTEXT.md").read_text(encoding="utf-8")
            assert c_plan["explicit_effort"] is None and c_plan["run_effort"] == "medium" and c_plan["timeout"] == 5400.0 and c_plan["idle_timeout"] == 600.0 and [r["run_id"] for r in c_plan["target_runs"]] == [run_ref.name]
            cmd_c, sh_c = (c_dir / "batch_plan_command.txt").read_text(encoding="utf-8"), (c_dir / "run_batch.sh").read_text(encoding="utf-8")
            assert 'timeout="5400.0"' in cmd_c and 'idle_timeout="600.0"' in cmd_c and 'effort="' not in cmd_c
            assert 'BATCH_TIMEOUT="${BATCH_TIMEOUT:-5400.0}"' in sh_c and 'BATCH_IDLE_TIMEOUT="${BATCH_IDLE_TIMEOUT:-600.0}"' in sh_c
        eff_rep.write_text(_mk(sl="fix_eff_child"), encoding="utf-8")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            res_eff = tool.spawn_plan_from_report(eff_dir, "01", report_path=eff_rep, auto_start=False)
        assert res_eff is not None
        eff_c_dir = Path(res_eff["child_batch_dirs"][0]); tool.materialize_batch(eff_c_dir.name)
        eff_c_plan = yaml.safe_load((eff_c_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert eff_c_plan["explicit_effort"] == "high" and eff_c_plan["timeout"] == 7200.0 and eff_c_plan["idle_timeout"] == 900.0
        assert 'effort="high"' in (eff_c_dir / "batch_plan_command.txt").read_text(encoding="utf-8") and 'BATCH_RUN_EFFORT="${BATCH_RUN_EFFORT-${BATCH_EFFORT:-high}}"' in (eff_c_dir / "run_batch.sh").read_text(encoding="utf-8")

        # 7. Idempotence guard on (parent_batch_id, seq) + distinct seq="02" on same parent still allowed
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            idem = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False)
            assert idem is not None and idem.get("already_spawned") is True and idem["child_batch_ids"] == res["child_batch_ids"] and idem["mission_ids"] == ["050", "051"]
            parent_rep2.write_text(_mk(sl="fix_seq2_gap"), encoding="utf-8")
            res_s2 = tool.spawn_plan_from_report(parent_dir, "02", report_path=parent_rep2, auto_start=False)
        assert res_s2 is not None and not res_s2.get("already_spawned") and res_s2["child_batch_ids"][0].endswith("_lot10.3")
        child3_dir = tool.materialize_batch(Path(res_s2["child_batch_dirs"][0]).name)

        # 8. Anti-loop Fail-Fast guard (spawn_depth >= 1) + CLI batch_spawn_plan.py --dry-run
        child_rep = child1_dir / "01__050_fix_alpha_gap/final_report.md"; child_rep.write_text(valid_manifest, encoding="utf-8")
        tool.update_step_state(child1_dir, "01", "DONE", exit_code=0, commit_sha="READ_ONLY")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*max_spawn_depth=1 exceeded"): tool.spawn_plan_from_report(child1_dir, "01", report_path=child_rep, auto_start=False)
        repo_root = Path(__file__).resolve().parents[3]; cli_env = _isolated_batch_env(sim_root); cli_env.pop("PYTHONPATH", None)
        proc = subprocess.run([sys.executable, (repo_root / "tools/batch_spawn_plan.py").as_posix(), "--batch-dir", parent_dir.as_posix(), "--seq", "01", "--report-file", parent_rep.as_posix(), "--dry-run"], cwd=str(self.tmp_path), env=cli_env, capture_output=True, text=True, check=True)
        assert "[DRY-RUN AUTO-SPAWN]" in proc.stdout and "ids=054,055" in proc.stdout and "depth=1" in proc.stdout and isinstance(BatchSpawnPlanTool(root_dir=sim_root), BatchSpawnPlanTool)

        # 9. Depth-First ordering in batch_queue.parquet, orphan resilience & constitution/prompts SSOT sync
        q_tbl = pq.read_table(sim_root / "data/batches/batch_queue.parquet")
        assert q_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(q_tbl.schema) == 29
        expected_df = [parent_dir.name, child1_dir.name, child2_dir.name, child3_dir.name, wc_dir.name, eff_dir.name, eff_c_dir.name]
        assert [r["batch_id"] for r in tool.read_queue_rows(ensure_exists=True)] == expected_df and [r["batch_id"] for r in tool.bootstrap_queue_from_batches()] == expected_df
        tool.update_batch_status(parent_dir.name, "DONE")
        assert next(r["batch_id"] for r in tool.read_queue_rows(ensure_exists=True) if r["status"] == "QUEUED") == child1_dir.name
        tool.delete_batch(parent_dir.name)
        assert [r["batch_id"] for r in tool.read_queue_rows(ensure_exists=True)] == expected_df[1:]
        auto_c = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))["auto_spawn_read_only_contract"]
        assert len((repo_root / "meta_prompt.yaml").read_text(encoding="utf-8").splitlines()) <= 135 and auto_c["max_non_doc_files_fail_fast"] == MAX_NON_DOC_TARGET_FILES and set(auto_c["mission_modes"].keys()) == {"READ_ONLY", "READ_ONLY_PLAN", "WRITE_COMMIT"}
        for prompt_rel in ("docs/prompts/inv.txt", "docs/prompts/run.txt"):
            p_txt = (repo_root / prompt_rel).read_text(encoding="utf-8")
            assert "{AUTO_PLAN_BLOCK}" in p_txt and "READ_ONLY_PLAN" in p_txt and "requires_etl_replay: true" not in p_txt

        # 10. Real Git parent commit respecting .gitignore (050..999 untracked, 001..049 tracked) + Fail-Fast guards
        git_root = init_batch_sandbox_repo(self.tmp_path / "git_spawn_repo", subdirs=("docs/v1.62", "docs/prompts", "docs/missions", "data/batches", "data/runs"), prompts={"inv.txt": "INV {OM_SLUG}", "run.txt": "RUN {OM_SLUG}"}, missions=(("009", "audit_rop", "READ_ONLY_PLAN", "Audit ROP"),))
        (git_root / ".gitignore").write_text("data/\ntmp/\ndocs/missions/0[5-9][0-9]_*\ndocs/missions/[1-9][0-9][0-9]_*\n", encoding="utf-8")
        (git_root / "docs/v1.62/prompt_initio.txt").write_text(_LEGACY_INITIO, encoding="utf-8")
        for gcmd in (("init", "-q"), ("config", "user.email", "t@t"), ("config", "user.name", "t"), ("add", "."), ("commit", "-q", "-m", "init")): git_run(git_root, *gcmd)
        gtool = BatchSchedulerTool(root_dir=git_root); gpar = gtool.plan_batch("009", lot_override=20, auto_start=False, materialize=True); gtool.update_step_state(gpar, "01", "DONE", exit_code=0, commit_sha="READ_ONLY_PLAN")
        (gpar / "01__009_audit_rop/final_report.md").write_text(valid_manifest, encoding="utf-8"); gres = gtool.spawn_plan_from_report(gpar, "01", auto_start=False); g_bid = yaml.safe_load((gpar / "batch_plan.yaml").read_text(encoding="utf-8"))["build_id"]
        assert gres is not None and gres["parent_commit_sha"] == "" and git_run(git_root, "status", "--porcelain") == "" and git_run(git_root, "log", "-1", "--format=%s") == "init"
        assert git_run(git_root, "ls-files", "docs/missions/050_fix_alpha_gap.md", "docs/missions/051_fix_beta_gap.md") == "" and pq.read_table(gpar / "batch_state.parquet").to_pylist()[0]["commit_sha"] == "READ_ONLY_PLAN" and next(r["commit_sha"] for r in gtool.read_queue_rows() if r["batch_id"] == gpar.name) == "READ_ONLY_PLAN"
        (git_root / "docs/missions/009_audit_rop.md").write_text(render_canonical_om("docs/missions/009_audit_rop.md", "009", mode="READ_ONLY_PLAN", title="Audit ROP", note="Updated"), encoding="utf-8"); gen_sha = gtool.commit_parent_plan_missions(gpar, "01", [git_root / "docs/missions/009_audit_rop.md", git_root / "docs/missions/050_fix_alpha_gap.md"], parent_slug="audit_rop")
        assert bool(gen_sha) and git_run(git_root, "status", "--porcelain") == "" and git_run(git_root, "log", "-1", "--format=%s") == f"{g_bid}: audit_rop" and git_run(git_root, "show", "--pretty=", "--name-only", "HEAD").splitlines() == ["docs/missions/009_audit_rop.md"] and git_run(git_root, "ls-files", "docs/missions/050_fix_alpha_gap.md") == ""
        assert pq.read_table(gpar / "batch_state.parquet").to_pylist()[0]["commit_sha"] == gen_sha and next(r["commit_sha"] for r in gtool.read_queue_rows() if r["batch_id"] == gpar.name) == gen_sha
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*outside docs/missions"): gtool.commit_parent_plan_missions(gpar, "01", [git_root / "meta_prompt.yaml"])
        (git_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\ndirty: true\n", encoding="utf-8"); git_run(git_root, "add", "meta_prompt.yaml")
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*unrelated staged files"): gtool.commit_parent_plan_missions(gpar, "01", [git_root / "docs/missions/050_fix_alpha_gap.md"])

        # 11. DAG-proportional validation_cmd enforcement (DEVEX_ONLY/EXPORTS/INFRA/OVERTURE/ISO) & nano-sentinel ban ([TOOL-DEVEX-17])
        rc_tf = ["config/ini/exp_build_canonical_packs.ini", "docs/ssot/yaml/pipeline/exp_build_canonical_packs.yaml", "tests/tool/devex_cli/test_TOOL_DEVEX_15_exports_stage40_cli_and_meta.py"]
        rc_ex = auto_c["release_closure_pin_clean_policy"]["bounded_no_replay_exemption"]
        assert rc_ex["allowed_non_devex_files"] == ["config/ini/exp_build_canonical_packs.ini"] and rc_ex["required_validation_tokens"] == ["make pin", "make check-q"]
        assert rc_ex["phase_4a_required_validation_tokens"] == ["make pin", "make check-q"] and rc_ex["phase_4b_scope"] == "DEVEX_ONLY" and rc_ex["phase_4b_required_validation_tokens"] == ["make common-export", "make datalake-clean", "make check-q"]
        for sl, tf, rep, vc in (
            ("devex_ok", ["tools/a.py", "tests/b.py", "docs/c.md", "makefiles/05_batch.mk", "meta_prompt.yaml", "AGENTS.md", "config/agent_harness_contract.yaml", "config/audit_rules.yaml"], False, "make budget && make check-q"),
            ("exp_run", ["core/logic_exp_foo.py", "config/csv/commercial_x.csv"], True, "make check-q && make exp-activate && make exports"),
            ("exp_docs", ["executors/exec_exp_bar.py"], True, "make check-q && make exp-docs"),
            ("infra_ok", ["docker-compose.yml", "executors/exec_infra_x.py"], True, "make check-q && make infra-activate && make infra"),
            ("ov_ok", ["core/logic_overture_x.py", "config/csv/building_3d_rules_cfg.csv"], True, "make check-q && make overture-activate && make overture"),
            ("iso_gtfs", ["core/logic_enrich_gtfs_layer_res12.py", "core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py"], True, _VCMD),
            ("rc_4a_ok", rc_tf, False, "make pin release=v1.03 && make check-q"),
            ("rc_4a_compat_ok", rc_tf, False, "make pin release=v1.03 && make check-q && make datalake-clean apply=1 prune_metrics=1"),
            ("rc_4b_ok", ["tools/export_common_release.py", "tools/clean_datalake.py"], False, "make common-export release=v1.03 && make datalake-clean apply=1 prune_metrics=1 && make pins && make cockpit && make check-q"),
        ):
            assert tool.extract_auto_plan_manifest(_mk(sl=sl, tf=tf, rep=rep, vc=vc)) is not None
        neg_dag_cases = [
            ("devex_no_q", ["tools/a.py"], False, "make budget", r"make check-q"),
            *((f"pipe_ro_{i}", [pf], False, "make check-q", r"requires_etl_replay: false") for i, pf in enumerate(("main.py", "core/logic_x.py", "executors/exec_x.py", "config/ini/a.ini", "config/csv/a.csv", "config/contracts/a.yaml", "config/templates/a.yaml", "docker-compose.yml"))),
            ("exp_bad", ["config/ini/exports_dag.ini"], True, "make check-q", r"EXPORTS"),
            ("infra_bad", ["config/ini/infra_foo.ini"], True, "make check-q && make infra", r"INFRA"),
            ("ov_bad", ["executors/exec_overture_x.py"], True, "make check-q && make overture-activate", r"OVERTURE"),
            ("iso_gtfs_bad", ["core/logic_enrich_gtfs_layer_res12.py"], True, "make check-q && make infra-activate && make infra", r"iso_replay_rule"),
            *((f"nano_{n}", ["core/logic_x.py"], True, f"make iso-activate toi={n} && make etl && make capsule-inspect compare=ISO_ref", r"excluded nano-sentinel") for n in ("uccle_churchill", "uccle_commune", "colfontaine_commune")),
            ("rc_no_pin", rc_tf, False, "make pins && make check-q && make datalake-clean apply=1", r"requires_etl_replay: false"),
            ("rc_4b_with_ini", rc_tf, False, "make common-export release=v1.03 && make datalake-clean apply=1 && make check-q", r"requires_etl_replay: false"),
            ("rc_4a_no_q", rc_tf, False, "make pin release=v1.03", r"make check-q"),
            ("rc_4b_no_q", ["tools/export_common_release.py"], False, "make common-export release=v1.03 && make datalake-clean apply=1", r"make check-q"),
            ("rc_extra_ini", ["config/ini/exp_build_canonical_packs.ini", "config/ini/global_dags.ini"], False, "make pin release=v1.03 && make check-q", r"requires_etl_replay: false"),
            ("rc_wrong_ini", ["config/ini/global_dags.ini"], False, "make pin release=v1.03 && make check-q", r"requires_etl_replay: false"),
        ]
        for sl, tf, rep, vc, err_rx in neg_dag_cases:
            with pytest.raises(ValueError, match=rf"\[TOOL-DEVEX-07\].*{err_rx}"):
                tool.extract_auto_plan_manifest(_mk(sl=sl, tf=tf, rep=rep, vc=vc))
