# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_auto_spawn_model_inheritance.py

from contextlib import redirect_stdout
import io
from typing import Any
from unittest.mock import MagicMock, patch
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, BatchSpawnGuardsMixin

_VCMD = (
    'python tools/sync_headers.py && make tree && make budget && make check-q && '
    'make iso-activate stages="0-100" release=2026-11-18.0 dataset=benelux_border_corridor toi=arlon_luxembourg '
    '&& make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261217T204009_2026-11-18.0_benelux_border_corridor_arlon_luxembourg'
)


class TestToolDevex07AutoSpawnModelInheritance(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates strict parent inv_model/run_model inheritance over AUTO_PLAN_MANIFEST overrides."""

    def test_TOOL_DEVEX_07_auto_spawn_model_inheritance(self) -> None:
        sim_root = self.tmp_path / "model_inherit_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}", encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text(
            "# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
            encoding="utf-8",
        )
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")
        (sim_root / "docs/missions/009_plan_high_parent.md").write_text(
            render_canonical_om("docs/missions/009_plan_high_parent.md", "009", mode="READ_ONLY_PLAN", title="Plan High Parent"),
            encoding="utf-8",
        )
        mk_rep: Any = lambda sl, extra_yaml: (
            f"<!-- final_report.md -->\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\n{extra_yaml}missions:\n"
            f"  - slug: {sl}\n    title: Fix {sl}\n    context_source: Audit 009\n    objectives: [Fix model inheritance]\n"
            f"    target_files: [tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n"
            f"    validation_cmd: '{_VCMD}'\n```\n{AUTO_PLAN_END_MARKER}\n"
        )
        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            p1_dir = tool.plan_batch("009", lot_override=257, inv_model="gemini-4-neon-high", run_model="gemini-4-neon-high", auto_start=False, materialize=True)
            p2_dir = tool.plan_batch("009", lot_override=258, inv_model="gemini-4-neon-high", run_model="gemini-4-neon-medium", auto_start=False, materialize=True)
            p3_dir = tool.plan_batch("009", lot_override=259, inv_model="gemini-4-neon-medium", run_model="gemini-4-neon-medium", auto_start=False, materialize=True)
        for pd in (p1_dir, p2_dir, p3_dir):
            tool.update_step_state(pd, "01", "DONE", exit_code=0, commit_sha="READ_ONLY_PLAN")

        # 1. Parent high/high vs manifest high/medium -> child inherits high/high, warning only on run_model
        p1_rep = p1_dir / "01__009_plan_high_parent/final_report.md"
        p1_rep.write_text(mk_rep("child_high_high", 'inv_model: "gemini-4-neon-high"\nrun_model: "gemini-4-neon-medium"\n'), encoding="utf-8")
        buf1 = io.StringIO()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), redirect_stdout(buf1):
            res1 = tool.spawn_plan_from_report(p1_dir, "01", report_path=p1_rep, auto_start=False)
        assert res1 is not None
        out1 = buf1.getvalue()
        assert "[AUTO-SPAWN] Ignoring manifest model override run_model=gemini-4-neon-medium; inheriting parent run_model=gemini-4-neon-high" in out1
        assert "Ignoring manifest model override inv_model=" not in out1
        c1_id = res1["child_batch_ids"][0]
        c1_q = next(r for r in tool.read_queue_rows() if r["batch_id"] == c1_id)
        assert c1_q["inv_model"] == "gemini-4-neon-high" and c1_q["run_model"] == "gemini-4-neon-high"
        c1_dir = tool.materialize_batch(c1_id)
        c1_plan = yaml.safe_load((c1_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert c1_plan["inv_model"] == "gemini-4-neon-high" and c1_plan["run_model"] == "gemini-4-neon-high" and c1_plan["explicit_effort"] is None
        assert 'inv_model="gemini-4-neon-high"' in (c1_dir / "batch_plan_command.txt").read_text(encoding="utf-8")
        assert 'run_model="gemini-4-neon-high"' in (c1_dir / "batch_plan_command.txt").read_text(encoding="utf-8")
        assert 'BATCH_RUN_MODEL="${BATCH_RUN_MODEL:-${BATCH_MODEL:-gemini-4-neon-high}}"' in (c1_dir / "run_batch.sh").read_text(encoding="utf-8")

        # 2. Parent high/medium vs manifest medium/medium -> child inherits high/medium, warning only on inv_model
        p2_rep = p2_dir / "01__009_plan_high_parent/final_report.md"
        p2_rep.write_text(mk_rep("child_high_med", 'inv_model: "gemini-4-neon-medium"\nrun_model: "gemini-4-neon-medium"\n'), encoding="utf-8")
        buf2 = io.StringIO()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), redirect_stdout(buf2):
            res2 = tool.spawn_plan_from_report(p2_dir, "01", report_path=p2_rep, auto_start=False)
        assert res2 is not None
        out2 = buf2.getvalue()
        assert "[AUTO-SPAWN] Ignoring manifest model override inv_model=gemini-4-neon-medium; inheriting parent inv_model=gemini-4-neon-high" in out2
        assert "Ignoring manifest model override run_model=" not in out2
        c2_dir = tool.materialize_batch(res2["child_batch_ids"][0])
        c2_plan = yaml.safe_load((c2_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert c2_plan["inv_model"] == "gemini-4-neon-high" and c2_plan["run_model"] == "gemini-4-neon-medium"

        # 3. Updated q_row (e.g. resume_batch) overrides older batch_plan.yaml + manifest effort does not pollute suffixed high/high parent
        q_rows = tool.read_queue_rows()
        for row in q_rows:
            if row["batch_id"] == p3_dir.name:
                row["inv_model"], row["run_model"] = "gemini-4-neon-high", "gemini-4-neon-high"
        tool.write_queue_parquet_atomic(q_rows)
        p3_rep = p3_dir / "01__009_plan_high_parent/final_report.md"
        p3_rep.write_text(mk_rep("child_qrow_override", 'inv_model: "gemini-4-neon-medium"\nrun_model: "gemini-4-neon-medium"\neffort: "medium"\n'), encoding="utf-8")
        buf3 = io.StringIO()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), redirect_stdout(buf3):
            res3 = tool.spawn_plan_from_report(p3_dir, "01", report_path=p3_rep, auto_start=False)
        assert res3 is not None
        out3 = buf3.getvalue()
        assert "Ignoring manifest model override inv_model=gemini-4-neon-medium; inheriting parent inv_model=gemini-4-neon-high" in out3
        assert "Ignoring manifest model override run_model=gemini-4-neon-medium; inheriting parent run_model=gemini-4-neon-high" in out3
        c3_dir = tool.materialize_batch(res3["child_batch_ids"][0])
        c3_plan = yaml.safe_load((c3_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert c3_plan["inv_model"] == "gemini-4-neon-high" and c3_plan["run_model"] == "gemini-4-neon-high" and c3_plan["explicit_effort"] is None
        assert 'effort="' not in (c3_dir / "batch_plan_command.txt").read_text(encoding="utf-8")
        exp_inv, exp_run, exp_eff, _, _ = BatchSpawnGuardsMixin.resolve_spawn_parent_settings(
            {"inv_model": "gemini-4-neon", "run_model": "gemini-4-neon", "explicit_effort": "high"},
            {"inv_model": "gemini-4-neon-low", "run_model": "gemini-4-neon-low", "effort": "low"},
        )
        assert (exp_inv, exp_run, exp_eff) == ("gemini-4-neon", "gemini-4-neon", "high")

        # 4. Empty parent context -> manifest fallback works without override warnings
        buf4 = io.StringIO()
        with redirect_stdout(buf4):
            fb1 = BatchSpawnGuardsMixin.resolve_spawn_parent_settings(
                {}, {"inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "effort": "medium", "timeout": 3600.0, "idle_timeout": 300.0}
            )
            fb2 = BatchSpawnGuardsMixin.resolve_spawn_parent_settings(
                {"inv_model": "", "run_model": "", "explicit_effort": None},
                {"inv_model": "gemini-4-neon", "run_model": "gemini-4-neon", "effort": "low"},
                q_row={"inv_model": "", "run_model": ""},
            )
        assert fb1 == ("gemini-4-neon-high", "gemini-4-neon-medium", "medium", 3600.0, 300.0)
        assert fb2 == ("gemini-4-neon", "gemini-4-neon", "low", None, None)
        assert "Ignoring manifest model override" not in buf4.getvalue()
