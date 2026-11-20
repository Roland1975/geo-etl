# tests/tool/night_auditor/test_TOOL_DEVEX_04_batch_scheduler.py
# VERSION ID: 06

import os, subprocess, sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.agy_run import _is_mission_deliverable_ready, build_arg_parser, purge_custom_mission_brief, run_pty_session
from tools.batch_scheduler import BATCH_STATE_SCHEMA, DEFAULT_AGY_MODEL, STEP_LOG_FILES, BatchSchedulerTool, main as batch_main
from tools.mixins.night_auditor import TARGET_RUNS_END_MARKER, TARGET_RUNS_START_MARKER


class TestToolDevex04BatchScheduler(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates BatchSchedulerTool (plan, update-state, run, resume=1) and agy_run log overrides."""

    def test_TOOL_DEVEX_04_batch_scheduler_and_log_overrides(self) -> None:
        sim_root = self.tmp_path / "batch_repo"
        (sim_root / "docs/v1.58").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/missions").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}|DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("V={VERSION}|OM={OM_SLUG}|LOG={LOG_FILE}", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n# VERSION ID: 25\ndocument:\n  title: test\n", encoding="utf-8")
        m02 = sim_root / "docs/missions/02_audit_performance_run_et_telemetrie.md"
        m11 = sim_root / "docs/missions/11_audit_resilience_memoire_duckdb_et_concurrence.md"
        m02.write_text("# docs/missions/02_audit_performance_run_et_telemetrie.md\n# VERSION ID: 01\n# Mission 02\n", encoding="utf-8")
        m11.write_text("# docs/missions/11_audit_resilience_memoire_duckdb_et_concurrence.md\n# VERSION ID: 01\n# Mission 11\n", encoding="utf-8")

        tool = BatchSchedulerTool(root_dir=sim_root)

        # 1. Auto-increment lot<N> strictly from data/batches/*_lot*
        assert tool.detect_next_lot_number() == 1
        (sim_root / "data/batches/ISO_20261119_100000_lot3").mkdir(parents=True, exist_ok=True)
        (sim_root / "data/batches/ISO_20261119_120000_lot7").mkdir(parents=True, exist_ok=True)
        assert tool.detect_next_lot_number() == 8
        assert tool.detect_next_lot_number(lot_override=18) == 18
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            tool.detect_next_lot_number(lot_override=0)

        # 2. Ordered mission resolution & Fail-Fast on missing or ambiguous IDs
        q = tool.resolve_mission_queue("11,2")
        assert [(s, sid, slg) for s, sid, slg, _ in q] == [
            ("01", "11", "audit_resilience_memoire_duckdb_et_concurrence"),
            ("02", "02", "audit_performance_run_et_telemetrie"),
        ]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            tool.resolve_mission_queue("99")
        dup_m02 = sim_root / "docs/missions/02_duplicate_mission.md"
        dup_m02.write_text("# dup\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\].*Expected exactly 1"):
            tool.resolve_mission_queue("02")
        dup_m02.unlink()

        # 3. Fail-Fast dirty Git working tree guardrail on plan
        dirty_proc = MagicMock(returncode=0, stdout=" M tools/agy_run.py\n", stderr="")
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=dirty_proc):
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-04\].*not clean"):
                tool.plan_batch("11,02")

        # 4. Batch capsule creation, 4 initial snapshots & ZSTD batch_state.parquet
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            batch_dir = tool.plan_batch("11,02")
        assert batch_dir.name.endswith("_lot8") and batch_dir.is_dir()
        plan_doc = yaml.safe_load((batch_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert plan_doc["lot"] == 8 and plan_doc["version"] == "1.58" and plan_doc["model"] == DEFAULT_AGY_MODEL == "gemini-4-argon-high" and len(plan_doc["missions"]) == 2
        assert plan_doc["target_runs"] == []
        assert plan_doc["missions"][0]["step_dir"] == "01__11_audit_resilience_memoire_duckdb_et_concurrence"
        assert plan_doc["missions"][1]["step_dir"] == "02__02_audit_performance_run_et_telemetrie"

        assert STEP_LOG_FILES == ("inv_raw.log", "inv_thinking.log", "run_raw.log", "run_thinking.log")
        for step_sub in ("01__11_audit_resilience_memoire_duckdb_et_concurrence", "02__02_audit_performance_run_et_telemetrie"):
            sd = batch_dir / step_sub
            assert all((sd / fn).is_file() and (sd / fn).stat().st_size > 0 for fn in ("draft.md", "inv.txt", "run.txt", "meta_prompt.yaml"))
            assert all((sd / ln).is_file() and (sd / ln).stat().st_size == 0 for ln in STEP_LOG_FILES)
            d_txt = (sd / "draft.md").read_text(encoding="utf-8")
            assert TARGET_RUNS_START_MARKER in d_txt and TARGET_RUNS_END_MARKER in d_txt and "target_runs: []" in d_txt

        state_p = batch_dir / "batch_state.parquet"
        tbl = pq.read_table(state_p)
        assert tbl.schema.equals(BATCH_STATE_SCHEMA)
        rows = tbl.to_pylist()
        assert [r["seq"] for r in rows] == ["01", "02"] and all(r["status"] == "PENDING" for r in rows)

        # Atomic state transitions PENDING -> RUNNING_INV -> RUNNING_RUN -> DONE / FAILED
        tool.update_step_state(batch_dir, "01", "RUNNING_INV")
        r01 = pq.read_table(state_p).to_pylist()[0]
        assert r01["status"] == "RUNNING_INV" and r01["started_at"] != ""
        tool.update_step_state(batch_dir, "01", "RUNNING_RUN")
        tool.update_step_state(batch_dir, "01", "DONE", exit_code=0, commit_sha="abc1234")
        r01_done = pq.read_table(state_p).to_pylist()[0]
        assert r01_done["status"] == "DONE" and r01_done["commit_sha"] == "abc1234" and r01_done["exit_code"] == 0 and r01_done["ended_at"] != ""

        tool.update_step_state(batch_dir, "02", "RUNNING_INV")
        tool.update_step_state(batch_dir, "02", "FAILED", exit_code=1)
        r02_fail = pq.read_table(state_p).to_pylist()[1]
        assert r02_fail["status"] == "FAILED" and r02_fail["exit_code"] == 1

        # Non-resume run must Fail-Fast when steps are not all PENDING or when active PID exists
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-04\].*non-PENDING"):
                tool.run_batch(batch_dir.name, resume=False)
        pid_f = sim_root / "data/batches/batch_active.pid"
        pid_f.write_text(f"{os.getpid()}\n", encoding="utf-8")
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-04\].*Active runner"):
            tool.run_batch(batch_dir.name, resume=True)
        pid_f.unlink()

        # 5. Syntax validation bash -n of run_batch.sh, resume=1 semantics & zero rollback
        script_p = batch_dir / "run_batch.sh"
        assert script_p.is_file() and os.access(script_p, os.X_OK)
        subprocess.run(["bash", "-n", script_p.as_posix()], check=True)
        script_txt = script_p.read_text(encoding="utf-8")
        assert "trap '' HUP PIPE" in script_txt and "unset MAKEFLAGS MFLAGS" in script_txt and "[SKIP DONE]" in script_txt
        assert f'BATCH_DIR="data/batches/{batch_dir.name}"' in script_txt and "/datadisk" not in script_txt
        assert 'BATCH_MODEL="${BATCH_MODEL:-gemini-4-argon-high}"' in script_txt
        assert 'env -u MAKEFLAGS -u MFLAGS make agy-inv bg=0 model="${BATCH_MODEL}"' in script_txt
        assert 'env -u MAKEFLAGS -u MFLAGS make agy-run bg=0 model="${BATCH_MODEL}"' in script_txt
        assert "pkill -P $$ 2>/dev/null || true" in script_txt and 'tmp/agy_logs/agy_active.pid' in script_txt
        assert "git reset" not in script_txt and "git checkout" not in script_txt
        assert ': > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV' in script_txt
        assert 'rm -f "${STEP_DIR}/final_report.md" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_RUN' in script_txt
        assert 'log_file="${STEP_DIR}/inv_thinking.log"' in script_txt and 'raw_log_file="${STEP_DIR}/inv_raw.log"' in script_txt
        assert 'log_file="${STEP_DIR}/run_thinking.log"' in script_txt and 'raw_log_file="${STEP_DIR}/run_raw.log"' in script_txt
        r_uccle = sim_root / "data/runs/ISO_20261120T092826_2026-10-21.0_uccle_churchill_uccle_churchill"
        r_bru = sim_root / "data/runs/ISO_20261120T120627_2026-10-21.0_brussels_brussels"
        r_uccle.mkdir(parents=True, exist_ok=True); r_bru.mkdir(parents=True, exist_ok=True)
        (r_bru / "settings.ini").write_text("[global]\nactive_toi = brussels\n[ingest_overture_transit]\noverture_release = 2026-10-21.0\noverture_source_dataset = brussels\n", encoding="utf-8")
        assert tool.resolve_target_runs() == [{"run_id": r_bru.name, "run_dir": f"data/runs/{r_bru.name}", "release": "2026-10-21.0", "dataset": "brussels", "toi": "brussels"}]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            tool.resolve_target_runs("ISO_99999999_missing")
        m11_orig = m11.read_text(encoding="utf-8")
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool), patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert batch_main(["plan", "--ids", "11", "--lot", "9", "--model", "claude-sonnet-5-5-high", "--runs", f"{r_uccle.name},data/runs/{r_bru.name}"]) == 0
        lot9_dir = next((sim_root / "data/batches").glob("ISO_*_lot9"))
        lot9_plan = yaml.safe_load((lot9_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert lot9_plan["model"] == "claude-sonnet-5-5-high" and [r["toi"] for r in lot9_plan["target_runs"]] == ["uccle_churchill", "brussels"]
        lot9_draft = (lot9_dir / "01__11_audit_resilience_memoire_duckdb_et_concurrence/draft.md").read_text(encoding="utf-8")
        assert 'make activate aliases="0-100" release=2026-10-21.0 dataset=uccle_churchill toi=uccle_churchill && make etl' in lot9_draft
        assert 'make activate aliases="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl' in lot9_draft
        assert f"compare={r_uccle.name}" in lot9_draft and f"compare={r_bru.name}" in lot9_draft and m11.read_text(encoding="utf-8") == m11_orig
        assert 'BATCH_MODEL="${BATCH_MODEL:-claude-sonnet-5-5-high}"' in (lot9_dir / "run_batch.sh").read_text(encoding="utf-8")
        repo_root = Path(__file__).resolve().parents[3]
        mk_txt = (repo_root / "makefiles/01_pipeline_devex.mk").read_text(encoding="utf-8")
        assert "$(if $(filter 0,$(bg)),,--bg)" in mk_txt and "[bg=0]" in mk_txt and '$(if $(runs),--runs "$(runs)",)' in mk_txt
        assert '$(if $(model),--model "$(model)",)' in mk_txt and '$(if $(model),BATCH_MODEL="$(model)",)' in mk_txt
        assert "batch-status:" in mk_txt and "format_ascii_table" in mk_txt and 'batch-status id="$(id)"' in mk_txt
        st_res = subprocess.run(["make", "--no-print-directory", "batch-status", f"id={batch_dir.as_posix()}"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "⚪ [BATCH STATUS]" in st_res.stdout and "abc1234" in st_res.stdout
        assert "| SEQ | ID | SLUG" in st_res.stdout and "| STATUS" in st_res.stdout and "| DURATION_S | COMMIT" in st_res.stdout

        # Verify run_batch with resume=True tolerates dirty Git tree, propagates model override and executes script
        script_p.write_text("#!/usr/bin/env bash\necho \"RESUMED=$BATCH_RESUME REINV=$BATCH_REINV MODEL=$BATCH_MODEL\"\n", encoding="utf-8")
        os.chmod(script_p, 0o755)
        rc = tool.run_batch(batch_dir.name, resume=True, reinv=False, bg=False, model="claude-opus-5-5-medium")
        assert rc == 0 and "RESUMED=1 REINV=0 MODEL=claude-opus-5-5-medium" in (batch_dir / "batch_master.log").read_text(encoding="utf-8")

        # 6. Validate custom mission brief purge & --log-file / --raw-log-file overrides in tools/agy_run.py
        p_init = sim_root / "docs/v1.58/prompt_initio.txt"
        p_init.write_text(
            "# docs/v1.58/prompt_initio.txt\n# VERSION ID: 60\nHEADER_BLOCK\n"
            ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n================================================================================\n"
            "OLD_STALE_MISSION_BRIEF_CONTENT\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\nFOOTER_MATRICE_INTACT\n",
            encoding="utf-8",
        )
        c_log = batch_dir / "01__11_audit_resilience_memoire_duckdb_et_concurrence/inv_thinking.log"
        c_raw = batch_dir / "01__11_audit_resilience_memoire_duckdb_et_concurrence/inv_raw.log"
        purge_custom_mission_brief(p_init)
        purged_txt = p_init.read_text(encoding="utf-8")
        assert "OLD_STALE_MISSION_BRIEF_CONTENT" not in purged_txt
        assert ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]" in purged_txt and "<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]" in purged_txt
        assert "HEADER_BLOCK" in purged_txt and "FOOTER_MATRICE_INTACT" in purged_txt
        assert not _is_mission_deliverable_ready("inv", "slug_test", sim_root, "1.58", c_log, 0.0)

        p_init.write_text(
            "# docs/v1.58/prompt_initio.txt\n# VERSION ID: 60\nHEADER_BLOCK\n"
            ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\nSECOND_STALE_BRIEF_CONTENT\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\nFOOTER_MATRICE_INTACT\n",
            encoding="utf-8",
        )
        parsed = build_arg_parser().parse_args(["inv", "--om", "slug_test", "--draft-file", "d.md", "--log-file", "custom/inv_thinking.log", "--raw-log-file", "custom/inv_raw.log"])
        assert parsed.log_file == "custom/inv_thinking.log" and parsed.raw_log_file == "custom/inv_raw.log"
        mock_cli = (
            "import sys\nsys.stdout.write('>\\n? for shortcuts')\nsys.stdout.flush()\n"
            "buf = ''\nwhile True:\n    ch = sys.stdin.read(1)\n    if not ch: break\n"
            "    if ch == '\\x1b': sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n"
            "    buf += ch\n    if ch in ('\\r', '\\n'):\n        ln, buf = buf.strip(), ''\n"
            "        if '/usage' in ln: sys.stdout.write('Models & Quota\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n"
            "        elif '/exit' in ln: break\n        elif ln: sys.stdout.write('○ Thought for 1s\\n[TÉLÉMÉTRIE FIN]\\n? for shortcuts'); sys.stdout.flush()\n"
        )
        c_log.write_text("RESIDUAL_STALE_THINKING_LOG_TAIL\n", encoding="utf-8")
        c_raw.write_text("RESIDUAL_STALE_RAW_LOG_TAIL\n", encoding="utf-8")
        out_log = run_pty_session("inv", "audit_resilience_memoire_duckdb_et_concurrence", draft_file=m11, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.15, max_timeout=10.0, log_file=c_log, raw_log_file=c_raw)
        assert out_log == c_log and c_log.is_file() and c_raw.is_file()
        assert "SECOND_STALE_BRIEF_CONTENT" not in p_init.read_text(encoding="utf-8")
        c_log_txt, c_raw_txt = c_log.read_text(encoding="utf-8"), c_raw.read_text(encoding="utf-8")
        assert "RESIDUAL_STALE_THINKING_LOG_TAIL" not in c_log_txt and "RESIDUAL_STALE_RAW_LOG_TAIL" not in c_raw_txt
        assert not (sim_root / "tmp/agy_logs").exists() or not list((sim_root / "tmp/agy_logs").glob("*.log"))
        assert f"LOG=data/batches/{batch_dir.name}/01__11_audit_resilience_memoire_duckdb_et_concurrence/inv_thinking.log" in c_log_txt
        assert c_log_txt.rstrip().splitlines()[-1].startswith("=== [TÉLÉMÉTRIE FIN]")
