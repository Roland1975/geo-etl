# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_batch_scheduler.py

import os, signal, subprocess, sys, time
from pathlib import Path
from typing import List
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq, pytest, yaml
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env, render_canonical_om
from tools.agy_run import _is_mission_deliverable_ready, build_arg_parser, has_custom_mission_brief, prepare_isolated_prompt_initio, resolve_model_and_effort, run_pty_session
from tools.batch_scheduler import BATCH_STATE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL, DEFAULT_AGY_RUN_MODEL, STEP_LOG_FILES, BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler import TARGET_RUNS_END_MARKER, TARGET_RUNS_START_MARKER

class TestToolDevex04BatchScheduler(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates BatchSchedulerTool (plan, update-state, resume=1, effort, Makefile targets) and agy_run log overrides."""
    def test_TOOL_DEVEX_04_batch_scheduler_and_log_overrides(self) -> None:
        sim_root = self.tmp_path / "batch_repo"
        for sub in ("docs/v1.58", "docs/prompts", "docs/missions", "data/batches/ISO_20261119_100000_lot3", "data/batches/ISO_20261119_120000_lot7"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\ndocument:\n  title: test\n", encoding="utf-8")
        m02, m11 = sim_root / "docs/missions/002_audit_performance_run_et_telemetrie.md", sim_root / "docs/missions/011_audit_resilience_memoire_duckdb_et_concurrence.md"
        m02.write_text(render_canonical_om("docs/missions/002_audit_performance_run_et_telemetrie.md", "002", title="Perf"), encoding="utf-8")
        m11.write_text(render_canonical_om("docs/missions/011_audit_resilience_memoire_duckdb_et_concurrence.md", "011", title="Resilience"), encoding="utf-8")
        tool = BatchSchedulerTool(root_dir=sim_root)
        assert tool.detect_next_lot_number() == 8 and tool.detect_next_lot_number(lot_override=18) == 18
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"): tool.detect_next_lot_number(lot_override=0)
        q = tool.resolve_mission_queue("11,2")
        assert [(s, sid, slg) for s, sid, slg, _ in q] == [("01", "011", "audit_resilience_memoire_duckdb_et_concurrence"), ("02", "002", "audit_performance_run_et_telemetrie")]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"): tool.resolve_mission_queue("99")
        dup_m02 = sim_root / "docs/missions/002_duplicate_mission.md"; dup_m02.write_text("# dup\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\].*Expected exactly 1"): tool.resolve_mission_queue("002")
        dup_m02.unlink()
        dirty_proc, clean_proc = MagicMock(returncode=0, stdout=" M tools/agy_run.py\n", stderr=""), MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=dirty_proc), pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-04\].*not clean"):
            tool.plan_batch("11,02", auto_start=False)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc): batch_dir = tool.plan_batch("11,02", auto_start=False, materialize=True)
        assert batch_dir.name.endswith("_lot8.0") and batch_dir.is_dir()
        assert (batch_dir / "batch_master.log").is_file() and (batch_dir / "batch_master.log").stat().st_size == 0
        plan_doc = yaml.safe_load((batch_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert plan_doc["lot"] == 8 and plan_doc["lot_minor"] == 0 and plan_doc["parent_lot"] == 0 and plan_doc["version"] == "1.58" and plan_doc["model"] == DEFAULT_AGY_MODEL == DEFAULT_AGY_INV_MODEL and plan_doc["effort"] == "high"
        assert plan_doc["inv_model"] == DEFAULT_AGY_INV_MODEL == "gemini-4-neon-high" and plan_doc["run_model"] == DEFAULT_AGY_RUN_MODEL == "gemini-4-neon-medium" and plan_doc["inv_effort"] == "high" and plan_doc["run_effort"] == "medium"
        assert plan_doc["target_runs"] == [] and len(plan_doc["missions"]) == 2 and len(plan_doc["missions"][0]["draft_sha256"]) == 64
        assert plan_doc["missions"][0]["step_dir"] == "01__011_audit_resilience_memoire_duckdb_et_concurrence" and plan_doc["missions"][1]["step_dir"] == "02__002_audit_performance_run_et_telemetrie"
        assert plan_doc["missions"][0]["prompt_file"] == f"data/batches/{batch_dir.name}/01__011_audit_resilience_memoire_duckdb_et_concurrence/prompt_initio.txt" and plan_doc["missions"][0]["report_file"] == f"data/batches/{batch_dir.name}/01__011_audit_resilience_memoire_duckdb_et_concurrence/final_report.md"

        for step_sub in ("01__011_audit_resilience_memoire_duckdb_et_concurrence", "02__002_audit_performance_run_et_telemetrie"):
            sd = batch_dir / step_sub
            assert all((sd / fn).is_file() and (sd / fn).stat().st_size > 0 for fn in ("draft.md", "inv.txt", "run.txt", "meta_prompt.yaml", "prompt_initio.txt"))
            assert not has_custom_mission_brief(sd / "prompt_initio.txt")
            assert all((sd / ln).is_file() and (sd / ln).stat().st_size == 0 for ln in STEP_LOG_FILES)
            d_txt = (sd / "draft.md").read_text(encoding="utf-8")
            assert TARGET_RUNS_START_MARKER in d_txt and TARGET_RUNS_END_MARKER in d_txt and "target_runs: []" in d_txt

        state_p = batch_dir / "batch_state.parquet"
        tbl = pq.read_table(state_p)
        assert tbl.schema.equals(BATCH_STATE_SCHEMA)
        rows = tbl.to_pylist()
        assert [r["seq"] for r in rows] == ["01", "02"] and all(r["status"] == "PENDING" for r in rows)
        assert all(r["inv_model"] == "gemini-4-neon-high" and r["run_model"] == "gemini-4-neon-medium" for r in rows)

        tool.update_step_state(batch_dir, "01", "RUNNING_INV"); r01 = pq.read_table(state_p).to_pylist()[0]
        assert r01["status"] == "RUNNING_INV" and r01["started_at"] != ""
        tool.update_step_state(batch_dir, "01", "RUNNING_RUN"); tool.update_step_state(batch_dir, "01", "DONE", exit_code=0, commit_sha="abc1234")
        r01_done = pq.read_table(state_p).to_pylist()[0]
        assert r01_done["status"] == "DONE" and r01_done["commit_sha"] == "abc1234" and r01_done["exit_code"] == 0 and r01_done["ended_at"] != ""
        tool.update_step_state(batch_dir, "02", "RUNNING_INV"); tool.update_step_state(batch_dir, "02", "FAILED", exit_code=1)
        r02_fail = pq.read_table(state_p).to_pylist()[1]
        assert r02_fail["status"] == "FAILED" and r02_fail["exit_code"] == 1 and r02_fail["ended_at"] != ""
        tool.update_step_state(batch_dir, "02", "RUNNING_RUN"); r02_resumed = pq.read_table(state_p).to_pylist()[1]
        assert r02_resumed["status"] == "RUNNING_RUN" and r02_resumed["ended_at"] == "" and r02_resumed["exit_code"] == 0
        tool.update_step_state(batch_dir, "02", "FAILED", exit_code=1); tool.mutate_queue_row(batch_dir.name, updates={"status": "FAILED", "exit_code": 1})
        pid_f = sim_root / "data/batches/batch_active.pid"; pid_f.write_text(f"{os.getpid()}\n", encoding="utf-8")
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-07\].*Active batch worker"): tool.resume_batch(batch_dir.name, bg=False)
        pid_f.unlink()

        script_p = batch_dir / "run_batch.sh"
        assert script_p.is_file() and os.access(script_p, os.X_OK)
        subprocess.run(["bash", "-n", script_p.as_posix()], check=True)
        script_txt = script_p.read_text(encoding="utf-8")
        assert "trap '' HUP PIPE" in script_txt and "unset MAKEFLAGS MFLAGS" in script_txt and "[SKIP DONE]" in script_txt and 'if [ "${BATCH_SUPERVISED:-0}" != "1" ]' in script_txt
        assert f'BATCH_DIR="data/batches/{batch_dir.name}"' in script_txt and "/datadisk" not in script_txt and 'BUILD_ID="b' in script_txt and 'export GEO_ETL_BUILD_ID="${BUILD_ID}"' in script_txt
        assert 'format-commit --batch-dir "${BATCH_DIR}" --slug "${SLUG}"' in script_txt and "automated checkpoint" not in script_txt
        assert 'BATCH_INV_MODEL="${BATCH_INV_MODEL:-${BATCH_MODEL:-gemini-4-neon-high}}"' in script_txt and 'BATCH_RUN_MODEL="${BATCH_RUN_MODEL:-${BATCH_MODEL:-gemini-4-neon-medium}}"' in script_txt
        assert 'BATCH_INV_EFFORT="${BATCH_INV_EFFORT-${BATCH_EFFORT:-}}"' in script_txt and 'BATCH_RUN_EFFORT="${BATCH_RUN_EFFORT-${BATCH_EFFORT:-}}"' in script_txt and 'BATCH_EFFORT="${BATCH_EFFORT:-}"' in script_txt
        assert 'env -u MAKEFLAGS -u MFLAGS python3 tools/agy_run.py inv --om "${SLUG}" --draft-file "${STEP_DIR}/draft.md" --prompt-file "${STEP_DIR}/prompt_initio.txt" --log-file "${STEP_DIR}/inv_thinking.log" --raw-log-file "${STEP_DIR}/inv_raw.log" --inv-model "${BATCH_INV_MODEL}" --model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"}' in script_txt
        assert 'env -u MAKEFLAGS -u MFLAGS python3 tools/agy_run.py run --om "${SLUG}" --prompt-file "${STEP_DIR}/prompt_initio.txt" --report-file "${STEP_DIR}/final_report.md" --log-file "${STEP_DIR}/run_thinking.log" --raw-log-file "${STEP_DIR}/run_raw.log" --run-model "${BATCH_RUN_MODEL}" --model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"}' in script_txt
        assert '[ ! -s "${STEP_DIR}/final_report.md" ]' in script_txt and "--allow-empty" not in script_txt and 'COMMIT_SHA="READ_ONLY"' in script_txt and 'COMMIT_SHA="NO_CHANGES"' in script_txt and "MODE:[[:space:]]*READ_ONLY" in script_txt and "MODE:[[:space:]]*WRITE_COMMIT" in script_txt
        assert "[SKIP QA] Clean Git tree (NO_CHANGES)" in script_txt and 'python3 tools/batch_spawn_plan.py --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --report-file "${STEP_DIR}/final_report.md"' in script_txt
        assert all(bad not in script_txt for bad in ("make agy-inv", "make agy-run", "tmp/agy_logs", "tmp/audit_report_")) and "has_custom_mission_brief" in script_txt and "docs/v${VERSION}/prompt_initio.txt" not in script_txt
        assert "pkill -P $$ 2>/dev/null || true" in script_txt and "git reset" not in script_txt and resolve_model_and_effort("claude-sonnet-5-5") == ("claude-sonnet-5-5", "") and resolve_model_and_effort("gemini-4-neon") == ("gemini-4-neon", "high")
        b_bid = plan_doc["build_id"]
        assert tool.format_lot_commit_message(batch_dir, "fix_batch_queue_bug") == f"{b_bid}: fix_batch_queue_bug"
        assert tool.format_lot_commit_message(batch_dir, "add_wide_matrix_iso", commit_type="feat", scope="iso") == f"{b_bid}: add_wide_matrix_iso"
        assert tool.format_lot_commit_message(batch_dir, "audit_ssot_rules") == f"{b_bid}: audit_ssot_rules"
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
            assert batch_main(["format-commit", "--batch-dir", batch_dir.as_posix(), "--slug", "fix_alpha_gap", "--type", "fix", "--scope", "batch"]) == 0

        r_uccle = sim_root / "data/runs/ISO_20261120T092826_2026-10-21.0_uccle_churchill_uccle_churchill"
        r_bru = sim_root / "data/runs/ISO_20261120T120627_2026-10-21.0_brussels_brussels"
        r_uccle.mkdir(parents=True, exist_ok=True); r_bru.mkdir(parents=True, exist_ok=True)
        (r_bru / "settings.ini").write_text("[global]\nactive_toi = brussels\n[ingest_overture_transit]\noverture_release = 2026-10-21.0\noverture_source_dataset = brussels\n", encoding="utf-8")
        assert tool.resolve_target_runs() == [{"run_id": r_bru.name, "run_dir": f"data/runs/{r_bru.name}", "release": "2026-10-21.0", "dataset": "brussels", "toi": "brussels"}]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            tool.resolve_target_runs("ISO_99999999_missing")
        m11_orig = m11.read_text(encoding="utf-8")
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool), patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert batch_main(["plan", "--ids", "11", "--lot", "9", "--no-start", "--model", "claude-sonnet-5-5", "--effort", "xhigh", "--runs", f"{r_uccle.name},data/runs/{r_bru.name}"]) == 0
            assert batch_main(["plan", "--ids", "11", "--lot", "10", "--no-start", "--inv-model", "neon-xhigh", "--run-model", "argon-medium"]) == 0
        lot9_dir = tool.materialize_batch("9.0")
        lot9_plan = yaml.safe_load((lot9_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert lot9_plan["model"] == "claude-sonnet-5-5" and lot9_plan["inv_model"] == "claude-sonnet-5-5" and lot9_plan["run_model"] == "claude-sonnet-5-5" and lot9_plan["effort"] == "xhigh"
        assert [r["toi"] for r in lot9_plan["target_runs"]] == ["uccle_churchill", "brussels"]
        lot9_draft = (lot9_dir / "01__011_audit_resilience_memoire_duckdb_et_concurrence/draft.md").read_text(encoding="utf-8")
        assert 'make iso-activate stages="0-100" release=2026-10-21.0 dataset=uccle_churchill toi=uccle_churchill && make etl' in lot9_draft
        assert f"compare={r_uccle.name}" in lot9_draft and f"compare={r_bru.name}" in lot9_draft and m11.read_text(encoding="utf-8") == m11_orig
        lot9_sh = (lot9_dir / "run_batch.sh").read_text(encoding="utf-8")
        assert 'BATCH_INV_MODEL="${BATCH_INV_MODEL:-${BATCH_MODEL:-claude-sonnet-5-5}}"' in lot9_sh and 'BATCH_INV_EFFORT="${BATCH_INV_EFFORT-${BATCH_EFFORT:-xhigh}}"' in lot9_sh and 'BATCH_RUN_EFFORT="${BATCH_RUN_EFFORT-${BATCH_EFFORT:-xhigh}}"' in lot9_sh
        lot10_dir = tool.materialize_batch("10.0")
        lot10_plan = yaml.safe_load((lot10_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert lot10_plan["inv_model"] == "gemini-4-neon-xhigh" and lot10_plan["run_model"] == "gemini-4-argon-medium"

        repo_root = Path(__file__).resolve().parents[3]
        mk_txt = "\n".join(p.read_text(encoding="utf-8") for p in sorted((repo_root / "makefiles").glob("*.mk")))
        assert "batch-run:" not in mk_txt and "batch-cancel:" in mk_txt and "batch-stop:" in mk_txt and all(t not in mk_txt for t in ("agy-inv:", "agy-run:", "agy-tail:", "agy-stop:"))
        assert all(f'$(if $(filter command line,$(origin {k})),--{k.replace("_", "-")} "$({k})",)' in mk_txt for k in ("inv_model", "run_model", "model", "effort"))
        pid_f.write_text(f"{os.getpid()}\n", encoding="utf-8")
        st_res = subprocess.run(["make", "--no-print-directory", "batch-status", f"id={batch_dir.as_posix()}"], cwd=str(repo_root), env=_isolated_batch_env(sim_root), capture_output=True, text=True, check=True)
        pid_f.unlink()
        assert "⚪ [BATCH STATUS]" in st_res.stdout and "abc1234" in st_res.stdout and "| SEQ | ID  | SLUG" in st_res.stdout
        cln_res = subprocess.run(["make", "-n", "clean"], cwd=str(repo_root), env=_isolated_batch_env(sim_root), capture_output=True, text=True, check=True)
        assert all(tok in cln_res.stdout for tok in ("tmp/sessions", "tmp/draft_*", "tmp/run_lot*.sh", "tmp/*.md")) and "repo_tree.txt" not in cln_res.stdout and "last_error_report.txt" not in cln_res.stdout

        script_p.write_text("#!/usr/bin/env bash\necho \"RESUMED=$BATCH_RESUME REINV=$BATCH_REINV SUP=$BATCH_SUPERVISED INV=$BATCH_INV_MODEL RUN=$BATCH_RUN_MODEL MODEL=$BATCH_MODEL EFFORT=$BATCH_EFFORT INV_EFF=$BATCH_INV_EFFORT RUN_EFF=$BATCH_RUN_EFFORT\"\n", encoding="utf-8")
        os.chmod(script_p, 0o755)
        for q_dir in (lot9_dir, lot10_dir): tool.mutate_queue_row(q_dir.name, updates={"status": "DONE"})
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(batch_dir.name, reinv=False, bg=False, model="claude-opus-5-5-medium") == 0
        assert "RESUMED=1 REINV=0 SUP=1 INV=claude-opus-5-5-medium RUN=claude-opus-5-5-medium MODEL=claude-opus-5-5-medium EFFORT= INV_EFF= RUN_EFF=\n" in (batch_dir / "batch_master.log").read_text(encoding="utf-8")
        assert next(r["commit_sha"] for r in tool.read_queue_rows() if r["batch_id"] == batch_dir.name) == "abc1234"
        tool.mutate_queue_row(batch_dir.name, updates={"status": "FAILED", "exit_code": 1})
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(batch_dir.name, reinv=False, bg=False, inv_model="argon-high", run_model="neon-low") == 0
        assert "INV_EFF= RUN_EFF=\n" in (batch_dir / "batch_master.log").read_text(encoding="utf-8") and pq.read_table(state_p).to_pylist()[1]["inv_model"] == "gemini-4-argon-high" and pq.read_table(state_p).to_pylist()[1]["run_model"] == "gemini-4-neon-low"
        tool.mutate_queue_row(batch_dir.name, updates={"status": "FAILED", "exit_code": 1})
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(batch_dir.name, reinv=False, bg=False, inv_model="gemini-4-neon", run_model="claude-sonnet-5-5", effort="xhigh") == 0
        assert "INV=gemini-4-neon RUN=claude-sonnet-5-5" in (batch_dir / "batch_master.log").read_text(encoding="utf-8") and "EFFORT=xhigh INV_EFF=xhigh RUN_EFF=xhigh\n" in (batch_dir / "batch_master.log").read_text(encoding="utf-8")
        tool.mutate_queue_row(batch_dir.name, updates={"status": "FAILED", "exit_code": 1})
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(batch_dir.name, reinv=False, bg=False, run_model="claude-sonnet-5-5") == 0
        assert "RUN=claude-sonnet-5-5" in (batch_dir / "batch_master.log").read_text(encoding="utf-8") and "RUN_EFF=\n" in (batch_dir / "batch_master.log").read_text(encoding="utf-8")

        # Real bash READ_ONLY guard vs WRITE_COMMIT mentioning MODE: READ_ONLY in prose
        ro_repo = self.tmp_path / "ro_guard_git"; ro_repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=str(ro_repo), check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=str(ro_repo), check=True); subprocess.run(["git", "config", "user.name", "t"], cwd=str(ro_repo), check=True)
        (ro_repo / "f.txt").write_text("init\n", encoding="utf-8"); subprocess.run(["git", "add", "."], cwd=str(ro_repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(ro_repo), check=True)
        guard_sh = 'IS_RO=0; if ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "$1" 2>/dev/null && grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "$1" "$2" 2>/dev/null; then IS_RO=1; fi; if [ "$IS_RO" = "1" ]; then [ -n "$(git status --porcelain)" ] && exit 1; echo READ_ONLY; else echo WRITE_COMMIT; fi'
        (ro_repo / "d_ro.md").write_text("<!-- MODE: READ_ONLY -->\n", encoding="utf-8"); (ro_repo / "p_ro.txt").write_text("x\n", encoding="utf-8")
        (ro_repo / "d_wc.md").write_text("<!-- MODE: WRITE_COMMIT -->\nMentions <!-- MODE: READ_ONLY --> in prose\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(ro_repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "docs"], cwd=str(ro_repo), check=True)
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_ro.md", "p_ro.txt"], cwd=str(ro_repo), capture_output=True, text=True, check=True).stdout.strip() == "READ_ONLY"
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_wc.md", "p_ro.txt"], cwd=str(ro_repo), capture_output=True, text=True, check=True).stdout.strip() == "WRITE_COMMIT"
        (ro_repo / "f.txt").write_text("mutated\n", encoding="utf-8")
        assert subprocess.run(["bash", "-c", guard_sh, "_", "d_ro.md", "p_ro.txt"], cwd=str(ro_repo), capture_output=True, text=True).returncode == 1

        p_init = sim_root / "docs/v1.58/prompt_initio.txt"
        p_init.write_text("# docs/v1.58/prompt_initio.txt\nHEADER_BLOCK\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\nSECOND_STALE_BRIEF_CONTENT\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\nFOOTER_MATRICE_INTACT\n", encoding="utf-8")
        c_step = batch_dir / "01__011_audit_resilience_memoire_duckdb_et_concurrence"
        c_prompt, c_log, c_raw = c_step / "prompt_initio.txt", c_step / "inv_thinking.log", c_step / "inv_raw.log"
        c_log.write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\n[TÉLÉMÉTRIE FIN]\n", encoding="utf-8")
        prepare_isolated_prompt_initio(p_init, c_prompt)
        assert "SECOND_STALE_BRIEF_CONTENT" not in c_prompt.read_text(encoding="utf-8") and not has_custom_mission_brief(c_prompt) and "SECOND_STALE_BRIEF_CONTENT" in p_init.read_text(encoding="utf-8")
        assert not _is_mission_deliverable_ready("inv", "slug_test", sim_root, "1.58", c_log, 0.0, prompt_initio_path=c_prompt)
        parsed = build_arg_parser().parse_args(["inv", "--om", "slug_test", "--draft-file", "d.md", "--prompt-file", "custom/prompt_initio.txt", "--log-file", "custom/inv_thinking.log", "--raw-log-file", "custom/inv_raw.log"])
        assert parsed.prompt_file == "custom/prompt_initio.txt" and parsed.log_file == "custom/inv_thinking.log" and parsed.raw_log_file == "custom/inv_raw.log"
        mock_cli = "import sys\nsys.stdout.write('>\\n? for shortcuts'); sys.stdout.flush()\nbuf = ''\nwhile True:\n    ch = sys.stdin.read(1)\n    if not ch: break\n    if ch == '\\x1b': sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n    buf += ch\n    if ch in ('\\r', '\\n'):\n        ln, buf = buf.strip(), ''\n        if '/usage' in ln: sys.stdout.write('Models & Quota\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n        elif '/exit' in ln: break\n        elif ln: sys.stdout.write('○ Thought for 1s\\n[TÉLÉMÉTRIE FIN]\\n? for shortcuts'); sys.stdout.flush()\n"
        c_log.write_text("RESIDUAL_STALE_THINKING_LOG_TAIL\n", encoding="utf-8"); c_raw.write_text("RESIDUAL_STALE_RAW_LOG_TAIL\n", encoding="utf-8")
        out_log = run_pty_session("inv", "audit_resilience_memoire_duckdb_et_concurrence", draft_file=m11, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.06, max_timeout=10.0, log_file=c_log, raw_log_file=c_raw, prompt_file=c_prompt)
        assert out_log == c_log and "RESIDUAL_STALE_THINKING_LOG_TAIL" not in c_log.read_text(encoding="utf-8") and c_log.read_text(encoding="utf-8").rstrip().splitlines()[-1].startswith("=== [TÉLÉMÉTRIE FIN]")
        assert sorted(p.name for p in (sim_root / "tmp").iterdir()) == ["repo_tree.txt"] and not (sim_root / "tmp/agy_logs").exists()
        # Verify --effort omitted for non-Gemini model without explicit effort + end /usage timeout tolerance & residual budget
        fake_proc = MagicMock(pid=99999); fake_proc.poll.return_value = 0
        with patch("tools.agy_run.subprocess.Popen", return_value=fake_proc) as m_pop, patch("tools.agy_run._read_until_prompt_ready", return_value=""), patch("tools.agy_run._write_all"):
            run_pty_session("run", "slug_x", root_dir=sim_root, model="claude-sonnet-5-5", log_file=c_log, raw_log_file=c_raw, prompt_file=c_prompt)
            assert "--effort" not in m_pop.call_args[0][0] and "--model" in m_pop.call_args[0][0]
        live_proc = MagicMock(pid=99999); live_proc.poll.side_effect = [None, None, None, 0]
        seen_usage_max: List[float] = []
        def _mock_usage(_fd: int, _p: MagicMock, _idle: float, m_to: float, **_kw: object) -> str:
            seen_usage_max.append(m_to)
            if len(seen_usage_max) == 1: time.sleep(0.03); return "Quota: 99%"
            raise TimeoutError("end usage stall")
        with patch("tools.agy_run.subprocess.Popen", return_value=live_proc), patch("tools.agy_run._read_until_prompt_ready", return_value=""), patch("tools.agy_run._write_all"), patch("tools.agy_run._capture_and_close_usage", side_effect=_mock_usage), patch("tools.agy_run._is_mission_deliverable_ready", return_value=True):
            run_pty_session("run", "slug_u", root_dir=sim_root, agy_cmd=["true"], max_timeout=10.0, log_file=c_log, raw_log_file=c_raw, prompt_file=c_prompt)
            assert len(seen_usage_max) == 2 and seen_usage_max[1] < 10.0 and "[TOOL-DEVEX-04] post-deliverable /usage timeout tolerated" in c_log.read_text(encoding="utf-8")
        live_proc2 = MagicMock(pid=99999); live_proc2.poll.side_effect = [None, None, None, 0]; seen_usage_max.clear()
        with patch("tools.agy_run.subprocess.Popen", return_value=live_proc2), patch("tools.agy_run._read_until_prompt_ready", return_value=""), patch("tools.agy_run._write_all"), patch("tools.agy_run._capture_and_close_usage", side_effect=_mock_usage), patch("tools.agy_run._is_mission_deliverable_ready", return_value=False), pytest.raises(TimeoutError, match=r"\[TOOL-DEVEX-04\] End /usage timed out without ready deliverable"):
            run_pty_session("run", "slug_u2", root_dir=sim_root, agy_cmd=["true"], max_timeout=10.0, log_file=c_log, raw_log_file=c_raw, prompt_file=c_prompt)
        # Real SIGTERM on tools/agy_run.py must tear down PGID3 child cleanly (0 orphan)
        child_pid_f = c_step / "pgid3_child.pid"
        mock_agy_s = f"import os, pathlib, sys, time; pathlib.Path({str(child_pid_f)!r}).write_text(str(os.getpid())); sys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush(); time.sleep(30)"
        runner_code = f"import pathlib, sys; sys.path.insert(0, {str(repo_root)!r}); from tools.agy_run import run_pty_session; run_pty_session('run', 'slug_sig', root_dir=pathlib.Path({str(sim_root)!r}), agy_cmd=[sys.executable, '-u', '-c', {mock_agy_s!r}], idle_timeout=5.0, max_timeout=20.0, log_file=pathlib.Path({str(c_log)!r}), raw_log_file=pathlib.Path({str(c_raw)!r}), prompt_file=pathlib.Path({str(c_prompt)!r}))"
        r_proc = subprocess.Popen([sys.executable, "-c", runner_code], cwd=str(sim_root))
        t_sig = time.monotonic()
        while not child_pid_f.is_file() and time.monotonic() - t_sig < 5.0: time.sleep(0.05)
        assert child_pid_f.is_file(); child_pid = int(child_pid_f.read_text(encoding="utf-8").strip())
        r_proc.send_signal(signal.SIGTERM); assert r_proc.wait(timeout=5) == 143
        with pytest.raises(ProcessLookupError, match=r"No such process"): os.kill(child_pid, 0)
        # [GLOBAL-ARC-31] BL-2: BatchRunsMixin decoupled CSV perimeter slugs & Overture active release cascade
        bl2_root = self.tmp_path / "bl2_decoupled_repo"
        (bl2_root / "config/csv").mkdir(parents=True, exist_ok=True)
        (bl2_root / "config/csv/perimeters_toi_cfg.csv").write_text("# comment\ntoi_slug,enabled\ncustom_border_zone,true\n", encoding="utf-8")
        r_act = bl2_root / "data/runs/iso/ISO_20261201T101010_active_my_ds_custom_border_zone"
        r_act.mkdir(parents=True, exist_ok=True)
        ov_man = bl2_root / "data/in/overture/manifests/overture_manifest.json"
        ov_man.parent.mkdir(parents=True, exist_ok=True)
        ov_man.write_text('{"active_release": "2026-12-01.0"}', encoding="utf-8")
        assert tool.extract_run_triplet(r_act, bl2_root) == ("2026-12-01.0", "my_ds", "custom_border_zone")
        ov_man.unlink()
        sym_tgt = bl2_root / "data/in/overture/2026-12-02.0"; sym_tgt.mkdir(parents=True, exist_ok=True)
        sym_link = bl2_root / "data/in/overture/active"; sym_link.symlink_to(sym_tgt)
        assert tool.extract_run_triplet(r_act, bl2_root) == ("2026-12-02.0", "my_ds", "custom_border_zone")
        sym_link.unlink()
        (bl2_root / "config/ini").mkdir(parents=True, exist_ok=True)
        (bl2_root / "config/ini/global_routing_cube.ini").write_text("[global]\noverture_release = 2026-12-03.0\n", encoding="utf-8")
        assert tool.extract_run_triplet(r_act, bl2_root) == ("2026-12-03.0", "my_ds", "custom_border_zone")
        hyd = tool.hydrate_draft_target_runs("<!-- MODE: WRITE_COMMIT -->\n# Draft\n", [{"run_id": r_act.name, "run_dir": f"data/runs/iso/{r_act.name}", "release": "2026-12-03.0", "dataset": "my_ds", "toi": "custom_border_zone"}], bl2_root)
        assert TARGET_RUNS_START_MARKER in hyd and "release=2026-12-03.0 dataset=my_ds toi=custom_border_zone" in hyd and TARGET_RUNS_END_MARKER in hyd
