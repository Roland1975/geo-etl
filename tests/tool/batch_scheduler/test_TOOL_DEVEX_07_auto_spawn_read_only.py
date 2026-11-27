# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_auto_spawn_read_only.py

from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch
import pyarrow.parquet as pq
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchSchedulerTool
from tools.batch_spawn_plan import BatchSpawnPlanTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, MAX_NON_DOC_TARGET_FILES, MAX_SPAWN_DEPTH


class TestToolDevex07AutoSpawnReadOnly(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates READ_ONLY -> WRITE_COMMIT auto-spawn (max_spawn_depth=1) & CLI entrypoint."""

    def test_TOOL_DEVEX_07_auto_spawn_read_only_chaining_and_guards(self) -> None:
        sim_root = self.tmp_path / "auto_spawn_repo"
        for sub in ("docs/v1.62", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text(
            "# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        (sim_root / "docs/missions/007_audit_ro.md").write_text(
            "# docs/missions/007_audit_ro.md\n# Mission 007 [READ_ONLY]\n<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN -->\n",
            encoding="utf-8",
        )
        (sim_root / "docs/missions/008_write_parent.md").write_text(
            "# docs/missions/008_write_parent.md\n# Mission 008 [WRITE_COMMIT]\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED -->\n",
            encoding="utf-8",
        )
        run_ref = sim_root / "data/runs/ISO_20261126T235320_2026-10-21.0_brussels_brussels"
        run_ref.mkdir(parents=True, exist_ok=True)

        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            parent_dir = tool.plan_batch("007", lot_override=10, runs_str=run_ref.name, auto_start=False)
            wc_dir = tool.plan_batch("008", lot_override=11, auto_start=False)
        assert parent_dir.name.endswith("_lot10.0") and wc_dir.name.endswith("_lot11.0")
        tool.update_step_state(parent_dir, "01", "DONE", exit_code=0, commit_sha="READ_ONLY")
        tool.update_step_state(wc_dir, "01", "DONE", exit_code=0, commit_sha="abc1234")

        parent_step = parent_dir / "01__007_audit_ro"
        parent_rep = parent_step / "final_report.md"

        # 1. No-op when report is missing or lacks AUTO_PLAN_MANIFEST_START
        assert tool.spawn_plan_from_report(parent_dir, "01", auto_start=False) is None
        parent_rep.write_text("<!-- final_report.md -->\n# Audit without manifest\n", encoding="utf-8")
        assert tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False) is None

        # 2. Fail-Fast rejections on malformed manifests + 1-to-N non-docs/ limit boundary
        assert MAX_NON_DOC_TARGET_FILES == 15
        files_16 = ", ".join(f"tools/f_{i}.py" for i in range(16))
        files_15_plus_docs = ", ".join([*(f"tools/f_{i}.py" for i in range(15)), "docs/guides/a.md", "docs/v1.62/yaml/specs/tool/TOOL_DEVEX_07.yaml"])
        bad_payloads = [
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions: []\n",
            f"{AUTO_PLAN_START_MARKER}\n: invalid: [yaml\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: READ_ONLY\nmissions:\n  - slug: x\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\n<!-- MODE: READ_ONLY -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: x\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\n<!-- MODE: READ_ONLY_PLAN -->\nmode: WRITE_COMMIT\nmissions:\n  - slug: x\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmissions:\n  - slug: ok_slug\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [f]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: BAD-SLUG\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [f]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: ok_slug\n    title: t\n    context_source: c\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: ok_slug\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [f]\n    ssot_specs: []\n    requires_etl_replay: true\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: ok_slug\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [f]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: false\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: ok_slug\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [f]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: \"true\"\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n",
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: mega_lot\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [{files_16}]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n",
        ]
        for bad in bad_payloads:
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                tool.extract_auto_plan_manifest(bad)
        ok_boundary = f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n  - slug: ok_boundary\n    title: t\n    context_source: c\n    objectives: [o]\n    target_files: [{files_15_plus_docs}]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: make check-q\n{AUTO_PLAN_END_MARKER}\n"
        parsed_b = tool.extract_auto_plan_manifest(ok_boundary)
        assert parsed_b is not None and len(parsed_b["missions"][0]["target_files"]) == 17

        # 3. Valid fenced YAML manifest + dry_run=True (zero mutations, allocates >= 050)
        valid_manifest = (
            f"<!-- final_report.md -->\n# Audit Findings\n\n{AUTO_PLAN_START_MARKER}\n```yaml\n"
            "mode: WRITE_COMMIT\n"
            "missions:\n"
            "  - slug: fix_alpha_gap\n"
            "    title: Fix Alpha Gap\n"
            "    context_source: Audit 007 Section 1\n"
            "    objectives:\n"
            "      - Patch alpha handler\n"
            "    target_files:\n"
            "      - tools/batch_scheduler.py\n"
            "    ssot_specs:\n"
            "      - TOOL-DEVEX-07\n"
            "    requires_etl_replay: true\n"
            "    validation_cmd: make check-fast\n"
            "  - slug: fix_beta_gap\n"
            "    title: Fix Beta Gap\n"
            "    context_source: Audit 007 Section 2\n"
            "    objectives:\n"
            "      - Patch beta handler\n"
            "    target_files:\n"
            "      - tools/agy_run.py\n"
            "    ssot_specs:\n"
            "      - TOOL-DEVEX-04\n"
            "    requires_etl_replay: true\n"
            "    validation_cmd: make check-q\n"
            f"```\n{AUTO_PLAN_END_MARKER}\n"
        )
        parent_rep.write_text(valid_manifest, encoding="utf-8")
        dry_res = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, dry_run=True)
        assert dry_res is not None and dry_res["dry_run"] is True and dry_res["spawn_depth"] == 1 == MAX_SPAWN_DEPTH
        assert dry_res["mission_ids"] == ["050", "051"] and dry_res["child_batch_ids"] == [] and dry_res["child_batch_dirs"] == [] and not (sim_root / "docs/missions/050_fix_alpha_gap.md").exists()

        # 4. Fail-Fast rejection when parent step is WRITE_COMMIT (not READ_ONLY)
        wc_rep = wc_dir / "01__008_write_parent/final_report.md"
        wc_rep.write_text(valid_manifest, encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*not READ_ONLY"):
            tool.spawn_plan_from_report(wc_dir, "01", report_path=wc_rep, auto_start=False)

        # 5. Nominal auto-spawn: creates docs/missions/050..051, sync_headers + sync_repo_tree, plans child batch (spawn_depth=1)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            res = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False)
        assert res is not None and res["dry_run"] is False and res["spawn_depth"] == 1 and res["fail_fast_lot"] is True
        assert res["parent_batch_id"] == parent_dir.name and res["mission_ids"] == ["050", "051"]
        m50 = sim_root / "docs/missions/050_fix_alpha_gap.md"
        m51 = sim_root / "docs/missions/051_fix_beta_gap.md"
        assert m50.is_file() and m51.is_file()
        m50_txt = m50.read_text(encoding="utf-8")
        assert m50_txt.splitlines()[:3] == [
            "# docs/missions/050_fix_alpha_gap.md",
            "# Mission 050 [WRITE_COMMIT] — Fix Alpha Gap",
            "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->",
        ]
        assert f"- **Parent Batch** : `{parent_dir.name}`" in m50_txt
        assert (sim_root / "tmp/repo_tree.txt").is_file()

        assert len(res["child_batch_ids"]) == 2 and len(res["child_batch_dirs"]) == 2
        child1_dir, child2_dir = Path(res["child_batch_dirs"][0]), Path(res["child_batch_dirs"][1])
        assert child1_dir.name.endswith("_lot10.1") and child2_dir.name.endswith("_lot10.2")
        assert res["child_batch_id"] == child1_dir.name and res["child_batch_dir"] == child1_dir.as_posix()
        assert (child1_dir / "01__050_fix_alpha_gap").is_dir() and (child2_dir / "01__051_fix_beta_gap").is_dir()
        for c_dir, exp_min in ((child1_dir, 1), (child2_dir, 2)):
            c_plan = yaml.safe_load((c_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
            assert c_plan["lot"] == 10 and c_plan["lot_minor"] == exp_min and c_plan["parent_lot"] == 10 and c_plan["spawn_depth"] == 1 and c_plan["fail_fast_lot"] is True and c_plan["parent_batch_id"] == parent_dir.name
            assert [r["run_id"] for r in c_plan["target_runs"]] == [run_ref.name]
        q_tbl = pq.read_table(sim_root / "data/batches/batch_queue.parquet")
        assert q_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(q_tbl.schema) == 21
        q_by_id = {r["batch_id"]: r for r in q_tbl.to_pylist()}
        assert q_by_id[parent_dir.name]["spawn_depth"] == 0 and q_by_id[parent_dir.name]["lot_minor"] == 0 and q_by_id[parent_dir.name]["parent_lot"] == 0 and q_by_id[parent_dir.name]["parent_batch_id"] == ""
        for c_dir, exp_min in ((child1_dir, 1), (child2_dir, 2)):
            assert q_by_id[c_dir.name]["lot"] == 10 and q_by_id[c_dir.name]["lot_minor"] == exp_min and q_by_id[c_dir.name]["parent_lot"] == 10 and q_by_id[c_dir.name]["spawn_depth"] == 1 and q_by_id[c_dir.name]["fail_fast_lot"] is True and q_by_id[c_dir.name]["parent_batch_id"] == parent_dir.name

        # 6. Anti-loop Fail-Fast guard: spawn_depth >= 1 is strictly refused even if child step claims READ_ONLY
        child_rep = child1_dir / "01__050_fix_alpha_gap/final_report.md"
        child_rep.write_text(valid_manifest, encoding="utf-8")
        tool.update_step_state(child1_dir, "01", "DONE", exit_code=0, commit_sha="READ_ONLY")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*max_spawn_depth=1 exceeded"):
            tool.spawn_plan_from_report(child1_dir, "01", report_path=child_rep, auto_start=False)

        # 7. CLI invocation tools/batch_spawn_plan.py without PYTHONPATH under isolated GEO_ETL_BATCH_ROOT
        repo_root = Path(__file__).resolve().parents[3]
        cli_env = _isolated_batch_env(sim_root)
        cli_env.pop("PYTHONPATH", None)
        proc = subprocess.run(
            [sys.executable, (repo_root / "tools/batch_spawn_plan.py").as_posix(), "--batch-dir", parent_dir.as_posix(), "--seq", "01", "--report-file", parent_rep.as_posix(), "--dry-run"],
            cwd=str(self.tmp_path),
            env=cli_env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert "[DRY-RUN AUTO-SPAWN]" in proc.stdout and "ids=052,053" in proc.stdout and "depth=1" in proc.stdout
        assert isinstance(BatchSpawnPlanTool(root_dir=sim_root), BatchSpawnPlanTool)

        # 8. Depth-First ordering in batch_queue.parquet (lot10.0 -> lot10.1 -> lot10.2 -> lot11.0) + orphan resilience
        expected_df = [parent_dir.name, child1_dir.name, child2_dir.name, wc_dir.name]
        assert [r["batch_id"] for r in tool.read_queue_rows(ensure_exists=True)] == expected_df
        assert [r["batch_id"] for r in tool.bootstrap_queue_from_batches()] == expected_df
        tool.update_batch_status(parent_dir.name, "DONE")
        first_queued = next(r["batch_id"] for r in tool.read_queue_rows(ensure_exists=True) if r["status"] == "QUEUED")
        assert first_queued == child1_dir.name
        tool.delete_batch(parent_dir.name)
        orphan_ids = [r["batch_id"] for r in tool.read_queue_rows(ensure_exists=True)]
        assert orphan_ids == [child1_dir.name, child2_dir.name, wc_dir.name]

        # 9. Constitution & prompts sync (meta_prompt.yaml <= 240L + inv.txt/run.txt SSOT placeholder contract)
        meta_lines = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8").splitlines()
        meta_cfg = yaml.safe_load("\n".join(meta_lines))
        auto_c = meta_cfg["auto_spawn_read_only_contract"]
        assert len(meta_lines) <= 240 and auto_c["max_non_doc_files_fail_fast"] == MAX_NON_DOC_TARGET_FILES
        assert set(auto_c["mission_modes"].keys()) == {"READ_ONLY", "READ_ONLY_PLAN", "WRITE_COMMIT"}
        assert "READ_ONLY_PLAN" in auto_c["fractal_header_3_lines"]["line_2"] and "READ_ONLY_PLAN" in auto_c["fractal_header_3_lines"]["line_3"]
        for prompt_rel in ("docs/prompts/inv.txt", "docs/prompts/run.txt"):
            p_txt = (repo_root / prompt_rel).read_text(encoding="utf-8")
            assert "{AUTO_PLAN_BLOCK}" in p_txt and "READ_ONLY_PLAN" in p_txt and "requires_etl_replay: true" not in p_txt
