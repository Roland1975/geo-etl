# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_hierarchical_lots_and_migration.py

import os, subprocess, sys
from pathlib import Path
from unittest.mock import patch
import pyarrow as pa, pyarrow.parquet as pq, pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.agy_run import build_consolidated_prompt, detect_latest_version, prepare_isolated_prompt_initio, run_pty_session
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL, BatchSchedulerTool, main as batch_main


class TestToolDevex07HierarchicalLotsAndMigration(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates <major>.<minor> parsing, 29-col schema, 1-to-N selectors, LOT_CONTEXT.md, docs/ssot/ dual-read & {BUILD_ID}."""

    def test_TOOL_DEVEX_07_hierarchical_lots_and_migration(self) -> None:
        sim_root = self.tmp_path / "hier_repo"
        batches_dir = sim_root / "data/batches"
        arch_dir = batches_dir / "_archive"
        arch_dir.mkdir(parents=True, exist_ok=True)
        tool = BatchSchedulerTool(root_dir=sim_root)

        # 1. parse_lot_from_name() across legacy, .0, .minor, multi-DAG, full paths & invalid inputs
        assert tool.parse_lot_from_name("ISO_20261127_100000_lot98") == (98, 0)
        assert tool.parse_lot_from_name("ISO_20261127_100000_lot100.0") == (100, 0)
        assert tool.parse_lot_from_name("ISO_20261127_100000_lot100.2") == (100, 2)
        assert tool.parse_lot_from_name("INFRA_20261127_100000_lot5.1") == (5, 1)
        assert tool.parse_lot_from_name("data/batches/_archive/ISO_20261127_100000_lot12.3/") == (12, 3)
        assert tool.parse_lot_from_name("") is None
        assert tool.parse_lot_from_name("ISO_20261127_100000_nolot") is None
        assert tool.parse_lot_from_name("ISO_20261127_100000_lot94.") is None

        # 2. detect_next_lot_number() dual-read & detect_next_lot_minor() (+ Fail-Fast major <= 0)
        (batches_dir / "ISO_20261127_090000_lot98").mkdir()
        (batches_dir / "ISO_20261127_100000_lot100.0").mkdir()
        (batches_dir / "ISO_20261127_100500_lot100.2").mkdir()
        (arch_dir / "ISO_20261127_101000_lot101.1").mkdir()
        assert tool.detect_next_lot_number() == 102
        assert tool.detect_next_lot_minor(98) == 1
        assert tool.detect_next_lot_minor(100) == 3
        assert tool.detect_next_lot_minor(101) == 2
        assert tool.detect_next_lot_minor(100, q_rows=[{"batch_id": "ISO_20261127_100900_lot100.4", "lot": 100, "lot_minor": 4}]) == 5
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
            tool.detect_next_lot_minor(0)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
            tool.detect_next_lot_minor(-3)

        # 3. BATCH_QUEUE_SCHEMA 29 cols, backward compat 14/16/19/21/22/24 cols & Depth-First (lot, lot_minor) sort
        assert len(BATCH_QUEUE_SCHEMA) == 29
        assert BATCH_QUEUE_SCHEMA.field("lot_minor").type == pa.int32() and BATCH_QUEUE_SCHEMA.field("parent_lot").type == pa.int32()
        assert BATCH_QUEUE_SCHEMA.field("queue_rank").type == pa.float64() and BATCH_QUEUE_SCHEMA.field("commit_sha").type == pa.string() and BATCH_QUEUE_SCHEMA.field("build_id").type == pa.string()
        assert BATCH_QUEUE_SCHEMA.field("enqueued_paths").type == pa.string() and BATCH_QUEUE_SCHEMA.field("enqueued_sha256").type == pa.string() and BATCH_QUEUE_SCHEMA.field("materialized").type == pa.bool_() and BATCH_QUEUE_SCHEMA.field("parent_report").type == pa.string() and BATCH_QUEUE_SCHEMA.field("parent_seq").type == pa.string()
        base = {
            "status": "DONE", "missions_count": 1, "mission_ids": "147", "inv_model": DEFAULT_AGY_INV_MODEL,
            "run_model": DEFAULT_AGY_RUN_MODEL, "started_at": "", "ended_at": "", "duration_s": 10.0,
            "pid": 0, "exit_code": 0, "error_reason": "", "launch_command": "", "fail_fast_lot": True,
        }
        b89 = "ISO_20261126_080000_lot89.0"
        b90 = "ISO_20261126_090000_lot90.0"
        b91 = "ISO_20261126_100000_lot91.0"
        b94_0 = "ISO_20261127_110000_lot94.0"
        b94_1 = "ISO_20261127_110500_lot94.1"
        b94_2 = "ISO_20261127_111000_lot94.2"
        b95_0 = "ISO_20261127_111500_lot95.0"
        rows_df = [
            {**base, "batch_id": b95_0, "lot": 95, "lot_minor": 0, "queued_at": "2026-11-27 11:15:00", "spawn_depth": 0, "parent_batch_id": "", "parent_lot": 0},
            {**base, "batch_id": b94_2, "lot": 94, "lot_minor": 2, "queued_at": "2026-11-27 11:10:00", "spawn_depth": 1, "parent_batch_id": b94_0, "parent_lot": 94},
            {**base, "batch_id": b90, "lot": 90, "lot_minor": 0, "queued_at": "2026-11-26 09:00:00", "spawn_depth": 1, "parent_batch_id": b89, "parent_lot": 89},
            {**base, "batch_id": b91, "lot": 91, "lot_minor": 0, "queued_at": "2026-11-26 10:00:00", "spawn_depth": 0, "parent_batch_id": "", "parent_lot": 0},
            {**base, "batch_id": b89, "lot": 89, "lot_minor": 0, "queued_at": "2026-11-26 08:00:00", "spawn_depth": 0, "parent_batch_id": "", "parent_lot": 0},
            {**base, "batch_id": b94_0, "lot": 94, "lot_minor": 0, "queued_at": "2026-11-27 11:00:00", "spawn_depth": 0, "parent_batch_id": "", "parent_lot": 0},
            {**base, "batch_id": b94_1, "lot": 94, "lot_minor": 1, "queued_at": "2026-11-27 11:05:00", "spawn_depth": 1, "parent_batch_id": b94_0, "parent_lot": 94},
        ]
        q_pq = tool.write_queue_parquet_atomic(rows_df)
        assert [r["batch_id"] for r in tool.read_queue_rows()] == [b89, b90, b91, b94_0, b94_1, b94_2, b95_0]
        # Orphan resilience when parent 94.0 is removed
        tool.write_queue_parquet_atomic([r for r in rows_df if r["batch_id"] != b94_0])
        assert [r["batch_id"] for r in tool.read_queue_rows()] == [b89, b90, b91, b94_1, b94_2, b95_0]
        # Restore full queue & verify 19/22/24-col backward compat inference for lot_minor, parent_lot, commit_sha, build_id & JIT fields
        tool.write_queue_parquet_atomic(rows_df)
        jit5 = ("enqueued_paths", "enqueued_sha256", "materialized", "parent_report", "parent_seq")
        drop19 = ("lot_minor", "parent_lot", "queue_rank", "commit_sha", "build_id", *jit5)
        leg19_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in drop19])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in r.items() if k not in drop19} for r in tool.read_queue_rows()], schema=leg19_schema), q_pq, compression="ZSTD")
        by_id19 = {r["batch_id"]: r for r in tool.read_queue_rows()}
        assert by_id19[b94_2]["lot_minor"] == 2 and by_id19[b94_2]["parent_lot"] == 94 and by_id19[b90]["parent_lot"] == 89 and by_id19[b94_2]["queue_rank"] > 0.0 and by_id19[b94_2]["commit_sha"] == "" and by_id19[b94_2]["build_id"] == "b6-lot94.2" and by_id19[b94_2]["materialized"] is True
        drop22 = ("commit_sha", "build_id", *jit5)
        leg22_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in drop22])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in r.items() if k not in drop22} for r in tool.read_queue_rows()], schema=leg22_schema), q_pq, compression="ZSTD")
        by_id22 = {r["batch_id"]: r for r in tool.read_queue_rows()}
        assert by_id22[b94_2]["commit_sha"] == "" and by_id22[b94_2]["build_id"] == "b6-lot94.2" and by_id22[b94_2]["materialized"] is True
        leg24_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in jit5])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in r.items() if k not in jit5} for r in tool.read_queue_rows()], schema=leg24_schema), q_pq, compression="ZSTD")
        by_id24 = {r["batch_id"]: r for r in tool.read_queue_rows()}
        assert by_id24[b94_2]["materialized"] is True and by_id24[b94_2]["enqueued_paths"] == "" and by_id24[b94_2]["enqueued_sha256"] == "" and by_id24[b94_2]["parent_report"] == "" and by_id24[b94_2]["parent_seq"] == ""
        tool.write_queue_parquet_atomic(rows_df)

        # 4. 1-to-N grammar resolve_batch_targets() + Fail-Fast rejects + Ambiguous guard on duplicate (lot, lot_minor)
        assert [r["batch_id"] for r in tool.resolve_batch_targets(b94_1)] == [b94_1]
        for fam_tok in ("94", "lot94", "_lot94", "l94", "ot94"):
            assert [r["batch_id"] for r in tool.resolve_batch_targets(fam_tok)] == [b94_0, b94_1, b94_2]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("94.0")] == [b94_0]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("lot94.1")] == [b94_1]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("_lot94.2")] == [b94_2]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("94-95")] == [b94_0, b94_1, b94_2, b95_0]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("94.1-94.2")] == [b94_1, b94_2]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("94.1-95.0")] == [b94_1, b94_2, b95_0]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("94,")] == [b94_0, b94_1, b94_2, b95_0]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("94.1,")] == [b94_1, b94_2, b95_0]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("lot94.1,")] == [b94_1, b94_2, b95_0]
        for bad_tok in ("94.3-94.1", "94.,", "0,", "0.1,", "94.99"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                tool.resolve_batch_targets(bad_tok)
        dup_rows = tool.read_queue_rows() + [{**base, "batch_id": "ISO_20261127_119999_lot94.1", "lot": 94, "lot_minor": 1, "queued_at": "2026-11-27 11:59:00", "spawn_depth": 1, "parent_batch_id": b94_0, "parent_lot": 94}]
        for amb_tok in ("94", "94.1"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Ambiguous"):
                tool.resolve_batch_targets(amb_tok, rows=dup_rows)

        # 5. write_lot_context_md() atomic output & contract
        ctx_dir = sim_root / "data/batches" / b94_1; ctx_dir.mkdir(parents=True, exist_ok=True)
        ctx_p = tool.write_lot_context_md(ctx_dir, {"batch_id": b94_1, "build_id": "b5-lot94.1", "lot": 94, "lot_minor": 1, "batch_path": f"data/batches/{b94_1}", "spawn_depth": 1, "parent_batch_id": b94_0, "parent_lot": 94, "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "created_at": "2026-11-27 11:05:00", "missions": [{"seq": "01", "source_id": "147", "slug": "hier_core", "step_dir": "01__147_hier_core", "source_file": "docs/missions/147_hier_core.md"}]}, parent_report_rel=f"data/batches/{b94_0}/01__145_audit/final_report.md")
        ctx_txt = ctx_p.read_text(encoding="utf-8")
        assert ctx_txt.splitlines()[0] == f"<!-- data/batches/{b94_1}/LOT_CONTEXT.md -->"
        assert f"# Lot Context — lot94.1 ({b94_1})" in ctx_txt and "**build_id**: `b5-lot94.1`" in ctx_txt and f"data/batches/{b94_0}/01__145_audit/final_report.md" in ctx_txt
        assert "| 01 | 147 | hier_core | 01__147_hier_core | docs/missions/147_hier_core.md |" in ctx_txt and not list(ctx_dir.glob("LOT_CONTEXT.md.tmp.*"))

        # 6. E2E LOT_CONTEXT.md via plan_batch() & spawn_plan_from_report(), meta_prompt/prompts contract & removal of batch-migrate-lots
        e2e_root = self.tmp_path / "e2e_ctx"
        for sub in ("docs/missions", "docs/prompts", "docs/v1.62"): (e2e_root / sub).mkdir(parents=True, exist_ok=True)
        (e2e_root / "docs/missions/090_ro_audit.md").write_text("# docs/missions/090_ro_audit.md\n# Mission 090 [READ_ONLY] — Audit\n<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n", encoding="utf-8")
        for fn in ("docs/prompts/inv.txt", "docs/prompts/run.txt", "meta_prompt.yaml"): (e2e_root / fn).write_text("ok\n", encoding="utf-8")
        (e2e_root / "docs/v1.62/prompt_initio.txt").write_text("# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        e2e_tool = BatchSchedulerTool(root_dir=e2e_root)
        with patch.object(e2e_tool, "_check_git_clean"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_repo_tree"):
            root_bdir = e2e_tool.plan_batch("90", auto_start=False, materialize=True)
            assert (root_bdir / "LOT_CONTEXT.md").is_file() and "**parent_report**: `none`" in (root_bdir / "LOT_CONTEXT.md").read_text(encoding="utf-8") and "**build_id**: `b1-lot1.0`" in (root_bdir / "LOT_CONTEXT.md").read_text(encoding="utf-8")
            assert yaml.safe_load((root_bdir / "batch_plan.yaml").read_text(encoding="utf-8"))["build_id"] == "b1-lot1.0"
            rep_p = root_bdir / "01__090_ro_audit/final_report.md"
            rep_p.write_text("<!-- >>> [AUTO_PLAN_MANIFEST_START] -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: child_fix\n    title: Child fix\n    context_source: Audit\n    objectives: [Fix]\n    target_files: [tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: 'make check-q && make iso-activate stages=\"0-100\" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_ref'\n<!-- <<< [AUTO_PLAN_MANIFEST_END] -->\n", encoding="utf-8")
            sp = e2e_tool.spawn_plan_from_report(root_bdir, "01", auto_start=False)
        assert sp is not None and sp["child_batch_ids"]
        child_dir = Path(sp["child_batch_dirs"][0]); e2e_tool.materialize_batch(child_dir.name); exp_rep = f"data/batches/{root_bdir.name}/01__090_ro_audit/final_report.md"
        child_ctx_txt = (child_dir / "LOT_CONTEXT.md").read_text(encoding="utf-8")
        child_plan = yaml.safe_load((child_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert exp_rep in child_ctx_txt and "**build_id**: `b2-lot1.1`" in child_ctx_txt and child_plan["parent_report"] == exp_rep and child_plan["build_id"] == "b2-lot1.1"
        repo_root = Path(__file__).resolve().parents[3]; meta_lines = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8").splitlines()
        meta_cfg = yaml.safe_load("\n".join(meta_lines))
        assert len(meta_lines) <= 240 and "LOT_CONTEXT.md" in meta_cfg["batch_capsule_anatomy"]["context_discovery_file"] and "migration_cmd" not in meta_cfg["batch_capsule_anatomy"]
        assert "LOT_CONTEXT.md" in (repo_root / "docs/prompts/inv.txt").read_text(encoding="utf-8") and "LOT_CONTEXT.md" in (repo_root / "docs/prompts/run.txt").read_text(encoding="utf-8")
        assert not hasattr(tool, "migrate_lots_to_point_zero")
        with pytest.raises(SystemExit) as exc_mig:
            batch_main(["migrate-lots"])
        assert exc_mig.value.code != 0
        iso_env = _isolated_batch_env(e2e_root)
        assert "batch-migrate-lots" not in (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8")
        r_dead = subprocess.run(["make", "-n", "batch-migrate-lots"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True)
        r_help = subprocess.run(["make", "help"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        assert r_dead.returncode != 0 and "batch-migrate-lots" not in r_help

        # 7. Dual-read docs/ssot/ (without docs/v*) + {BUILD_ID} substitution & immutable guard
        ssot_root = self.tmp_path / "ssot_only_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches"): (ssot_root / sub).mkdir(parents=True, exist_ok=True)
        (ssot_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\nSSOT_MARKER\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (ssot_root / "docs/prompts/inv.txt").write_text("INV VER={VERSION} BID={BUILD_ID} PF={PROMPT_FILE} {DRAFT_CONTENT}", encoding="utf-8")
        (ssot_root / "docs/prompts/run.txt").write_text("RUN VER={VERSION} BID={BUILD_ID} PF={PROMPT_FILE}", encoding="utf-8")
        (ssot_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        (ssot_root / "docs/missions/091_ssot_check.md").write_text("# docs/missions/091_ssot_check.md\n# Mission 091 [WRITE_COMMIT]\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n", encoding="utf-8")
        assert detect_latest_version(ssot_root / "docs") == "ssot"
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            prepare_isolated_prompt_initio(ssot_root / "docs/ssot/prompt_initio.txt", ssot_root / "docs/ssot/prompt_initio.txt")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            build_consolidated_prompt("run", "ssot", "ssot_check", "log.txt", prompts_dir=ssot_root / "docs/prompts", prompt_file_rel="docs/ssot/prompt_initio.txt")
        ssot_tool = BatchSchedulerTool(root_dir=ssot_root)
        with patch.object(ssot_tool, "_check_git_clean"):
            ssot_bdir = ssot_tool.plan_batch("091", auto_start=False, materialize=True)
        step_dir = ssot_bdir / "01__091_ssot_check"
        assert "SSOT_MARKER" in (step_dir / "prompt_initio.txt").read_text(encoding="utf-8")
        p_rel = (step_dir / "prompt_initio.txt").relative_to(ssot_root).as_posix()
        clean_env = {k: v for k, v in os.environ.items() if k != "GEO_ETL_BUILD_ID"}
        with patch.dict(os.environ, clean_env, clear=True):
            assert "BID=b1-lot1.0" in build_consolidated_prompt("run", "ssot", "ssot_check", "l.log", prompts_dir=ssot_root / "docs/prompts", prompt_file_rel=p_rel)
            assert "BID=b99-lot42.1" in build_consolidated_prompt("run", "ssot", "ssot_check", "l.log", prompts_dir=ssot_root / "docs/prompts", prompt_file_rel=p_rel, build_id="b99-lot42.1")
            mock_cli = "import sys\nsys.stdout.write('>\\n? for shortcuts'); sys.stdout.flush()\nbuf=''\nwhile True:\n ch=sys.stdin.read(1)\n if not ch: break\n if ch=='\\x1b': sys.stdout.write('\\n? for shortcuts'); sys.stdout.flush(); continue\n buf+=ch\n if ch in ('\\r','\\n'):\n  ln,buf=buf.strip(),''\n  if '/usage' in ln: sys.stdout.write('Models & Quota\\nQuota: 99%\\nesc Close'); sys.stdout.flush()\n  elif '/exit' in ln: break\n  elif ln: sys.stdout.write('○ Thought for 1s\\n[TÉLÉMÉTRIE FIN]\\n? for shortcuts'); sys.stdout.flush()\n"
            inv_log = run_pty_session("inv", "ssot_check", draft_file=step_dir / "draft.md", root_dir=ssot_root, agy_cmd=[sys.executable, "-u", "-c", mock_cli], idle_timeout=0.06, max_timeout=10.0, prompt_file=step_dir / "prompt_initio.txt", log_file=step_dir / "inv_thinking.log", raw_log_file=step_dir / "inv_raw.log")
            assert "VER=ssot BID=b1-lot1.0" in inv_log.read_text(encoding="utf-8")
