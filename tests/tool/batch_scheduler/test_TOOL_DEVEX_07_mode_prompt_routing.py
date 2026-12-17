# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_mode_prompt_routing.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates mode-specialized inv/run prompts, dynamic routing/fallback, plan_batch snapshots, and SSOT capitalization."""

from datetime import datetime
from pathlib import Path
import re
import subprocess
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq
import pytest
import yaml

from core.utils.utils_logging_cli import BRUSSELS_TZ
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
import tools.agy_run as agy_run_mod
from tools.agy_run import build_consolidated_prompt
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
from tools.mixins.om_manager import OM_CANONICAL_SECTIONS
from tools.om_manager import OmManagerTool


class TestToolDevex07ModePromptRouting(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Mode-specialized inv/run prompt contracts, routing priority, fallback, and batch snapshots."""

    def test_TOOL_DEVEX_07_mode_prompt_routing(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        prompts_root = repo_root / "docs/prompts"

        # 1. Physical prompts on disk: 6 specialized + 2 legacy fallback, byte limits, 6 OM sections, mode invariants, DocCoherence == []
        for legacy_n in ("inv.txt", "run.txt"):
            assert (prompts_root / legacy_n).is_file()
        spec_texts = {}
        for phase, max_b in (("inv", 3500), ("run", 5500)):
            for sfx in ("read", "plan", "write"):
                fp = prompts_root / f"{phase}_{sfx}.txt"
                assert fp.is_file(), f"Missing specialized prompt: {fp}"
                raw_b = fp.read_bytes()
                assert len(raw_b) < max_b, f"{fp.name} exceeds {max_b} B ({len(raw_b)} B)"
                txt = raw_b.decode("utf-8")
                assert not txt.startswith("# docs/prompts/"), f"Unexpected path header in {fp.name}"
                for sec in OM_CANONICAL_SECTIONS:
                    assert sec in txt, f"Missing canonical OM section '{sec}' in {fp.name}"
                assert all(tok in txt for tok in ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "LOT_CONTEXT.md", "EOF"))
                if phase == "inv":
                    assert "{DRAFT_CONTENT}" in txt
                else:
                    assert all(tok in txt for tok in ("{REPORT_FILE}", "Single-Writer", "=== RAPPORT DE CLÔTURE ==="))
                spec_texts[f"{phase}_{sfx}"] = txt

        for k_no_ap in ("inv_read", "run_read", "inv_write", "run_write"):
            assert "{AUTO_PLAN_BLOCK}" not in spec_texts[k_no_ap]
        assert all(tok in spec_texts["inv_read"] for tok in ("MODE: READ_ONLY", "0 manifeste", "{REPORT_FILE}", "Single-Writer", "=== RAPPORT DE CLÔTURE ===", "COMMIT_SHA=READ_ONLY", "[SKIP RUN MONOPHASE]"))
        assert all(tok in spec_texts["run_read"] for tok in ("COMMIT_SHA=READ_ONLY", "0 manifeste", "Repli mince rétro-compatible"))
        for k_ap in ("inv_plan", "run_plan"):
            assert all(tok in spec_texts[k_ap] for tok in ("{AUTO_PLAN_BLOCK}", "AUTO_PLAN_MANIFEST", "<= 12", "0 OVER", "0 NEAR"))
        assert all(tok in spec_texts["inv_plan"] for tok in ("MODE: READ_ONLY_PLAN", "[OPS-TIMEOUT-GUARD]", "43200", "25920", "{REPORT_FILE}", "Single-Writer", "=== RAPPORT DE CLÔTURE ===", "COMMIT_SHA=READ_ONLY_PLAN", "[SKIP RUN MONOPHASE]", "requires_etl_replay: true", "[TOOL-DEVEX-07]"))
        assert all(tok in spec_texts["run_plan"] for tok in ("Repli mince rétro-compatible", "COMMIT_SHA=READ_ONLY_PLAN", "requires_etl_replay: true", "[TOOL-DEVEX-07]", "uniquement si", "EOF")) and "intégralement en un seul tour" not in spec_texts["run_plan"]
        assert all(tok in spec_texts["inv_write"] for tok in ("[OPS-TIMEOUT-GUARD]", "make metrics-forecast", "43200", "25920", "+35%", "60%"))
        assert all(tok in spec_texts["run_write"] for tok in ("[META-QA-BEFORE-ETL]", "[OPS-VALHALLA-MEM]", "[OPS-CONCURRENCY-GUARD]", "[SKIP QA STAMP]", "uniquement si", "tmp/repo_tree.txt", "EOF", 'git commit -m "{BUILD_ID}: {OM_SLUG}"')) and "intégralement en un seul tour" not in spec_texts["run_write"]
        for fn_cap, lim_cap in (("inv_plan.txt", 2600), ("inv_write.txt", 2200), ("run_write.txt", 3000), ("inv_read.txt", 2200), ("run_read.txt", 1850), ("run_plan.txt", 2200), ("inv.txt", 2700), ("run.txt", 3500)):
            assert len((prompts_root / fn_cap).read_bytes()) <= lim_cap, f"{fn_cap} exceeds FinOps cap {lim_cap} B"
        assert "uniquement si" in (prompts_root / "run.txt").read_text(encoding="utf-8") and "intégralement en un seul tour" not in (prompts_root / "run.txt").read_text(encoding="utf-8")
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []

        # 1b. Anti-redundancy guardrail & KV-cache prefix invariance (>85%) on all 8 inv/run prompts while preserving WRITE_COMMIT tollgate
        tree_rx, tollgate = re.compile(r"exécute\s+`?make\s+tree`?", re.IGNORECASE), "python tools/sync_headers.py && make tree && make budget && make check-q"
        meta_sfx, dyn_vars = "- BUILD={BUILD_ID} | OM_SLUG={OM_SLUG} | LOG_FILE={LOG_FILE}", ("{PROMPT_FILE}", "{LOG_FILE}", "{REPORT_FILE}", "{BUILD_ID}", "{OM_SLUG}", "{DRAFT_CONTENT}")
        for inv_name in ("inv.txt", "inv_read.txt", "inv_plan.txt", "inv_write.txt"):
            inv_fp = prompts_root / inv_name; inv_txt = inv_fp.read_text(encoding="utf-8"); inv_lines = inv_txt.splitlines()
            assert len(inv_fp.read_bytes()) < 3500 and not tree_rx.search(inv_txt) and "make tree" not in inv_txt
            assert "ZoneInfo('Europe/Brussels')" in inv_lines[0] and "TZ=Europe/Brussels date" not in inv_lines[0]
            inv_pfx = inv_txt[:inv_txt.index(meta_sfx)]
            assert inv_txt.index("[TÉLÉMÉTRIE FIN]") < inv_txt.index(meta_sfx) < inv_txt.index("{DRAFT_CONTENT}") and all(tok not in inv_pfx for tok in dyn_vars) and len(inv_pfx.encode("utf-8")) * 100 > len(inv_fp.read_bytes()) * 85
            step2 = next(ln for ln in inv_lines if ln.startswith("2. "))
            assert step2.startswith("2. Lis `meta_prompt.yaml`") and "tmp/repo_tree.txt" in step2
        for run_name in ("run.txt", "run_read.txt", "run_plan.txt", "run_write.txt"):
            run_fp = prompts_root / run_name; run_txt = run_fp.read_text(encoding="utf-8"); run_lines = run_txt.splitlines()
            assert len(run_fp.read_bytes()) < 5500 and not tree_rx.search(run_txt) and "make tree" not in run_lines[0]
            assert "[TÉLÉMÉTRIE DÉBUT]" in run_lines[0] and "ZoneInfo('Europe/Brussels')" in run_lines[0] and "TZ=Europe/Brussels date" not in run_lines[0]
            run_pfx = run_txt[:run_txt.index(meta_sfx)]
            assert run_txt.index("[TÉLÉMÉTRIE FIN]") < run_txt.index(meta_sfx) and all(tok not in run_pfx for tok in dyn_vars) and len(run_pfx.encode("utf-8")) * 100 > len(run_fp.read_bytes()) * 85
            assert (tollgate in run_txt and "make tree" not in run_txt.replace(tollgate, "")) if run_name in ("run_write.txt", "run.txt") else ("make tree" not in run_txt)

        # 2. Dynamic routing & strict draft.md priority in build_consolidated_prompt() (isolated sim_root)
        sim_root = self.tmp_path / "mode_routing_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "meta_prompt.yaml").write_text((repo_root / "meta_prompt.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text(
            "# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        p_dir = sim_root / "docs/prompts"
        tpl_payloads = {
            "inv.txt": "TPL=INV_LEGACY|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}\n{AUTO_PLAN_BLOCK}\n{DRAFT_CONTENT}",
            "run.txt": "TPL=RUN_LEGACY|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}\n{AUTO_PLAN_BLOCK}",
            "inv_read.txt": "TPL=INV_READ|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}\n{DRAFT_CONTENT}",
            "run_read.txt": "TPL=RUN_READ|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}",
            "inv_plan.txt": "TPL=INV_PLAN|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}\n{AUTO_PLAN_BLOCK}\n{DRAFT_CONTENT}",
            "run_plan.txt": "TPL=RUN_PLAN|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}\n{AUTO_PLAN_BLOCK}",
            "inv_write.txt": "TPL=INV_WRITE|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}\n{DRAFT_CONTENT}",
            "run_write.txt": "TPL=RUN_WRITE|B={BUILD_ID}|S={OM_SLUG}|L={LOG_FILE}|P={PROMPT_FILE}|R={REPORT_FILE}",
        }
        for name, body in tpl_payloads.items():
            (p_dir / name).write_text(body, encoding="utf-8")

        cap = sim_root / "data/batches/ISO_20261207_120000_lot90.0"
        cases = (
            ("01__010_ro", "<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\nBody RO.\n", "", "TPL=INV_READ", "TPL=RUN_READ", False),
            ("02__011_plan", "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\nBody PLAN.\n", "", "TPL=INV_PLAN", "TPL=RUN_PLAN", True),
            ("03__012_write", "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\nProse <!-- MODE: READ_ONLY_PLAN -->.\n", "<!-- MODE: READ_ONLY_PLAN -->\n", "TPL=INV_WRITE", "TPL=RUN_WRITE", False),
            ("04__013_ro_prio", "<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n", "<!-- MODE: READ_ONLY_PLAN -->\n", "TPL=INV_READ", "TPL=RUN_READ", False),
            ("05__014_nomode_plan", "# Plain draft without mode\n", "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", "TPL=INV_WRITE", "TPL=RUN_PLAN", True),
            ("06__015_nomode_def", "# Plain draft without mode\n", "# Plain prompt without mode\n", "TPL=INV_WRITE", "TPL=RUN_WRITE", False),
        )
        for step_name, d_txt, p_txt, exp_inv, exp_run, exp_run_ap in cases:
            s_dir = cap / step_name
            s_dir.mkdir(parents=True, exist_ok=True)
            (s_dir / "draft.md").write_text(d_txt, encoding="utf-8")
            (s_dir / "prompt_initio.txt").write_text(p_txt, encoding="utf-8")
            p_rel = f"data/batches/{cap.name}/{step_name}/prompt_initio.txt"
            out_inv = build_consolidated_prompt("inv", "ssot", step_name, f"data/batches/{cap.name}/{step_name}/inv_thinking.log", draft_file=s_dir / "draft.md", prompts_dir=p_dir, prompt_file_rel=p_rel, build_id="b90-lot90.0")
            out_run = build_consolidated_prompt("run", "ssot", step_name, f"data/batches/{cap.name}/{step_name}/run_thinking.log", prompts_dir=p_dir, prompt_file_rel=p_rel, build_id="b90-lot90.0")
            assert exp_inv in out_inv and exp_run in out_run and "{AUTO_PLAN_BLOCK}" not in out_inv and "{AUTO_PLAN_BLOCK}" not in out_run
            if exp_inv == "TPL=INV_PLAN":
                assert AUTO_PLAN_START_MARKER in out_inv and AUTO_PLAN_END_MARKER in out_inv
            else:
                assert AUTO_PLAN_START_MARKER not in out_inv
            if exp_run_ap:
                assert AUTO_PLAN_START_MARKER in out_run and AUTO_PLAN_END_MARKER in out_run
            else:
                assert AUTO_PLAN_START_MARKER not in out_run

        # 3. BatchSchedulerTool.plan_batch() mode-specialized snapshot (before removing specialized prompts)
        (sim_root / "docs/missions/010_snap_ro.md").write_text(render_canonical_om("docs/missions/010_snap_ro.md", "010", mode="READ_ONLY", title="Snap RO"), encoding="utf-8")
        (sim_root / "docs/missions/011_snap_plan.md").write_text(render_canonical_om("docs/missions/011_snap_plan.md", "011", mode="READ_ONLY_PLAN", title="Snap Plan"), encoding="utf-8")
        (sim_root / "docs/missions/012_snap_write.md").write_text(render_canonical_om("docs/missions/012_snap_write.md", "012", mode="WRITE_COMMIT", title="Snap Write", note="Prose <!-- MODE: READ_ONLY_PLAN -->."), encoding="utf-8")
        sched = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b_spec = sched.plan_batch("010,011,012", lot_override=91, auto_start=False, materialize=True)
        for step_n, exp_i, exp_r in (
            ("01__010_snap_ro", "TPL=INV_READ", "TPL=RUN_READ"),
            ("02__011_snap_plan", "TPL=INV_PLAN", "TPL=RUN_PLAN"),
            ("03__012_snap_write", "TPL=INV_WRITE", "TPL=RUN_WRITE"),
        ):
            assert exp_i in (b_spec / step_n / "inv.txt").read_text(encoding="utf-8")
            assert exp_r in (b_spec / step_n / "run.txt").read_text(encoding="utf-8")

        # 4. Automatic fallback to inv.txt / run.txt in build_consolidated_prompt() & plan_batch() + FileNotFoundError [TOOL-DEVEX-04]
        for phase in ("inv", "run"):
            for sfx in ("read", "plan", "write"):
                (p_dir / f"{phase}_{sfx}.txt").unlink()
        for step_name, expect_ap in (("01__010_ro", False), ("02__011_plan", True), ("03__012_write", False)):
            s_dir = cap / step_name
            p_rel = f"data/batches/{cap.name}/{step_name}/prompt_initio.txt"
            fb_inv = build_consolidated_prompt("inv", "ssot", step_name, f"{step_name}/inv.log", draft_file=s_dir / "draft.md", prompts_dir=p_dir, prompt_file_rel=p_rel, build_id="b90-lot90.0")
            fb_run = build_consolidated_prompt("run", "ssot", step_name, f"{step_name}/run.log", prompts_dir=p_dir, prompt_file_rel=p_rel, build_id="b90-lot90.0")
            assert "TPL=INV_LEGACY" in fb_inv and "TPL=RUN_LEGACY" in fb_run
            assert (AUTO_PLAN_START_MARKER in fb_inv) is expect_ap and (AUTO_PLAN_START_MARKER in fb_run) is expect_ap
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b_fb = sched.plan_batch("010,011,012", lot_override=92, auto_start=False, materialize=True)
        for step_n in ("01__010_snap_ro", "02__011_snap_plan", "03__012_snap_write"):
            assert "TPL=INV_LEGACY" in (b_fb / step_n / "inv.txt").read_text(encoding="utf-8")
            assert "TPL=RUN_LEGACY" in (b_fb / step_n / "run.txt").read_text(encoding="utf-8")
        empty_pdir = self.tmp_path / "empty_prompts"
        empty_pdir.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-04\]"):
            build_consolidated_prompt("inv", "ssot", "missing", "missing/inv.log", draft_file=cap / "01__010_ro/draft.md", prompts_dir=empty_pdir, prompt_file_rel="data/batches/x/01__010_ro/prompt_initio.txt")

        # 5. SSOT capitalization & fractal ceilings
        mp_txt = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        assert len(mp_txt.splitlines()) <= 199 and len(mp_txt.encode("utf-8")) <= 28500
        mp_doc = yaml.safe_load(mp_txt)
        sync_bounds = " ".join(mp_doc["ast_symbol_tree_guide"]["synchronization_bounds"])
        u_proto = mp_doc["ast_symbol_tree_guide"]["usage_protocol"]
        assert "sync_repo_tree()" in sync_bounds and "0 appel make tree redondant en borne début et fin" in sync_bounds and "kvcache_prefix_invariance" in mp_doc["ast_symbol_tree_guide"] and "<=1380L" in u_proto and "<=192KB" in u_proto and "conditionnel en run_plan/run_write" in u_proto
        cli_rt = " ".join(str(v) for v in mp_doc["cli_investigation_routing"].values())
        assert all(tok in cli_rt for tok in ("om-read", "om-plan", "om-write", "om-lint"))
        tf_set = set(mp_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["transverse_files"])
        for expected_tf in (
            "docs/prompts/inv_read.txt", "docs/prompts/run_read.txt", "docs/prompts/inv_plan.txt",
            "docs/prompts/run_plan.txt", "docs/prompts/inv_write.txt", "docs/prompts/run_write.txt",
            "docs/prompts/om_read.txt", "docs/prompts/om_plan.txt", "docs/prompts/om_write.txt",
            "tools/om_manager.py", "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_om_templates_and_cli.py",
            "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_mode_prompt_routing.py",
        ):
            assert expected_tf in tf_set, f"Missing '{expected_tf}' in spec_routing_index"
        assert len((repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml").read_text(encoding="utf-8").splitlines()) <= 45
        assert len((repo_root / "tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py").read_text(encoding="utf-8").splitlines()) <= 208
        assert len((repo_root / "tools/batch_scheduler.py").read_text(encoding="utf-8").splitlines()) <= 210

        # 6. Europe/Brussels TZ propagation & now_brussels() in run_batch.sh, OM, worker, admin & agy_run
        fixed_cet, rb_sh = datetime(2025, 1, 15, 0, 30, 0, tzinfo=BRUSSELS_TZ), b_spec / "run_batch.sh"
        rb_txt, agy_src = rb_sh.read_text(encoding="utf-8"), (repo_root / "tools/agy_run.py").read_text(encoding="utf-8")
        assert 'export TZ="Europe/Brussels"' in rb_txt and subprocess.run(["bash", "-n", str(rb_sh)], check=False).returncode == 0
        assert 'if [ ! -s tmp/repo_tree.txt ]; then make tree; fi && cp tmp/repo_tree.txt "${STEP_DIR}/repo_tree.txt"' in rb_txt and "\n  make tree && cp tmp/repo_tree.txt" not in rb_txt and "exécute make tree" not in agy_src and agy_src.count("sync_repo_tree(") == 2
        with patch("tools.mixins.om_manager.mixin_om_scaffold.now_brussels", return_value=fixed_cet):
            assert "**Date** : 2025-01-15" in OmManagerTool(root_dir=sim_root).assemble_mission_markdown("write", "tz_probe", dryrun=True)["content"]
        with patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", return_value=MagicMock(pid=43210)) as m_wpop:
            sched.spawn_detached_worker(start_batch_id=b_spec.name)
        assert m_wpop.call_args.kwargs["env"]["TZ"] == "Europe/Brussels"
        st_rows = pq.read_table(b_spec / "batch_state.parquet").to_pylist(); st_rows[0]["status"] = "RUNNING_INV"; sched.write_state_parquet_atomic(b_spec, st_rows)
        with patch("tools.mixins.batch_scheduler.mixin_batch_admin.now_brussels", return_value=fixed_cet):
            assert sched.reconcile_aborted_batch_state(b_spec) >= 1 and pq.read_table(b_spec / "batch_state.parquet").to_pylist()[0]["ended_at"] == "2025-01-15 00:30:00"
        m_apop = MagicMock(pid=9999, poll=MagicMock(return_value=0))
        with patch.object(agy_run_mod.pty, "openpty", return_value=(991, 992)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_read_until_prompt_ready", return_value=""), patch.object(agy_run_mod, "_capture_and_close_usage", return_value="ok"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "now_brussels", return_value=fixed_cet), patch.object(agy_run_mod.subprocess, "Popen", return_value=m_apop) as m_pop:
            agy_log = agy_run_mod.run_pty_session("run", "tz_probe", root_dir=sim_root, agy_cmd=["true"], prompt_file=cap / "01__010_ro/prompt_initio.txt", log_file=cap / "01__010_ro/run_thinking.log", raw_log_file=cap / "01__010_ro/run_raw.log")
        assert m_pop.call_args.kwargs["env"]["TZ"] == "Europe/Brussels" and "=== [TÉLÉMÉTRIE FIN] END=2025-01-15 00:30:00" in agy_log.read_text(encoding="utf-8")
