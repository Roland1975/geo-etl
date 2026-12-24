# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_pty_self_healing.py

import io, itertools, os, pty, sys, time
from pathlib import Path
from types import SimpleNamespace
from typing import List, Set
from unittest.mock import MagicMock, Mock, patch
import pyarrow.parquet as pq, pytest

from tests.base_test import BaseGeoETLTest
import tools.agy_run as agy_run_mod
from tools.agy_run import _is_mission_deliverable_ready, clean_ansi, detect_latest_version, extract_clean_turn_lines, run_pty_session
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import BatchPtyHealingMixin, PTY_STARTUP_STALL_MARKER
from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CHILD_WORKLOAD_RE
import tools.mixins.batch_scheduler.mixin_batch_pty_healing as pty_heal_mod


class TestToolDevex07PtySelfHealing(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates PTY slash-menu anti-stall, in-place unstall, seamless retry, and permanent disarm."""

    def test_TOOL_DEVEX_07_pty_self_healing(self) -> None:
        # 1) Leading '/' payload sanitization (direct + BatchSchedulerTool MRO)
        assert all(BatchPtyHealingMixin.sanitize_pty_prompt_payload(i) == o for i, o in (("", ""), ("/add-dir test", " /add-dir test"), ("\n/help", " /help"), ("\r\n/usage", " /usage"), (" /ok", " /ok"), ("[TÉLÉMÉTRIE DÉBUT]\n/app", "[TÉLÉMÉTRIE DÉBUT]\n/app")))
        assert BatchSchedulerTool.sanitize_pty_prompt_payload("/add-dir mro") == " /add-dir mro"

        # 2) Useful PTY activity predicate vs ANSI slash-menu & lot47 Models & Quota redraw chrome
        slash_chrome = "\x1b[36m> /add-dir\x1b[0m   Add a directory to the workspace\n/agents     List available custom agents\n/artifact   View and review artifacts\n/btw        Ask a side question\n/changelog  View release notes\n↓ 34 more\n↑/↓ Navigate · enter Select · tab Complete\n? for shortcuts\n"
        quota_chrome = "Models & Quota\nAccount: user@example.com (Google AI Ultra)\nWeekly Limit Remaining [██████████]\nFive Hour Limit Remaining\nRefreshes in 19m\n0m\n5m\n19m\nLoading quota summary...\nesc Close\n"
        assert BatchPtyHealingMixin.has_useful_pty_activity(slash_chrome) is False and BatchPtyHealingMixin.has_useful_pty_activity(quota_chrome) is False
        assert BatchPtyHealingMixin.has_useful_pty_activity("Echoed prompt instruction line", prompt_norm="Echoed prompt instruction line") is False
        assert BatchPtyHealingMixin.has_useful_pty_activity(slash_chrome + "○ Thought for 0.1s\n") is True and BatchPtyHealingMixin.has_useful_pty_activity(quota_chrome + "● Ran make etl\n") is True and BatchPtyHealingMixin.has_useful_pty_activity("Mission completed cleanly.\n") is True

        # Shared isolated simulated repo for real PTY self-healing scenarios
        ver = detect_latest_version(Path("docs"))
        ssot_rel = "docs/ssot" if ver == "ssot" else f"docs/v{ver}"
        sim_root = self.tmp_path / "sim_healing_repo"
        (sim_root / ssot_rel).mkdir(parents=True, exist_ok=True)
        (sim_root / f"{ssot_rel}/prompt_initio.txt").write_text("# template\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "docs/prompts").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        draft_p = sim_root / "draft_heal.md"
        draft_p.write_text("Self-healing PTY draft payload", encoding="utf-8")

        # 3) In-place unstall (ESC + Enter) on slash-menu stall -> succeeds on attempt 1/3 with zero restart
        cap1 = sim_root / "data/batches/ISO_20261125_000001_lot1/01__76_unstall"; cap1.mkdir(parents=True, exist_ok=True)
        cli_unstall = "import sys\nsys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush()\nin_modal, stalled, esc_seen, buf = False, False, False, ''\nwhile (ch := sys.stdin.read(1)):\n    if ch == '\\x1b':\n        if in_modal: in_modal = False; sys.stdout.write('\\n? for shortcuts\\n'); sys.stdout.flush()\n        elif stalled: esc_seen = True\n        continue\n    buf += ch\n    if ch in ('\\r', '\\n'):\n        line, buf = buf.strip(), ''\n        if '/usage' in line: in_modal = True; sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 95%\\nesc Close\\n'); sys.stdout.flush()\n        elif '/exit' in line and not in_modal: break\n        elif stalled and esc_seen: stalled = False; sys.stdout.write('○ Thought for 0.1s\\nUnstalled in-place recovery succeeded cleanly.\\n? for shortcuts\\n'); sys.stdout.flush()\n        elif line and not in_modal and not stalled: stalled = True; sys.stdout.write('> /add-dir   Add a directory to the workspace\\n↓ 34 more\\n? for shortcuts\\n'); sys.stdout.flush()\n"
        log1 = run_pty_session("inv", "om_unstall", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", cli_unstall], idle_timeout=0.14, max_timeout=10.0, log_file=cap1 / "inv_thinking.log", raw_log_file=cap1 / "inv_raw.log", prompt_file=cap1 / "prompt_initio.txt", unstall_schedule=(0.02, 0.06), startup_stall_timeout=0.8)
        log1_txt = log1.read_text(encoding="utf-8")
        assert "Unstalled in-place recovery succeeded cleanly." in log1_txt and "[BATCH SELF-HEALING] TUI slash-menu stall detected at t=" in log1_txt
        assert "resuming phase seamlessly" not in log1_txt and not (cap1 / "inv_raw.aborted_attempt1.log").exists() and log1_txt.count("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===") == 1

        # 4) Seamless restart (attempt 1/3 -> 2/3), DONE state (never FAILED), and global timeout deduction
        batch_dir = sim_root / "data/batches/ISO_20261125_000002_lot2"; cap2 = batch_dir / "01__76_restart"; cap2.mkdir(parents=True, exist_ok=True)
        tool = BatchSchedulerTool(root_dir=sim_root)
        tool.write_state_parquet_atomic(batch_dir, [{"seq": "01", "source_id": "76", "slug": "restart", "status": "PENDING", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0}])
        tool.update_step_state(batch_dir, "01", "RUNNING_INV")
        attempt_counter = cap2 / "attempt_count.txt"
        cli_restart = f"import sys, pathlib\np = pathlib.Path({str(attempt_counter)!r})\nn = int(p.read_text()) + 1 if p.exists() else 1; p.write_text(str(n))\nsys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush()\nin_modal, buf = False, ''\nwhile (ch := sys.stdin.read(1)):\n    if ch == '\\x1b':\n        if in_modal: in_modal = False; sys.stdout.write('\\n? for shortcuts\\n'); sys.stdout.flush()\n        continue\n    buf += ch\n    if ch in ('\\r', '\\n'):\n        line, buf = buf.strip(), ''\n        if '/usage' in line: in_modal = True; sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 95%\\nesc Close\\n'); sys.stdout.flush()\n        elif '/exit' in line and not in_modal: break\n        elif line and not in_modal:\n            sys.stdout.write('> /add-dir   Add a directory to the workspace\\nModels & Quota\\n0m\\n? for shortcuts\\n' if n == 1 else '○ Thought for 0.1s\\nRecovered transparently on attempt 2 after restart.\\n? for shortcuts\\n'); sys.stdout.flush()\n"
        log2 = run_pty_session("inv", "om_restart", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", cli_restart], idle_timeout=0.14, max_timeout=10.0, log_file=cap2 / "inv_thinking.log", raw_log_file=cap2 / "inv_raw.log", prompt_file=cap2 / "prompt_initio.txt", unstall_schedule=(0.02, 0.045), startup_stall_timeout=0.08, max_startup_retries=3)
        tool.update_step_state(batch_dir, "01", "DONE", exit_code=0)
        state_rows = pq.read_table(batch_dir / "batch_state.parquet").to_pylist()
        assert state_rows[0]["status"] == "DONE" and state_rows[0]["exit_code"] == 0
        log2_txt = log2.read_text(encoding="utf-8")
        assert "[BATCH SELF-HEALING] TUI slash-menu stall detected at startup (attempt 1/3); resuming phase seamlessly" in log2_txt
        assert "Recovered transparently on attempt 2 after restart." in log2_txt and log2_txt.count("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===") == 1
        aborted_raw = cap2 / "inv_raw.aborted_attempt1.log"
        assert aborted_raw.is_file() and "/add-dir" in aborted_raw.read_text(encoding="utf-8")

        remaining_budgets: List[float] = []

        def _always_stall(att: int, _m: int, rem: float) -> None:
            remaining_budgets.append(rem)
            time.sleep(0.005)
            raise TimeoutError(f"[TOOL-DEVEX-07] {PTY_STARTUP_STALL_MARKER} stall #{att}")

        with pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-07\].*persisted after 3/3"):
            BatchPtyHealingMixin.run_phase_with_self_healing(_always_stall, max_timeout=5.0, max_startup_retries=3)
        assert len(remaining_budgets) == 3 and remaining_budgets[0] > remaining_budgets[1] > remaining_budgets[2]

        def _non_startup_timeout(_a: int, _m: int, _r: float) -> None:
            raise TimeoutError("[TOOL-DEVEX-04] regular idle timeout")

        with pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-07\] Non-startup phase timeout"):
            BatchPtyHealingMixin.run_phase_with_self_healing(_non_startup_timeout, max_timeout=5.0, max_startup_retries=3)

        # 5) Immediate and permanent disarm once first useful token arrives
        cap3 = sim_root / "data/batches/ISO_20261125_000003_lot3/01__76_disarm"; cap3.mkdir(parents=True, exist_ok=True)
        cli_disarm = "import sys, time\nsys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush()\nin_modal, buf = False, ''\nwhile (ch := sys.stdin.read(1)):\n    if ch == '\\x1b':\n        if in_modal: in_modal = False; sys.stdout.write('\\n? for shortcuts\\n'); sys.stdout.flush()\n        continue\n    buf += ch\n    if ch in ('\\r', '\\n'):\n        line, buf = buf.strip(), ''\n        if '/usage' in line: in_modal = True; sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 95%\\nesc Close\\n'); sys.stdout.flush()\n        elif '/exit' in line and not in_modal: break\n        elif line and not in_modal:\n            time.sleep(0.01); sys.stdout.write('○ Thought for 0.1s\\n'); sys.stdout.flush()\n            time.sleep(0.09); sys.stdout.write('Final answer emitted cleanly after prolonged silence.\\n? for shortcuts\\n'); sys.stdout.flush()\n"
        log3 = run_pty_session("inv", "om_disarm", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", cli_disarm], idle_timeout=0.18, max_timeout=5.0, log_file=cap3 / "inv_thinking.log", raw_log_file=cap3 / "inv_raw.log", prompt_file=cap3 / "prompt_initio.txt", unstall_schedule=(0.02, 0.045), startup_stall_timeout=0.06, max_startup_retries=3)
        log3_txt = log3.read_text(encoding="utf-8")
        assert "Final answer emitted cleanly after prolonged silence." in log3_txt and "[BATCH SELF-HEALING]" not in log3_txt
        assert not (cap3 / "inv_raw.aborted_attempt1.log").exists()

        # 6) Silent TUI startup stall: tier-1 (t=15s) does NOT fire without slash-menu, tier-2 (t=45s) fires ESC+Enter
        m_fd, s_fd = pty.openpty()
        try:
            fired: Set[int] = set()
            buf_log = io.StringIO()
            assert not BatchPtyHealingMixin.attempt_pty_tui_unstall(m_fd, ">\n? for shortcuts\n", 16.0, fired, schedule=(15.0, 45.0), log_handle=buf_log) and fired == set() and buf_log.getvalue() == ""
            assert BatchPtyHealingMixin.attempt_pty_tui_unstall(m_fd, ">\n? for shortcuts\n", 46.0, fired, schedule=(15.0, 45.0), log_handle=buf_log) and fired == {1} and "silent TUI startup stall" in buf_log.getvalue() and os.read(s_fd, 64) in (b"\x1b\r", b"\x1b\n")
        finally: os.close(m_fd); os.close(s_fd)

        # 7) lot74/lot82 PTY fragment rejection, _UNBULLETED_MILESTONE_RE & widened _CHILD_WORKLOAD_RE
        frag_tui = "⣷ Generating...\n### Sta\n### Tab\n• Ge\n• dat\n────────┼────\n• Horo\n• Horodatage début / fin et durée totale\nRan 6 commands\nCreated 1 file\nWrote 1 file\nEdited 1 file (final_report.md)\ned 1 file (final_report.md)\n"
        cleaned_lns = extract_clean_turn_lines(frag_tui, True, set())
        assert all(ok in cleaned_lns for ok in ("● Ran 6 commands", "● Created 1 file", "● Wrote 1 file", "● Edited 1 file (final_report.md)", "• Horodatage début / fin et durée totale"))
        assert all(bad not in cleaned_lns for bad in ("### Sta", "### Tab", "• Ge", "• dat", "────────┼────", "• Horo", "ed 1 file (final_report.md)"))
        assert all(_CHILD_WORKLOAD_RE.search(c) for c in ("python3 foo.py", "docker ps", "osmium merge", "valhalla_service", "curl http://x", "bash -c ok"))

        # 8) Anti-self-satisfaction, TUI closure fragments (CHA/SGR splits), READ_ONLY_PLAN manifest guard & AUTO-CONTINUATION watchdog
        assert clean_ansi("│col1\x1b[38X\x1b[38C│col2\t│\r\n") == "│col1 │col2 │\n"
        assert clean_ansi("===\x1b[24GRAPPORT\x1b[1m DE CLÔTURE\x1b[0m ===") == "=== RAPPORT DE CLÔTURE ==="
        p_norm_close = "affiche === RAPPORT DE CLÔTURE === dans ta réponse finale"
        for frag in ("  === RAPPORT DE CLÔTURE ", "  === RAPPORT DE CLÔ", "== RAPPORT D", "E CLÔ", "ORT DE CLÔT", "LÔTURE ==="):
            assert extract_clean_turn_lines(f"⣷ Generating...\n{frag}\n", True, set(), prompt_norm=p_norm_close) == [frag.rstrip()]
        cap4 = sim_root / "data/batches/ISO_20261125_000004_lot4/01__76_cont"; cap4.mkdir(parents=True, exist_ok=True)
        rep4, log4, p4, d4 = cap4 / "final_report.md", cap4 / "run_thinking.log", cap4 / "prompt_initio.txt", cap4 / "draft.md"
        rep4.write_text("<!-- final_report.md -->\n# Report\n", encoding="utf-8")
        log4.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n\n--- [AUTO-CONTINUATION #1/3] ---\n[AUTO-CONTINUATION #1/3] ... === RAPPORT DE CLÔTURE === ...\n● Ran make tree\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_cont", sim_root, ver, log4, 0.0, prompt_initio_path=p4, report_path=rep4) is False
        for frag_ln in ("  === RAPPORT DE CLÔ\n", "ORT DE CLÔT\n", "=== RAPPORT DE CLÔTURE ===\n"):
            log4.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n" + frag_ln, encoding="utf-8")
            assert _is_mission_deliverable_ready("run", "om_cont", sim_root, ver, log4, 0.0, prompt_initio_path=p4, report_path=rep4) is True
        d4.write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_cont", sim_root, ver, log4, 0.0, prompt_initio_path=p4, report_path=rep4) is False
        rep4.write_text("# Report\n<!-- >>> [AUTO_PLAN_MANIFEST_START] -->\nmode: WRITE_COMMIT\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_cont", sim_root, ver, log4, 0.0, prompt_initio_path=p4, report_path=rep4) is False
        rep4.write_text("# Report\n<!-- >>> [AUTO_PLAN_MANIFEST_START] -->\nmode: WRITE_COMMIT\n<!-- <<< [AUTO_PLAN_MANIFEST_END] -->\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_cont", sim_root, ver, log4, 0.0, prompt_initio_path=p4, report_path=rep4) is True
        for mode_hdr in ("<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n", "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n"):
            d4.write_text(mode_hdr, encoding="utf-8"); rep4.write_text("# Report without manifest\n", encoding="utf-8")
            assert _is_mission_deliverable_ready("run", "om_cont", sim_root, ver, log4, 0.0, prompt_initio_path=p4, report_path=rep4) is True
        agy_src = Path("tools/agy_run.py").read_text(encoding="utf-8")
        assert "MODE: READ_ONLY | MUTATIONS: FORBIDDEN" in agy_src and "_MODE_WRITE_RE" in agy_src and "_MODE_RO_RE" in agy_src
        assert agy_src.count("startup_watchdog=True, unstall_schedule=unstall_schedule, startup_stall_timeout=startup_stall_timeout") >= 2

        # 9) Wall-clock residual budgets, silent vs slash stall notice, extended _CHILD_WORKLOAD_RE & lot205.0 spinner-fragment filtering
        assert "python tools/sync_headers.py && make tree && make budget && make check-q" in agy_src and "max(60.0," not in agy_src
        assert agy_src.count("max(1.0, eff_max - (time.monotonic() - start_wall))") >= 4
        (sim_root / "docs/prompts/run.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|REP={REPORT_FILE}", encoding="utf-8")
        cap5 = sim_root / "data/batches/ISO_20261125_000005_lot5/01__76_budget"; cap5.mkdir(parents=True, exist_ok=True)
        (cap5 / "prompt_initio.txt").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n", encoding="utf-8")
        read_budgets: List[float] = []; usage_budgets: List[float] = []
        def _rec(dst: List[float], val: float, ret: str) -> str: dst.append(val); return ret
        m_proc = MagicMock(pid=8888, poll=MagicMock(return_value=None), wait=MagicMock(return_value=0))
        orig_monotonic, orig_sleep, orig_time = time.monotonic, time.sleep, time.time
        mono_it = itertools.chain([100.0, 100.0, 102.0, 104.0, 109.5, 109.5, 109.8, 109.9], itertools.repeat(109.9))
        fake_time = SimpleNamespace(monotonic=lambda: next(mono_it), sleep=Mock(), time=orig_time)
        with patch.object(agy_run_mod.pty, "openpty", return_value=(991, 992)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod.os, "killpg"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "resolve_agy_bin", return_value="agy"), patch.object(agy_run_mod.subprocess, "Popen", return_value=m_proc), patch.object(agy_run_mod, "_is_mission_deliverable_ready", side_effect=[False, True]), patch.object(agy_run_mod, "time", fake_time), patch.object(pty_heal_mod, "time", fake_time), patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=lambda *a, **kw: _rec(read_budgets, float(a[3]), "")), patch.object(agy_run_mod, "_capture_and_close_usage", side_effect=lambda *a, **kw: _rec(usage_budgets, float(a[3]), "ok")):
            assert time.monotonic is orig_monotonic and time.sleep is orig_sleep
            log5 = run_pty_session("run", "om_budget", root_dir=sim_root, agy_cmd=None, max_timeout=10.0, log_file=cap5 / "run_thinking.log", raw_log_file=cap5 / "run_raw.log", prompt_file=cap5 / "prompt_initio.txt", report_file=cap5 / "final_report.md")
        assert read_budgets == [10.0, 6.0, 1.0] and usage_budgets == [8.0, 1.0] and all(b <= 10.0 for b in (*read_budgets, *usage_budgets))
        assert "python tools/sync_headers.py && make tree && make budget && make check-q" in log5.read_text(encoding="utf-8")

        for raw_body, expect_tok, forbid_tok in (
            ("--- [USAGE DÉBUT] ---\nModels & Quota\nWeekly Limit Remaining 95%\nesc Close\n>\n? for shortcuts\n", "silent TUI startup stall detected at startup (attempt 1/2)", "TUI slash-menu stall detected at startup"),
            ("\x1b[36m> /add-dir\x1b[0m   Add a directory to the workspace\n", "TUI slash-menu stall detected at startup (attempt 1/2)", "silent TUI startup stall detected at startup"),
        ):
            r_log, t_log = cap5 / "probe_raw.log", cap5 / "probe_think.log"
            t_log.write_text("", encoding="utf-8")
            def _one_stall(att: int, _m: int, _rem: float, _rb: str = raw_body, _rl: Path = r_log) -> str:
                if att == 1: _rl.write_text(_rb, encoding="utf-8"); raise TimeoutError(f"[TOOL-DEVEX-07] {PTY_STARTUP_STALL_MARKER} probe")
                return "ok"
            assert BatchPtyHealingMixin.run_phase_with_self_healing(_one_stall, max_timeout=5.0, max_startup_retries=2, log_path=t_log, raw_log_path=r_log) == "ok"
            t_txt = t_log.read_text(encoding="utf-8")
            assert expect_tok in t_txt and forbid_tok not in t_txt

        assert all(_CHILD_WORKLOAD_RE.search(c) for c in ("sh -c ok", "tar -xf a.tar", "gzip a.log", "pigz -9 a.log", "rsync -a src dst", "ogr2ogr out.gpkg in.pq"))
        assert not any(_CHILD_WORKLOAD_RE.search(c) for c in ("ssh user@host", "wash /tmp"))
        lot205_frags = ("• Les 12 fo", "• Aucune modificati", "• **Capitalisation **", "• TOOL_DEVE", "• Parité `` ", "• HTML de")
        lot205_stream = "\n".join(f"{f}\n⢿ Working..." for f in lot205_frags) + "\nComplete final response line preserved before idle prompt.\n? for shortcuts\n"
        lot205_clean = extract_clean_turn_lines(lot205_stream, True, set())
        assert "Complete final response line preserved before idle prompt." in lot205_clean and all(f.strip() not in lot205_clean for f in lot205_frags)
        for close_tok in ("=== RAPPORT DE CLÔTURE ===", "[TÉLÉMÉTRIE FIN]", "[USAGE FIN]", "=== RAPPORT DE CLÔ", "ORT DE CLÔT"):
            assert close_tok in extract_clean_turn_lines(f"{close_tok}\n⢿ Working...\n", True, set())

        # 10) agy 1.5.30 chrome filtering, non-destructive AUTO-CONTINUATION stall & draft_file priority
        assert extract_clean_turn_lines(" esc to interrupt generation.\nPress esc to interrupt\nReal output line preserved cleanly.\n", True, set()) == ["Real output line preserved cleanly."]
        assert all(BatchPtyHealingMixin.has_useful_pty_activity(t) is False for t in (" esc to interrupt generation.\n", "Press esc to interrupt\n", "Model Selection\n"))
        cap6 = sim_root / "data/batches/ISO_20261125_000006_lot6/01__586_cont_guard"; cap6.mkdir(parents=True, exist_ok=True)
        (cap6 / "prompt_initio.txt").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n", encoding="utf-8")
        (cap6 / "draft.md").write_text("<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n", encoding="utf-8")
        ro_draft = sim_root / "explicit_ro_plan_draft.md"; ro_draft.write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
        with patch.object(agy_run_mod.pty, "openpty", return_value=(993, 994)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod.os, "killpg"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "resolve_agy_bin", return_value="agy"), patch.object(agy_run_mod.subprocess, "Popen", return_value=m_proc), patch.object(agy_run_mod, "_is_mission_deliverable_ready", side_effect=[False, True]), patch.object(agy_run_mod, "time", SimpleNamespace(monotonic=orig_monotonic, sleep=Mock(), time=orig_time)), patch.object(agy_run_mod, "_capture_and_close_usage", return_value="ok"), patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=["", "", TimeoutError(f"[TOOL-DEVEX-07] {PTY_STARTUP_STALL_MARKER} cont stall")]):
            assert time.sleep is orig_sleep
            log6 = run_pty_session("run", "om_cont_guard", draft_file=ro_draft, root_dir=sim_root, agy_cmd=None, max_timeout=30.0, log_file=cap6 / "run_thinking.log", raw_log_file=cap6 / "run_raw.log", prompt_file=cap6 / "prompt_initio.txt", report_file=cap6 / "final_report.md")
        log6_txt = log6.read_text(encoding="utf-8")
        assert all(tok in log6_txt for tok in ("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===", "[BATCH SELF-HEALING] [TOOL-DEVEX-07] Non-destructive AUTO-CONTINUATION #1/3 stall", "--- [USAGE FIN] ---", "[TÉLÉMÉTRIE FIN]", "MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN"))
        assert list(cap6.glob("*.aborted_attempt*.log")) == []
        with patch.object(agy_run_mod.pty, "openpty", return_value=(995, 996)), patch.object(agy_run_mod.fcntl, "ioctl"), patch.object(agy_run_mod.os, "close"), patch.object(agy_run_mod.os, "killpg"), patch.object(agy_run_mod, "sync_repo_tree"), patch.object(agy_run_mod, "_write_all"), patch.object(agy_run_mod, "resolve_agy_bin", return_value="agy"), patch.object(agy_run_mod.subprocess, "Popen", return_value=m_proc), patch.object(agy_run_mod, "_is_mission_deliverable_ready", return_value=False), patch.object(agy_run_mod, "time", SimpleNamespace(monotonic=orig_monotonic, sleep=Mock(), time=orig_time)), patch.object(agy_run_mod, "_capture_and_close_usage", return_value="ok"), patch.object(agy_run_mod, "_read_until_prompt_ready", side_effect=["", "", TimeoutError("[TOOL-DEVEX-04] idle cont timeout")]):
            assert time.sleep is orig_sleep
            with pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-07\] Non-startup phase timeout.*AUTO-CONTINUATION timeout"):
                run_pty_session("run", "om_cont_err", root_dir=sim_root, agy_cmd=None, max_timeout=30.0, log_file=cap6 / "err_thinking.log", raw_log_file=cap6 / "err_raw.log", prompt_file=cap6 / "prompt_initio.txt", report_file=cap6 / "final_report.md")
        assert list(cap6.glob("*.aborted_attempt*.log")) == [] and "=== [PROMPT CONSOLIDÉ ENVOYÉ] ===" in (cap6 / "err_thinking.log").read_text(encoding="utf-8")
