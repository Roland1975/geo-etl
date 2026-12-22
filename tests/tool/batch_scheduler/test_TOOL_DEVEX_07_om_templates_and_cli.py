# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_om_templates_and_cli.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates flat OM templates, tools/om_manager.py CLI, make om-* targets, and batch-plan pre-flight linter."""

from pathlib import Path
import os, subprocess, sys, tempfile
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import LEAKED_MAKE_ENV_KEYS, _isolated_batch_env, init_batch_sandbox_repo, render_canonical_om, run_isolated_make
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin
from tools.mixins.batch_scheduler.mixin_batch_worker import _STRIP_MAKE_ENV_KEYS
from tools.mixins.om_manager import OM_CANONICAL_SECTIONS, OM_GENERIC_STRICT_MAX_ID, OM_MODE_SPECS, OM_TEMPLATE_MARKER_RE
from tools.om_manager import OmManagerTool
from tools.publish_ssot import PublishSsotTool


class TestToolDevex07OmTemplatesAndCli(BaseGeoETLTest):
    """[TOOL-DEVEX-07] Validates flat OM templates, scaffolder/assembler CLI, make om-* targets, and pre-flight batch-plan linting."""

    def test_TOOL_DEVEX_07_om_templates_cli_and_preflight_linter(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        for key in ("slug", "body", "from_lot", "dryrun", "file", "title"):
            assert key in _STRIP_MAKE_ENV_KEYS and key in LEAKED_MAKE_ENV_KEYS

        # 1. Flat templates under docs/prompts/ + exact 6 canonical sections + DocCoherenceAuditorMixin == []
        for mode_k, spec in OM_MODE_SPECS.items():
            tpl_p = repo_root / "docs/prompts" / spec["template_file"]
            assert tpl_p.is_file() and tpl_p.stat().st_size < 2000
            raw = tpl_p.read_text(encoding="utf-8")
            m_tpl = OM_TEMPLATE_MARKER_RE.search(raw)
            assert m_tpl is not None and m_tpl.group(1) == spec["template_name"]
            assert f"[{spec['mode']}]" in raw and f"MUTATIONS: {spec['mutations']}" in raw
            parsed_secs = OmManagerTool.parse_body_sections(raw)
            assert tuple(parsed_secs.keys()) == OM_CANONICAL_SECTIONS
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []

        # 2. Isolated sim_root: ID allocation (floor 050, _archive scan, >999 overflow), slug & from_lot resolution
        sim_root = init_batch_sandbox_repo(
            self.tmp_path / "om_mgr_repo",
            subdirs=("docs/ssot", "docs/prompts", "docs/missions/_archive", "data/batches/_archive", "data/batches/archived", "data/runs"),
            copy_from_repo=(repo_root, ("docs/prompts/inv.txt", "docs/prompts/run.txt", "docs/prompts/om_read.txt", "docs/prompts/om_plan.txt", "docs/prompts/om_write.txt", "meta_prompt.yaml")),
            write_prompt_initio=True,
        )

        om_tool = OmManagerTool(root_dir=sim_root)
        (sim_root / "docs/missions/012_generic_audit.md").write_text("# docs/missions/012_generic_audit.md\n# Mission 012\n", encoding="utf-8")
        assert om_tool.allocate_next_om_id() == "050"
        (sim_root / "docs/missions/_archive/343_old_plan.md").write_text("# archived\n", encoding="utf-8")
        assert om_tool.allocate_next_om_id() == "344"
        ov_p = sim_root / "docs/missions/_archive/999_max.md"; ov_p.write_text("# max\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*overflow"): om_tool.allocate_next_om_id()
        ov_p.unlink()
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Invalid mission slug"): om_tool.assemble_mission_markdown("read", "Bad-Slug!")

        r_act = sim_root / "data/batches/ISO_20261206_100000_lot176.1/01__340_step_a/final_report.md"
        r_arc = sim_root / "data/batches/_archive/ISO_20261205_090000_lot175.0/01__338_step_b/final_report.md"
        r_leg = sim_root / "data/batches/archived/ISO_20261204_080000_lot174/01__335_step_c/final_report.md"
        for rf in (r_act, r_arc, r_leg):
            rf.parent.mkdir(parents=True, exist_ok=True); rf.write_text("# Report\n", encoding="utf-8")
        reps_multi = om_tool.resolve_from_lot_reports("176.1,lot175.0,_lot174")
        assert [r["lot"] for r in reps_multi] == ["lot174.0", "lot175.0", "lot176.1"] and [r["status"] for r in reps_multi] == ["DONE", "DONE", "DONE"]
        assert len(om_tool.resolve_from_lot_reports("176")) == 1
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\]"): om_tool.resolve_from_lot_reports("999.0")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"): om_tool.resolve_from_lot_reports("176.1,,175.0")

        # 3. Strict assembly from body= (read/plan/write), error rejections & overwrite refusal
        body_ok = self.tmp_path / "body_ok.md"
        body_ok.write_text("## Contexte\nAudit cible sur le module CLI.\n\n## Faits & Mesures\nBaseline 71 cibles PHONY.\n\n## Rapports Sources\n- N/A\n\n## Objectif & Invariants\nValider le linter strict sans regression.\n\n## Pistes d'Exploration\nInspecter tools/om_manager.py et makefiles/00_helpers.mk.\n\n## Validation\n- Verifier make budget et make check-q.\n", encoding="utf-8")
        res_dry = om_tool.assemble_mission_markdown("read", "audit_cli_dry", body_path=body_ok, from_lot="176.1", title="Audit CLI Dry", dryrun=True)
        assert res_dry["dryrun"] is True and res_dry["written"] is False and not (sim_root / res_dry["rel_path"]).exists()
        assert "- **Date** :" in res_dry["content"] and r_act.relative_to(sim_root).as_posix() in res_dry["content"] and "git status --short && make budget" in res_dry["content"]

        res_read = om_tool.assemble_mission_markdown("read", "audit_cli_read", body_path=body_ok, from_lot="176.1", title="Audit CLI Read")
        res_plan = om_tool.assemble_mission_markdown("plan", "plan_cli_split", body_path=body_ok, from_lot="lot175.0")
        res_write = om_tool.assemble_mission_markdown("write", "fix_cli_lint", body_path=body_ok)
        assert (res_read["id"], res_plan["id"], res_write["id"]) == ("344", "345", "346")
        assert all((sim_root / r["rel_path"]).is_file() and r["issues"] == [] for r in (res_read, res_plan, res_write))
        assert "python3 tools/sync_headers.py && make tree && make budget && make audit-dead-refs && make check-q" in res_write["content"]

        with patch.object(om_tool, "allocate_next_om_id", return_value="344"), pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-07\]"):
            om_tool.assemble_mission_markdown("read", "audit_cli_read", body_path=body_ok)
        b_ok_txt = body_ok.read_text(encoding="utf-8")
        for tag_case, bad_body_txt in (
            ("missing_sec", "## Contexte\nOk\n"), ("unknown_sec", b_ok_txt + "\n## Bonus\nNope\n"),
            ("empty_sec", b_ok_txt.replace("Baseline 71 cibles PHONY.", "")), ("todo_kw", b_ok_txt.replace("Baseline 71", "TODO baseline")),
            ("angle_ph", b_ok_txt.replace("Baseline 71", "<à compléter>")), ("ellipsis_ln", b_ok_txt + "\n- ...\n"),
            ("missing_rep", b_ok_txt.replace("- N/A", "- `data/batches/ISO_20261201_000000_lot99.0/01__099_x/final_report.md`")),
        ):
            bp = self.tmp_path / f"bad_{tag_case}.md"; bp.write_text(bad_body_txt, encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"): om_tool.assemble_mission_markdown("write", f"bad_{tag_case}", body_path=bp)

        # 4. Skeleton mode (body omitted) -> created with placeholders, then rejected by om-lint
        res_skel = om_tool.assemble_mission_markdown("plan", "skeleton_demo")
        assert res_skel["id"] == "347" and res_skel["skeleton"] is True and (sim_root / res_skel["rel_path"]).is_file()
        assert len(om_tool.lint_mission_file(sim_root / res_skel["rel_path"], preflight=False)) >= 1

        # 5. Portable CLI without PYTHONPATH + isolated make om-read/plan/write/lint
        iso_env = _isolated_batch_env(sim_root)
        iso_env.pop("PYTHONPATH", None)
        cli_ok = subprocess.run([sys.executable, (repo_root / "tools/om_manager.py").as_posix(), "lint", "--id", "346"], cwd=str(self.tmp_path), env=iso_env, capture_output=True, text=True)
        assert cli_ok.returncode == 0 and "[OM-LINT OK]" in cli_ok.stdout
        cli_fail = subprocess.run([sys.executable, (repo_root / "tools/om_manager.py").as_posix(), "lint"], cwd=str(self.tmp_path), env=iso_env, capture_output=True, text=True)
        assert cli_fail.returncode == 1 and "[OM-LINT FAIL]" in cli_fail.stdout and "347_skeleton_demo.md" in cli_fail.stdout

        mk_dry = run_isolated_make(repo_root, sim_root, ("om-read", "slug=mk_dry_check", f"body={body_ok.as_posix()}", "from_lot=176.1", "dryrun=1"), drop_env=("PYTHONPATH",), check=False)
        assert mk_dry.returncode == 0 and "[OM-LINT OK]" in mk_dry.stdout and not (sim_root / "docs/missions/348_mk_dry_check.md").exists()
        mk_wr = run_isolated_make(repo_root, sim_root, ("om-write", "slug=mk_write_ok", f"body={body_ok.as_posix()}", "title=Make Write OK"), drop_env=("PYTHONPATH",), check=False)
        assert mk_wr.returncode == 0 and "[OM CREATED]" in mk_wr.stdout and (sim_root / "docs/missions/348_mk_write_ok.md").is_file()
        mk_pl = run_isolated_make(repo_root, sim_root, ("om-plan", "slug=mk_plan_ok", f"body={body_ok.as_posix()}"), drop_env=("PYTHONPATH",), check=False)
        assert mk_pl.returncode == 0 and (sim_root / "docs/missions/349_mk_plan_ok.md").is_file()
        mk_lint = run_isolated_make(repo_root, sim_root, ("om-lint", "id=348"), drop_env=("PYTHONPATH",), check=False)
        assert mk_lint.returncode == 0 and "[OM-LINT OK]" in mk_lint.stdout

        # 6. Pre-flight BatchSchedulerTool.plan_batch(): fail-fast on 001..049 & >=344 (0 orphan dir) + 050..343/spawn_depth=1 compat
        assert OM_GENERIC_STRICT_MAX_ID == 49
        (sim_root / "docs/missions/002_legacy_min.md").write_text("# docs/missions/002_legacy_min.md\n# Mission 002\n", encoding="utf-8")
        (sim_root / "docs/missions/003_valid_generic.md").write_text(render_canonical_om("docs/missions/003_valid_generic.md", "003", mode="READ_ONLY_PLAN", title="Valid Generic"), encoding="utf-8")
        (sim_root / "docs/missions/010_generic_ro.md").write_text("# docs/missions/010_generic_ro.md\n# Mission 010 [READ_ONLY] — Audit\n<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\nBody.\n", encoding="utf-8")
        (sim_root / "docs/missions/055_bad_mismatch.md").write_text("# docs/missions/055_bad_mismatch.md\n# Mission 055 [READ_ONLY] — Bad\n<!-- MODE: WRITE_COMMIT | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        (sim_root / "docs/missions/090_legacy_min.md").write_text("# docs/missions/090_legacy_min.md\n# Mission 090\n", encoding="utf-8")
        (sim_root / "docs/missions/350_incomplete_root.md").write_text("# docs/missions/350_incomplete_root.md\n# Mission 350 [WRITE_COMMIT] — Incomplete\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n## Contexte\nOnly one section.\n", encoding="utf-8")
        (sim_root / "docs/missions/351_spawned_child.md").write_text("# docs/missions/351_spawned_child.md\n# Mission 351 [WRITE_COMMIT] — Child\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n## Objectifs\n- Child task.\n", encoding="utf-8")
        sched = BatchSchedulerTool(root_dir=sim_root)
        before_dirs = {p.name for p in (sim_root / "data/batches").iterdir()}
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            for bad_id in ("002", "010", "055", "347", "350"):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*pre-flight lint failed"):
                    sched.plan_batch(bad_id, auto_start=False)
            assert {p.name for p in (sim_root / "data/batches").iterdir()} == before_dirs
            b_leg = sched.plan_batch("003,090,348", lot_override=200, auto_start=False, materialize=True)
            b_child = sched.plan_batch("351", lot_override=200, lot_minor_override=1, spawn_depth=1, parent_batch_id=b_leg.name, auto_start=False, materialize=True)
            assert b_leg.is_dir() and b_child.is_dir()

        # 7. OmScaffoldMixin fixes (Date dedup, acronym auto-title, from_lot - N/A merge, Validation dedup) & 05_batch.mk / .active_session hygiene
        r_act_rel = r_act.relative_to(sim_root).as_posix()
        r_arc_rel = r_arc.relative_to(sim_root).as_posix()
        body_dedup = self.tmp_path / "body_dedup.md"
        body_dedup.write_text(f"## Contexte\n- **Date** : 2026-12-07 | **Branche** : `feat/demo` | **HEAD** : `deadbeef`\nAudit cible sans doublon.\n\n## Faits & Mesures\nBaseline 75 cibles PHONY sur 5 makefiles.\n\n## Rapports Sources\n- N/A\n- `{r_act_rel}` (lot176.1)\n\n## Objectif & Invariants\nPreserver acronymes, dedupliquer Date, Rapports Sources et Validation.\n\n## Pistes d'Exploration\nVerifier tools/mixins/om_manager/mixin_om_scaffold.py.\n\n## Validation\n- `python tools/sync_headers.py && make tree && make budget && make audit-dead-refs && make check-q`\n", encoding="utf-8")
        res_dedup = om_tool.assemble_mission_markdown("write", "plan_multidag_v3_dag_om_cli_ssot_sql_etl_h3_wkb_qgis", body_path=body_dedup, from_lot="176.1,lot175.0", dryrun=True)
        c_dedup = res_dedup["content"]
        assert c_dedup.count("- **Date** :") == 1 and "— Plan MultiDAG V3 DAG OM CLI SSOT SQL ETL H3 WKB QGIS\n" in c_dedup
        rs_sec = c_dedup.split("## Rapports Sources\n", 1)[1].split("\n\n## ", 1)[0]
        assert "- N/A" not in rs_sec and rs_sec.count(r_act_rel) == 1 and rs_sec.count(r_arc_rel) == 1
        val_sec = c_dedup.split("## Validation\n", 1)[1]
        assert val_sec.count("tools/sync_headers.py") == 1 and "python3 tools/sync_headers.py" not in val_sec

        batch_mk = repo_root / "makefiles/05_batch.mk"
        assert batch_mk.is_file()
        batch_phony = [t for ln in batch_mk.read_text(encoding="utf-8").splitlines() if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert batch_phony == ["batch-plan", "batch-resume", "batch-cancel", "batch-stop", "batch-update", "batch-delete", "batch-archive", "batch-status", "batch-export-reports", "batch-tail", "batch-agy-clean"]
        for scan_root in (repo_root / "tools", repo_root / "makefiles"):
            for fp in scan_root.rglob("*"):
                if fp.is_file() and fp.suffix in (".py", ".mk", ".sh"):
                    assert ".active_session" not in fp.read_text(encoding="utf-8", errors="replace"), f"Residue .active_session in {fp}"

        # 8. Predictive from_lot= resolution on queued/running capsules (DONE/PENDING), CLI warning, lint & pre-flight batch-plan
        (sim_root / "data/batches/_archive/ISO_20261201_000000_lot179.0/01__340_arc_empty").mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\]"):
            om_tool.resolve_from_lot_reports("179.0")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b_q = sched.plan_batch("348", lot_override=180, auto_start=False, materialize=True)
        pred_rel = f"data/batches/{b_q.name}/01__348_mk_write_ok/final_report.md"
        assert om_tool.resolve_from_lot_reports("180.0") == [{"lot": "lot180.0", "batch_id": b_q.name, "report_path": pred_rel, "status": "PENDING"}]
        cli_q = subprocess.run([sys.executable, (repo_root / "tools/om_manager.py").as_posix(), "plan", "--slug", "queued_downstream", "--body", body_ok.as_posix(), "--from-lot", "180.0"], cwd=str(self.tmp_path), env=iso_env, capture_output=True, text=True)
        assert cli_q.returncode == 0 and "⚠️ [PENDING_REPORT]" in cli_q.stdout
        new_om_path = sim_root / "docs/missions/352_queued_downstream.md"
        new_om_txt = new_om_path.read_text(encoding="utf-8")
        assert pred_rel in new_om_txt and "(en cours / en file)" in new_om_txt and om_tool.lint_mission_file(new_om_path, preflight=False) == []
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert sched.plan_batch("352", lot_override=201, auto_start=False, materialize=True).is_dir()
        for bad_rp in (f"data/batches/{b_q.name}/01__348_mk_write_ok/other.md", "data/batches/_archive/ISO_20261201_000000_lot179.0/01__340_arc_empty/final_report.md"):
            bad_issues = om_tool.lint_mission_text("docs/missions/352_queued_downstream.md", new_om_txt.replace(pred_rel, bad_rp), preflight=False)
            assert any("missing source report on disk" in msg for msg in bad_issues)

        # 9. External portability (--root-dir & --ssot-dir) outside /app with PublishSsotTool snapshot
        clean_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "GEO_ETL_BATCH_ROOT")}
        with tempfile.TemporaryDirectory() as ext_tmp:
            ext_root = Path(ext_tmp)
            src_repo, ext_ws = ext_root / "src_om_ssot", ext_root / "ext_om_ws"
            (src_repo / "docs/ssot").mkdir(parents=True, exist_ok=True); (src_repo / "docs/prompts").mkdir(parents=True, exist_ok=True)
            (src_repo / "docs/ssot/prompt_initio.txt").write_text("# prompt\n", encoding="utf-8")
            for mode_k, m_tag in (("read", "SNAP_OM_READ_2923"), ("plan", "SNAP_OM_PLAN_2923"), ("write", "SNAP_OM_WRITE_2923")):
                spec = OM_MODE_SPECS[mode_k]
                (src_repo / "docs/prompts" / spec["template_file"]).write_text(
                    f"<!-- OM_TEMPLATE: {spec['template_name']} -->\n## Contexte\nContexte {m_tag}.\n\n## Faits & Mesures\nMesures {m_tag}.\n\n## Rapports Sources\n- N/A\n\n## Objectif & Invariants\nObjectif {m_tag}.\n\n## Pistes d'Exploration\nPistes {m_tag}.\n\n## Validation\n- `{spec['default_validation']}`\n",
                    encoding="utf-8",
                )
            for git_cmd in (["git", "init"], ["git", "config", "user.email", "ci@geo-etl.local"], ["git", "config", "user.name", "CI"], ["git", "add", "-A"], ["git", "commit", "-m", "b999-lot292.3: sim_om_snap"]):
                subprocess.run(git_cmd, cwd=str(src_repo), capture_output=True, text=True, check=True)
            snap_dir = Path(PublishSsotTool(root_dir=src_repo).publish(scope="full", output_dir=ext_root / "published_ssot")["target_dir"])

            ext_ws.mkdir(parents=True, exist_ok=True)
            assert not (ext_ws / "docs/prompts").exists()
            for cur_ssot in (snap_dir, snap_dir / "docs/ssot"):
                ext_mgr = OmManagerTool(root_dir=ext_ws, ssot_dir=cur_ssot)
                for mode_k, m_tag in (("read", "SNAP_OM_READ_2923"), ("plan", "SNAP_OM_PLAN_2923"), ("write", "SNAP_OM_WRITE_2923")):
                    res_m = ext_mgr.assemble_mission_markdown(mode_k, f"snap_{mode_k}", dryrun=True)
                    assert m_tag in res_m["content"] and res_m["issues"] == []

            missing_d, empty_ssot = ext_root / "missing_xyz", ext_root / "empty_ssot"; empty_ssot.mkdir(parents=True, exist_ok=True)
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\]"): OmManagerTool(root_dir=ext_ws, ssot_dir=missing_d)
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\]"): OmManagerTool(root_dir=missing_d, ssot_dir=snap_dir)
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\]"): OmManagerTool(root_dir=ext_ws, ssot_dir=empty_ssot).assemble_mission_markdown("write", "no_tpl_fail", dryrun=True)

            om_cli = (repo_root / "tools/om_manager.py").as_posix()
            c_pre = subprocess.run([sys.executable, om_cli, "--root-dir", ext_ws.as_posix(), "--ssot-dir", snap_dir.as_posix(), "write", "--slug", "ext_pre_flag"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True)
            assert c_pre.returncode == 0 and "[OM CREATED]" in c_pre.stdout and "SNAP_OM_WRITE_2923" in (ext_ws / "docs/missions/050_ext_pre_flag.md").read_text(encoding="utf-8")
            c_post = subprocess.run([sys.executable, om_cli, "write", "--root-dir", ext_ws.as_posix(), "--ssot-dir", snap_dir.as_posix(), "--slug", "ext_post_flag", "--dryrun"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True)
            assert c_post.returncode == 0 and "SNAP_OM_WRITE_2923" in c_post.stdout and not (ext_ws / "docs/missions/051_ext_post_flag.md").exists()
            c_lint = subprocess.run([sys.executable, om_cli, "lint", "--root-dir", ext_ws.as_posix(), "--id", "050"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True)
            assert c_lint.returncode == 0 and "[OM-LINT OK]" in c_lint.stdout
            c_bad_root = subprocess.run([sys.executable, om_cli, "--root-dir", missing_d.as_posix(), "lint"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True)
            c_bad_ssot = subprocess.run([sys.executable, om_cli, "write", "--root-dir", ext_ws.as_posix(), "--ssot-dir", missing_d.as_posix(), "--slug", "fail_s"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True)
            assert c_bad_root.returncode == 1 and "❌" in c_bad_root.stderr and c_bad_ssot.returncode == 1 and "❌" in c_bad_ssot.stderr

        # 10. Anti-nano-sentinel guard in ## Validation (lint + pre-flight plan_batch) & 0 false positives on 001..049
        base_om_ok = render_canonical_om("docs/missions/360_nano_guard.md", "360", mode="WRITE_COMMIT", title="Nano Guard")
        for nano in ("uccle_churchill", "uccle_commune", "colfontaine_commune"):
            bad_val = base_om_ok.replace("## Validation\n- `make check-q`", f"## Validation\n- `make iso-activate toi={nano} && make etl`")
            nano_issues = om_tool.lint_mission_text("docs/missions/360_nano_guard.md", bad_val, preflight=False)
            assert any("excluded nano-sentinel" in msg and nano in msg for msg in nano_issues)
        bad_nano_p = sim_root / "docs/missions/360_nano_guard.md"
        bad_nano_p.write_text(base_om_ok.replace("## Validation\n- `make check-q`", "## Validation\n- `make iso-activate toi=uccle_churchill && make etl`"), encoding="utf-8")
        dirs_before_nano = {p.name for p in (sim_root / "data/batches").iterdir()}
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*excluded nano-sentinel"):
                sched.plan_batch("360", auto_start=False)
        assert {p.name for p in (sim_root / "data/batches").iterdir()} == dirs_before_nano
        tol_om = base_om_ok.replace("## Objectif & Invariants\n- Validate batch fixture 360.", "## Objectif & Invariants\n- Interdire uccle_churchill, uccle_commune, colfontaine_commune.").replace("## Validation\n- `make check-q`", "## Validation\n<!-- legacy uccle_churchill comment -->\n- `make check-q`")
        assert om_tool.lint_mission_text("docs/missions/360_nano_guard.md", tol_om, preflight=False) == []
        real_om_tool = OmManagerTool(root_dir=repo_root)
        generic_files = sorted(p for p in (repo_root / "docs/missions").glob("0[0-4][0-9]_*.md") if int(p.name[:3]) <= OM_GENERIC_STRICT_MAX_ID)
        assert len(generic_files) >= 25
        for gf in generic_files:
            assert real_om_tool.lint_mission_file(gf, preflight=False) == [], f"Unexpected lint issue in {gf.name}"

        # 11. make om-lint lot=<ID> & --lot alias, Fail-Fast empty/conflict/out-of-range guards, env isolation & id/file non-regression
        for args_ok, exp_rel in ((("om-lint", "lot=348"), "docs/missions/348_mk_write_ok.md"), (("om-lint", "lot=3"), "docs/missions/003_valid_generic.md"), (("om-lint", "id=348"), "docs/missions/348_mk_write_ok.md"), (("om-lint", "file=docs/missions/348_mk_write_ok.md"), "docs/missions/348_mk_write_ok.md"), (("om-lint", "id=348", "lot=348"), "docs/missions/348_mk_write_ok.md")):
            ok_res = run_isolated_make(repo_root, sim_root, args_ok, drop_env=("PYTHONPATH",), check=False)
            assert ok_res.returncode == 0 and "[OM-LINT OK]" in ok_res.stdout and exp_rel in ok_res.stdout
        cli_lot = subprocess.run([sys.executable, (repo_root / "tools/om_manager.py").as_posix(), "lint", "--lot", "348"], cwd=str(self.tmp_path), env=iso_env, capture_output=True, text=True)
        assert cli_lot.returncode == 0 and "[OM-LINT OK]" in cli_lot.stdout and "docs/missions/348_mk_write_ok.md" in cli_lot.stdout
        for bad_args in (("om-lint", "lot=99999"), ("om-lint", "lot=998"), ("om-lint", "lot="), ("om-lint", "id="), ("om-lint", "file="), ("om-lint", "id=348", "lot=349"), ("om-lint", "file=docs/missions/348_mk_write_ok.md", "lot=348")):
            bad_res = run_isolated_make(repo_root, sim_root, bad_args, drop_env=("PYTHONPATH",), check=False)
            assert bad_res.returncode != 0 and "[TOOL-DEVEX-07]" in bad_res.stderr, f"Expected Fail-Fast for {bad_args}, got rc={bad_res.returncode} err={bad_res.stderr}"
        for env_ov in (None, {"lot": "348"}):
            mk_latest = run_isolated_make(repo_root, sim_root, ("om-lint",), env_overrides=env_ov, drop_env=("PYTHONPATH",), check=False)
            assert mk_latest.returncode != 0 and "[OM-LINT FAIL]" in mk_latest.stdout and "docs/missions/360_nano_guard.md" in mk_latest.stdout
