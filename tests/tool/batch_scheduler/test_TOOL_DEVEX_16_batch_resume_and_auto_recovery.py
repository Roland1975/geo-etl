# tests/tool/batch_scheduler/test_TOOL_DEVEX_16_batch_resume_and_auto_recovery.py

import ast, json, os, subprocess
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import pytest, yaml

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool
from tools.make_help import MakeHelpTool
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin
from tools.mixins.batch_scheduler import AUTO_RESUME_ACTIVE_ENV, MAX_AUTO_RESUME_ENV, RESUME_CONTEXT_FILENAME, SELF_HEAL_EVENTS_FILENAME, AgyPromptContractMixin, BatchKvTelemetryMixin, BatchResumeRecoveryMixin


class TestToolDevex16BatchResumeAndAutoRecovery(BaseGeoETLTest):
    """[TOOL-DEVEX-16] Validates INI batch.max_auto_resume, BatchResumeRecoveryMixin, KV-safe prompt suffix, worker 1x auto-resume and QUEUED precedence."""

    def test_TOOL_DEVEX_16_batch_resume_and_auto_recovery(self) -> None:
        # 1. MRO, orthogonal AST (def=4/4, 0 base, 0 nested), schemas 29c/13c, INI & SSOT specs
        assert issubclass(BatchSchedulerTool, BatchResumeRecoveryMixin)
        assert len(BATCH_QUEUE_SCHEMA) == 29 and len(BATCH_STATE_SCHEMA) == 13
        assert int(CONFIG["batch.max_auto_resume"]) == 1
        mixin_p = Path("tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py")
        m_tree = ast.parse(mixin_p.read_text(encoding="utf-8"))
        m_cls = [n for n in m_tree.body if isinstance(n, ast.ClassDef)]
        m_defs = [n for n in ast.walk(m_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        m_nested = [c for fn in m_defs for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(mixin_p.read_text(encoding="utf-8").splitlines()) <= 200 and len(m_cls) == 1 and not m_cls[0].bases and len(m_defs) == 4 and not m_nested
        pf_doc = yaml.safe_load(Path("docs/ssot/yaml/pipeline/pre_flight.yaml").read_text(encoding="utf-8"))
        assert "batch.max_auto_resume" in {k["key"] for st in pf_doc["steps"] for k in st.get("ini_keys", [])}
        spec_txt = Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_16.yaml").read_text(encoding="utf-8")
        assert len(spec_txt.splitlines()) <= 35 and "test_TOOL_DEVEX_16_batch_resume_and_auto_recovery.py" in spec_txt

        # 2. resolve_auto_resume_max_attempts precedence & Fail-Fast validation
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(MAX_AUTO_RESUME_ENV, None)
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts() == 1
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 3}) == 3
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(override=0) == 0
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 2.0}) == 2
            with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\] \[TOOL-DEVEX-16\] Missing required configuration key 'batch\.max_auto_resume'"):
                BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={})
        with patch.dict(os.environ, {MAX_AUTO_RESUME_ENV: "4"}, clear=False):
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 1}) == 4
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(override=2, config={"batch.max_auto_resume": 1}) == 2
            assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 1}, ignore_env=True) == 1
        bad_vals: List[Any] = [True, False, -1, 1.5, "abc", float("nan")]
        for bv in bad_vals:
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-16\]"):
                BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": bv}, ignore_env=True)

        # Sandbox real git repo setup
        sim_root = self.tmp_path / "sim_resume_repo"
        for sub in ("docs/missions", "docs/prompts", "docs/ssot", "tmp"): (sim_root / sub).mkdir(parents=True, exist_ok=True)
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]): subprocess.run(gcmd, cwd=str(sim_root), check=True)
        for mid, slug, mode, title in (("021", "write_a", "WRITE_COMMIT", "Write A"), ("022", "write_b", "WRITE_COMMIT", "Write B"), ("023", "fix_c", "WRITE_COMMIT", "Fix C"), ("024", "plan_ro", "READ_ONLY_PLAN", "Plan RO")):
            (sim_root / f"docs/missions/{mid}_{slug}.md").write_text(render_canonical_om(f"docs/missions/{mid}_{slug}.md", mid, mode=mode, title=title), encoding="utf-8")
        real_run_write = Path("docs/prompts/run_write.txt").read_text(encoding="utf-8")
        for fn in ("inv.txt", "run.txt", "inv_plan.txt", "run_plan.txt", "inv_write.txt"): (sim_root / "docs/prompts" / fn).write_text("STATIC_PREFIX\n- BUILD={BUILD_ID} | OM={OM_SLUG}\n", encoding="utf-8")
        (sim_root / "docs/prompts/run_write.txt").write_text(real_run_write, encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\ndocument:\n  title: test\n", encoding="utf-8")
        (sim_root / "tracked.py").write_text("# tracked.py\nX = 1\n", encoding="utf-8"); (sim_root / ".gitignore").write_text("data/\ntmp/\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(sim_root), check=True); subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(sim_root), check=True)
        tool = BatchSchedulerTool(root_dir=sim_root)
        b_wc = tool.plan_batch("021", lot_override=70, auto_start=False, materialize=True)
        b_ro = tool.plan_batch("024", lot_override=71, auto_start=False, materialize=True)
        s_wc, s_ro = b_wc / "01__021_write_a", b_ro / "01__024_plan_ro"
        q_wc = tool.resolve_batch_target("70.0"); q_ro = tool.resolve_batch_target("71.0")

        # 3. evaluate_auto_resume_eligibility Fail-Fast guards & SHA-256 duplicate_failure_signature
        (s_wc / "run_thinking.log").write_text("PROMPT\n=================================\nAssertionError: broken test at 2026-12-18 00:01:02 pid=1234\n", encoding="utf-8")
        with patch.dict(os.environ, {AUTO_RESUME_ACTIVE_ENV: "1"}, clear=False):
            e_rec = tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1)
            assert not e_rec["eligible"] and e_rec["reason"] == "auto_resume_recursion_guard" and e_rec["verdict"] == "FATAL"
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(AUTO_RESUME_ACTIVE_ENV, None); os.environ.pop(MAX_AUTO_RESUME_ENV, None)
            assert tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1, max_attempts_override=0)["reason"] == "auto_resume_disabled"
            for sig_rc in (-15, 130, 137, 143):
                e_sig = tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=sig_rc)
                assert not e_sig["eligible"] and e_sig["reason"] == f"fatal_signal_{sig_rc}" and e_sig["verdict"] == "FATAL"
            assert tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1, error_reason="git_dirty")["reason"] == "git_dirty"
            assert tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1, error_reason="read_only_git_dirty")["reason"] == "read_only_git_dirty"
            (sim_root / "tracked.py").write_text("# dirty\nX = 2\n", encoding="utf-8")
            assert tool.evaluate_auto_resume_eligibility(b_ro, q_ro, exit_code=1)["reason"] == "read_only_git_dirty"
            (sim_root / "tracked.py").write_text("# tracked.py\nX = 1\n", encoding="utf-8")
            (s_wc / "run_thinking.log").write_text("=================================\nTimeoutError: phase exceeded limit\n", encoding="utf-8")
            assert tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1)["reason"] == "phase_timeout"
            (s_wc / "run_thinking.log").write_text("=================================\nmax_spawn_depth=1 exceeded\n", encoding="utf-8")
            assert tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1)["reason"] == "max_spawn_depth_exceeded"
            (s_wc / "run_thinking.log").write_text("=================================\nWeekly Limit Remaining 0%\n", encoding="utf-8")
            assert tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1)["reason"] == "quota_exhausted"
            (s_wc / "run_thinking.log").write_text("=================================\nPYTEST failure in unit_x at 2026-12-18 00:05:00 pid=999\n", encoding="utf-8")
            e_ok = tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1, attempt_count=0)
            assert e_ok["eligible"] is True and e_ok["reason"] == "worker_auto_resume_eligible" and e_ok["verdict"] == "RETRY"
            (s_wc / "run_thinking.log").write_text("=================================\nPYTEST failure in unit_x at 2026-12-18 00:09:59 pid=4242\n", encoding="utf-8")
            e_dup = tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1, attempt_count=1, prev_signature=e_ok["failure_signature"])
            assert not e_dup["eligible"] and e_dup["reason"] == "duplicate_failure_signature" and e_dup["verdict"] == "SAME_ERROR_STOP"
            e_exh = tool.evaluate_auto_resume_eligibility(b_wc, q_wc, exit_code=1, attempt_count=1, prev_signature="other_sig")
            assert not e_exh["eligible"] and e_exh["reason"] == "auto_resume_quota_exhausted" and e_exh["verdict"] == "EXHAUSTED"

        # 4. prepare_resume_context (<= 2500c, atomic, 5 events, git <= 20L, last_error_report + log tail, directives) & clear_resume_contexts
        for i in range(7):
            tool._append_self_heal_event(b_wc, {"seq": "01", "phase": "qa", "mode": "WRITE_COMMIT", "tier": 2, "category": "recoverable_llm", "reason": f"ev_{i}", "action": "t2", "attempt": 1, "max_attempts": 2, "duration_s": 0.5, "verdict": "RETRY", "changes": []})
        (sim_root / "tmp/last_error_report.txt").write_text("MYPY_ERR_LINE " + "Z" * 2400 + "\n", encoding="utf-8")
        (sim_root / "tracked.py").write_text("# tracked.py\nX = 99\n", encoding="utf-8")
        rc_p = tool.prepare_resume_context(b_wc, q_wc, attempt_label="auto_resume_attempt_1/1", exit_code=2, error_reason="batch_script_failed")
        assert rc_p is not None and rc_p == s_wc / RESUME_CONTEXT_FILENAME and not list(s_wc.glob(f".{RESUME_CONTEXT_FILENAME}.tmp.*"))
        rc_txt = rc_p.read_text(encoding="utf-8")
        assert len(rc_txt) <= 2500 and "ev_6" in rc_txt and "ev_2" in rc_txt and "ev_0" not in rc_txt
        assert "tracked.py" in rc_txt and "MYPY_ERR_LINE" in rc_txt and "head=1" in rc_txt and "after=" in rc_txt and "direct fix" in rc_txt.lower()
        (sim_root / "tracked.py").write_text("# tracked.py\nX = 1\n", encoding="utf-8"); (sim_root / "tmp/last_error_report.txt").unlink()
        (b_wc / SELF_HEAL_EVENTS_FILENAME).unlink()

        # 5. KV-safe suffix injection in build_consolidated_prompt (0 B nominal, suffix on BATCH_RESUME=1, invariant pfx_hash)
        p_rel = (s_wc / "prompt_initio.txt").relative_to(sim_root).as_posix()
        l_rel = (s_wc / "run_thinking.log").relative_to(sim_root).as_posix()
        with patch.dict(os.environ, {"BATCH_RESUME": "0"}, clear=False):
            p_nom = AgyPromptContractMixin.build_consolidated_prompt("run", "ssot", "write_a", l_rel, prompts_dir=sim_root / "docs/prompts", prompt_file_rel=p_rel, build_id="b1-lot70.0")
        with patch.dict(os.environ, {"BATCH_RESUME": "1"}, clear=False):
            p_res = AgyPromptContractMixin.build_consolidated_prompt("run", "ssot", "write_a", l_rel, prompts_dir=sim_root / "docs/prompts", prompt_file_rel=p_rel, build_id="b1-lot70.0")
        h_nom, r_nom = BatchKvTelemetryMixin.compute_prefix_fingerprint(p_nom)
        h_res, _ = BatchKvTelemetryMixin.compute_prefix_fingerprint(p_res)
        assert RESUME_CONTEXT_FILENAME not in p_nom and "[RESUME CONTEXT" not in p_nom and p_res.startswith(p_nom + "\n\n") and "[RESUME CONTEXT" in p_res
        assert h_nom == h_res and r_nom > 85.0
        assert tool.clear_resume_contexts(b_wc) == 1 and not rc_p.exists()

        # 6a. Worker auto-resume 1x succeeds -> DONE, resume_context purged, AR=1/1 (RECOVERED) -> drains next QUEUED lot
        tool.mutate_queue_row(b_wc.name, updates={"status": "DONE"}); tool.mutate_queue_row(b_ro.name, updates={"status": "DONE"})
        b1 = tool.plan_batch("021", lot_override=80, auto_start=False, materialize=True)
        b2 = tool.plan_batch("022", lot_override=81, auto_start=False, materialize=True)
        s1 = b1 / "01__021_write_a"
        (b1 / "run_batch.sh").write_text(
            f"#!/usr/bin/env bash\nset -e\nM='{b1.as_posix()}/.pass1'\nP='{b1.as_posix()}/.probe'\n"
            f"if [ ! -f \"$M\" ]; then\n  touch \"$M\"\n  echo '=================================' > '{(s1 / 'run_thinking.log').as_posix()}'\n  echo 'TRANSIENT_UNIT_FAIL' >> '{(s1 / 'run_thinking.log').as_posix()}'\n  echo \"PASS1 RES=$BATCH_RESUME AR=${{BATCH_AUTO_RESUME_ACTIVE:-0}} BID=$BATCH_BUILD_ID\"\n  exit 1\nfi\n"
            f"grep -q 'TRANSIENT_UNIT_FAIL' '{(s1 / RESUME_CONTEXT_FILENAME).as_posix()}'\n"
            f"echo \"PASS2 RES=$BATCH_RESUME AR=${{BATCH_AUTO_RESUME_ACTIVE:-0}} BID=$BATCH_BUILD_ID\" | tee \"$P\"\n"
            f": > '{(s1 / 'run_thinking.log').as_posix()}'\nexit 0\n",
            encoding="utf-8",
        )
        (b2 / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"LOT81_DRAINED RES=$BATCH_RESUME\"\n", encoding="utf-8")
        os.chmod(b1 / "run_batch.sh", 0o755); os.chmod(b2 / "run_batch.sh", 0o755)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(AUTO_RESUME_ACTIVE_ENV, None); os.environ.pop(MAX_AUTO_RESUME_ENV, None)
            assert tool.run_worker_loop() == 0
        q_map = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_map[80]["status"] == "DONE" and q_map[81]["status"] == "DONE" and not (s1 / RESUME_CONTEXT_FILENAME).exists()
        m1_txt = (b1 / "batch_master.log").read_text(encoding="utf-8")
        assert "PASS1 RES=0 AR=0" in m1_txt and "PASS2 RES=1 AR=1" in m1_txt and q_map[80]["build_id"] in (b1 / ".probe").read_text(encoding="utf-8")
        assert "LOT81_DRAINED RES=0" in (b2 / "batch_master.log").read_text(encoding="utf-8")
        ev1 = [json.loads(ln) for ln in (b1 / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(ev1) == 1 and ev1[0]["tier"] == 3 and ev1[0]["phase"] == "auto_resume" and tool.summarize_batch_self_heal(b1) == "🔧 [SELF-HEAL] lot80.0: T1=0/0 T2=0/0 AR=1/1 (RECOVERED)"

        # 6b. Auto-resume 1x fails -> FAILED (AR=0/1), next QUEUED stays intact; 6c. Corrective lot head=1 / after= drains before lotN.2
        b3 = tool.plan_batch("021", lot_override=82, auto_start=False, materialize=True)
        b4 = tool.plan_batch("022", lot_override=83, auto_start=False, materialize=True)
        (b3 / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"HARD_FAIL_$(date +%s%N)\"; exit 3\n", encoding="utf-8")
        (b4 / "run_batch.sh").write_text("#!/usr/bin/env bash\necho LOT83_OK\n", encoding="utf-8")
        os.chmod(b3 / "run_batch.sh", 0o755); os.chmod(b4 / "run_batch.sh", 0o755)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(AUTO_RESUME_ACTIVE_ENV, None); os.environ.pop(MAX_AUTO_RESUME_ENV, None)
            assert tool.run_worker_loop() == 3
        q_map2 = {r["lot"]: r for r in tool.read_queue_rows()}
        assert q_map2[82]["status"] == "FAILED" and q_map2[83]["status"] == "QUEUED"
        assert "AR=0/1" in (tool.summarize_batch_self_heal(b3) or "")
        b_fix, b_after = tool.plan_batch("023", lot_override=84, head=True, auto_start=False, materialize=True), tool.plan_batch("023", lot_override=85, after="84.0", auto_start=False, materialize=True)
        drain_log = sim_root / "tmp/drain_order.txt"
        for bd, tag in ((b_fix, "FIX84"), (b_after, "AFTER85"), (b4, "LOT83")):
            (bd / "run_batch.sh").write_text(f"#!/usr/bin/env bash\necho {tag} >> '{drain_log.as_posix()}'\n", encoding="utf-8"); os.chmod(bd / "run_batch.sh", 0o755)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(AUTO_RESUME_ACTIVE_ENV, None); os.environ.pop(MAX_AUTO_RESUME_ENV, None)
            assert tool.run_worker_loop() == 0
        assert drain_log.read_text(encoding="utf-8").splitlines() == ["FIX84", "AFTER85", "LOT83"]

        # 6d. JIT resume (materialized=False): no spurious resume_context before 1st run; auto-resume active on failure
        b_jit = tool.plan_batch("021", lot_override=86, auto_start=False, materialize=False)
        orig_mat = tool.materialize_batch
        def _mat_with_script(q_r: Dict[str, Any], **kw: Any) -> Any:
            res = orig_mat(q_r, **kw)
            sj = b_jit / "01__021_write_a"
            (b_jit / "run_batch.sh").write_text(f"#!/usr/bin/env bash\nset -e\nM='{b_jit.as_posix()}/.jit1'\nif [ ! -f \"$M\" ]; then\n  [ ! -f '{(sj / RESUME_CONTEXT_FILENAME).as_posix()}' ]; touch \"$M\"; echo JIT_FAIL_ONCE; exit 1\nfi\n[ -f '{(sj / RESUME_CONTEXT_FILENAME).as_posix()}' ]; echo JIT_RECOVERED; exit 0\n", encoding="utf-8")
            os.chmod(b_jit / "run_batch.sh", 0o755)
            return res
        with patch.object(tool, "materialize_batch", side_effect=_mat_with_script), patch.dict(os.environ, {}, clear=False):
            os.environ.pop(AUTO_RESUME_ACTIVE_ENV, None); os.environ.pop(MAX_AUTO_RESUME_ENV, None)
            assert tool.resume_batch(batch_id="86.0", bg=False) == 0
        assert tool.resolve_batch_target("86.0")["status"] == "DONE" and tool.summarize_batch_self_heal(b_jit) == "🔧 [SELF-HEAL] lot86.0: T1=0/0 T2=0/0 AR=1/1 (RECOVERED)"

        # 7. Observability: no AR without tier==3, AR present with tier==3, render_batch_status <= 4096 B
        tool._append_self_heal_event(b2, {"seq": "01", "phase": "qa", "mode": "WRITE_COMMIT", "tier": 1, "category": "recoverable_deterministic", "reason": "r", "action": "a", "attempt": 1, "max_attempts": 1, "duration_s": 0.1, "verdict": "RECOVERED", "changes": []})
        assert tool.summarize_batch_self_heal(b2) == "🔧 [SELF-HEAL] lot81.0: T1=1/1 T2=0/0 (RECOVERED)" and "AR=" not in (tool.summarize_batch_self_heal(b2) or "")
        st_out = tool.render_batch_status()
        assert len(st_out.encode("utf-8")) <= 4096 and "AR=1/1 (RECOVERED)" in st_out

        # 8. CLI make -n batch-resume (isolated env, args, alias id=, non-leak), MakeHelpTool & SSOT doc coherence
        repo_root = Path(__file__).resolve().parents[3]; iso_env = _isolated_batch_env(sim_root); iso_polluted = _isolated_batch_env(sim_root)
        iso_polluted.update({"lot": "99.9", "id": "88.8", "reinv": "1", "bg": "0", "timeout": "123", "idle_timeout": "45", "model": "bad"})
        out_def = subprocess.run(["make", "-n", "batch-resume"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        assert "tools/batch_scheduler.py resume" in out_def and "--bg" in out_def and all(f not in out_def for f in ("--id", "--reinv", "--fg", "--timeout", "--idle-timeout"))
        out_arg = subprocess.run(["make", "-n", "batch-resume", "lot=94.1", "reinv=1", "bg=0", "timeout=3600", "idle_timeout=600"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        assert all(tok in out_arg for tok in ("tools/batch_scheduler.py resume", '--id "94.1"', "--reinv", "--fg", '--timeout "3600"', '--idle-timeout "600"'))
        assert '--id "94.2"' in subprocess.run(["make", "-n", "batch-resume", "id=94.2"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        out_pol = subprocess.run(["make", "-n", "batch-resume"], cwd=str(repo_root), env=iso_polluted, capture_output=True, text=True, check=True).stdout
        assert "--bg" in out_pol and all(f not in out_pol for f in ("--id", "--reinv", "--fg", "--timeout", "--idle-timeout", "--model", "99.9", "88.8"))
        mh = MakeHelpTool(root_dir=repo_root)
        assert mh.validate_makefile_docs() == [] and "make batch-resume" in mh.render_help(show_examples=True) and DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []
        for rel_p, max_l, max_b in (("docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml", 45, 0), ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_16.yaml", 35, 0), ("docs/guides/devex_batch/agy_batch_debugging_and_recovery.md", 400, 0), ("AGENTS.md", 60, 0), ("meta_prompt.yaml", 199, 28500)):
            fp_d = repo_root / rel_p; txt_d = fp_d.read_text(encoding="utf-8")
            assert len(txt_d.splitlines()) <= max_l and (not max_b or fp_d.stat().st_size <= max_b) and all(k in txt_d for k in ("make batch-resume", "resume_context.md", "max_auto_resume"))
