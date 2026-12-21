# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_read_only_plan_header_and_prompts.py

from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.agy_run import build_consolidated_prompt, detect_latest_version, has_custom_mission_brief
from tools.batch_scheduler import BatchSchedulerTool
from tools.export_codebase import ExportCodebaseTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER


class TestToolDevex07ReadOnlyPlanHeaderAndPrompts(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates header-driven READ_ONLY / READ_ONLY_PLAN / WRITE_COMMIT modes, SSOT prompt injection, and Fail-Fast spawn."""

    def test_TOOL_DEVEX_07_read_only_plan_header_and_prompts(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        ver = detect_latest_version(repo_root / "docs"); assert ver == "ssot"
        sim_root = self.tmp_path / "ro_plan_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "data/runs"): (sim_root / sub).mkdir(parents=True, exist_ok=True)
        for p_rel in ("docs/prompts/inv.txt", "docs/prompts/run.txt", "meta_prompt.yaml"): (sim_root / p_rel).write_text((repo_root / p_rel).read_text(encoding="utf-8"), encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        m_ro = sim_root / "docs/missions/010_audit_pure_ro.md"
        m_ro.write_text(render_canonical_om("docs/missions/010_audit_pure_ro.md", "010", mode="READ_ONLY", title="Pure Audit"), encoding="utf-8")
        m_rop = sim_root / "docs/missions/011_audit_plan_ro.md"
        m_rop.write_text(render_canonical_om("docs/missions/011_audit_plan_ro.md", "011", mode="READ_ONLY_PLAN", title="Plan Audit"), encoding="utf-8")
        m_wc = sim_root / "docs/missions/012_write_with_prose.md"
        m_wc.write_text(render_canonical_om("docs/missions/012_write_with_prose.md", "012", mode="WRITE_COMMIT", title="Direct Fix", note="Prose mentioning <!-- MODE: READ_ONLY_PLAN --> and <!-- MODE: READ_ONLY -->."), encoding="utf-8")

        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b_ro = tool.plan_batch("010", lot_override=20, auto_start=False, materialize=True)
            b_rop = tool.plan_batch("011", lot_override=21, auto_start=False, materialize=True)
            b_wc = tool.plan_batch("012", lot_override=22, auto_start=False, materialize=True)

        s_ro = b_ro / "01__010_audit_pure_ro"
        s_rop = b_rop / "01__011_audit_plan_ro"
        s_wc = b_wc / "01__012_write_with_prose"
        p_dir = sim_root / "docs/prompts"

        # 1. MODE: READ_ONLY pure -> zero AUTO_PLAN_MANIFEST injection, no-op spawn without manifest
        inv_ro = build_consolidated_prompt("inv", ver, "audit_pure_ro", f"data/batches/{b_ro.name}/01__010_audit_pure_ro/inv_thinking.log", draft_file=s_ro / "draft.md", prompts_dir=p_dir, prompt_file_rel=f"data/batches/{b_ro.name}/01__010_audit_pure_ro/prompt_initio.txt")
        run_ro = build_consolidated_prompt("run", ver, "audit_pure_ro", f"data/batches/{b_ro.name}/01__010_audit_pure_ro/run_thinking.log", prompts_dir=p_dir, prompt_file_rel=f"data/batches/{b_ro.name}/01__010_audit_pure_ro/prompt_initio.txt")
        for txt in (inv_ro, run_ro):
            assert "{AUTO_PLAN_BLOCK}" not in txt and AUTO_PLAN_START_MARKER not in txt and "requires_etl_replay: true" not in txt
        tool.update_step_state(b_ro, "01", "DONE", exit_code=0, commit_sha="READ_ONLY")
        assert tool.spawn_plan_from_report(b_ro, "01", auto_start=False) is None
        (s_ro / "final_report.md").write_text("<!-- final_report.md -->\n# Pure audit\n", encoding="utf-8")
        assert tool.spawn_plan_from_report(b_ro, "01", auto_start=False) is None

        # 2. MODE: READ_ONLY_PLAN -> automatic SSOT injection in inv & run, Fail-Fast if report/manifest missing, nominal spawn when present
        inv_rop = build_consolidated_prompt("inv", ver, "audit_plan_ro", f"data/batches/{b_rop.name}/01__011_audit_plan_ro/inv_thinking.log", draft_file=s_rop / "draft.md", prompts_dir=p_dir, prompt_file_rel=f"data/batches/{b_rop.name}/01__011_audit_plan_ro/prompt_initio.txt")
        run_rop = build_consolidated_prompt("run", ver, "audit_plan_ro", f"data/batches/{b_rop.name}/01__011_audit_plan_ro/run_thinking.log", prompts_dir=p_dir, prompt_file_rel=f"data/batches/{b_rop.name}/01__011_audit_plan_ro/prompt_initio.txt")
        for txt in (inv_rop, run_rop):
            assert "{AUTO_PLAN_BLOCK}" not in txt
            assert all(tok in txt for tok in (AUTO_PLAN_START_MARKER, AUTO_PLAN_END_MARKER, "<= 12", "0 OVER", "TOOL-DEVEX-17", "DEVEX_ONLY", "brussels_ring2_res6", "westhoek_rural_ring1_res6")) and "0 NEAR" not in txt
        tool.update_step_state(b_rop, "01", "DONE", exit_code=0, commit_sha="READ_ONLY_PLAN")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*missing report file"):
            tool.spawn_plan_from_report(b_rop, "01", auto_start=False)
        rep_rop = s_rop / "final_report.md"
        rep_rop.write_text("<!-- final_report.md -->\n# Forgot manifest\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*without mandatory AUTO_PLAN_MANIFEST_START"):
            tool.spawn_plan_from_report(b_rop, "01", report_path=rep_rop, auto_start=False)
        cli_env = _isolated_batch_env(sim_root)
        cli_env.pop("PYTHONPATH", None)
        fail_cli = subprocess.run(
            [sys.executable, (repo_root / "tools/batch_spawn_plan.py").as_posix(), "--batch-dir", b_rop.as_posix(), "--seq", "01", "--report-file", rep_rop.as_posix()],
            cwd=str(self.tmp_path), env=cli_env, capture_output=True, text=True,
        )
        assert fail_cli.returncode != 0 and "[TOOL-DEVEX-07]" in fail_cli.stderr
        valid_manifest = (
            f"<!-- final_report.md -->\n# Plan\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n"
            "  - slug: fix_plan_item\n    title: Fix Plan Item\n    context_source: Audit 011\n    objectives: [Fix it]\n"
            "    target_files: [tools/agy_run.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n"
            f"    validation_cmd: 'make check-q && make iso-activate stages=\"0-100\" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_ref'\n```\n{AUTO_PLAN_END_MARKER}\n"
        )
        rep_rop.write_text(valid_manifest, encoding="utf-8")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            sp_rop = tool.spawn_plan_from_report(b_rop, "01", report_path=rep_rop, auto_start=False)
        assert sp_rop is not None and sp_rop["spawn_depth"] == 1 and sp_rop["child_batch_ids"][0].endswith("_lot21.1")
        child_ctx = (tool.materialize_batch(sp_rop["child_batch_ids"][0]) / "LOT_CONTEXT.md").read_text(encoding="utf-8")
        assert f"data/batches/{b_rop.name}/01__011_audit_plan_ro/final_report.md" in child_ctx

        # 3. MODE: WRITE_COMMIT (with prose mentioning READ_ONLY_PLAN) -> draft priority, zero injection, spawn refused
        inv_wc = build_consolidated_prompt("inv", ver, "write_with_prose", f"data/batches/{b_wc.name}/01__012_write_with_prose/inv_thinking.log", draft_file=s_wc / "draft.md", prompts_dir=p_dir, prompt_file_rel=f"data/batches/{b_wc.name}/01__012_write_with_prose/prompt_initio.txt")
        run_wc = build_consolidated_prompt("run", ver, "write_with_prose", f"data/batches/{b_wc.name}/01__012_write_with_prose/run_thinking.log", prompts_dir=p_dir, prompt_file_rel=f"data/batches/{b_wc.name}/01__012_write_with_prose/prompt_initio.txt")
        for txt in (inv_wc, run_wc):
            assert AUTO_PLAN_START_MARKER not in txt and "requires_etl_replay: true" not in txt
        assert "{BUILD_ID}" not in run_wc and "{OM_SLUG}" not in run_wc and ': write_with_prose"' in run_wc
        (s_wc / "final_report.md").write_text(valid_manifest, encoding="utf-8")
        tool.update_step_state(b_wc, "01", "DONE", exit_code=0, commit_sha="abc9999")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*not READ_ONLY"):
            tool.spawn_plan_from_report(b_wc, "01", auto_start=False)

        # 4. Legacy READ_ONLY compatibility + draft READ_ONLY overrides prompt prose READ_ONLY_PLAN
        (s_ro / "prompt_initio.txt").write_text("<!-- MODE: READ_ONLY_PLAN --> in prose\n", encoding="utf-8")
        (s_ro / "final_report.md").write_text("<!-- final_report.md -->\n# Still pure RO\n", encoding="utf-8")
        assert tool.spawn_plan_from_report(b_ro, "01", auto_start=False) is None
        (s_ro / "final_report.md").write_text(valid_manifest, encoding="utf-8")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            sp_legacy = tool.spawn_plan_from_report(b_ro, "01", auto_start=False)
        assert sp_legacy is not None and sp_legacy["child_batch_ids"][0].endswith("_lot20.1")

        # 5. Real bash guard in run_batch.sh for all 3 modes + dirty Git Fail-Fast + --check-stamp / [SKIP QA STAMP]
        sh_txt = (b_rop / "run_batch.sh").read_text(encoding="utf-8")
        assert 'COMMIT_SHA="READ_ONLY_PLAN"' in sh_txt and 'COMMIT_SHA="READ_ONLY"' in sh_txt and "IS_READ_ONLY_PLAN=0" in sh_txt
        assert "python3 tools/check_qa.py --check-stamp" in sh_txt and "[SKIP QA STAMP]" in sh_txt
        subprocess.run(["bash", "-n", (b_rop / "run_batch.sh").as_posix()], check=True)
        ro_sh_txt = (b_ro / "run_batch.sh").read_text(encoding="utf-8")
        assert "[SKIP RUN MONOPHASE]" in ro_sh_txt and '(MODE: ${STEP_MODE})' in ro_sh_txt and ro_sh_txt.index('STEP_MODE="READ_ONLY_PLAN"') < ro_sh_txt.index('if [ "${IS_READ_ONLY}" = "1" ]; then') < ro_sh_txt.index("tools/agy_run.py run")
        subprocess.run(["bash", "-n", (b_ro / "run_batch.sh").as_posix()], check=True)
        g_repo = self.tmp_path / "guard_3modes"; g_repo.mkdir()
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]):
            subprocess.run(gcmd, cwd=str(g_repo), check=True)
        (g_repo / "base.txt").write_text("ok\n", encoding="utf-8")
        (g_repo / "d_ro.md").write_text("<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        (g_repo / "d_rop.md").write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        (g_repo / "d_wc.md").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n<!-- MODE: READ_ONLY_PLAN -->\n", encoding="utf-8")
        (g_repo / "p_rop.txt").write_text("<!-- MODE: READ_ONLY_PLAN -->\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(g_repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(g_repo), check=True)
        guard_lines = [ln.strip() for ln in sh_txt.splitlines() if "IS_READ_ONLY" in ln or "COMMIT_SHA=\"READ_ONLY" in ln]
        assert any("READ_ONLY_PLAN" in ln for ln in guard_lines)
        guard_sh = (
            'IS_READ_ONLY=0; IS_READ_ONLY_PLAN=0; '
            'if ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "$1" 2>/dev/null; then '
            '  if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "$1" 2>/dev/null || { ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "$1" 2>/dev/null && grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "$2" 2>/dev/null; }; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; '
            '  elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "$1" "$2" 2>/dev/null; then IS_READ_ONLY=1; fi; '
            'fi; '
            'if [ "${IS_READ_ONLY}" = "1" ]; then [ -n "$(git status --porcelain)" ] && exit 1; if [ "${IS_READ_ONLY_PLAN}" = "1" ]; then echo READ_ONLY_PLAN; else echo READ_ONLY; fi; else echo WRITE_COMMIT; fi'
        )
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_ro.md", "p_rop.txt"], cwd=str(g_repo), capture_output=True, text=True, check=True).stdout.strip() == "READ_ONLY"
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_rop.md", "p_rop.txt"], cwd=str(g_repo), capture_output=True, text=True, check=True).stdout.strip() == "READ_ONLY_PLAN"
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_wc.md", "p_rop.txt"], cwd=str(g_repo), capture_output=True, text=True, check=True).stdout.strip() == "WRITE_COMMIT"
        (g_repo / "base.txt").write_text("dirty\n", encoding="utf-8")
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_rop.md", "p_rop.txt"], cwd=str(g_repo), capture_output=True, text=True).returncode == 1
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_ro.md", "p_rop.txt"], cwd=str(g_repo), capture_output=True, text=True).returncode == 1

        # 6. ExportCodebaseTool [READ_ONLY_PLAN], repo_tree FORMAT, agy_run auto-continuation & immutable prompt_initio.txt
        sum_lines = ExportCodebaseTool.summarize_repo_file_ast("docs/missions/011_audit_plan_ro.md", {}, root_dir=sim_root)
        assert sum_lines and "[READ_ONLY_PLAN]" in sum_lines[0]
        tree_out = sim_root / "tmp/test_tree.txt"
        tree_out.parent.mkdir(parents=True, exist_ok=True)
        ExportCodebaseTool._write_tree_only_bundle(tree_out, "b0-lot0.0", ["docs/missions/011_audit_plan_ro.md"], 0, root_dir=sim_root)
        assert "[READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT]" in tree_out.read_text(encoding="utf-8")
        agy_src = (repo_root / "tools/agy_run.py").read_text(encoding="utf-8")
        assert "_MODE_RO_PLAN_RE" in agy_src and "MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN" in agy_src
        tpl_path = repo_root / "docs/ssot/prompt_initio.txt"
        tpl_raw = tpl_path.read_bytes()
        tpl_txt = tpl_raw.decode("utf-8")
        assert tpl_path.is_file() and not has_custom_mission_brief(tpl_path) and len(tpl_txt.splitlines()) <= 35 and len(tpl_raw) < 3500

        # 7. Prompt alignment (Single-Writer, EOF pagination, mode scoping), meta_prompt.yaml SSOT & mode-aware TARGET_RUNS hydration
        assert "Single-Writer" in tpl_txt and "journal de phase" not in tpl_txt
        assert "EOF" in tpl_txt and "1001..1200" not in tpl_txt and "READ_ONLY_PLAN" in tpl_txt and all(t in tpl_txt for t in ("TOOL-DEVEX-17", "DEVEX_ONLY", "brussels_ring2_res6", "westhoek_rural_ring1_res6"))
        inv_txt = (repo_root / "docs/prompts/inv.txt").read_text(encoding="utf-8")
        run_txt = (repo_root / "docs/prompts/run.txt").read_text(encoding="utf-8")
        for p_txt in (inv_txt, run_txt):
            assert "EOF" in p_txt and "1001..1200" not in p_txt and "6 appels" not in p_txt
        assert all(b not in run_txt for b in ("make doc &&", "via `make doc`", "0,23 s", "~48 s", "uccle_churchill", "4+1", "sentinel_arlon_luxembourg", "batch(${BATCH_ID}):", 'git commit -m "..."'))
        assert all(t in run_txt for t in ("make doc run=", "perimeters_toi_cfg.csv", 'git commit -m "{BUILD_ID}: {OM_SLUG}"', "TOOL-DEVEX-17", "DEVEX_ONLY", "brussels_ring2_res6", "westhoek_rural_ring1_res6"))
        assert "meta_prompt.yaml" in inv_txt and "yaml/specs/tool/" in inv_txt
        mp_txt = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        mp_doc = yaml.safe_load(mp_txt)
        ahc_doc = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
        assert len(mp_txt.splitlines()) <= 135 and "make doc &&" not in ahc_doc["auto_spawn_read_only_contract"]["yaml_template"]
        assert "make iso-activate" in ahc_doc["auto_spawn_read_only_contract"]["yaml_template"] and "make iso-activate" in ahc_doc["auto_spawn_read_only_contract"]["iso_replay_rule"]
        cli_routing_txt = " ".join(str(v) for v in mp_doc["cli_investigation_routing"].values())
        for cli_cmd in ("capsule-audit", "sql-probe", "metrics-summary", "metrics-forecast", "sources-discover", "overture-schema-check", "budget", "impact", "schema-probe", "capsule-inspect", "check-fast"):
            assert cli_cmd in cli_routing_txt, f"Missing '{cli_cmd}' in cli_investigation_routing"
        gf = mp_doc["git_forensics_routing"]
        assert {"rule", "status_and_log", "diff_stat", "file_diff"}.issubset(gf.keys())
        gf_txt = " ".join(str(v) for v in gf.values())
        assert all(tok in gf_txt for tok in ("git status -sb", "git log --oneline", "git diff --stat"))
        assert all("make etl-activate" not in s and "docs/ssot/" in s and "docs/v1.62/" not in s for s in (mp_txt, inv_txt, run_txt, tpl_txt))
        assert all("cli_investigation_routing" in s and "git_forensics_routing" in s and "make iso-activate" in s for s in (inv_txt, run_txt, tpl_txt))
        u_proto = mp_doc["ast_symbol_tree_guide"]["usage_protocol"]
        assert "EOF" in u_proto and "1001..1200" not in u_proto
        assert {"TOOL-DEVEX-09", "TOOL-DEVEX-10"}.issubset(set(mp_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["specs"]))
        mcc = ahc_doc["auto_spawn_read_only_contract"]["mission_catalog_conventions"]
        assert {"generic_range", "generic_modes", "oneshot_range"}.issubset(mcc.keys())
        sample_run = {"run_id": "ISO_20261202T231318_2026-10-21.0_brussels_brussels", "run_dir": "data/runs/iso/ISO_20261202T231318_2026-10-21.0_brussels_brussels", "release": "2026-10-21.0", "dataset": "brussels", "toi": "brussels"}
        wc_md = "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nProse <!-- MODE: READ_ONLY_PLAN -->\n"
        ro_md = "<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n"
        rop_md = "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n"
        runs_src = (repo_root / "tools/mixins/batch_scheduler/mixin_batch_runs.py").read_text(encoding="utf-8")
        assert "uccle_churchill" not in runs_src and "data/runs/ISO_*" not in runs_src
        (sim_root / "config/ini").mkdir(parents=True, exist_ok=True)
        (sim_root / "config/ini/global_routing_cube.ini").write_text("[global]\nactive_toi = brussels\noverture_source_dataset = brussels\n", encoding="utf-8")
        (sim_root / "config/ini/iso_ingest_overture_transit.ini").write_text("[ingest_overture_transit]\noverture_source_dataset = brussels\n", encoding="utf-8")
        assert tool.extract_run_triplet(sim_root / "ISO_no_triplet", sim_root)[1:] == ("brussels", "brussels")
        for md_case in (wc_md, "# No mode header\n"):
            hyd_w = tool.hydrate_draft_target_runs(md_case, [sample_run], root_dir=sim_root)
            assert "Rejeu iso-périmètre obligatoire" in hyd_w and "make iso-activate" in hyd_w
            hyd_w0 = tool.hydrate_draft_target_runs(md_case, [], root_dir=sim_root)
            assert "data/runs/<dag>/<RUN_ID>/" in hyd_w0 and "toi=brussels dataset=brussels" in hyd_w0 and "uccle_churchill" not in hyd_w0 and "data/runs/ISO_*" not in hyd_w0
        hyd_ro = tool.hydrate_draft_target_runs(ro_md, [sample_run], root_dir=sim_root)
        assert "make capsule-inspect run=" in hyd_ro and "READ_ONLY" in hyd_ro and "Rejeu iso-périmètre obligatoire" not in hyd_ro and "make iso-activate" not in hyd_ro
        hyd_ro0 = tool.hydrate_draft_target_runs(ro_md, [], root_dir=sim_root)
        assert "data/runs/<dag>/<RUN_ID>/" in hyd_ro0 and "uccle_churchill" not in hyd_ro0 and "data/runs/ISO_*" not in hyd_ro0
        hyd_rop = tool.hydrate_draft_target_runs(rop_md, [sample_run], root_dir=sim_root)
        assert all(tok in hyd_rop for tok in ("make capsule-inspect run=", "validation_cmd", "AUTO_PLAN_MANIFEST", "ne pas exécuter en phase `READ_ONLY_PLAN`")) and "Rejeu iso-périmètre obligatoire" not in hyd_rop
        hyd_rop0 = tool.hydrate_draft_target_runs(rop_md, [], root_dir=sim_root)
        assert "data/runs/<dag>/<RUN_ID>/" in hyd_rop0 and "uccle_churchill" not in hyd_rop0 and "data/runs/ISO_*" not in hyd_rop0

        # 8. Dual-sentinel propagation on benelux_fr_de corridor run & fallback target_runs=[] ([TOOL-DEVEX-17])
        corridor_run = {"run_id": "ISO_20261221T164419_2026-11-18.0_benelux_border_corridor_benelux_fr_de", "run_dir": "data/runs/iso/ISO_20261221T164419_2026-11-18.0_benelux_border_corridor_benelux_fr_de", "release": "2026-11-18.0", "dataset": "benelux_border_corridor", "toi": "benelux_fr_de"}
        hyd_c_wc = tool.hydrate_draft_target_runs(wc_md, [corridor_run], root_dir=sim_root)
        assert "toi=brussels_ring2_res6 && make etl" in hyd_c_wc and "toi=westhoek_rural_ring1_res6 && make etl" in hyd_c_wc and "toi=benelux_fr_de && make etl" not in hyd_c_wc and "[TOOL-DEVEX-17]" in hyd_c_wc
        hyd_c_rop = tool.hydrate_draft_target_runs(rop_md, [corridor_run], root_dir=sim_root)
        assert "toi=brussels_ring2_res6 && make etl" in hyd_c_rop and "toi=westhoek_rural_ring1_res6 && make etl" in hyd_c_rop and "toi=benelux_fr_de && make etl" not in hyd_c_rop and "AUTO_PLAN_MANIFEST" in hyd_c_rop
        hyd_c_ro = tool.hydrate_draft_target_runs(ro_md, [corridor_run], root_dir=sim_root)
        assert f"make capsule-inspect run={corridor_run['run_id']}" in hyd_c_ro and "make iso-activate" not in hyd_c_ro
        (sim_root / "config/ini/global_routing_cube.ini").write_text("[global]\nactive_toi = benelux_fr_de\noverture_source_dataset = benelux_border_corridor\n", encoding="utf-8")
        hyd_c_fb = tool.hydrate_draft_target_runs(wc_md, [], root_dir=sim_root)
        assert "toi=brussels_ring2_res6 dataset=benelux_border_corridor && make etl" in hyd_c_fb and "toi=westhoek_rural_ring1_res6 dataset=benelux_border_corridor && make etl" in hyd_c_fb and "toi=benelux_fr_de" not in hyd_c_fb
        hyd_c_rop0 = tool.hydrate_draft_target_runs(rop_md, [], root_dir=sim_root)
        assert "brussels_ring2_res6" in hyd_c_rop0 and "westhoek_rural_ring1_res6" in hyd_c_rop0 and "DEVEX_ONLY" in hyd_c_rop0
