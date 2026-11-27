# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_hierarchical_lots_and_migration.py

import os, subprocess
from pathlib import Path
from unittest.mock import patch
import pyarrow as pa, pyarrow.parquet as pq, pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL, BatchSchedulerTool, main as batch_main


class TestToolDevex07HierarchicalLotsAndMigration(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates <major>.<minor> parsing, 21-col schema, 1-to-N selectors, LOT_CONTEXT.md & .0 migration."""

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

        # 3. BATCH_QUEUE_SCHEMA 21 cols, backward compat 14/16/19 cols & Depth-First (lot, lot_minor) sort
        assert len(BATCH_QUEUE_SCHEMA) == 21
        assert BATCH_QUEUE_SCHEMA.field("lot_minor").type == pa.int32()
        assert BATCH_QUEUE_SCHEMA.field("parent_lot").type == pa.int32()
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
        # Restore full queue & verify 19-col backward compat inference for lot_minor & parent_lot
        tool.write_queue_parquet_atomic(rows_df)
        leg19_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in ("lot_minor", "parent_lot")])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in r.items() if k not in ("lot_minor", "parent_lot")} for r in tool.read_queue_rows()], schema=leg19_schema), q_pq, compression="ZSTD")
        by_id19 = {r["batch_id"]: r for r in tool.read_queue_rows()}
        assert by_id19[b94_2]["lot_minor"] == 2 and by_id19[b94_2]["parent_lot"] == 94 and by_id19[b90]["parent_lot"] == 89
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
        ctx_p = tool.write_lot_context_md(ctx_dir, {"batch_id": b94_1, "lot": 94, "lot_minor": 1, "batch_path": f"data/batches/{b94_1}", "spawn_depth": 1, "parent_batch_id": b94_0, "parent_lot": 94, "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "created_at": "2026-11-27 11:05:00", "missions": [{"seq": "01", "source_id": "147", "slug": "hier_core", "step_dir": "01__147_hier_core", "source_file": "docs/missions/147_hier_core.md"}]}, parent_report_rel=f"data/batches/{b94_0}/01__145_audit/final_report.md")
        ctx_txt = ctx_p.read_text(encoding="utf-8")
        assert ctx_txt.splitlines()[0] == f"<!-- data/batches/{b94_1}/LOT_CONTEXT.md -->"
        assert f"# Lot Context — lot94.1 ({b94_1})" in ctx_txt and f"data/batches/{b94_0}/01__145_audit/final_report.md" in ctx_txt
        assert "| 01 | 147 | hier_core | 01__147_hier_core | docs/missions/147_hier_core.md |" in ctx_txt and not list(ctx_dir.glob("LOT_CONTEXT.md.tmp.*"))

        # 6. migrate_lots_to_point_zero() + CLI migrate-lots (collision Fail-Fast, dry-run, active skip, idempotence, finalize)
        mig_root = self.tmp_path / "mig_repo"
        m_bdir = mig_root / "data/batches"
        m_arch = m_bdir / "_archive"
        m_arch.mkdir(parents=True, exist_ok=True)
        m_tool = BatchSchedulerTool(root_dir=mig_root)
        l94, l97, l11, l98, l1 = "ISO_20261127_100000_lot94", "ISO_20261127_110000_lot97", "ISO_20261125_080000_lot11", "ISO_20261127_120000_lot98", "ISO_20261120_080000_lot1"
        for root_p, bid, p_bid, depth in ((m_bdir, l94, "", 0), (m_bdir, l97, l94, 1), (m_arch, l11, "", 0), (m_bdir, l98, "", 0)):
            d = root_p / bid
            step_d = d / "01__147_step"
            step_d.mkdir(parents=True, exist_ok=True)
            bp = f"data/batches/_archive/{bid}" if root_p == m_arch else f"data/batches/{bid}"
            (d / "batch_plan.yaml").write_text(yaml.safe_dump({"batch_id": bid, "lot": int(bid.split("_lot")[1]), "batch_path": bp, "spawn_depth": depth, "parent_batch_id": p_bid, "missions": [{"seq": "01", "prompt_file": f"{bp}/01__147_step/prompt_initio.txt", "report_file": f"{bp}/01__147_step/final_report.md"}]}, sort_keys=False), encoding="utf-8")
            m_tool.write_state_parquet_atomic(d, [{"seq": "01", "source_id": "147", "slug": "step", "status": "DONE", "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "started_at": "", "ended_at": "", "duration_s": 1.0, "commit_sha": "abc", "exit_code": 0, "batch_path": bp, "launch_command": ""}])
            sh_p = d / "run_batch.sh"
            sh_p.write_text(f"#!/usr/bin/env bash\nBATCH_ID=\"{bid}\"\nBATCH_DIR=\"{bp}\"\n", encoding="utf-8")
            os.chmod(sh_p, 0o755)
            (d / "batch_master.log").write_text("KEEP_MASTER\n", encoding="utf-8")
            (step_d / "inv_thinking.log").write_text("KEEP_INV\n", encoding="utf-8")
            (step_d / "run_raw.log.gz").write_bytes(b"KEEP_GZ")
            (step_d / "final_report.md").write_text("KEEP_REP\n", encoding="utf-8")
        (m_bdir / l98 / "batch.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        leg19_rows = [
            {**base, "batch_id": l1, "lot": 1, "status": "ARCHIVED", "queued_at": "2026-11-20 08:00:00", "batch_path": f"data/batches/_archive/{l1}", "spawn_depth": 0, "parent_batch_id": ""},
            {**base, "batch_id": l11, "lot": 11, "status": "ARCHIVED", "queued_at": "2026-11-25 08:00:00", "batch_path": f"data/batches/_archive/{l11}", "spawn_depth": 0, "parent_batch_id": ""},
            {**base, "batch_id": l94, "lot": 94, "status": "DONE", "queued_at": "2026-11-27 10:00:00", "batch_path": f"data/batches/{l94}", "spawn_depth": 0, "parent_batch_id": ""},
            {**base, "batch_id": l97, "lot": 97, "status": "DONE", "queued_at": "2026-11-27 11:00:00", "batch_path": f"data/batches/{l97}", "spawn_depth": 1, "parent_batch_id": l94},
            {**base, "batch_id": l98, "lot": 98, "status": "RUNNING", "pid": os.getpid(), "queued_at": "2026-11-27 12:00:00", "batch_path": f"data/batches/{l98}", "spawn_depth": 0, "parent_batch_id": ""},
        ]
        pq.write_table(pa.Table.from_pylist(leg19_rows, schema=leg19_schema), m_bdir / "batch_queue.parquet", compression="ZSTD")
        # Collision Fail-Fast check (zero partial mutation)
        (m_bdir / f"{l94}.0").mkdir()
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*already exists"):
            m_tool.migrate_lots_to_point_zero(dry_run=False, skip_active_lot=True)
        assert (m_bdir / l94).is_dir() and (m_bdir / l97).is_dir() and (m_arch / l11).is_dir()
        (m_bdir / f"{l94}.0").rmdir()
        # Dry-run check (zero mutation)
        dry_res = m_tool.migrate_lots_to_point_zero(dry_run=True, skip_active_lot=True)
        assert dry_res["dry_run"] is True and dry_res["dirs_renamed"] == 3 and dry_res["queue_rows_updated"] == 4 and dry_res["skipped_active_lots"] == [l98]
        assert (m_bdir / l94).is_dir() and not (m_bdir / f"{l94}.0").exists()
        # Real migration (skip_active_lot=True)
        mig_res = m_tool.migrate_lots_to_point_zero(dry_run=False, skip_active_lot=True)
        assert mig_res["dirs_renamed"] == 3 and mig_res["plans_updated"] == 3 and mig_res["state_parquets_updated"] == 3 and mig_res["scripts_updated"] == 3 and mig_res["queue_rows_updated"] == 4 and mig_res["skipped_active_lots"] == [l98]
        assert (m_bdir / f"{l94}.0").is_dir() and (m_bdir / f"{l97}.0").is_dir() and (m_arch / f"{l11}.0").is_dir() and (m_bdir / l98).is_dir()
        pl97 = yaml.safe_load((m_bdir / f"{l97}.0/batch_plan.yaml").read_text(encoding="utf-8"))
        assert pl97["batch_id"] == f"{l97}.0" and pl97["lot_minor"] == 0 and pl97["parent_batch_id"] == f"{l94}.0" and pl97["parent_lot"] == 94 and f"{l97}.0/01__147_step/final_report.md" in pl97["missions"][0]["report_file"]
        assert pq.read_table(m_bdir / f"{l97}.0/batch_state.parquet").to_pylist()[0]["batch_path"] == f"data/batches/{l97}.0"
        sh97 = m_bdir / f"{l97}.0/run_batch.sh"
        assert f'BATCH_ID="{l97}.0"' in sh97.read_text(encoding="utf-8") and (os.stat(sh97).st_mode & 0o111) != 0
        assert (m_bdir / f"{l94}.0/batch_master.log").read_text(encoding="utf-8") == "KEEP_MASTER\n"
        assert (m_bdir / f"{l94}.0/01__147_step/inv_thinking.log").read_text(encoding="utf-8") == "KEEP_INV\n"
        assert (m_bdir / f"{l94}.0/01__147_step/run_raw.log.gz").read_bytes() == b"KEEP_GZ"
        assert (m_bdir / f"{l94}.0/01__147_step/final_report.md").read_text(encoding="utf-8") == "KEEP_REP\n"
        q_mig = pq.read_table(m_bdir / "batch_queue.parquet")
        assert q_mig.schema.equals(BATCH_QUEUE_SCHEMA) and len(q_mig.schema) == 21
        q_map = {r["batch_id"]: r for r in q_mig.to_pylist()}
        assert f"{l1}.0" in q_map and q_map[f"{l97}.0"]["parent_batch_id"] == f"{l94}.0" and q_map[f"{l97}.0"]["parent_lot"] == 94 and l98 in q_map
        # 2nd pass strictly idempotent
        idem_res = m_tool.migrate_lots_to_point_zero(dry_run=False, skip_active_lot=True)
        assert idem_res["dirs_renamed"] == 0 and idem_res["plans_updated"] == 0 and idem_res["queue_rows_updated"] == 0 and idem_res["skipped_active_lots"] == [l98]
        # Finalize active lot 98 -> CLI migrate-lots migrates _lot98 -> _lot98.0
        (m_bdir / l98 / "batch.pid").unlink()
        m_tool.mutate_queue_row(l98, updates={"status": "DONE", "pid": 0})
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=m_tool):
            assert batch_main(["migrate-lots", "--dry-run"]) == 0 and (m_bdir / l98).is_dir()
            assert batch_main(["migrate-lots"]) == 0
        assert (m_bdir / f"{l98}.0").is_dir() and f"{l98}.0" in {r["batch_id"] for r in m_tool.read_queue_rows()}

        # 7. E2E LOT_CONTEXT.md via plan_batch() & spawn_plan_from_report(), meta_prompt/prompts contract & Makefile batch-migrate-lots
        e2e_root = self.tmp_path / "e2e_ctx"
        for sub in ("docs/missions", "docs/prompts", "docs/v1.62"): (e2e_root / sub).mkdir(parents=True, exist_ok=True)
        (e2e_root / "docs/missions/090_ro_audit.md").write_text("# docs/missions/090_ro_audit.md\n# Mission 090 [READ_ONLY] — Audit\n<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n", encoding="utf-8")
        for fn in ("docs/prompts/inv.txt", "docs/prompts/run.txt", "meta_prompt.yaml"): (e2e_root / fn).write_text("ok\n", encoding="utf-8")
        (e2e_root / "docs/v1.62/prompt_initio.txt").write_text("# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        e2e_tool = BatchSchedulerTool(root_dir=e2e_root)
        with patch.object(e2e_tool, "_check_git_clean"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_repo_tree"):
            root_bdir = e2e_tool.plan_batch("90", auto_start=False)
            assert (root_bdir / "LOT_CONTEXT.md").is_file() and "**parent_report**: `none`" in (root_bdir / "LOT_CONTEXT.md").read_text(encoding="utf-8")
            rep_p = root_bdir / "01__090_ro_audit/final_report.md"
            rep_p.write_text("<!-- >>> [AUTO_PLAN_MANIFEST_START] -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: child_fix\n    title: Child fix\n    context_source: Audit\n    objectives: [Fix]\n    target_files: [tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n<!-- <<< [AUTO_PLAN_MANIFEST_END] -->\n", encoding="utf-8")
            sp = e2e_tool.spawn_plan_from_report(root_bdir, "01", auto_start=False)
        assert sp is not None and sp["child_batch_ids"]
        child_dir = Path(sp["child_batch_dirs"][0]); exp_rep = f"data/batches/{root_bdir.name}/01__090_ro_audit/final_report.md"
        assert exp_rep in (child_dir / "LOT_CONTEXT.md").read_text(encoding="utf-8") and yaml.safe_load((child_dir / "batch_plan.yaml").read_text(encoding="utf-8"))["parent_report"] == exp_rep
        repo_root = Path(__file__).resolve().parents[3]; meta_lines = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8").splitlines()
        meta_cfg = yaml.safe_load("\n".join(meta_lines))
        assert len(meta_lines) <= 240 and "LOT_CONTEXT.md" in meta_cfg["batch_capsule_anatomy"]["context_discovery_file"] and "make batch-migrate-lots" in meta_cfg["batch_capsule_anatomy"]["migration_cmd"]
        assert "LOT_CONTEXT.md" in (repo_root / "docs/prompts/inv.txt").read_text(encoding="utf-8") and "LOT_CONTEXT.md" in (repo_root / "docs/prompts/run.txt").read_text(encoding="utf-8")
        iso_env = _isolated_batch_env(e2e_root)
        r_plain = subprocess.run(["make", "-n", "batch-migrate-lots"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        r_dry1 = subprocess.run(["make", "-n", "batch-migrate-lots", "dry_run=1"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        r_dry0 = subprocess.run(["make", "-n", "batch-migrate-lots", "dry_run=0"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        r_help = subprocess.run(["make", "help"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        assert "tools/batch_scheduler.py migrate-lots" in r_plain and "--dry-run" not in r_plain and "--dry-run" in r_dry1 and "--dry-run" not in r_dry0 and "make batch-migrate-lots" in r_help
