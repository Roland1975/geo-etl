# tests/tool/agent_governance/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py

import ast
import configparser
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Tuple
import yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_batch_env_helpers import _isolated_batch_env
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin


class TestToolDevex07AwsCliAndAgyIsolation(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [TOOL-DEVEX-16] Validates geo-etl governance: AGENTS.md AWS/self-heal locks, agent_harness_contract, Makefile orchestrator delegation, runbook & SSOT specs."""

    def test_TOOL_DEVEX_07_aws_cli_and_agy_isolation(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1) AGENTS.md (<= 7000 B): AWS [TOOL-DEVEX-07] & Self-Healing/Auto-Resume [TOOL-DEVEX-16] locks
        agents_path = repo_root / "AGENTS.md"
        assert agents_path.stat().st_size <= 7000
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
        for tok in (
            "GLOBAL-ARC-31", "orchestrator/", "modules/*", "forbidden_git_prefixes", "python3 -P",
            "test_GLOBAL_ARC_31_monorepo_modules_isolation.py", "test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py",
        ):
            assert tok in agents_txt, f"[GLOBAL-ARC-31] Missing 3-block isolation token in AGENTS.md: {tok}"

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

        # 3) makefiles/05_batch.mk (11 batch-*) & makefiles/00_helpers.mk (4 om-*) orchestrator delegation + make -n proof
        legacy_script_re = re.compile(r"(?<!orchestrator/)tools/(?:agy_run|batch_scheduler|batch_spawn_plan|om_manager|batch_heal_helpers)\.py")
        mk_batch = (repo_root / "makefiles/05_batch.mk").read_text(encoding="utf-8")
        assert legacy_script_re.search(mk_batch) is None
        phony_match = re.search(r"^\.PHONY:\s*(.+)$", mk_batch, re.MULTILINE)
        assert phony_match is not None
        batch_targets = phony_match.group(1).split()
        assert len(batch_targets) == 11 and all(t.startswith("batch-") for t in batch_targets)
        batch_sections = re.split(r"(?m)^([a-z0-9_-]+):\s*$", mk_batch)
        batch_recipes = {batch_sections[i]: batch_sections[i + 1] for i in range(1, len(batch_sections) - 1, 2)}
        for tgt in batch_targets:
            assert "PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/batch_scheduler.py" in batch_recipes[tgt], f"Target {tgt} missing orchestrator delegation"

        mk_helpers = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8")
        assert legacy_script_re.search(mk_helpers) is None
        assert "python3 orchestrator/tools/" not in mk_batch and "python3 orchestrator/tools/" not in mk_helpers
        helper_sections = re.split(r"(?m)^([a-z0-9_-]+):\s*$", mk_helpers)
        helper_recipes = {helper_sections[i]: helper_sections[i + 1] for i in range(1, len(helper_sections) - 1, 2)}
        for om_tgt in ("om-read", "om-plan", "om-write", "om-lint"):
            assert "PYTHONPATH=$(CURDIR)/orchestrator python3 -P orchestrator/tools/om_manager.py" in helper_recipes[om_tgt], f"Target {om_tgt} missing orchestrator delegation"

        iso_env = _isolated_batch_env(self.tmp_path)
        exp_batch_cmd = f"PYTHONPATH={repo_root}/orchestrator python3 -P orchestrator/tools/batch_scheduler.py"
        exp_om_cmd = f"PYTHONPATH={repo_root}/orchestrator python3 -P orchestrator/tools/om_manager.py"
        for plan_cmd, exp_sub in (
            (["make", "-n", "batch-plan", "ids=001"], f"{exp_batch_cmd} plan"),
            (["make", "-n", "batch-plan", "resume=1", "lot=1.0"], f"{exp_batch_cmd} resume"),
        ):
            res = subprocess.run(plan_cmd, cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            assert exp_sub in res.stdout and "python3 orchestrator/tools/" not in res.stdout and legacy_script_re.search(res.stdout) is None, f"Unexpected make -n output for {plan_cmd}: {res.stdout}"
        for tgt in (t for t in batch_targets if t != "batch-plan"):
            res = subprocess.run(["make", "-n", tgt, "lot=1.0", "status=DONE"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            assert exp_batch_cmd in res.stdout and "python3 orchestrator/tools/" not in res.stdout and legacy_script_re.search(res.stdout) is None, f"Unexpected make -n output for {tgt}: {res.stdout}"
            if tgt == "batch-tail":
                assert f"{exp_batch_cmd} resolve-log" in res.stdout and f"{exp_batch_cmd} status" in res.stdout
        for bare_tgt in ("batch-stop", "batch-status"):
            res = subprocess.run(["make", "-n", bare_tgt], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            assert exp_batch_cmd in res.stdout and "python3 orchestrator/tools/" not in res.stdout and legacy_script_re.search(res.stdout) is None, f"Unexpected bare make -n output for {bare_tgt}: {res.stdout}"
        for om_tgt in ("om-read", "om-plan", "om-write", "om-lint"):
            res = subprocess.run(["make", "-n", om_tgt, "slug=demo", "id=001"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
            assert exp_om_cmd in res.stdout and "python3 orchestrator/tools/" not in res.stdout and legacy_script_re.search(res.stdout) is None, f"Unexpected make -n output for {om_tgt}: {res.stdout}"
        clean_find = 'find config core executors tests tools -type d -name "__pycache__" -exec rm -rf {} +'
        clean_dry = subprocess.run(["make", "-n", "clean"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
        for clean_txt in (helper_recipes["clean"], clean_dry):
            for req in ("rm -rf __pycache__", "tmp/.check_qa_stamp.json", clean_find):
                assert req in clean_txt, f"[TOOL-DEVEX-07] Missing confined clean token: {req}"
            for banned in ("find . ", "modules/", "orchestrator/", "data/"):
                assert banned not in clean_txt, f"[TOOL-DEVEX-07] Forbidden clean scope token: {banned}"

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
                assert "python3 -P" in entry["description"] and "make clean" in entry["description"]

        prod_cfg = self.get_prod_config()
        assert int(prod_cfg["batch.max_self_heal_attempts"]) == 2
        assert float(prod_cfg["batch.self_heal_timeout_sec"]) == 900.0
        assert int(prod_cfg["batch.max_auto_resume"]) == 1
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(repo_root) == []

        # 6) Cross-block parity guards via pure disk reads (0 orchestrator/ Python import, [GLOBAL-ARC-31])
        orch_contract = yaml.safe_load((repo_root / "orchestrator/config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
        devex_exact = contract_doc["dag_replay_matrix"]["scopes"]["DEVEX_ONLY"]["exact_files"]
        orch_exact = orch_contract["workspace_targets"]["targets"]["geo-etl"]["replay_policy"]["devex_exact_files"]
        assert devex_exact == orch_exact and "README.md" in devex_exact and len(devex_exact) == 7

        g_cp, o_cp = configparser.ConfigParser(interpolation=None), configparser.ConfigParser(interpolation=None)
        g_cp.read(repo_root / "config/ini/global_dags.ini", encoding="utf-8")
        o_cp.read(repo_root / "orchestrator/config/ini/orchestrator.ini", encoding="utf-8")
        g_b, o_b = g_cp["batch"], o_cp["batch"]
        for ini_k in ("max_timeout_sec", "idle_timeout_sec", "max_self_heal_attempts", "self_heal_timeout_sec", "max_auto_resume"):
            assert float(g_b[ini_k]) == float(o_b[ini_k]), f"[TOOL-DEVEX-07] INI [batch].{ini_k} drift: {g_b[ini_k]} vs {o_b[ini_k]}"

        schemas: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
        for rel_p, var_name in (
            ("tests/tool/devex_cli/mixin_batch_env_helpers.py", "BATCH_QUEUE_SCHEMA"),
            ("orchestrator/tools/mixins/batch_scheduler/mixin_batch_queue.py", "BATCH_QUEUE_SCHEMA"),
            ("tests/tool/devex_cli/mixin_batch_env_helpers.py", "BATCH_STATE_SCHEMA"),
            ("orchestrator/tools/batch_scheduler.py", "BATCH_STATE_SCHEMA"),
        ):
            tree = ast.parse((repo_root / rel_p).read_text(encoding="utf-8"), filename=rel_p)
            cols: List[Tuple[str, str]] = []
            for stmt in tree.body:
                if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == var_name for t in stmt.targets):
                    assert isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Attribute) and stmt.value.func.attr == "schema"
                    assert len(stmt.value.args) == 1 and isinstance(stmt.value.args[0], ast.List)
                    for el in stmt.value.args[0].elts:
                        assert isinstance(el, ast.Tuple) and len(el.elts) == 2
                        assert isinstance(el.elts[0], ast.Constant) and isinstance(el.elts[0].value, str)
                        assert isinstance(el.elts[1], ast.Call) and isinstance(el.elts[1].func, ast.Attribute)
                        cols.append((el.elts[0].value, el.elts[1].func.attr))
            schemas[(rel_p, var_name)] = cols
        q_loc = schemas[("tests/tool/devex_cli/mixin_batch_env_helpers.py", "BATCH_QUEUE_SCHEMA")]
        q_orch = schemas[("orchestrator/tools/mixins/batch_scheduler/mixin_batch_queue.py", "BATCH_QUEUE_SCHEMA")]
        s_loc = schemas[("tests/tool/devex_cli/mixin_batch_env_helpers.py", "BATCH_STATE_SCHEMA")]
        s_orch = schemas[("orchestrator/tools/batch_scheduler.py", "BATCH_STATE_SCHEMA")]
        assert len(q_loc) == 29 and q_loc == q_orch
        assert len(s_loc) == 13 and s_loc == s_orch
