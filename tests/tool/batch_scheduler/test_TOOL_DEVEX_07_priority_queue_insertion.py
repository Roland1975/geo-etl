# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_priority_queue_insertion.py

import os
from pathlib import Path
import subprocess
from typing import Any, List
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import LEAKED_MAKE_ENV_KEYS, _isolated_batch_env, render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler.mixin_batch_worker import _STRIP_MAKE_ENV_KEYS


class TestToolDevex07PriorityQueueInsertion(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates queue_rank 29-col schema, --head/--after priority insertion, worker drainage & Makefile guards."""

    def test_TOOL_DEVEX_07_priority_queue_insertion(self) -> None:
        sim_root = self.tmp_path / "prio_repo"
        for sub in ("docs/v1.62", "docs/prompts", "docs/missions", "data/batches"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text(
            "# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        (sim_root / "docs/missions/001_alpha.md").write_text(render_canonical_om("docs/missions/001_alpha.md", "001", mode="WRITE_COMMIT", title="Alpha"), encoding="utf-8")
        (sim_root / "docs/missions/002_beta.md").write_text(render_canonical_om("docs/missions/002_beta.md", "002", mode="READ_ONLY", title="Beta"), encoding="utf-8")
        (sim_root / "docs/missions/003_gamma.md").write_text(render_canonical_om("docs/missions/003_gamma.md", "003", mode="WRITE_COMMIT", title="Gamma"), encoding="utf-8")

        tool = BatchSchedulerTool(root_dir=sim_root)
        batches_dir = sim_root / "data/batches"
        q_pq = batches_dir / "batch_queue.parquet"
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")

        # 1. 29-col schema (queue_rank: float64, commit_sha & build_id: string, materialized: bool) & atomic re-indexing 100.0, 200.0, ...
        assert len(BATCH_QUEUE_SCHEMA) == 29 and BATCH_QUEUE_SCHEMA.field("queue_rank").type == pa.float64() and BATCH_QUEUE_SCHEMA.field("commit_sha").type == pa.string() and BATCH_QUEUE_SCHEMA.field("build_id").type == pa.string() and BATCH_QUEUE_SCHEMA.field("materialized").type == pa.bool_()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d127_0 = tool.plan_batch("001", lot_override=127, auto_start=False, materialize=True)
            d127_1 = tool.plan_batch("001", auto_start=False, spawn_depth=1, parent_batch_id=d127_0.name, materialize=True)
            d128_0 = tool.plan_batch("003", lot_override=128, auto_start=False, materialize=True)
        tool.mutate_queue_row(d127_0.name, updates={"status": "DONE"})
        q_tbl = pq.read_table(q_pq)
        assert q_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(q_tbl.schema) == 29
        rows_1 = tool.read_queue_rows()
        assert [r["batch_id"] for r in rows_1] == [d127_0.name, d127_1.name, d128_0.name]
        assert [r["queue_rank"] for r in rows_1] == [100.0, 200.0, 300.0]

        # 2. --head insertion before 1st QUEUED (child lot127.1), double --head, and --head with 0 QUEUED (tail)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d129_h1 = tool.plan_batch("002", lot_override=129, auto_start=False, head=True, materialize=True)
            d130_h2 = tool.plan_batch("001", lot_override=130, auto_start=False, head=True, materialize=True)
        rows_2 = tool.read_queue_rows()
        assert [r["batch_id"] for r in rows_2] == [d127_0.name, d130_h2.name, d129_h1.name, d127_1.name, d128_0.name]
        assert [r["queue_rank"] for r in rows_2] == [100.0, 200.0, 300.0, 400.0, 500.0]

        # 3. --after by family <lot>, exact <lotN.M>, full <batch_id> & CLI batch_main(['plan', ...])
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d131_fam = tool.plan_batch("001", lot_override=131, auto_start=False, after="127", materialize=True)
            d132_sub = tool.plan_batch("003", lot_override=132, auto_start=False, after="129.0", materialize=True)
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool), patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert batch_main(["plan", "--ids", "001", "--lot", "133", "--no-start", "--after", d128_0.name]) == 0
        rows_3 = tool.read_queue_rows()
        d133_id = next(r["batch_id"] for r in rows_3 if r["lot"] == 133)
        assert [r["batch_id"] for r in rows_3] == [
            d127_0.name, d130_h2.name, d129_h1.name, d132_sub.name, d127_1.name, d131_fam.name, d128_0.name, d133_id,
        ]
        assert [r["queue_rank"] for r in rows_3] == [float((i + 1) * 100) for i in range(8)]

        # 3b. render_batch_status(): queue_rank ASC ordering + global 1-based RANK column (default, multi-lot, range, open-ended)
        parse_tbl: Any = lambda txt: [[c.strip() for c in ln.strip("|").split("|")] for ln in txt.split("📋 [BATCH DETAIL]")[0].splitlines() if ln.startswith("| ") and not ln.startswith("| RANK ")]
        parse_det: Any = lambda txt: [ln.split("📋 [BATCH DETAIL] ", 1)[1].strip() for ln in txt.splitlines() if ln.startswith("📋 [BATCH DETAIL] ")]
        st_def = tool.render_batch_status()
        assert "| RANK | LOT" in st_def
        tbl_def = parse_tbl(st_def)
        assert [c[0] for c in tbl_def] == [str(i) for i in range(1, 9)]
        assert [c[2] for c in tbl_def] == [r["batch_id"] for r in rows_3]
        assert [r["batch_id"] for r in tool.resolve_batch_targets("128,130,127.1", rows=rows_3)] == [d128_0.name, d130_h2.name, d127_1.name]
        st_filt = tool.render_batch_status(lot_query="128,130,127.1")
        assert [(c[0], c[2]) for c in parse_tbl(st_filt)] == [("2", d130_h2.name), ("5", d127_1.name), ("7", d128_0.name)]
        assert parse_det(st_filt) == [d130_h2.name, d127_1.name, d128_0.name]
        st_rng = tool.render_batch_status(lot_query="127-130")
        assert [(c[0], c[2]) for c in parse_tbl(st_rng)] == [("1", d127_0.name), ("2", d130_h2.name), ("3", d129_h1.name), ("5", d127_1.name), ("7", d128_0.name)]
        assert parse_det(st_rng) == [d127_0.name, d130_h2.name, d129_h1.name, d127_1.name, d128_0.name]
        st_open = tool.render_batch_status(lot_query="129,")
        assert [(c[0], c[2]) for c in parse_tbl(st_open)] == [("2", d130_h2.name), ("3", d129_h1.name), ("4", d132_sub.name), ("6", d131_fam.name), ("8", d133_id)]
        assert parse_det(st_open) == [d130_h2.name, d129_h1.name, d132_sub.name, d131_fam.name, d133_id]

        # 4. Persistence across mutate_queue_row (updates & append_row), update_batch_status, delete_batch & auto-spawn of --head parent
        tool.mutate_queue_row(d130_h2.name, updates={"error_reason": "noop_note"})
        tool.update_batch_status(d132_sub.name, "ABORTED")
        tool.delete_batch(d133_id)
        d134_app = "ISO_20261130_180000_lot134.0"
        app_row = {**rows_3[0], "batch_id": d134_app, "lot": 134, "lot_minor": 0, "status": "DONE", "queue_rank": 0.0}
        tool.mutate_queue_row(d134_app, append_row=app_row)
        rep_129 = d129_h1 / "01__002_beta/final_report.md"
        rep_129.write_text(
            "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: head_child_fix\n"
            "    title: Child of head lot\n    context_source: Audit\n    objectives: [Fix]\n    target_files: [tools/batch_scheduler.py]\n"
            "    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: 'make check-q && make iso-activate stages=\"0-100\" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_ref'\n<!-- <<< [AUTO_PLAN_MANIFEST_END] -->\n",
            encoding="utf-8",
        )
        tool.update_step_state(d129_h1, "01", "DONE", exit_code=0, commit_sha="READ_ONLY")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_repo_tree"):
            sp = tool.spawn_plan_from_report(d129_h1, "01", auto_start=False)
        assert sp is not None and len(sp["child_batch_ids"]) == 1
        d129_c1 = sp["child_batch_ids"][0]
        rows_4 = tool.read_queue_rows()
        assert [r["batch_id"] for r in rows_4] == [
            d127_0.name, d130_h2.name, d129_h1.name, d129_c1, d132_sub.name, d127_1.name, d131_fam.name, d128_0.name, d134_app,
        ]

        # 5. Priority drainage via BatchWorkerMixin.run_worker_loop() with mocked Popen
        popen_mock = MagicMock(side_effect=lambda cmd, **kw: MagicMock(pid=4242, wait=MagicMock(return_value=0)))
        with patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", popen_mock), patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.run_worker_loop() == 0
        executed_ids: List[str] = [Path(c.args[0][1]).parent.name for c in popen_mock.call_args_list]
        assert executed_ids == [d130_h2.name, d129_h1.name, d129_c1, d127_1.name, d131_fam.name, d128_0.name]

        # --head with 0 QUEUED appends at tail
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d135_tail = tool.plan_batch("001", lot_override=135, auto_start=False, head=True, materialize=True)
        rows_tail = tool.read_queue_rows()
        assert rows_tail[-1]["batch_id"] == d135_tail.name and rows_tail[-1]["queue_rank"] == float(len(rows_tail) * 100)

        # 6. Backward compatibility with legacy 21/24-column Parquet -> read_queue_rows() & plan_batch(..., head=True) atomic upgrade to 29-col ZSTD
        jit5 = ("enqueued_paths", "enqueued_sha256", "materialized", "parent_report", "parent_seq")
        leg24_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in jit5])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in r.items() if k not in jit5} for r in rows_tail], schema=leg24_schema), q_pq, compression="ZSTD")
        assert all(r["materialized"] is True and r["enqueued_paths"] == "" for r in tool.read_queue_rows())
        drop21 = ("queue_rank", "commit_sha", "build_id", *jit5)
        leg21_schema = pa.schema([f for f in BATCH_QUEUE_SCHEMA if f.name not in drop21])
        leg21_rows = [{k: v for k, v in r.items() if k not in drop21} for r in rows_tail]
        pq.write_table(pa.Table.from_pylist(leg21_rows, schema=leg21_schema), q_pq, compression="ZSTD")
        compat21 = tool.read_queue_rows()
        assert [r["queue_rank"] for r in compat21] == [float((i + 1) * 100) for i in range(len(compat21))] and all(r["commit_sha"] == "" and r["materialized"] is True and r["build_id"] == f"b{i + 1}-lot{r['lot']}.{r['lot_minor']}" for i, r in enumerate(compat21))
        st_leg21 = tool.render_batch_status()
        assert "| RANK | LOT" in st_leg21
        assert [(c[0], c[2]) for c in parse_tbl(st_leg21)] == [(str(i), r["batch_id"]) for i, r in enumerate(compat21, start=1)]
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            d136_up = tool.plan_batch("001", lot_override=136, auto_start=False, head=True, materialize=True)
        up_tbl = pq.read_table(q_pq)
        assert up_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(up_tbl.schema) == 29
        assert pq.ParquetFile(q_pq).metadata.row_group(0).column(0).compression == "ZSTD"
        up_ids = [r["batch_id"] for r in tool.read_queue_rows()]
        assert up_ids.index(d136_up.name) < up_ids.index(d135_tail.name)
        r_128 = {**next(r for r in rows_tail if r["batch_id"] == d128_0.name), "queue_rank": 150.0}
        r_130 = {**next(r for r in rows_tail if r["batch_id"] == d130_h2.name), "queue_rank": 50.0}
        pq.write_table(pa.Table.from_pylist([r_128, r_130], schema=BATCH_QUEUE_SCHEMA), q_pq, compression="ZSTD")
        assert [(c[0], c[2]) for c in parse_tbl(tool.render_batch_status())] == [("1", d130_h2.name), ("2", d128_0.name)]
        # 6b. Physically disordered Parquet: read_queue_rows(), run_worker_loop() & resume_batch(bg=False) enforce queue_rank order
        dis_rows = [
            {**r_128, "status": "QUEUED", "queue_rank": 200.0},
            {**next(r for r in rows_tail if r["batch_id"] == d129_h1.name), "status": "QUEUED", "queue_rank": 100.0},
            {**next(r for r in rows_tail if r["batch_id"] == d131_fam.name), "status": "FAILED", "queue_rank": 150.0},
            {**r_130, "status": "FAILED", "queue_rank": 50.0},
        ]
        pq.write_table(pa.Table.from_pylist(dis_rows, schema=BATCH_QUEUE_SCHEMA), q_pq, compression="ZSTD")
        assert [r["batch_id"] for r in tool.read_queue_rows()] == [d130_h2.name, d129_h1.name, d131_fam.name, d128_0.name]
        p_dis = MagicMock(side_effect=lambda cmd, **kw: MagicMock(pid=4343, wait=MagicMock(return_value=0)))
        with patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", p_dis), patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.run_worker_loop() == 0
        assert [Path(c.args[0][1]).parent.name for c in p_dis.call_args_list] == [d129_h1.name, d128_0.name]
        pq.write_table(pa.Table.from_pylist(dis_rows, schema=BATCH_QUEUE_SCHEMA), q_pq, compression="ZSTD")
        with patch.object(tool, "run_worker_loop", return_value=0) as mock_wl:
            assert tool.resume_batch(bg=False) == 0
        assert mock_wl.call_args.kwargs["start_batch_id"] == d131_fam.name
        tool.write_queue_parquet_atomic(rows_tail)

        # 7. Fail-Fast [TOOL-DEVEX-07] rejections with strict zero-orphan-directory guarantee
        dirs_before = sorted(p.name for p in batches_dir.iterdir() if p.is_dir())
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*mutually exclusive"):
                tool.plan_batch("001", auto_start=False, head=True, after="127")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*matched 0"):
                tool.plan_batch("001", auto_start=False, after="999")
            ambig = tool.read_queue_rows() + [{**rows_tail[0], "batch_id": "ISO_20261130_235959_lot127.0", "lot": 127, "lot_minor": 0, "queue_rank": 0.0}]
            tool.write_queue_parquet_atomic(ambig)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*Ambiguous"):
                tool.plan_batch("001", auto_start=False, after="127.0")
        assert sorted(p.name for p in batches_dir.iterdir() if p.is_dir()) == dirs_before

        # 8. Makefile dry-run (head=1, after=127.7), env non-leak & _STRIP_MAKE_ENV_KEYS / LEAKED_MAKE_ENV_KEYS
        assert {"head", "after"}.issubset(_STRIP_MAKE_ENV_KEYS) and {"head", "after"}.issubset(set(LEAKED_MAKE_ENV_KEYS))
        repo_root = Path(__file__).resolve().parents[3]
        iso_env = _isolated_batch_env(sim_root)
        r_head = subprocess.run(["make", "-n", "batch-plan", "ids=001", "head=1"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        r_after = subprocess.run(["make", "-n", "batch-plan", "ids=001", "after=127.7"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert "--head" in r_head.stdout and "--after" not in r_head.stdout
        assert '--after "127.7"' in r_after.stdout and "--head" not in r_after.stdout
        with patch.dict(os.environ, {"head": "1", "after": "127.7"}, clear=False):
            clean_env = _isolated_batch_env(sim_root)
            assert "head" not in clean_env and "after" not in clean_env
            poll_env = _isolated_batch_env(sim_root)
            poll_env.update({"head": "1", "after": "127.7"})
            r_clean = subprocess.run(["make", "-n", "batch-plan", "ids=001"], cwd=str(repo_root), env=poll_env, capture_output=True, text=True, check=True)
            assert "--head" not in r_clean.stdout and "--after" not in r_clean.stdout
