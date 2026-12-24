# tests/tool/batch_scheduler/test_TOOL_DEVEX_16_exit_classifier_and_tier1_heal.py

import json
import os
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
from tools.batch_scheduler import BatchSchedulerTool
from tools.batch_spawn_plan import BatchSpawnPlanTool
from tools.mixins.batch_scheduler import (
    AUTO_PLAN_END_MARKER,
    AUTO_PLAN_START_MARKER,
    DEFAULT_SELF_HEAL_TIMEOUT,
    EXIT_CATEGORIES,
    FATAL_SIGNAL_EXIT_CODES,
    SELF_HEAL_ACTIVE_ENV,
    SELF_HEAL_EVENTS_FILENAME,
    AgySettingsMixin,
    BatchAutoSpawnMixin,
    BatchExitClassifierMixin,
)
from tools.om_manager import OmManagerTool

_VCMD = (
    "python tools/sync_headers.py && make tree && make budget && make check-q && "
    'make iso-activate stages="0-100" release=2026-11-18.0 dataset=benelux_border_corridor toi=brussels_ring2_res6 '
    "&& make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261221T164419_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
)


class TestToolDevex16ExitClassifierAndTier1Heal(BaseGeoETLTest):
    """[TOOL-DEVEX-16] Validates INI [batch] self-heal config, exit taxonomy classifier, Tier-1 sanitizer/heal and BatchSpawnPlanTool wiring."""

    def test_TOOL_DEVEX_16_exit_classifier_and_tier1_heal(self, capsys: pytest.CaptureFixture[str]) -> None:
        # 1. INI SSOT values, DEFAULT_SELF_HEAL_TIMEOUT, pre_flight.yaml & TOOL_DEVEX_16.yaml
        prod_cfg = self.get_prod_config()
        assert int(prod_cfg["batch.max_self_heal_attempts"]) == 2
        assert float(prod_cfg["batch.self_heal_timeout_sec"]) == 900.0
        assert DEFAULT_SELF_HEAL_TIMEOUT == 900.0
        assert EXIT_CATEGORIES == ("fatal", "recoverable_deterministic", "recoverable_llm")
        assert FATAL_SIGNAL_EXIT_CODES == frozenset({-15, 130, 137, 143})
        pf_doc = yaml.safe_load(Path("docs/ssot/yaml/pipeline/pre_flight.yaml").read_text(encoding="utf-8"))
        pf_keys = {k["key"] for st in pf_doc["steps"] for k in st.get("ini_keys", [])}
        assert {"batch.max_self_heal_attempts", "batch.self_heal_timeout_sec"}.issubset(pf_keys)
        spec_p = Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_16.yaml")
        spec_lines = spec_p.read_text(encoding="utf-8").splitlines()
        assert len(spec_lines) <= 35
        spec_doc = yaml.safe_load(spec_p.read_text(encoding="utf-8"))["specifications"][0]
        assert spec_doc["id"] == "TOOL-DEVEX-16" and spec_doc["perimeters"] == ["DEVEX", "GLOBAL"] and "business_logic" not in spec_doc
        assert issubclass(BatchSchedulerTool, BatchExitClassifierMixin)

        # 2. resolve_batch_timeout("self_heal") & resolve_self_heal_max_attempts Fail-Fast
        cfg_custom: Dict[str, Any] = {"batch.self_heal_timeout_sec": 600.0, "batch.max_self_heal_attempts": 3}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_SELF_HEAL_TIMEOUT", None)
            assert AgySettingsMixin.resolve_batch_timeout("self_heal", config=cfg_custom) == 600.0
            assert AgySettingsMixin.resolve_batch_timeout("self_heal") == 900.0
        with patch.dict(os.environ, {"AGY_SELF_HEAL_TIMEOUT": "420"}, clear=False):
            assert AgySettingsMixin.resolve_batch_timeout("self_heal", config=cfg_custom) == 420.0
            assert AgySettingsMixin.resolve_batch_timeout("self_heal", override=180.0, config=cfg_custom) == 180.0
            assert AgySettingsMixin.resolve_batch_timeout("self_heal", config=cfg_custom, ignore_env=True) == 600.0
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_SELF_HEAL_TIMEOUT", None)
            with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\] \[TOOL-DEVEX-04\] Missing required configuration key 'batch\.self_heal_timeout_sec'"):
                AgySettingsMixin.resolve_batch_timeout("self_heal", config={})
        for bad_t in (0, -10.0, True, "abc", float("nan")):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                AgySettingsMixin.resolve_batch_timeout("self_heal", override=bad_t)  # type: ignore[arg-type]
        assert BatchExitClassifierMixin.resolve_self_heal_max_attempts() == 2
        assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(config=cfg_custom) == 3
        assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(override=0) == 0
        assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(config={"batch.max_self_heal_attempts": "0"}) == 0
        assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(config={"batch.max_self_heal_attempts": 2.0}) == 2
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\] \[TOOL-DEVEX-16\] Missing required configuration key 'batch\.max_self_heal_attempts'"):
            BatchExitClassifierMixin.resolve_self_heal_max_attempts(config={})
        bad_attempts: List[Any] = [True, False, -1, 1.5, "abc", float("inf")]
        for bad_a in bad_attempts:
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-16\]"):
                BatchExitClassifierMixin.resolve_self_heal_max_attempts(config={"batch.max_self_heal_attempts": bad_a})

        # 3. classify_premature_exit across fatal, recoverable_deterministic & recoverable_llm
        with patch.dict(os.environ, {SELF_HEAL_ACTIVE_ENV: "1"}, clear=False):
            c_rec = BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="unresolved angle placeholder")
            assert c_rec["category"] == "fatal" and c_rec["tier"] == 0 and c_rec["reason"] == "self_heal_recursion_guard" and c_rec["recoverable"] is False
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert BatchExitClassifierMixin.classify_premature_exit("run", "READ_ONLY_PLAN", 1, git_dirty=True)["reason"] == "read_only_git_dirty"
            assert BatchExitClassifierMixin.classify_premature_exit("run", "READ_ONLY", 1, stderr_text="mutated workspace")["reason"] == "read_only_git_dirty"
            assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text="Git working tree is not clean")["reason"] == "pre_lot_git_dirty"
            for sig_code in (-15, 130, 137, 143):
                c_sig = BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", sig_code)
                assert c_sig["category"] == "fatal" and c_sig["reason"] == f"fatal_signal_{sig_code}"
            for to_tok in ("TimeoutError: x", "TimeoutExpired", "timed out after 900s", "max_timeout_sec", "idle_timeout_sec", "Global phase timeout", "Non-startup phase timeout", "of inactivity waiting for prompt"):
                assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text=to_tok)["reason"] == "phase_timeout"
            assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text="Session active without timeout or inactivity issue")["category"] == "recoverable_llm"
            for qa_fp in ("test_TOOL_DEVEX_04_batch_timeout_ini_param.py ... batch.max_timeout_sec timeout", "PYTEST TimeoutError: mock"):
                c_qfp = BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, error_report_text=qa_fp)
                assert c_qfp["category"] == "recoverable_llm" and c_qfp["reason"] == "qa_failure_llm_heal"
            assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text="PTY_STARTUP_STALL TimeoutError")["category"] == "recoverable_llm"
            assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="max_spawn_depth=1 exceeded")["reason"] == "max_spawn_depth_exceeded"
            c_ang = BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="unresolved angle placeholder(s): ['<stage>']")
            assert c_ang["category"] == "recoverable_deterministic" and c_ang["tier"] == 1 and c_ang["recoverable"] is True
            c_sec = BatchExitClassifierMixin.classify_premature_exit("om_lint", "WRITE_COMMIT", 1, stderr_text="missing required section(s): ['Validation']")
            assert c_sec["category"] == "recoverable_deterministic" and c_sec["tier"] == 1
            c_emp = BatchExitClassifierMixin.classify_premature_exit("om_lint", "WRITE_COMMIT", 1, stderr_text="empty section '## Rapports Sources'")
            assert c_emp["category"] == "recoverable_deterministic" and c_emp["tier"] == 1
            c_qa_m = BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, error_report_text="[REPO TREE DRIFT] run sync_headers")
            assert c_qa_m["category"] == "recoverable_deterministic" and c_qa_m["tier"] == 1
            for llm_err in ("MYPY error: incompatible types", "PYTEST failed 1 test", "FRACTAL OVER 260/250L", "HEADER + unused import"):
                c_llm = BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, error_report_text=llm_err)
                assert c_llm["category"] == "recoverable_llm" and c_llm["tier"] == 2 and c_llm["recoverable"] is True
            assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="Invalid YAML")["category"] == "recoverable_llm"
            assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="without mandatory AUTO_PLAN_MANIFEST_START")["category"] == "recoverable_llm"
            assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text="missing closure block")["category"] == "recoverable_llm"
            c_exh = BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, error_report_text="MYPY fail", attempt=2, max_attempts=2)
            assert c_exh["category"] == "fatal" and c_exh["reason"] == "self_heal_quota_exhausted"
            c_dis = BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, error_report_text="MYPY fail", attempt=0, max_attempts=0)
            assert c_dis["category"] == "fatal" and c_dis["reason"] == "self_heal_quota_exhausted"

        # 4. sanitize_manifest_or_om_text (HTML/CDATA/allowed angles, {var} vs ${VAR}, OM canonical sections)
        raw_mix = "<!-- keep <comment_tag> -->\n<![CDATA[keep <cdata_tag>]]>\ntitle: Fix <stage> for <stage_id>\nvalidation_cmd: 'make etl release=<rel_id> run=<new_run_id>'\n"
        san_mix, ch_mix = BatchExitClassifierMixin.sanitize_manifest_or_om_text(raw_mix, is_shell_cmd=False)
        assert "<!-- keep <comment_tag> -->" in san_mix and "<![CDATA[keep <cdata_tag>]]>" in san_mix
        assert "title: Fix {stage} for <stage_id>" in san_mix and "release=${REL_ID} run=<new_run_id>" in san_mix and len(ch_mix) == 2
        san_sh, ch_sh = BatchExitClassifierMixin.sanitize_manifest_or_om_text("echo <my-var> <RUN_ID>", is_shell_cmd=True)
        assert san_sh == "echo ${MY_VAR} <RUN_ID>" and len(ch_sh) == 1
        broken_om = (
            "# docs/missions/480_heal_om.md\n# Mission 480 [WRITE_COMMIT] — Fix <stage> lint\n"
            "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
            "## Contexte\n- Audit <dataset> sur <stage_id>.\n\n## Rapports Sources\n<!-- comment only -->\n\n## Validation\n- `make check-q`\n"
        )
        san_om, ch_om = BatchExitClassifierMixin.sanitize_manifest_or_om_text(broken_om, is_shell_cmd=False)
        assert "{stage}" in san_om and "{dataset}" in san_om and "<stage_id>" in san_om and len(ch_om) >= 5
        assert OmManagerTool(root_dir=self.tmp_path).lint_mission_text("docs/missions/480_heal_om.md", san_om, preflight=False) == []
        scoped_rep = f"<!-- final_report.md -->\n<div><text><clipPath>Keep <stage> in prose\n{AUTO_PLAN_START_MARKER}\n```yaml\ntitle: Fix <stage>\n```\n{AUTO_PLAN_END_MARKER}\n<svg><span>Footer</span></svg>\n"
        san_sc, ch_sc = BatchExitClassifierMixin.sanitize_manifest_or_om_text(scoped_rep, is_shell_cmd=False)
        assert "<div><text><clipPath>Keep <stage> in prose" in san_sc and "<svg><span>Footer</span></svg>" in san_sc
        assert "title: Fix {stage}" in san_sc and ch_sc == ["angle:<stage>->{stage}"]

        # 5. apply_tier1_deterministic_heal (om_lint, qa, spawn) & BatchSpawnPlanTool end-to-end
        sim_root = self.tmp_path / "sim_tier1_repo"
        for sub in ("docs/missions", "docs/prompts", "docs/ssot"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/missions/009_audit_plan.md").write_text(render_canonical_om("docs/missions/009_audit_plan.md", "009", mode="READ_ONLY_PLAN", title="Audit Plan"), encoding="utf-8")
        for fn in ("inv.txt", "run.txt", "inv_plan.txt", "run_plan.txt", "inv_write.txt", "run_write.txt"):
            (sim_root / "docs/prompts" / fn).write_text("PROMPT {OM_SLUG}\n", encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\ndocument:\n  title: test\n", encoding="utf-8")
        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            bdir = tool.plan_batch("9", lot_override=50, auto_start=False, materialize=True)
        om_file = sim_root / "docs/missions/480_heal_om.md"
        om_file.write_text(broken_om, encoding="utf-8")
        res_om = tool.apply_tier1_deterministic_heal("om_lint", "WRITE_COMMIT", bdir, "01", target_path=om_file, stderr_text="missing required section")
        assert res_om["healed"] is True and not list(om_file.parent.glob(".*.tmp.*"))
        assert OmManagerTool(root_dir=sim_root).lint_mission_text("docs/missions/480_heal_om.md", om_file.read_text(encoding="utf-8"), preflight=False) == []
        with patch("tools.mixins.batch_scheduler.mixin_batch_exit_classifier.sync_all_headers") as m_hdr, patch("tools.mixins.batch_scheduler.mixin_batch_exit_classifier.sync_repo_tree") as m_tree:
            res_qa = tool.apply_tier1_deterministic_heal("qa", "WRITE_COMMIT", bdir, "01", error_report_text="[REPO TREE DRIFT]")
            assert res_qa["healed"] is True and m_hdr.call_count == 1 and m_tree.call_count == 1

        bad_rep_txt = (
            f"<!-- final_report.md -->\n# Audit\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n"
            f"  - slug: heal_spawn_child\n    title: Fix <stage> pipeline\n    context_source: Audit\n"
            f"    objectives: ['Align exec_<stage>.py for <stage_id>']\n    target_files: [tools/a.py]\n"
            f"    ssot_specs: [TOOL-DEVEX-16]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n"
            f"```\n{AUTO_PLAN_END_MARKER}\n"
        )
        rep_p = bdir / "01__009_audit_plan/final_report.md"
        rep_p.write_text(bad_rep_txt, encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*<stage>"):
            BatchAutoSpawnMixin.extract_auto_plan_manifest(bad_rep_txt)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*<stage>"):
            tool.spawn_plan_from_report(bdir, "01", report_path=rep_p, auto_start=False)
        spawn_cli = BatchSpawnPlanTool(root_dir=sim_root)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*<stage>"):
            spawn_cli.execute(batch_dir=bdir, seq="01", report_file=rep_p, auto_start=False, dry_run=True)
        assert "<stage>" in rep_p.read_text(encoding="utf-8")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_auto_spawn.sync_repo_tree"), patch.object(BatchSchedulerTool, "commit_parent_plan_missions", return_value="abc1234"):
            sp_res = spawn_cli.execute(batch_dir=bdir, seq="01", report_file=rep_p, auto_start=False, dry_run=False)
        assert sp_res is not None and sp_res["dry_run"] is False and len(sp_res["child_batch_ids"]) == 1
        assert "{stage}" in rep_p.read_text(encoding="utf-8") and "<stage>" not in rep_p.read_text(encoding="utf-8")
        assert not list(rep_p.parent.glob(".*.tmp.*"))
        ev_file = bdir / SELF_HEAL_EVENTS_FILENAME
        assert ev_file.is_file()
        events = [json.loads(ln) for ln in ev_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(events) == 3 and [e["phase"] for e in events] == ["om_lint", "qa", "spawn"] and all(e["verdict"] == "RECOVERED" for e in events)
        out_log = capsys.readouterr().out
        assert out_log.count("[AUTO-HEAL TIER-1]") == 3
