# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py

import io, os, pty, select, signal, subprocess, sys, time
from pathlib import Path
from typing import Set
from unittest.mock import patch
import pytest
import yaml
from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.agy_run import (
    DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL as AGY_RUN_DEFAULT_MODEL, DEFAULT_AGY_RUN_MODEL, DEFAULT_IDLE_TIMEOUT, DEFAULT_MAX_TIMEOUT,
    _emit_dual, _is_mission_deliverable_ready, _read_until_prompt_ready, build_arg_parser, build_consolidated_prompt,
    clean_ansi, detect_latest_version, extract_clean_turn_lines, install_sighup_shield,
    resolve_idle_timeout, resolve_max_timeout, resolve_model_and_effort, resolve_phase_models, run_pty_session,
)
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin, _AGENTS_MD_MAX_BYTES, _META_PROMPT_MAX_BYTES
from tools.mixins.batch_scheduler import AgyPtyFilterMixin, AgySettingsMixin


class TestToolDevex04SsotAndFractalLimits(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates SSOT meta_prompt, consolidated batch_scheduler mixins, obsolete DevEx purge, and PTY agy_run."""

    def test_TOOL_DEVEX_04_ssot_contract_and_fractal_limits(self) -> None:
        max_tools_lines = int(CONFIG["global.fractal_max_lines_tools"]) if "global.fractal_max_lines_tools" in CONFIG else 250
        for obsolete_rel in ("config/night_missions.yaml", "config/nights_missions", "tools/utils_night_auditor.py", "tools/night_auditor.py", "tools/run_om_agy.py", "tools/run_patches.py", "tools/watch_patches_tuxedo1.sh", "tools/mixins/night_auditor", "tools/mixins/run_patches"):
            assert not Path(obsolete_rel).exists(), f"Obsolete DevEx artifact still present: {obsolete_rel}"
        meta_raw = Path("meta_prompt.yaml").read_text(encoding="utf-8")
        assert len(meta_raw.splitlines()) <= 135 and _META_PROMPT_MAX_BYTES == 20000 and _AGENTS_MD_MAX_BYTES == 8000 and len(meta_raw.encode("utf-8")) <= _META_PROMPT_MAX_BYTES and len(Path("AGENTS.md").read_bytes()) <= _AGENTS_MD_MAX_BYTES
        sim_mp = self.tmp_path / "sim_meta_bytes"; sim_mp.mkdir(parents=True, exist_ok=True)
        (sim_mp / "meta_prompt.yaml").write_bytes(b"# meta_prompt.yaml\n" + b"a" * (_META_PROMPT_MAX_BYTES - 19))
        (sim_mp / "AGENTS.md").write_bytes(b"# AGENTS.md\n" + b"a" * (_AGENTS_MD_MAX_BYTES - 12))
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_mp) == []
        (sim_mp / "meta_prompt.yaml").write_bytes(b"# meta_prompt.yaml\n" + b"a" * (_META_PROMPT_MAX_BYTES - 18))
        (sim_mp / "AGENTS.md").write_bytes(b"# AGENTS.md\n" + b"a" * (_AGENTS_MD_MAX_BYTES - 11))
        sim_issues = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_mp)
        assert any("meta_prompt.yaml" in e and f"_META_PROMPT_MAX_BYTES={_META_PROMPT_MAX_BYTES}" in e for e in sim_issues)
        assert any("AGENTS.md" in e and f"_AGENTS_MD_MAX_BYTES={_AGENTS_MD_MAX_BYTES}" in e for e in sim_issues)
        meta_doc = yaml.safe_load(meta_raw)
        assert all(k in meta_doc for k in ("ast_symbol_tree_guide", "spec_routing_index", "run_audit_protocol", "known_pitfalls")) and len(meta_doc["known_pitfalls"]) >= 10
        meth_map = {e["id"]: e["rule"] for e in meta_doc["ai_directives"]["methodology_and_memory_limits"]}
        assert all(t in meth_map["OPS_TIMEOUT_GUARD"] for t in ("[OPS-TIMEOUT-GUARD]", "metrics-forecast", "43200", "25920", "+35%", "60%")) and all(t in meth_map["OPS_VALHALLA_MEM"] for t in ("[OPS-VALHALLA-MEM]", "make valhalla-restart", "make valhalla-stop", "make valhalla-start"))
        assert all(t in meth_map["OPS_CONCURRENCY_GUARD"] for t in ("[OPS-CONCURRENCY-GUARD]", "2x14", "VALHALLA_CONCURRENCY=14", "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1", "DROP TABLE", "pillars_memory_limit_gb=44")) and all(t in str(meta_doc["cli_investigation_routing"]) for t in ("valhalla-restart", "valhalla-stop", "valhalla-start"))
        assert all(t in meth_map["OPS_SENTINEL_ISO_DRYRUN"] for t in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de", "GLOBAL-ARC-50", "0 ETL")) and all(bad not in meth_map["OPS_SENTINEL_ISO_DRYRUN"] for bad in ("4+1", "uccle_commune"))
        batch_mixins = sorted(Path("tools/mixins/batch_scheduler").glob("mixin_*.py"))
        assert len(batch_mixins) == 26
        for mod_path in [Path("tools/batch_scheduler.py"), Path("tools/agy_run.py"), Path("tools/check_qa.py"), *batch_mixins]:
            assert mod_path.exists() and len(mod_path.read_text(encoding="utf-8").splitlines()) <= max_tools_lines
        inv_s, run_s = Path("docs/prompts/inv.txt").read_text(encoding="utf-8"), Path("docs/prompts/run.txt").read_text(encoding="utf-8")
        assert len(inv_s.encode()) < 3500 and len(run_s.encode()) < 5500 and all(t in inv_s for t in ("[OPS-TIMEOUT-GUARD]", "make metrics-forecast", "batch.max_timeout_sec", "25920")) and all(t in run_s for t in ("[OPS-VALHALLA-MEM]", "[OPS-CONCURRENCY-GUARD]", "make valhalla-restart", "make valhalla-stop", "make valhalla-start", "2x14", "pillars_memory_limit_gb=44"))
        assert all(len((t := Path(p).read_text(encoding="utf-8")).splitlines()) <= 45 and all(g in t for g in ("[OPS-TIMEOUT-GUARD]", "[OPS-VALHALLA-MEM]", "[OPS-CONCURRENCY-GUARD]")) for p in ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_04.yaml", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml"))
        ga50_t = Path("docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_50.yaml").read_text(encoding="utf-8")
        assert len(ga50_t.splitlines()) <= 45 and all(g in ga50_t for g in ("[OPS-SENTINEL-ISO]", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de", "TOOL-DEVEX-17")) and all(bad not in ga50_t for bad in ("4+1", "uccle_commune"))
        assert len((run_w := Path("docs/prompts/run_write.txt").read_text(encoding="utf-8")).encode()) < 5500 and all(all(t in s for t in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de", "GLOBAL-ARC-50")) and all(b not in s for b in ("4+1", "sentinel_arlon_luxembourg", "uccle_churchill")) for s in (run_w, run_s)) and len((td08_t := Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_08.yaml").read_text(encoding="utf-8")).splitlines()) <= 45 and all(g in td08_t for g in ("[OPS-SENTINEL-ISO]", "TOOL-DEVEX-17", "brussels_ring2_res6", "westhoek_rural_ring1_res6", "benelux_fr_de")) and all(b not in td08_t for b in ("4+1", "sentinel_arlon_luxembourg", "sentinel_uccle_commune")) and DocCoherenceAuditorMixin.collect_doc_coherence_issues(Path(".")) == []
        mk_all = "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path("makefiles").glob("*.mk")))
        root_mk = Path("Makefile").read_text(encoding="utf-8")
        assert all(t not in mk_all for t in ("agy-inv:", "agy-run:", "agy-tail:", "agy-stop:", "make agy-inv", "make agy-run", "make agy-tail", "make agy-stop"))
        assert all(f"\n{t}" not in mk_all for t in ("night-audit:", "om-agy:", "session:", "patch:", "rollback:"))
        assert "agy-inv:" not in root_mk and "agy-run:" not in root_mk and "DEFAULT_AGY_INV_MODEL ?= gemini-4-neon-high" in root_mk and "DEFAULT_AGY_RUN_MODEL ?= gemini-4-neon-medium" in root_mk
        assert AGY_RUN_DEFAULT_MODEL == DEFAULT_AGY_INV_MODEL == "gemini-4-neon-high" and DEFAULT_AGY_RUN_MODEL == "gemini-4-neon-medium"
        assert DEFAULT_IDLE_TIMEOUT == float(CONFIG["batch.idle_timeout_sec"]) == 1800.0 and DEFAULT_MAX_TIMEOUT == float(CONFIG["batch.max_timeout_sec"]) == 43200.0
        assert resolve_model_and_effort() == ("gemini-4-neon-high", "high")
        assert resolve_model_and_effort("gemini-4-argon-medium") == ("gemini-4-argon-medium", "medium")
        assert resolve_model_and_effort("argon-high") == ("gemini-4-argon-high", "high") and resolve_model_and_effort("neon-xhigh") == ("gemini-4-neon-xhigh", "xhigh")
        assert resolve_phase_models() == ("gemini-4-neon-high", "high", "gemini-4-neon-medium", "medium")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\] Invalid effort level"):
            AgySettingsMixin.resolve_model_and_effort("gemini-4-neon-high", "ultra")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_TIMEOUT", None); os.environ.pop("AGY_IDLE_TIMEOUT", None)
            assert resolve_max_timeout() == 43200.0 and resolve_max_timeout(5400.0) == 5400.0
            assert resolve_idle_timeout() == 1800.0 and resolve_idle_timeout(300.0) == 300.0
        with patch.dict(os.environ, {"AGY_TIMEOUT": "10800", "AGY_IDLE_TIMEOUT": "1200"}):
            assert resolve_max_timeout() == 10800.0 and resolve_max_timeout(1800.0) == 1800.0
            assert resolve_idle_timeout() == 1200.0 and resolve_idle_timeout(450.0) == 450.0
        help_txt = build_arg_parser().format_help()
        assert "make agy-inv" not in help_txt and "make agy-run" not in help_txt and "make batch-plan" in help_txt
        assert "gemini-4-neon-high" in help_txt and "gemini-4-neon-medium" in help_txt and "--inv-model" in help_txt and "--run-model" in help_txt and "--idle-timeout" in help_txt and "--report-file" in help_txt
        ver = detect_latest_version(Path("docs")); assert ver == "ssot"
        assert clean_ansi("\x1bP>|xterm.js(6.1.0-beta.304)\x1b\\\x1b[?1;2c\x1b[32mOK\x1b[0m\r\n") == "OK\n"
        assert clean_ansi("^[P>|xterm.js(6.1.0-beta.304)^[\\^[[?1;2cOK\n") == "OK\n"
        assert clean_ansi("mixin_stray_scanner.py\x1b[20;1Hutils_contract_validator.py") == "mixin_stray_scanner.py\nutils_contract_validator.py"
        assert clean_ansi("│col1\x1b[38X\x1b[38C│col2\t│\r\n") == "│col1 │col2 │\n"
        seen_tui: Set[str] = set()
        raw_tui = clean_ansi(
            "● Ran\n● Ran make check-q (ctrl+o to expand)\n● Editing 1 file\n\t(Analyzing tools/agy_run.py)\n"
            "│\t\t│\n│ tools/agy_run.py │ [FULL FILE\n│ tools/agy_run.py │ [FULL FILE | MODIFY] │ Factorisation │\n"
            "└ Tip: \x1b[7CUse /help to see all commands\n? for shortcuts\n"
        )
        assert extract_clean_turn_lines(raw_tui, False, seen_tui) == ["● Ran make check-q"]
        assert extract_clean_turn_lines(raw_tui, True, seen_tui) == ["│ tools/agy_run.py │ [FULL FILE | MODIFY] │ Factorisation │"]
        sim_root = self.tmp_path / "sim_repo"
        for sub in ("docs/ssot" if ver == "ssot" else f"docs/v{ver}", "docs/prompts"): (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        cap_dir = sim_root / "data/batches/ISO_20261123_000001_lot1/01__95_om_test"
        cap_dir.mkdir(parents=True, exist_ok=True)
        cap_prompt, cap_inv_log, cap_inv_raw = cap_dir / "prompt_initio.txt", cap_dir / "inv_thinking.log", cap_dir / "inv_raw.log"
        draft_p = sim_root / "draft_om_test.md"; draft_p.write_text("Test mission draft payload", encoding="utf-8")
        rendered = build_consolidated_prompt("inv", ver, "om_test", "data/batches/ISO_20261123_000001_lot1/01__95_om_test/inv_thinking.log", draft_file=draft_p, prompts_dir=sim_root / "docs/prompts", prompt_file_rel="data/batches/ISO_20261123_000001_lot1/01__95_om_test/prompt_initio.txt")
        assert f"V={ver}|OM=om_test|LOG=data/batches/ISO_20261123_000001_lot1/01__95_om_test/inv_thinking.log|DRAFT=Test mission draft payload" == rendered
        mock_cli_code = (
            "import sys\n"
            "sys.stdout.write('>\\n? for shortcuts')\n"
            "sys.stdout.flush()\n"
            "in_modal, buf = False, ''\n"
            "while True:\n"
            "    ch = sys.stdin.read(1)\n"
            "    if not ch: break\n"
            "    if ch == '\\x1b':\n"
            "        in_modal = False\n"
            "        sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n"
            "    buf += ch\n"
            "    if ch in ('\\r', '\\n'):\n"
            "        line, buf = buf.strip(), ''\n"
            "        if '/usage' in line:\n"
            "            in_modal = True\n"
            "            sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 89%\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n"
            "        elif '/exit' in line and not in_modal: break\n"
            "        elif line and not in_modal:\n"
            "            sys.stdout.write('Antigravity CLI 1.4.7\\n⣷ Generating...\\n>\\nesc to cancel\\n'"
            " + '○ Thought for 1s\\n● Ran command\\n● Explored 2 files\\nExecuted mission step.\\n'"
            " + '└ Tip: To disable tips, toggle Show Tips in /settings.\\n⣽ Working...\\n? for shortcuts'); sys.stdout.flush()\n"
        )
        session_start_epoch = time.time()
        log_path = run_pty_session("inv", "om_test", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli_code], idle_timeout=0.06, max_timeout=15.0, log_file=cap_inv_log, raw_log_file=cap_inv_raw, prompt_file=cap_prompt)
        sim_tree_file = sim_root / "tmp/repo_tree.txt"
        assert sim_tree_file.is_file() and "draft_om_test.md [1 / -]" in sim_tree_file.read_text(encoding="utf-8")
        assert sorted(p.name for p in (sim_root / "tmp").iterdir()) == ["repo_tree.txt"]
        assert log_path == cap_inv_log and cap_inv_log.is_file() and cap_inv_raw.is_file()
        log_txt, raw_txt = log_path.read_text(encoding="utf-8"), cap_inv_raw.read_text(encoding="utf-8")
        assert "Generating..." in raw_txt and "Working..." in raw_txt
        assert log_txt.count("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===") == 1
        assert "--- [USAGE DÉBUT] ---" in log_txt and "Weekly Limit Remaining 89%" in log_txt
        assert "○ Thought for 1s" in log_txt and "● Ran command" in log_txt and "Executed mission step." in log_txt
        assert "Generating..." not in log_txt and "Working..." not in log_txt and "Antigravity CLI" not in log_txt
        assert "--- [USAGE FIN] ---" in log_txt and "=== [TÉLÉMÉTRIE FIN] END=" in log_txt
        active_code = (
            "import subprocess, sys, time\n"
            "sys.stdout.write('● Edited file_0.py\\n>\\n  ● [15:15:11] make etl... running\\n? for shortcuts\\nGemini 4 Argon · high · 1 task(s) · /tasks\\n')\n"
            "sys.stdout.flush()\n"
            "p = subprocess.Popen(['sleep', '0.10'])\n"
            "p.wait()\n"
            "sys.stdout.write('● Ran make etl\\n>\\n? for shortcuts\\nGemini 4 Argon · high\\n')\n"
            "sys.stdout.flush()\n"
            "time.sleep(0.15)\n"
        )
        m_fd, s_fd = pty.openpty()
        proc = subprocess.Popen([sys.executable, "-u", "-c", active_code], stdin=s_fd, stdout=s_fd, stderr=s_fd, close_fds=True)
        os.close(s_fd)
        try:
            out = _read_until_prompt_ready(m_fd, proc, idle_timeout=0.06, max_timeout=5.0, wait_model_turn=True, settle_silence=0.02)
            assert "Ran make etl" in out and "? for shortcuts" in out
        finally:
            os.close(m_fd); proc.terminate(); proc.wait(timeout=2.0)
        stalled_code = "import sys, time\nsys.stdout.write('● Working...\\nesc to cancel\\n')\nsys.stdout.flush()\ntime.sleep(0.5)\n"
        m_fd2, s_fd2 = pty.openpty()
        proc2 = subprocess.Popen([sys.executable, "-u", "-c", stalled_code], stdin=s_fd2, stdout=s_fd2, stderr=s_fd2, close_fds=True)
        os.close(s_fd2)
        try:
            with pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-04\].*inactivity"):
                _read_until_prompt_ready(m_fd2, proc2, idle_timeout=0.06, max_timeout=5.0, wait_model_turn=True)
        finally:
            os.close(m_fd2); proc2.terminate(); proc2.wait(timeout=2.0)
        bg_dock = "● Edited prompt_initio.txt\n>\n  ● [15:15:11] make etl... running\n? for shortcuts\nGemini 4 Argon · high · 1 task(s) · /tasks\n"
        assert not AgyPtyFilterMixin.is_turn_or_prompt_ready(bg_dock, 5.0)
        partial_redraw = bg_dock + "○ Thought for 4m 0s (Generating SQL and Loading CSV)\n● Ran mkdir -p tmp\n>\n────────────\n? for shortcuts\n"
        assert AgyPtyFilterMixin.has_active_background_or_child_task(partial_redraw) is True
        assert AgyPtyFilterMixin.is_turn_or_prompt_ready(partial_redraw, 12.0) is False
        done_dock = partial_redraw + "● Ran make etl\n>\n? for shortcuts\nGemini 4 Argon · high\n"
        assert AgyPtyFilterMixin.has_active_background_or_child_task(done_dock) is False
        assert AgyPtyFilterMixin.is_turn_or_prompt_ready(done_dock, 15.0) is True
        thought_after_sc = ">\n? for shortcuts\n○ Thought for 15s (Working on SQL, Loading CSV and Generating report)\n>\nGemini 4 Argon · high\n"
        assert AgyPtyFilterMixin.is_turn_or_prompt_ready(thought_after_sc, 5.0) is True
        assert AgyPtyFilterMixin.is_turn_or_prompt_ready("? for shortcuts\n⣽ Generating...\n", 5.0) is False
        run_log_p = cap_dir / "run_thinking.log"
        cap_report = cap_dir / "final_report.md"
        run_log_p.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=== RAPPORT DE CLÔTURE ===\n=================================\n● Ran pytest\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_test", sim_root, ver, run_log_p, session_start_epoch, prompt_initio_path=cap_prompt, report_path=cap_report) is False
        legacy_rep = sim_root / "tmp/audit_report_om_test.md"
        legacy_rep.write_text("<!-- tmp/audit_report_om_test.md -->\n# Legacy\n", encoding="utf-8")
        run_log_p.write_text(run_log_p.read_text(encoding="utf-8") + "=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_test", sim_root, ver, run_log_p, session_start_epoch, prompt_initio_path=cap_prompt, report_path=cap_report) is False
        cap_report.write_text("<!-- final_report.md -->\n# Capsule Report\n", encoding="utf-8")
        assert _is_mission_deliverable_ready("run", "om_test", sim_root, ver, run_log_p, session_start_epoch, prompt_initio_path=cap_prompt, report_path=cap_report) is True
        agy_run_src = Path("tools/agy_run.py").read_text(encoding="utf-8")
        assert "signal.signal(signal.SIGHUP, signal.SIG_IGN)" in agy_run_src and "start_new_session=True" in agy_run_src
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_DFL); install_sighup_shield()
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
            os.kill(os.getpid(), signal.SIGHUP)
        buf_log, buf_raw = io.StringIO(), io.StringIO()
        with patch.object(sys.stdout, "write", side_effect=OSError(5, "Input/output error")):
            _emit_dual(buf_log, "resilient line\n", buf_raw)
        assert buf_log.getvalue() == "resilient line\n" and buf_raw.getvalue() == "resilient line\n"
        for dead_t in ("agy-inv", "agy-run", "agy-tail", "agy-stop"):
            assert subprocess.run(["make", "-n", dead_t], capture_output=True, text=True).returncode != 0
        assert subprocess.run(["make", "-n", "batch-status"], env=_isolated_batch_env(sim_root), capture_output=True, text=True, check=True).returncode == 0
        run_prompt_txt = Path("docs/prompts/run.txt").read_text(encoding="utf-8")
        assert all(bad not in run_prompt_txt for bad in ("Consigne toutes les sorties", "annexe `tmp/last_error_report.txt` dans `{LOG_FILE}`", "Écris obligatoirement dans `{LOG_FILE}`"))
        assert "Single-Writer" in run_prompt_txt and "formellement interdit" in run_prompt_txt and "écris le bloc === RAPPORT DE CLÔTURE === dans {log_rel}" not in agy_run_src and "exécute make tree" not in agy_run_src
        chrome_mix = "Models within this group: Claude Opus 5.5, Claude Sonnet 5.5, GPT-OSS 120B\nCLAUDE AND GPT MODELS\nClaude Opus 5.5\nClaude Sonnet 5.5\nGPT-OSS 120B\nPress ctrl+o to expand or collapse tool details.\nUse /model to switch between available models.\nPress ctrl+b to send a long task to the background.\nKept business line for OM 52.\n"
        assert extract_clean_turn_lines(chrome_mix, True, set()) == ["Kept business line for OM 52."]
        closure_in = "⣷ Generating...\n=== RAPPORT DE CLÔTURE ===\n[TÉLÉMÉTRIE FIN]\n[USAGE FIN]\n"
        closure_out = extract_clean_turn_lines(closure_in, True, set(), prompt_norm="blabla === RAPPORT DE CLÔTURE === [TÉLÉMÉTRIE FIN] [USAGE FIN] fin")
        assert closure_out == ["=== RAPPORT DE CLÔTURE ===", "[TÉLÉMÉTRIE FIN]", "[USAGE FIN]"]
        split_code = "import sys, time\nsys.stdout.buffer.write(b'\\xe2\\x97\\x8f Working...\\n' + b'A'*4090 + b'\\x1b[38;5;1'); sys.stdout.buffer.flush(); time.sleep(0.01)\nsys.stdout.buffer.write(b'96mANSI_SPLIT_OK\\x1b[0m\\x1b]8;id=1;file:///a'); sys.stdout.buffer.flush(); time.sleep(0.01)\nsys.stdout.buffer.write(b'.py\\x1b\\\\OSC_SPLIT_OK\\n? for shortcuts\\n'); sys.stdout.buffer.flush(); time.sleep(0.15)\n"
        m_fd3, s_fd3 = pty.openpty()
        proc3 = subprocess.Popen([sys.executable, "-u", "-c", split_code], stdin=s_fd3, stdout=s_fd3, stderr=s_fd3, close_fds=True)
        os.close(s_fd3)
        try:
            with patch.object(AgyPtyFilterMixin, "has_active_background_or_child_task", wraps=AgyPtyFilterMixin.has_active_background_or_child_task) as m_bg, patch("tools.agy_run.select.select", wraps=select.select) as m_sel:
                assert AgyPtyFilterMixin.is_turn_or_prompt_ready("? for shortcuts\n", 5.0, skip_proc_check=True) is True and m_bg.call_count == 0
                out_split = _read_until_prompt_ready(m_fd3, proc3, idle_timeout=0.3, max_timeout=5.0, wait_model_turn=True, settle_silence=0.02)
                assert "ANSI_SPLIT_OK" in out_split and "OSC_SPLIT_OK" in out_split and "38;5;196m" not in out_split and "8;id=" not in out_split
                assert 1 <= m_bg.call_count <= m_sel.call_count
        finally:
            os.close(m_fd3); proc3.terminate(); proc3.wait(timeout=2.0)
