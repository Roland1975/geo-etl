# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_monophase_om_read.py
"""[TOOL-DEVEX-07] & [TOOL-DEVEX-16] Validates rationalized prompts, monophase READ_ONLY deliverable/continuation logic, and real Bash run_batch.sh execution."""

import itertools, json, os, subprocess, time
from pathlib import Path
from unittest.mock import MagicMock, patch
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
import tools.agy_run as agy_run_mod
from tools.agy_run import _is_mission_deliverable_ready, run_pty_session
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin


class TestToolDevex07MonophaseOmRead(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [TOOL-DEVEX-16] Validates monophase om-read execution, deliverable checks, continuation routing, and prompt rationalization."""

    def test_TOOL_DEVEX_07_monophase_om_read(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        prompts_root = repo_root / "docs/prompts"

        # 1. Disk contract on 6 rationalized templates + DocCoherence == []
        for phase, max_b in (("inv", 3500), ("run", 5500)):
            for sfx in ("read", "plan", "write"):
                fp = prompts_root / f"{phase}_{sfx}.txt"
                assert fp.is_file() and len(fp.read_bytes()) < max_b
        inv_read_txt = (prompts_root / "inv_read.txt").read_text(encoding="utf-8")
        run_read_txt = (prompts_root / "run_read.txt").read_text(encoding="utf-8")
        run_plan_txt = (prompts_root / "run_plan.txt").read_text(encoding="utf-8")
        assert all(t in inv_read_txt for t in ("{REPORT_FILE}", "Single-Writer", "=== RAPPORT DE CLÔTURE ===", "COMMIT_SHA=READ_ONLY", "[SKIP RUN MONOPHASE]", "0 manifeste"))
        assert "Repli mince rétro-compatible" in run_read_txt and "COMMIT_SHA=READ_ONLY" in run_read_txt
        assert "uniquement si" in run_plan_txt and "EOF" in run_plan_txt and "intégralement en un seul tour" not in run_plan_txt
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []

        # 2. _is_mission_deliverable_ready("inv", ...) for pure READ_ONLY vs READ_ONLY_PLAN & WRITE_COMMIT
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

        for slug_b, hdr_b in (("rop_bi", "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n"), ("wc_bi", "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nProse <!-- MODE: READ_ONLY -->\n")):
            c_bi = sim_root / f"data/batches/ISO_20261213_220000_lot95.0/02__011_{slug_b}"
            c_bi.mkdir(parents=True, exist_ok=True)
            (c_bi / "draft.md").write_text(hdr_b, encoding="utf-8")
            (c_bi / "final_report.md").write_text("# Report ignored in biphasic inv\n", encoding="utf-8")
            (c_bi / "inv_thinking.log").write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
            (c_bi / "prompt_initio.txt").write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
            assert _is_mission_deliverable_ready("inv", slug_b, sim_root, "ssot", c_bi / "inv_thinking.log", t0, prompt_initio_path=c_bi / "prompt_initio.txt", report_path=c_bi / "final_report.md") is False
            (c_bi / "prompt_initio.txt").write_text(">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n# Custom Brief\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
            assert _is_mission_deliverable_ready("inv", slug_b, sim_root, "ssot", c_bi / "inv_thinking.log", t0, prompt_initio_path=c_bi / "prompt_initio.txt", report_path=c_bi / "final_report.md") is True

        # 3. Mocked run_pty_session("inv", agy_cmd=None) continuation routing: pure READ_ONLY -> ro_msg; READ_ONLY_PLAN / WRITE_COMMIT -> classic inv msg
        for slug_c, hdr_c, exp_sub, forb_sub in (
            ("cont_ro", "<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n", "MODE: READ_ONLY | MUTATIONS: FORBIDDEN", "Finalise la rédaction de l'Ordre de Mission"),
            ("cont_rop", "<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", "Finalise la rédaction de l'Ordre de Mission", "MODE: READ_ONLY | MUTATIONS: FORBIDDEN"),
            ("cont_wc", "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\nProse <!-- MODE: READ_ONLY -->\n", "Finalise la rédaction de l'Ordre de Mission", "MODE: READ_ONLY | MUTATIONS: FORBIDDEN"),
        ):
            cc = sim_root / f"data/batches/ISO_20261213_220001_lot96.0/01__012_{slug_c}"
            cc.mkdir(parents=True, exist_ok=True)
            (cc / "draft.md").write_text(hdr_c + "# Draft\n", encoding="utf-8")
            m_proc = MagicMock(pid=7777, poll=MagicMock(return_value=None), wait=MagicMock(return_value=0))
            mono_it = itertools.chain([10.0, 10.0, 11.0, 12.0, 13.0, 14.0], itertools.repeat(14.0))
            with patch.object(agy_run_mod.pty, "openpty", return_value=(991, 992)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod.os, "killpg"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "resolve_agy_bin", return_value="agy"), patch.object(agy_run_mod.subprocess, "Popen", return_value=m_proc), patch.object(agy_run_mod, "_is_mission_deliverable_ready", side_effect=[False, True]), patch.object(agy_run_mod.time, "sleep"), patch("time.monotonic", side_effect=lambda: next(mono_it)), patch.object(agy_run_mod, "_read_until_prompt_ready", return_value=""), patch.object(agy_run_mod, "_capture_and_close_usage", return_value="ok"):
                out_log = run_pty_session("inv", slug_c, draft_file=cc / "draft.md", root_dir=sim_root, agy_cmd=None, max_timeout=30.0, log_file=cc / "inv_thinking.log", raw_log_file=cc / "inv_raw.log", prompt_file=cc / "prompt_initio.txt", report_file=cc / "final_report.md")
            cont_body = out_log.read_text(encoding="utf-8").split("--- [AUTO-CONTINUATION #1/3] ---", 1)[1]
            assert exp_sub in cont_body and forb_sub not in cont_body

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
            "import json, os, sys\nfrom pathlib import Path\n"
            "args = sys.argv[1:]; mode = args[0]\n"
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
            "import json, os, sys\nfrom pathlib import Path\n"
            "args = sys.argv[1:]; cmd = args[0]\n"
            "Path(os.environ['STUB_CALLS']).open('a', encoding='utf-8').write(json.dumps({'tool':'batch_scheduler','cmd':cmd,'args':args[1:]})+'\\n')\n"
            "if cmd == 'format-commit': print('b1-lot1.0: stub')\n"
            "elif cmd == 'heal': sys.exit(int(os.environ.get('STUB_HEAL_RC', '0')))\n",
            encoding="utf-8",
        )
        (g_ws / "tools/batch_spawn_plan.py").write_text(
            "import json, os, sys\nfrom pathlib import Path\n"
            "Path(os.environ['STUB_CALLS']).open('a', encoding='utf-8').write(json.dumps({'tool':'batch_spawn_plan','args':sys.argv[1:]})+'\\n')\n",
            encoding="utf-8",
        )
        (g_ws / "tools/check_qa.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
        for mid, slug_m, mode_m, title_m in (("010", "mono_ro", "READ_ONLY", "Mono RO"), ("011", "bi_plan", "READ_ONLY_PLAN", "Bi Plan"), ("012", "bi_write", "WRITE_COMMIT", "Bi Write")):
            (g_ws / f"docs/missions/{mid}_{slug_m}.md").write_text(render_canonical_om(f"docs/missions/{mid}_{slug_m}.md", mid, mode=mode_m, title=title_m), encoding="utf-8")
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"], ["git", "add", "."], ["git", "commit", "-q", "-m", "init"]):
            subprocess.run(gcmd, cwd=str(g_ws), check=True)
        sched = BatchSchedulerTool(root_dir=g_ws)
        b_ro, b_rop, b_wc = sched.plan_batch("010", lot_override=101, auto_start=False), sched.plan_batch("011", lot_override=102, auto_start=False), sched.plan_batch("012", lot_override=103, auto_start=False)

        # (a) Pure READ_ONLY nominal -> 1 inv (--report-file), 0 run, [SKIP RUN MONOPHASE], COMMIT_SHA=READ_ONLY, DONE
        calls_a = self.tmp_path / "calls_a.jsonl"
        env_base = {**os.environ, "PYTHONPATH": repo_root.as_posix(), "BATCH_SUPERVISED": "1", "STUB_CALLS": calls_a.as_posix(), "STUB_SCENARIO": "ok"}
        res_a = subprocess.run(["bash", (b_ro / "run_batch.sh").as_posix()], cwd=str(g_ws), env=env_base, capture_output=True, text=True)
        assert res_a.returncode == 0 and "⏭️ [SKIP RUN MONOPHASE]" in res_a.stdout
        evs_a = [json.loads(ln) for ln in calls_a.read_text(encoding="utf-8").splitlines()]
        agy_a = [e for e in evs_a if e["tool"] == "agy_run"]
        assert len(agy_a) == 1 and agy_a[0]["mode"] == "inv" and agy_a[0]["report"].endswith("/final_report.md") and not any(e["tool"] == "batch_scheduler" and e["cmd"] == "heal" for e in evs_a)
        assert any(e["tool"] == "batch_scheduler" and e["cmd"] == "update-state" and "DONE" in e["args"] and "READ_ONLY" in e["args"] for e in evs_a)

        # (b) Pure READ_ONLY dirty Git -> exit 1 Fail-Fast, 0 heal calls
        calls_b = self.tmp_path / "calls_b.jsonl"
        res_b = subprocess.run(["bash", (b_ro / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_b.as_posix(), "STUB_SCENARIO": "dirty"}, capture_output=True, text=True)
        assert res_b.returncode == 1 and "READ_ONLY mission mutated workspace" in res_b.stdout
        evs_b = [json.loads(ln) for ln in calls_b.read_text(encoding="utf-8").splitlines()]
        assert not any(e["tool"] == "batch_scheduler" and e["cmd"] == "heal" for e in evs_b)
        (g_ws / "tracked.txt").write_text("clean\n", encoding="utf-8")

        # (c) Pure READ_ONLY missing report/closure -> invokes heal --phase run --mode READ_ONLY
        for sc_name in ("missing_rep", "missing_close"):
            calls_c = self.tmp_path / f"calls_{sc_name}.jsonl"
            res_c = subprocess.run(["bash", (b_ro / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_c.as_posix(), "STUB_SCENARIO": sc_name, "STUB_HEAL_RC": "0"}, capture_output=True, text=True)
            assert res_c.returncode == 0 and "⏭️ [SKIP RUN MONOPHASE]" in res_c.stdout
            evs_c = [json.loads(ln) for ln in calls_c.read_text(encoding="utf-8").splitlines()]
            assert any(e["tool"] == "batch_scheduler" and e["cmd"] == "heal" and "--phase" in e["args"] and "run" in e["args"] and "--mode" in e["args"] and "READ_ONLY" in e["args"] for e in evs_c)

        # (d) READ_ONLY_PLAN & WRITE_COMMIT -> biphasic inv + run, 0 [SKIP RUN MONOPHASE]
        for label_d, b_dir_d in (("rop", b_rop), ("wc", b_wc)):
            calls_d = self.tmp_path / f"calls_{label_d}.jsonl"
            res_d = subprocess.run(["bash", (b_dir_d / "run_batch.sh").as_posix()], cwd=str(g_ws), env={**env_base, "STUB_CALLS": calls_d.as_posix(), "STUB_SCENARIO": "ok"}, capture_output=True, text=True)
            assert res_d.returncode == 0 and "[SKIP RUN MONOPHASE]" not in res_d.stdout
            agy_d = [json.loads(ln) for ln in calls_d.read_text(encoding="utf-8").splitlines() if json.loads(ln)["tool"] == "agy_run"]
            assert [e["mode"] for e in agy_d] == ["inv", "run"]

        # 5. SSOT capitalization & fractal ceilings
        assert len((repo_root / "tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py").read_text(encoding="utf-8").splitlines()) <= 208
        assert len((repo_root / "tools/agy_run.py").read_text(encoding="utf-8").splitlines()) <= 212
        assert len((repo_root / "tools/mixins/batch_scheduler/mixin_batch_runs.py").read_text(encoding="utf-8").splitlines()) <= 212
        assert len((repo_root / "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_om_templates_and_cli.py").read_text(encoding="utf-8").splitlines()) == 212
        spec07 = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml").read_text(encoding="utf-8")
        mp_txt = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        mp_doc = yaml.safe_load(mp_txt)
        assert len(spec07.splitlines()) <= 45 and "test_TOOL_DEVEX_07_monophase_om_read.py" in spec07 and "19)" in spec07
        assert len(mp_txt.splitlines()) <= 220 and len(mp_txt.encode("utf-8")) <= 32000
        assert "[SKIP RUN MONOPHASE]" in mp_doc["auto_spawn_read_only_contract"]["mission_modes"]["READ_ONLY"] and "conditionnel en run_plan" in mp_doc["ast_symbol_tree_guide"]["usage_protocol"]
        assert "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_monophase_om_read.py" in mp_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["transverse_files"]
