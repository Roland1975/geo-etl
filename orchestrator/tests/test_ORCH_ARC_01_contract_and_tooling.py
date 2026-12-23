# tests/test_ORCH_ARC_01_contract_and_tooling.py
"""[ORCH-ARC-01] Hermetic tests for agent_harness_contract.yaml, export_codebase.py, sync_headers.py, and Makefile."""

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Dict, Tuple

import pytest
import yaml

from tools.base_tool import resolve_orchestrator_root
from tools.export_codebase import (
    audit_fractal_budgets, classify_fractal_category, compute_ast_def_budget,
    load_fractal_ceilings, main as export_main, sync_repo_tree,
)
from tools.sync_headers import (
    default_prefix, main as sync_headers_main, sync_all_headers, validate_file_header,
)

_CANONICAL_TARGET_KEYS: Tuple[str, ...] = (
    "root_rel", "missions_rel", "allowed_git_prefixes", "forbidden_git_prefixes",
    "docker_container", "supports_etl_replay", "qa_command", "qa_stamp_command",
    "smoke_command", "tree_command", "sync_headers_command", "ssot_publish_command",
    "pythonpath_rel", "prompts_rel",
)
_SSOT_PUB_KEYS: Tuple[str, ...] = (
    "spec_id", "master_repo", "output_rel_dir", "index_filename", "manifest_filename",
    "auto_publish_on_lot_done", "default_scope", "pin_symlink_active",
    "trigger_path_prefixes", "trigger_exact_files", "consumer_pin_schema", "publish_hook_key",
)


def _write_mini_ini(root: Path, ceil: int = 20) -> None:
    ini = root / "config/ini/orchestrator.ini"
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_text(
        "; config/ini/orchestrator.ini\n[fractal_limits]\n"
        f"max_lines_python = {ceil}\nmax_lines_prod = {ceil}\nmax_lines_tools = {ceil}\n"
        f"max_lines_test = {ceil}\nmax_lines_ini = {ceil}\n"
        f"max_lines_conftest = {max(1, ceil // 2)}\nmax_lines_yaml_spec = {max(1, ceil // 2)}\n",
        encoding="utf-8",
    )


def test_agent_harness_contract_schema_and_replay_policy() -> None:
    """[ORCH-ARC-01] Validates all 3 sections, 14 target keys, angle-free yaml_template, and geo-etl replay_policy."""
    raw = (resolve_orchestrator_root() / "config/agent_harness_contract.yaml").read_text(encoding="utf-8")
    assert raw.splitlines()[0] == "# config/agent_harness_contract.yaml"
    doc = yaml.safe_load(raw)
    assert isinstance(doc, dict) and set(doc.keys()) == {
        "auto_spawn_read_only_contract", "workspace_targets", "ssot_publication_contract"
    }

    auto_c = doc["auto_spawn_read_only_contract"]
    assert auto_c["spec_id"] == "ORCH-BATCH-01" and auto_c["parent_spec_id"] == "TOOL-DEVEX-07"
    assert auto_c["no_op_clean_status"] == "NO_OP_CLEAN" and auto_c["no_op_clean_rule"].strip()
    assert auto_c["max_spawn_depth"] == 1 and auto_c["max_non_doc_files_normative"] == 12
    assert auto_c["max_non_doc_files_fail_fast"] == 15
    assert auto_c["manifest_markers"]["start"] == "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
    assert auto_c["manifest_markers"]["end"] == "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
    tpl = auto_c["yaml_template"]
    assert isinstance(tpl, str) and "<" not in tpl and ">" not in tpl
    assert "NO_OP_CLEAN" in tpl and "{slug}" in tpl and "{validation_cmd}" in tpl
    parsed_tpl = yaml.safe_load(tpl)
    assert isinstance(parsed_tpl, dict) and parsed_tpl["mode"] == "WRITE_COMMIT" and len(parsed_tpl["missions"]) == 1

    wt = doc["workspace_targets"]
    assert wt["default_target"] == "geo-etl" and wt["batch_dir_prefixes"] == ["ISO", "INFRA", "OVERTURE", "EXP"]
    targets = wt["targets"]
    assert set(targets.keys()) == {"geo-etl", "isfyou-builder", "orchestrator"}
    for t_name, spec in targets.items():
        assert all(req_k in spec for req_k in _CANONICAL_TARGET_KEYS), f"Missing keys on '{t_name}'"
        for rel_k in ("root_rel", "missions_rel", "pythonpath_rel", "prompts_rel"):
            rel_v = spec[rel_k]
            assert isinstance(rel_v, str) and rel_v.strip() and not rel_v.startswith(("/", "~")) and ".." not in rel_v.split("/")
    assert targets["geo-etl"]["supports_etl_replay"] is True
    assert targets["isfyou-builder"]["docker_container"] == "isfyou-builder"
    assert targets["orchestrator"]["allowed_git_prefixes"] == ["orchestrator/"]
    assert targets["orchestrator"]["sync_headers_command"] == "python3 tools/sync_headers.py"

    rp = targets["geo-etl"]["replay_policy"]
    assert rp["spec_id"] == "TOOL-DEVEX-17" and rp["corridor_full_toi"] == "benelux_fr_de"
    assert rp["dual_sentinels"] == ["brussels_ring2_res6", "westhoek_rural_ring1_res6"]
    assert set(rp["excluded_nano_sentinels"]) == {"uccle_churchill", "uccle_commune", "colfontaine_commune"}
    assert "config/ini/exp_build_canonical_packs.ini" in rp["release_closure_exemption"]["allowed_non_devex_files"]
    assert rp["docker_compose_module_exemption"]["forbidden_services"] == ["valhalla", "valhalla-2"]
    for dag_name in ("exports", "infra", "overture"):
        dag_cfg = rp["dags"][dag_name]
        assert dag_cfg["cross_dag_replay"] is False and re.compile(dag_cfg["path_regex"]) is not None
    assert rp["dags"]["exports"]["alt_validation_tokens"] == ["make exp-docs"]
    assert rp["dags"]["iso"]["cross_dag_replay"] is False
    assert set(rp["run_discovery_paths"].keys()) == {
        "perimeters_toi_csv", "routing_cube_ini", "crossborder_perimeters_ini", "overture_manifest_json"
    }

    pub = doc["ssot_publication_contract"]
    assert all(req_k in pub for req_k in _SSOT_PUB_KEYS)
    assert pub["publish_hook_key"] == "ssot_publish_command" and pub["auto_publish_on_lot_done"] is True


def test_export_codebase_tree_and_budget_audit(tmp_path: Path) -> None:
    """[ORCH-ARC-01] Verifies repo_tree generation, AST/NEAR formatting, mixin def caps, and INI fail-fast."""
    assert export_main(["--budget"]) == 0
    assert classify_fractal_category("tests/conftest.py") == "CONFTEST"
    assert classify_fractal_category("docs/ssot/yaml/specs/ORCH_ARC_01.yaml") == "YAML_SPEC"
    assert classify_fractal_category("README.md") is None

    _write_mini_ini(tmp_path, ceil=20)
    near_lines = [
        "# tools/sample_tool.py", '"""[ORCH-ARC-01] Sample tool."""',
        "class SampleRunner:", "    def run(self, x: int) -> int:", "        return x + 1",
        "def helper(a: int) -> int:", "    return a",
    ] + [f"VAL_{i} = {i}" for i in range(11)]
    fixture_files: Dict[str, str] = {
        "tools/sample_tool.py": "\n".join(near_lines) + "\n",
        "Makefile": "# Makefile\ncheck-q:\n\t@true\n",
        "config/sample.yaml": "# config/sample.yaml\nalpha: 1\n",
        "docs/missions/055_ephemeral.md": "# temp\n",
        "tmp/ignored.py": "x = 1\n",
        "data/ignored.py": "x = 1\n",
    }
    for rel, content in fixture_files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    tree_txt = sync_repo_tree(root_dir=tmp_path).read_text(encoding="utf-8")
    assert "tools/sample_tool.py [18/20L!NEAR | def=2/-]" in tree_txt
    assert "tags=[ORCH-ARC-01]" in tree_txt and "  class SampleRunner: run(1)" in tree_txt
    assert "  def helper(1)" in tree_txt and "055_ephemeral.md" not in tree_txt
    assert "tmp/ignored.py" not in tree_txt and "data/ignored.py" not in tree_txt
    assert export_main(["--budget", "--root-dir", str(tmp_path)]) == 0

    over_py = tmp_path / "tools/too_long.py"
    over_py.write_text("\n".join(f"X_{i} = {i}" for i in range(25)) + "\n", encoding="utf-8")
    assert export_main(["--budget", "--root-dir", str(tmp_path)]) == 1
    assert any(r["path"] == "tools/too_long.py" for r in audit_fractal_budgets(tmp_path)["over"])
    over_py.unlink()

    mixin_py = tmp_path / "tools/mixins/sample_mixin.py"
    mixin_py.parent.mkdir(parents=True, exist_ok=True)
    mixin_py.write_text("# tools/mixins/sample_mixin.py\nX = 1\n", encoding="utf-8")
    assert compute_ast_def_budget(mixin_py, "tools/mixins/sample_mixin.py") == (0, 4, "0/4")
    assert export_main(["--budget", "--root-dir", str(tmp_path)]) == 1
    mixin_py.write_text(
        "# tools/mixins/sample_mixin.py\n" + "\n".join(f"def f{i}() -> int:\n    return {i}" for i in range(5)) + "\n",
        encoding="utf-8",
    )
    assert export_main(["--budget", "--root-dir", str(tmp_path)]) == 1
    mixin_py.write_text("# tools/mixins/sample_mixin.py\ndef f0() -> int:\n    return 0\n", encoding="utf-8")
    assert export_main(["--budget", "--root-dir", str(tmp_path)]) == 0

    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        load_fractal_ceilings(tmp_path / "missing_root")
    broken_root = tmp_path / "broken_ini_root"
    (broken_root / "config/ini").mkdir(parents=True, exist_ok=True)
    (broken_root / "config/ini/orchestrator.ini").write_text("[fractal_limits]\nmax_lines_prod = 10\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[ORCH-ARC-01\]"):
        load_fractal_ceilings(broken_root)


def test_sync_headers_realign_preserve_and_cli_no_pythonpath(tmp_path: Path) -> None:
    """[ORCH-ARC-01] Verifies header realignment, shebang/VERSION ID handling, and direct CLI without PYTHONPATH."""
    assert default_prefix(Path("config/ini/orchestrator.ini")) == ("; ", "")
    assert default_prefix(Path("mypy.ini")) == ("# ", "")
    assert default_prefix(Path("page.html")) == ("<!-- ", " -->")
    assert default_prefix(Path("query.sql")) == ("-- ", "")
    assert default_prefix(Path("tools/sync_headers.py")) == ("# ", "")

    validate_file_header("tools/a.py", "# tools/a.py\nx = 1\n")
    validate_file_header("scripts/run.sh", "#!/usr/bin/env bash\n# scripts/run.sh\necho ok\n")
    for bad_content in ("", "# wrong/a.py\n", "# tools/a.py\n# VERSION ID: v1.0\n"):
        with pytest.raises(ValueError, match=r"\[ORCH-ARC-01\]"):
            validate_file_header("tools/a.py", bad_content)
    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        sync_all_headers(tmp_path / "does_not_exist")

    _write_mini_ini(tmp_path, ceil=40)
    files: Dict[str, str] = {
        "tools/mod.py": "# old/mod.py\n# VERSION ID: v0.9\nX = 1\n",
        "tools/__init__.py": "",
        "config/app.yaml": "# wrong/app.yaml\nkey: val\n",
        "config/ini/extra.ini": "; wrong/extra.ini\n[sec]\na = 1\n",
        "scripts/run.sh": "#!/usr/bin/env bash\n# wrong/run.sh\n# VERSION ID: v0.1\necho ok\n",
        "README.md": "# Orchestrator Readme\nBody line\n",
        "docs/prompts/inv_write.txt": "# wrong/inv_write.txt\nKeep untouched\n",
    }
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    orch_root = resolve_orchestrator_root()
    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc_no_tree = subprocess.run(
        [sys.executable, "tools/sync_headers.py", "--no-tree", "--root-dir", str(tmp_path)],
        cwd=str(orch_root), env=clean_env, capture_output=True, text=True, check=False,
    )
    assert proc_no_tree.returncode == 0, proc_no_tree.stderr
    assert (tmp_path / "tools/mod.py").read_text(encoding="utf-8") == "# tools/mod.py\nX = 1\n"
    assert (tmp_path / "tools/__init__.py").read_text(encoding="utf-8") == "# tools/__init__.py\n"
    assert (tmp_path / "config/app.yaml").read_text(encoding="utf-8") == "# config/app.yaml\nkey: val\n"
    assert (tmp_path / "config/ini/extra.ini").read_text(encoding="utf-8") == "; config/ini/extra.ini\n[sec]\na = 1\n"
    assert (tmp_path / "scripts/run.sh").read_text(encoding="utf-8") == "#!/usr/bin/env bash\n# scripts/run.sh\necho ok\n"
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "# Orchestrator Readme\nBody line\n"
    assert (tmp_path / "docs/prompts/inv_write.txt").read_text(encoding="utf-8") == "# wrong/inv_write.txt\nKeep untouched\n"
    assert not (tmp_path / "tmp/repo_tree.txt").exists()

    proc_with_tree = subprocess.run(
        [sys.executable, "tools/sync_headers.py", "--root-dir", str(tmp_path)],
        cwd=str(orch_root), env=clean_env, capture_output=True, text=True, check=False,
    )
    assert proc_with_tree.returncode == 0, proc_with_tree.stderr
    assert (tmp_path / "tmp/repo_tree.txt").is_file()
    assert sync_headers_main(["--no-tree", "--root-dir", str(tmp_path)]) == 0


def test_makefile_targets_wired_without_inline_snippets() -> None:
    """[ORCH-ARC-01] Verifies Makefile 20 QA/OM/batch targets, make -n probes, governance parity, and CUTOVER_RUNBOOK."""
    orch_root = resolve_orchestrator_root()
    mk_txt = (orch_root / "Makefile").read_text(encoding="utf-8")
    assert mk_txt.splitlines()[0] == "# Makefile"
    qa_targets = ("help", "mypy", "test", "sync-headers", "budget", "tree", "check-q", "clean")
    cli_targets = (
        "om-read", "om-plan", "om-write", "om-lint", "batch-plan", "batch-status",
        "batch-resume", "batch-stop", "batch-cancel", "batch-archive", "batch-export-reports", "batch-agy-clean",
    )
    m_phony = re.search(r"(?m)^\.PHONY:((?:.*\\\n)*.*)$", mk_txt)
    assert m_phony is not None
    phony_tokens = set(m_phony.group(1).replace("\\", " ").split())
    for tgt in qa_targets + cli_targets:
        assert tgt in phony_tokens, f"Missing '{tgt}' in .PHONY"
        assert re.search(rf"(?m)^{re.escape(tgt)}:", mk_txt), f"Missing rule '{tgt}:' in Makefile"
    for tok in (
        "tools/sync_headers.py --no-tree", "tools/export_codebase.py --budget",
        "tools/export_codebase.py --tree-only", "check-q: budget mypy test",
        "tools/om_manager.py", "tools/batch_scheduler.py", "--om-targets", "--target",
    ):
        assert tok in mk_txt, f"Missing '{tok}' in Makefile"
    assert "$(PYTHON) -c" not in mk_txt and "python3 -c" not in mk_txt

    help_p = subprocess.run(["make", "help"], cwd=str(orch_root), capture_output=True, text=True, check=False)
    assert help_p.returncode == 0, help_p.stderr
    assert all(tgt in help_p.stdout for tgt in qa_targets + cli_targets)

    probes = (
        (["make", "-n", "batch-plan", "ids=001", "target=orchestrator", "om_targets=001,002"],
         ('tools/batch_scheduler.py plan --ids "001"', '--target "orchestrator"', '--om-targets "001,002"', "--bg")),
        (["make", "-n", "om-read", "slug=sample_audit", "target=orchestrator", "dryrun=1"],
         ('SLUG="sample_audit"', 'tools/om_manager.py read --slug "$SLUG"', '--target "orchestrator"', "--dryrun")),
        (["make", "-n", "batch-agy-clean", "keep_recent=50", "dry_run=1"],
         ("tools/batch_scheduler.py agy-clean", '--keep-recent "50"', "--dry-run")),
        (["make", "-n", "batch-status", "lot=334.5"], ("tools/batch_scheduler.py status", '--lot "334.5"')),
    )
    for cmd, expected_tokens in probes:
        proc = subprocess.run(cmd, cwd=str(orch_root), capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"{cmd} failed: {proc.stderr}"
        for tok in expected_tokens:
            assert tok in proc.stdout, f"Expected '{tok}' in `{cmd}` output:\n{proc.stdout}"

    mp_doc = yaml.safe_load((orch_root / "meta_prompt.yaml").read_text(encoding="utf-8"))
    assert mp_doc["ssot_governance"]["active_specs"] == ["ORCH-ARC-01", "ORCH-BATCH-01", "ORCH-AGY-01"]
    assert mp_doc["ssot_governance"]["planned_specs"] == [] and mp_doc["paths"]["cutover_runbook"] == "docs/CUTOVER_RUNBOOK.md"
    routing_blob = str(mp_doc["cli_investigation_routing"])
    assert all(tgt in routing_blob for tgt in cli_targets + ("om_targets=",))

    agents_txt = (orch_root / "AGENTS.md").read_text(encoding="utf-8")
    assert all(tok in agents_txt for tok in ("ORCH-ARC-01", "ORCH-BATCH-01", "ORCH-AGY-01", "CUTOVER_RUNBOOK.md", "verify_workspace_trusted()"))
    assert "status: planned" not in agents_txt

    rb_txt = (orch_root / "docs/CUTOVER_RUNBOOK.md").read_text(encoding="utf-8")
    assert rb_txt.strip() and rb_txt.splitlines()[0] == "<!-- docs/CUTOVER_RUNBOOK.md -->"
