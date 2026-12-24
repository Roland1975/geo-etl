# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_monophase_om_read.py
"""[TOOL-DEVEX-07] & [TOOL-DEVEX-16] Validates rationalized prompts, monophase READ_ONLY & READ_ONLY_PLAN deliverable/continuation logic, and real Bash run_batch.sh execution."""

import itertools, json, os, subprocess, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
import tools.agy_run as agy_run_mod
from tools.agy_run import _is_mission_deliverable_ready, run_pty_session
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
import tools.mixins.batch_scheduler.mixin_batch_pty_healing as pty_heal_mod


class TestToolDevex07MonophaseOmRead(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [TOOL-DEVEX-16] Validates monophase om-read & om-plan execution, deliverable checks, continuation routing, self-heal inv_thinking.log reading, and prompt rationalization."""

    def test_TOOL_DEVEX_07_monophase_om_read(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        prompts_root = repo_root / "docs/prompts"

        # 1. Disk contract on 6 rationalized templates
        for phase, max_b in (("inv", 3500), ("run", 5500)):
            for sfx in ("read", "plan", "write"):
                fp = prompts_root / f"{phase}_{sfx}.txt"
                assert fp.is_file() and len(fp.read_bytes()) < max_b
        inv_read_txt = (prompts_root / "inv_read.txt").read_text(encoding="utf-8")
        run_read_txt = (prompts_root / "run_read.txt").read_text(encoding="utf-8")
        inv_plan_txt = (prompts_root / "inv_plan.txt").read_text(encoding="utf-8")
        run_plan_txt = (prompts_root / "run_plan.txt").read_text(encoding="utf-8")
        assert all(t in inv_read_txt for t in ("{REPORT_FILE}", "Single-Writer", "=== RAPPORT DE CLÔTURE ===", "COMMIT_SHA=READ_ONLY", "[SKIP RUN MONOPHASE]", "0 manifeste"))
        assert all(t in inv_plan_txt for t in ("{REPORT_FILE}", "Single-Writer", "=== RAPPORT DE CLÔTURE ===", "COMMIT_SHA=READ_ONLY_PLAN", "[SKIP RUN MONOPHASE]", "{AUTO_PLAN_BLOCK}", "AUTO_PLAN_MANIFEST"))
        assert "Repli mince rétro-compatible" in run_read_txt and "COMMIT_SHA=READ_ONLY" in run_read_txt
        assert "Repli mince rétro-compatible" in run_plan_txt and "uniquement si" in run_plan_txt and "EOF" in run_plan_txt and "intégralement en un seul tour" not in run_plan_txt

        # 2. _is_mission_deliverable_ready("inv", ...) for READ_ONLY & READ_ONLY_PLAN monophase vs WRITE_COMMIT biphasic
        sim_root = self.tmp_path / "monophase_unit"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "tmp"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        for fn in ("inv_read.txt", "inv_plan.txt", "inv_write.txt", "run_read.txt", "run_plan.txt", "run_write.txt", "inv.txt", "run.txt"):
            (sim_root / "docs/prompts" / fn).write_text((prompts_root / fn).read_text(encoding="utf-8"), encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text((repo_root / "meta_prompt.yaml").read_text(encoding="utf-8"), encoding="utf-8")

        t0 = time.time() - 5.0
        cap_ro = sim_root / "data/batches/ISO_20261213_220000_lot95.0/01__010_ro_mono"
        cap_ro.mkdir(parents=True, exist_ok=True)
        d_ro, p_ro, r_ro, l_ro = cap_ro / "draft.md", cap_ro / "prompt_initio.txt", cap_ro / "final_report.md", cap_ro / "inv_thinking.log"
        d_ro.write_text("<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        p_ro.write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n# Brief present\n<!-- MODE: READ_ONLY_PLAN -->\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        l_ro.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "ro_mono", sim_root, "ssot", l_ro, t0, prompt_initio_path=p_ro, report_path=r_ro) is False
        r_ro.write_text("<!-- final_report.md -->\n# Pure RO Report\n", encoding="utf-8")
        l_ro.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n--- [AUTO-CONTINUATION #1/3] ---\nEmit === RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "ro_mono", sim_root, "ssot", l_ro, t0, prompt_initio_path=p_ro, report_path=r_ro) is False
        p_ro.write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        for ok_close in ("=== RAPPORT DE CLÔTURE ===\n", "  === RAPPORT DE CLÔ\n", "[TÉLÉMÉTRIE FIN]\n"):
            l_ro.write_text(f"=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n{ok_close}", encoding="utf-8")
            assert _is_mission_deliverable_ready("inv", "ro_mono", sim_root, "ssot", l_ro, t0, prompt_initio_path=p_ro, report_path=r_ro) is True

        cap_rop = sim_root / "data/batches/ISO_20261213_220000_lot95.0/02__011_rop_mono"
        cap_rop.mkdir(parents=True, exist_ok=True)
        d_rp, p_rp, r_rp, l_rp = cap_rop / "draft.md", cap_rop / "prompt_initio.txt", cap_rop / "final_report.md", cap_rop / "inv_thinking.log"
        d_rp.write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        p_rp.write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        l_rp.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "rop_mono", sim_root, "ssot", l_rp, t0, prompt_initio_path=p_rp, report_path=r_rp) is False
        r_rp.write_text("<!-- final_report.md -->\n# Missing manifest\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "rop_mono", sim_root, "ssot", l_rp, t0, prompt_initio_path=p_rp, report_path=r_rp) is False
        r_rp.write_text(f"<!-- final_report.md -->\n{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "rop_mono", sim_root, "ssot", l_rp, t0, prompt_initio_path=p_rp, report_path=r_rp) is True

        c_bi = sim_root / "data/batches/ISO_20261213_220000_lot95.0/03__012_wc_bi"
        c_bi.mkdir(parents=True, exist_ok=True)
        (c_bi / "draft.md").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nProse <!-- MODE: READ_ONLY_PLAN -->\n", encoding="utf-8")
        (c_bi / "final_report.md").write_text("# Report ignored in biphasic inv\n", encoding="utf-8")
        (c_bi / "inv_thinking.log").write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        (c_bi / "prompt_initio.txt").write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "wc_bi", sim_root, "ssot", c_bi / "inv_thinking.log", t0, prompt_initio_path=c_bi / "prompt_initio.txt", report_path=c_bi / "final_report.md") is False
        (c_bi / "prompt_initio.txt").write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n# Custom Brief\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("inv", "wc_bi", sim_root, "ssot", c_bi / "inv_thinking.log", t0, prompt_initio_path=c_bi / "prompt_initio.txt", report_path=c_bi / "final_report.md") is True

        # 3. Mocked run_pty_session("inv", agy_cmd=None) continuation routing: READ_ONLY -> ro_msg; READ_ONLY_PLAN -> ro_plan_msg; WRITE_COMMIT -> classic inv msg
        for slug_c, hdr_c, exp_subs, forb_sub in (
            ("cont_ro", "<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n", ("MODE: READ_ONLY | MUTATIONS: FORBIDDEN",), "Finalise la rédaction de l'Ordre de Mission"),
            ("cont_rop", "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", ("MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN", "AUTO_PLAN_MANIFEST_START..END"), "Finalise la rédaction de l'Ordre de Mission"),
            ("cont_wc", "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nProse <!-- MODE: READ_ONLY_PLAN -->\n", ("Finalise la rédaction de l'Ordre de Mission",), "MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN"),
        ):
            cc = sim_root / f"data/batches/ISO_20261213_220001_lot96.0/01__012_{slug_c}"
            cc.mkdir(parents=True, exist_ok=True)
            (cc / "draft.md").write_text(hdr_c + "# Draft\n", encoding="utf-8")
            m_proc = MagicMock(pid=7777, poll=MagicMock(return_value=None), wait=MagicMock(return_value=0))
            orig_monotonic, orig_sleep, orig_time = time.monotonic, time.sleep, time.time
            mono_it = itertools.chain([10.0, 10.0, 11.0, 12.0, 13.0, 14.0], itertools.repeat(14.0))
            fake_time = SimpleNamespace(monotonic=lambda: next(mono_it), sleep=Mock(), time=orig_time)
            with patch.object(agy_run_mod.pty, "openpty", return_value=(991, 992)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod.os, "killpg"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "resolve_agy_bin", return_value="agy"), patch.object(agy_run_mod.subprocess, "Popen", return_value=m_proc), patch.object(agy_run_mod, "_is_mission_deliverable_ready", side_effect=[False, True]), patch.object(agy_run_mod, "time", fake_time), patch.object(pty_heal_mod, "time", fake_time), patch.object(agy_run_mod, "_read_until_prompt_ready", return_value=""), patch.object(agy_run_mod, "_capture_and_close_usage", return_value="ok"):
                assert time.monotonic is orig_monotonic and time.sleep is orig_sleep
                out_log = run_pty_session("inv", slug_c, draft_file=cc / "draft.md", root_dir=sim_root, agy_cmd=None, max_timeout=30.0, log_file=cc / "inv_thinking.log", raw_log_file=cc / "inv_raw.log", prompt_file=cc / "prompt_initio.txt", report_file=cc / "final_report.md")
            cont_body = out_log.read_text(encoding="utf-8").split("--- [AUTO-CONTINUATION #1/3] ---", 1)[1]
            assert all(s in cont_body for s in exp_subs) and forb_sub not in cont_body

        # 4. Real Bash execution of generated run_batch.sh in temp Git repo with lightweight stubs
        g_ws = self.tmp_path / "monophase_bash_ws"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "tmp", "tools"):
            (g_ws / sub).mkdir(parents=True, exist_ok=True)
        for fn in ("inv_read.txt", "inv_plan.txt", "inv_write.txt", "run_read.txt", "run_plan.txt", "run_write.txt", "inv.txt", "run.txt"):
            (g_ws / "docs/prompts" / fn).write_text((prompts_root / fn).read_text(encoding="utf-8"), encoding="utf-8")
        (g_ws / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (g_ws / "meta_prompt.yaml").write_text((repo_root / "meta_prompt.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        (g_ws / "tmp/repo_tree.txt").write_text("stub tree\n", encoding="utf-8")
        for sym in ("core", "config"): (g_ws / sym).symlink_to(repo_root / sym)
        for item in (repo_root / "tools").iterdir():
            if item.name not in ("agy_run.py", "batch_scheduler.py", "batch_spawn_plan.py", "check_qa.py", "__pycache__"): (g_ws / "tools" / item.name).symlink_to(item)
        (g_ws / "tracked.txt").write_text("clean\n", encoding="utf-8")
        (g_ws / ".gitignore").write_text("data/\ntmp/\n__pycache__/\n*.pyc\n", encoding="utf-8")
        (g_ws / "tools/agy_run.py").write_text(
            "import json, os, sys\nfrom pathlib import Path\nargs = sys.argv[1:]; mode = args[0]\n"
            "def _arg(fl): return args[args.index(fl)+1] if fl in args else ''\n"
            "Path(os.environ['STUB_CALLS']).open('a', encoding='utf-8').write(json.dumps({'tool':'agy_run','mode':mode,'report':_arg('--report-file'),'log':_arg('--log-file')})+'\\n')\n"
            "sc = os.environ.get('STUB_SCENARIO', 'ok')\n"
            "if sc == 'dirty': Path('tracked.txt').write_text('mutated\\n', encoding='utf-8')\n"
            "if mode == 'inv' and _arg('--report-file'):\n"
            "    if sc != 'missing_rep': Path(_arg('--report-file')).write_text('# Monophase Report\\n', encoding='utf-8')\n"
            "    Path(_arg('--log-file')).write_text('=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\\n=================================\\n' + ('' if sc == 'missing_close' else '=== RAPPORT DE CLÔTURE ===\\n'), encoding='utf-8')\n"
            "elif mode == 'inv':\n"
            "    Path(_arg('--prompt-file')).write_text('>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\\n# Brief\\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\\n', encoding='utf-8')\n"
            "    Path(_arg('--log-file')).write_text('=================================\\n[TÉLÉMÉTRIE FIN]\\n', encoding='utf-8')\n"
            "else:\n"
            "    Path(_arg('--report-file')).write_text('# Biphasic Report\\n', encoding='utf-8')\n"
            "    Path(_arg('--log-file')).write_text('=================================\\n=== RAPPORT DE CLÔTURE ===\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        (g_ws / "tools/batch_scheduler.py").write_text(
            "import json, os, sys\nfrom pathlib import Path\nargs = sys.argv[1:]; cmd = args[0]\n"
            "Path(os.environ['STUB_CALLS']).open('a', encoding='utf-8').write(json.dumps({'tool':'batch_scheduler','cmd':cmd,'args':args[1:]})+'\\n')\n"
            "if cmd == 'format-commit': print('b1-lot1.0: stub')\n"
            "elif cmd == 'heal': sys.exit(int(os.environ.get('STUB_HEAL_RC', '0')))\n",
            encoding="utf-8",
        )
        (g_ws / "tools/batch_spawn_plan.py").write_text(
            "import json, os, sys\nfrom pathlib import Path\nPath(os.environ['STUB_CALLS']).open('a', encoding='utf-8').write(json.dumps({'tool':'batch_spawn_plan','args':sys.argv[1:]})+'\\n')\n",
            encoding="utf-8",
        )
        (g_ws / "tools/check_qa.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
        for mid, slug_m, mode_m, title_m in (("010", "mono_ro", "READ_ONLY", "Mono RO"), ("011", "mono_plan", "READ_ONLY_PLAN", "Mono Plan"), ("012", "bi_write", "WRITE_COMMIT", "Bi Write")):
            (g_ws / f"docs/missions/{mid}_{slug_m}.md").write_text(render_canonical_om(f"docs/missions/{mid}_{slug_m}.md", mid, mode=mode_m, title=title_m), encoding="utf-8")
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"], ["git", "add", "."], ["git", "commit", "-q", "-m", "init"]):
            subprocess.run(gcmd, cwd=str(g_ws), check=True)
        sched = BatchSchedulerTool(root_dir=g_ws)
        b_ro, b_rop, b_wc = sched.plan_batch("010", lot_override=101, auto_start=False, materialize=True), sched.plan_batch("011", lot_override=102, auto_start=False, materialize=True), sched.plan_batch("012", lot_override=103, auto_start=False, materialize=True)
        env_base = {**os.environ, "PYTHONPATH": repo_root.as_posix(), "BATCH_SUPERVISED": "1", "STUB_SCENARIO": "ok"}

        # (a)-(c) READ_ONLY & READ_ONLY_PLAN monophase: nominal (both), dirty+missing_rep (RO), missing_close (RO_PLAN) -> 100% branches
        for m_lbl, b_dir_m in (("READ_ONLY", b_ro), ("READ_ONLY_PLAN", b_rop)):
            calls_a = self.tmp_path / f"calls_a_{m_lbl}.jsonl"
            res_a = subprocess.run(["bash", (b_dir_m / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_a.as_posix()}, capture_output=True, text=True)
            assert res_a.returncode == 0 and f"⏭️ [SKIP RUN MONOPHASE]" in res_a.stdout and f"(MODE: {m_lbl})" in res_a.stdout
            evs_a = [json.loads(ln) for ln in calls_a.read_text(encoding="utf-8").splitlines()]
            agy_a = [e for e in evs_a if e["tool"] == "agy_run"]
            assert len(agy_a) == 1 and agy_a[0]["mode"] == "inv" and agy_a[0]["report"].endswith("/final_report.md") and not any(e["tool"] == "batch_scheduler" and e["cmd"] == "heal" for e in evs_a)
            assert any(e["tool"] == "batch_scheduler" and e["cmd"] == "update-state" and "DONE" in e["args"] and m_lbl in e["args"] for e in evs_a) and any(e["tool"] == "batch_spawn_plan" for e in evs_a)
        calls_b = self.tmp_path / "calls_b_READ_ONLY.jsonl"
        res_b = subprocess.run(["bash", (b_ro / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_b.as_posix(), "STUB_SCENARIO": "dirty"}, capture_output=True, text=True)
        assert res_b.returncode == 1 and "READ_ONLY mission mutated workspace" in res_b.stdout and not any(json.loads(ln)["tool"] == "batch_scheduler" and json.loads(ln)["cmd"] == "heal" for ln in calls_b.read_text(encoding="utf-8").splitlines())
        (g_ws / "tracked.txt").write_text("clean\n", encoding="utf-8")
        for m_lbl, b_dir_m, sc_name in (("READ_ONLY", b_ro, "missing_rep"), ("READ_ONLY_PLAN", b_rop, "missing_close")):
            calls_c = self.tmp_path / f"calls_{m_lbl}_{sc_name}.jsonl"
            res_c = subprocess.run(["bash", (b_dir_m / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_c.as_posix(), "STUB_SCENARIO": sc_name, "STUB_HEAL_RC": "0"}, capture_output=True, text=True)
            assert res_c.returncode == 0 and f"(MODE: {m_lbl})" in res_c.stdout and any(e["tool"] == "batch_scheduler" and e["cmd"] == "heal" and "--phase" in e["args"] and "run" in e["args"] and "--mode" in e["args"] and m_lbl in e["args"] for e in (json.loads(ln) for ln in calls_c.read_text(encoding="utf-8").splitlines()))

        # (c-bis) Tier-2 self-heal reads closure from inv_thinking.log for READ_ONLY_PLAN (Single-Writer)
        step_rop = b_rop / "01__011_mono_plan"
        (step_rop / "inv_thinking.log").write_text("=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        (step_rop / "run_thinking.log").write_text("", encoding="utf-8")
        def _t2_write_plan(**kw: object) -> int:
            valid_yml = 'mode: WRITE_COMMIT\nmissions:\n  - slug: "fix_ok"\n    title: "Fix OK"\n    context_source: "Audit"\n    objectives: ["Fix"]\n    target_files: ["tools/x.py"]\n    ssot_specs: ["TOOL-DEVEX-07"]\n    requires_etl_replay: true\n    validation_cmd: "make iso-activate stages=\\"0-100\\" && make etl && make capsule-inspect run=<new_run_id> compare=ISO_ref"\n'
            (step_rop / "final_report.md").write_text(f"# Healed\n{AUTO_PLAN_START_MARKER}\n```yaml\n{valid_yml}```\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
            Path(str(kw["log_path"])).write_text("", encoding="utf-8"); return 1
        assert sched.run_self_heal_recovery(batch_dir=b_rop, seq="01", slug="mono_plan", phase="run", mode="READ_ONLY_PLAN", exit_code=1, max_attempts=1, tier2_runner=_t2_write_plan) == 0

        # (d) WRITE_COMMIT remains biphasic inv + run, 0 [SKIP RUN MONOPHASE]
        calls_wc = self.tmp_path / "calls_wc.jsonl"
        res_wc = subprocess.run(["bash", (b_wc / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_wc.as_posix()}, capture_output=True, text=True)
        assert res_wc.returncode == 0 and "[SKIP RUN MONOPHASE]" not in res_wc.stdout
        assert [json.loads(ln)["mode"] for ln in calls_wc.read_text(encoding="utf-8").splitlines() if json.loads(ln)["tool"] == "agy_run"] == ["inv", "run"]

        # 5. SSOT capitalization & fractal ceilings
        for rel_p, lim in (("tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py", 208), ("tools/agy_run.py", 250), ("tools/mixins/batch_scheduler/mixin_batch_runs.py", 250), ("tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py", 250)):
            assert len((repo_root / rel_p).read_text(encoding="utf-8").splitlines()) <= lim
        assert len((repo_root / "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_om_templates_and_cli.py").read_text(encoding="utf-8").splitlines()) <= 300
        spec07, mp_txt = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml").read_text(encoding="utf-8"), (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        mp_doc = yaml.safe_load(mp_txt)
        ahc_doc = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
        assert len(spec07.splitlines()) <= 45 and "test_TOOL_DEVEX_07_monophase_om_read.py" in spec07 and "19)" in spec07 and "21)" in spec07
        assert len(mp_txt.splitlines()) <= 135 and len(mp_txt.encode("utf-8")) <= 20000
        assert all("[SKIP RUN MONOPHASE]" in ahc_doc["auto_spawn_read_only_contract"]["mission_modes"][m] for m in ("READ_ONLY", "READ_ONLY_PLAN")) and "conditionnel en run_plan" in mp_doc["ast_symbol_tree_guide"]["usage_protocol"]
        assert "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_monophase_om_read.py" in mp_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["transverse_files"]
