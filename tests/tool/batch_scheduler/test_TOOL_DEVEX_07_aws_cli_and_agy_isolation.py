# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py

from pathlib import Path
import re
import yaml

from tests.base_test import BaseGeoETLTest
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin


class TestToolDevex07AwsCliAndAgyIsolation(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [TOOL-DEVEX-16] Validates geo-etl governance: AGENTS.md AWS/self-heal locks, agent_harness_contract, Makefile orchestrator delegation, runbook & SSOT specs."""

    def test_TOOL_DEVEX_07_aws_cli_and_agy_isolation(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1) AGENTS.md (<= 8000 B): AWS [TOOL-DEVEX-07] & Self-Healing/Auto-Resume [TOOL-DEVEX-16] locks
        agents_path = repo_root / "AGENTS.md"
        assert agents_path.stat().st_size <= 8000
        agents_txt = agents_path.read_text(encoding="utf-8")
        for tok in (
            "TOOL-DEVEX-07", "/home/ubuntu/.aws/credentials", "*accessKeys*.csv", "--dryrun", '--exclude "*.txt"',
            "build_isolated_agy_env()", "redact_aws_secrets()", "AWS_SHARED_CREDENTIALS_FILE=/dev/null",
            "AWS_CONFIG_FILE=/dev/null", "AWS_EC2_METADATA_DISABLED=true", "TOOL_DEVEX_07.yaml",
        ):
            assert tok in agents_txt, f"[TOOL-DEVEX-07] Missing AWS lock token in AGENTS.md: {tok}"
        for tok in (
            "TOOL-DEVEX-16", "max_self_heal_attempts = 2", "self_heal_timeout_sec = 900.0", "max_auto_resume = 1",
            "BATCH_SELF_HEAL_ACTIVE=1", "BATCH_AUTO_RESUME_ACTIVE=1", "SAME_ERROR_STOP", "resume_context.md",
            "self_heal_events.jsonl", "BATCH_QUEUE_SCHEMA", "BATCH_STATE_SCHEMA", "TOOL_DEVEX_16.yaml",
        ):
            assert tok in agents_txt, f"[TOOL-DEVEX-16] Missing self-heal lock token in AGENTS.md: {tok}"

        # 2) config/agent_harness_contract.yaml: auto_spawn, workspace_targets & ssot_publication_contract
        contract_doc = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
        auto_cfg = contract_doc["auto_spawn_read_only_contract"]
        assert auto_cfg["max_spawn_depth"] == 1
        assert auto_cfg["max_non_doc_files_normative"] == 12 and auto_cfg["max_non_doc_files_fail_fast"] == 15
        assert set(auto_cfg["mission_modes"].keys()) == {"READ_ONLY", "READ_ONLY_PLAN", "WRITE_COMMIT"}
        assert "release_closure_pin_clean_policy" in auto_cfg
        assert auto_cfg["docker_compose_module_exemption"]["forbidden_services"] == ["valhalla", "valhalla-2"]
        assert str(auto_cfg["enforcer_module"]).endswith("mixin_batch_auto_spawn.py")

        ws_targets = contract_doc["workspace_targets"]["targets"]
        assert {"geo-etl", "isfyou-builder", "orchestrator"}.issubset(ws_targets.keys())
        assert ws_targets["geo-etl"]["forbidden_git_prefixes"] == ["modules/", "orchestrator/"]
        ssot_pub = contract_doc["ssot_publication_contract"]
        assert ssot_pub["master_repo"] == "geo-etl" and ssot_pub["output_rel_dir"] == "data/ssot"
        assert ssot_pub["auto_publish_on_lot_done"] is True and ssot_pub["pin_symlink_active"] is False
        assert len(ssot_pub["consumer_pin_schema"]["required_fields"]) == 8

        # 3) makefiles/05_batch.mk (11 batch-*) & makefiles/00_helpers.mk (4 om-*) orchestrator delegation
        mk_batch = (repo_root / "makefiles/05_batch.mk").read_text(encoding="utf-8")
        assert "python3 tools/batch_scheduler.py" not in mk_batch
        phony_match = re.search(r"^\.PHONY:\s*(.+)$", mk_batch, re.MULTILINE)
        assert phony_match is not None
        batch_targets = phony_match.group(1).split()
        assert len(batch_targets) == 11 and all(t.startswith("batch-") for t in batch_targets)
        batch_sections = re.split(r"(?m)^([a-z0-9_-]+):\s*$", mk_batch)
        batch_recipes = {batch_sections[i]: batch_sections[i + 1] for i in range(1, len(batch_sections) - 1, 2)}
        for tgt in batch_targets:
            assert "PYTHONPATH=$(CURDIR)/orchestrator python3 orchestrator/tools/batch_scheduler.py" in batch_recipes[tgt], f"Target {tgt} missing orchestrator delegation"

        mk_helpers = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8")
        assert "python3 tools/om_manager.py" not in mk_helpers
        helper_sections = re.split(r"(?m)^([a-z0-9_-]+):\s*$", mk_helpers)
        helper_recipes = {helper_sections[i]: helper_sections[i + 1] for i in range(1, len(helper_sections) - 1, 2)}
        for om_tgt in ("om-read", "om-plan", "om-write", "om-lint"):
            assert "PYTHONPATH=$(CURDIR)/orchestrator python3 orchestrator/tools/om_manager.py" in helper_recipes[om_tgt], f"Target {om_tgt} missing orchestrator delegation"

        # 4) Runbook docs/guides/devex_batch/agy_batch_debugging_and_recovery.md governance tokens
        guide_txt = (repo_root / "docs/guides/devex_batch/agy_batch_debugging_and_recovery.md").read_text(encoding="utf-8")
        for tok in (
            "[TOOL-DEVEX-07]", "[TOOL-DEVEX-16]", "build_isolated_agy_env()", "redact_aws_secrets()", "raw_handle",
            "AGENTS.md", "self_heal_events.jsonl", "resume_context.md", "make batch-resume", "SAME_ERROR_STOP",
        ):
            assert tok in guide_txt, f"Missing token in runbook: {tok}"

        # 5) Specs TOOL_DEVEX_07.yaml & TOOL_DEVEX_16.yaml + INI [batch] + doc coherence
        for spec_rel, exp_id in (
            ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml", "TOOL-DEVEX-07"),
            ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_16.yaml", "TOOL-DEVEX-16"),
        ):
            sp = repo_root / spec_rel
            stxt = sp.read_text(encoding="utf-8")
            assert len(stxt.splitlines()) <= 45 and sp.stat().st_size <= 24_576
            entry = yaml.safe_load(stxt)["specifications"][0]
            assert entry["id"] == exp_id
            if exp_id == "TOOL-DEVEX-07":
                assert "AGENTS.md" in entry["implementation"]
                assert "test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py" in entry["test_binding"]

        prod_cfg = self.get_prod_config()
        assert int(prod_cfg["batch.max_self_heal_attempts"]) == 2
        assert float(prod_cfg["batch.self_heal_timeout_sec"]) == 900.0
        assert int(prod_cfg["batch.max_auto_resume"]) == 1
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []
