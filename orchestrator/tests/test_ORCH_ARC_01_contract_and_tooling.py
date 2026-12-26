# tests/test_ORCH_ARC_01_contract_and_tooling.py
"""[ORCH-ARC-01] Hermetic tests for agent_harness_contract.yaml, export_codebase.py, sync_headers.py, and Makefile."""

import os, re, subprocess, sys
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple
import pytest, yaml

from tools.base_tool import resolve_orchestrator_root
from tools.export_codebase import audit_fractal_budgets, classify_fractal_category, compute_ast_def_budget, load_fractal_ceilings, main as export_main, sync_repo_tree
from tools.sync_headers import default_prefix, main as sync_headers_main, sync_all_headers, validate_file_header

_CANONICAL_TARGET_KEYS: Tuple[str, ...] = ("root_rel", "missions_rel", "allowed_git_prefixes", "forbidden_git_prefixes", "docker_container", "supports_etl_replay", "qa_command", "qa_stamp_command", "smoke_command", "tree_command", "sync_headers_command", "ssot_publish_command", "pythonpath_rel", "prompts_rel")
_SSOT_PUB_KEYS: Tuple[str, ...] = ("spec_id", "master_repo", "output_rel_dir", "index_filename", "manifest_filename", "auto_publish_on_lot_done", "default_scope", "pin_symlink_active", "trigger_path_prefixes", "trigger_exact_files", "consumer_pin_schema", "publish_hook_key")
_MAKE_CMD_KEYS: Tuple[str, ...] = ("tree_command", "qa_command", "qa_stamp_command", "smoke_command", "sync_headers_command", "ssot_publish_command")


def _write_mini_ini(root: Path, ceil: int = 20) -> None:
    ini = root / "config/ini/orchestrator.ini"
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_text(f"; config/ini/orchestrator.ini\n[fractal_limits]\nmax_lines_python = {ceil}\nmax_lines_prod = {ceil}\nmax_lines_tools = {ceil}\nmax_lines_test = {ceil}\nmax_lines_ini = {ceil}\nmax_lines_conftest = {max(1, ceil // 2)}\nmax_lines_yaml_spec = {max(1, ceil // 2)}\n", encoding="utf-8")


def test_agent_harness_contract_schema_and_replay_policy() -> None:
    """[ORCH-ARC-01] Validates all 3 sections, 14 target keys, angle-free yaml_template, and geo-etl replay_policy."""
    raw = (resolve_orchestrator_root() / "config/agent_harness_contract.yaml").read_text(encoding="utf-8")
    assert raw.splitlines()[0] == "# config/agent_harness_contract.yaml"
    doc = yaml.safe_load(raw)
    assert isinstance(doc, dict) and set(doc.keys()) == {"auto_spawn_read_only_contract", "workspace_targets", "ssot_publication_contract"}

    auto_c = doc["auto_spawn_read_only_contract"]
    assert auto_c["spec_id"] == "ORCH-BATCH-01" and auto_c["parent_spec_id"] == "TOOL-DEVEX-07"
    assert auto_c["no_op_clean_status"] == "NO_OP_CLEAN" and auto_c["no_op_clean_rule"].strip()
    assert auto_c["max_spawn_depth"] == 1 and auto_c["max_non_doc_files_normative"] == 12 and auto_c["max_non_doc_files_fail_fast"] == 15
    assert auto_c["manifest_markers"] == {"start": "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->", "end": "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"}
    tpl = auto_c["yaml_template"]
    assert isinstance(tpl, str) and "<" not in tpl and ">" not in tpl and all(tok in tpl for tok in ("NO_OP_CLEAN", "{slug}", "{validation_cmd}"))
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
    assert targets["geo-etl"]["supports_etl_replay"] is True and targets["isfyou-builder"]["docker_container"] == "isfyou-builder"
    assert targets["orchestrator"]["allowed_git_prefixes"] == ["orchestrator/"] and targets["orchestrator"]["sync_headers_command"] == "python3 tools/sync_headers.py"

    rp = targets["geo-etl"]["replay_policy"]
    assert rp["spec_id"] == "TOOL-DEVEX-17" and rp["corridor_full_toi"] == "benelux_fr_de"
    assert rp["dual_sentinels"] == ["brussels_ring2_res6", "westhoek_rural_ring1_res6"]
    assert set(rp["excluded_nano_sentinels"]) == {"uccle_churchill", "uccle_commune", "colfontaine_commune"}
    assert "README.md" in rp["devex_exact_files"] and "config/ini/exp_build_canonical_packs.ini" in rp["release_closure_exemption"]["allowed_non_devex_files"]
    assert rp["docker_compose_module_exemption"]["forbidden_services"] == ["valhalla", "valhalla-2"]
    for dag_name in ("exports", "infra", "overture"):
        dag_cfg = rp["dags"][dag_name]
        assert dag_cfg["cross_dag_replay"] is False and re.compile(dag_cfg["path_regex"]) is not None
    assert rp["dags"]["exports"]["alt_validation_tokens"] == ["make exp-docs"] and rp["dags"]["iso"]["cross_dag_replay"] is False
    assert set(rp["run_discovery_paths"].keys()) == {"perimeters_toi_csv", "routing_cube_ini", "crossborder_perimeters_ini", "overture_manifest_json"}

    pub = doc["ssot_publication_contract"]
    assert all(req_k in pub for req_k in _SSOT_PUB_KEYS) and pub["publish_hook_key"] == "ssot_publish_command" and pub["auto_publish_on_lot_done"] is True


def test_export_codebase_tree_and_budget_audit(tmp_path: Path) -> None:
    """[ORCH-ARC-01] Verifies repo_tree generation, AST/NEAR formatting, mixin def caps, and INI fail-fast."""
    assert export_main(["--budget"]) == 0
    for sample, cat in (("tests/conftest.py", "CONFTEST"), ("docs/ssot/yaml/specs/ORCH_ARC_01.yaml", "YAML_SPEC"), ("README.md", None)):
        assert classify_fractal_category(sample) == cat

    _write_mini_ini(tmp_path, ceil=20)
    near_lines = ["# tools/sample_tool.py", '"""[ORCH-ARC-01] Sample tool."""', "class SampleRunner:", "    def run(self, x: int) -> int:", "        return x + 1", "def helper(a: int) -> int:", "    return a", *[f"VAL_{i} = {i}" for i in range(11)]]
    fixture_files: Dict[str, str] = {"tools/sample_tool.py": "\n".join(near_lines) + "\n", "Makefile": "# Makefile\ncheck-q:\n\t@true\n", "config/sample.yaml": "# config/sample.yaml\nalpha: 1\n", "docs/missions/055_ephemeral.md": "# temp\n", "tmp/ignored.py": "x = 1\n", "data/ignored.py": "x = 1\n"}
    for rel, content in fixture_files.items():
        p = tmp_path / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(content, encoding="utf-8")
    tree_txt = sync_repo_tree(root_dir=tmp_path).read_text(encoding="utf-8")
    assert all(exp in tree_txt for exp in ("tools/sample_tool.py [18/20L!NEAR | def=2/-]", "tags=[ORCH-ARC-01]", "  class SampleRunner: run(1)", "  def helper(1)"))
    assert all(exc not in tree_txt for exc in ("055_ephemeral.md", "tmp/ignored.py", "data/ignored.py"))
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
    mixin_py.write_text("# tools/mixins/sample_mixin.py\n" + "\n".join(f"def f{i}() -> int:\n    return {i}" for i in range(5)) + "\n", encoding="utf-8")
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
    for sample_p, expected_pfx in (("config/ini/orchestrator.ini", ("; ", "")), ("mypy.ini", ("# ", "")), ("page.html", ("<!-- ", " -->")), ("query.sql", ("-- ", "")), ("tools/sync_headers.py", ("# ", ""))):
        assert default_prefix(Path(sample_p)) == expected_pfx
    validate_file_header("tools/a.py", "# tools/a.py\nx = 1\n")
    validate_file_header("scripts/run.sh", "#!/usr/bin/env bash\n# scripts/run.sh\necho ok\n")
    for bad_content in ("", "# wrong/a.py\n", "# tools/a.py\n# VERSION ID: v1.0\n"):
        with pytest.raises(ValueError, match=r"\[ORCH-ARC-01\]"):
            validate_file_header("tools/a.py", bad_content)
    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        sync_all_headers(tmp_path / "does_not_exist")

    _write_mini_ini(tmp_path, ceil=40)
    fixtures: Dict[str, Tuple[str, str]] = {
        "tools/mod.py": ("# old/mod.py\n# VERSION ID: v0.9\nX = 1\n", "# tools/mod.py\nX = 1\n"),
        "tools/__init__.py": ("", "# tools/__init__.py\n"),
        "config/app.yaml": ("# wrong/app.yaml\nkey: val\n", "# config/app.yaml\nkey: val\n"),
        "config/ini/extra.ini": ("; wrong/extra.ini\n[sec]\na = 1\n", "; config/ini/extra.ini\n[sec]\na = 1\n"),
        "scripts/run.sh": ("#!/usr/bin/env bash\n# wrong/run.sh\n# VERSION ID: v0.1\necho ok\n", "#!/usr/bin/env bash\n# scripts/run.sh\necho ok\n"),
        "README.md": ("# Orchestrator Readme\nBody line\n", "# Orchestrator Readme\nBody line\n"),
        "docs/prompts/inv_write.txt": ("# wrong/inv_write.txt\nKeep untouched\n", "# wrong/inv_write.txt\nKeep untouched\n"),
    }
    for rel, (before, _) in fixtures.items():
        p = tmp_path / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(before, encoding="utf-8")

    orch_root = resolve_orchestrator_root()
    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc_no_tree = subprocess.run([sys.executable, "tools/sync_headers.py", "--no-tree", "--root-dir", str(tmp_path)], cwd=str(orch_root), env=clean_env, capture_output=True, text=True, check=False)
    assert proc_no_tree.returncode == 0, proc_no_tree.stderr
    for rel, (_, after) in fixtures.items():
        assert (tmp_path / rel).read_text(encoding="utf-8") == after
    assert not (tmp_path / "tmp/repo_tree.txt").exists()

    proc_with_tree = subprocess.run([sys.executable, "tools/sync_headers.py", "--root-dir", str(tmp_path)], cwd=str(orch_root), env=clean_env, capture_output=True, text=True, check=False)
    assert proc_with_tree.returncode == 0, proc_with_tree.stderr
    assert (tmp_path / "tmp/repo_tree.txt").is_file()
    assert sync_headers_main(["--no-tree", "--root-dir", str(tmp_path)]) == 0


def test_makefile_targets_wired_without_inline_snippets() -> None:
    """[ORCH-ARC-01] Verifies Makefile 20 QA/OM/batch targets, make -n probes, governance parity, and CUTOVER_RUNBOOK."""
    orch_root = resolve_orchestrator_root()
    mk_txt = (orch_root / "Makefile").read_text(encoding="utf-8")
    assert mk_txt.splitlines()[0] == "# Makefile"
    qa_targets = ("help", "mypy", "test", "sync-headers", "budget", "tree", "check-q", "clean")
    cli_targets = ("om-read", "om-plan", "om-write", "om-lint", "batch-plan", "batch-status", "batch-resume", "batch-stop", "batch-cancel", "batch-archive", "batch-export-reports", "batch-agy-clean")
    m_phony = re.search(r"(?m)^\.PHONY:((?:.*\\\n)*.*)$", mk_txt)
    assert m_phony is not None
    phony_tokens = set(m_phony.group(1).replace("\\", " ").split())
    for tgt in qa_targets + cli_targets:
        assert tgt in phony_tokens and re.search(rf"(?m)^{re.escape(tgt)}:", mk_txt), f"Missing '{tgt}' in Makefile/.PHONY"
    assert all(tok in mk_txt for tok in ("tools/sync_headers.py --no-tree", "tools/export_codebase.py --budget", "tools/export_codebase.py --tree-only", "check-q: budget mypy test", "tools/om_manager.py", "tools/batch_scheduler.py", "--om-targets", "--target"))
    assert re.search(r"(?m)^PYTHON\s*:=\s*python3 -P$", mk_txt) is not None and mk_txt.count("$(PYTHON)") == 19 and re.findall(r"(?m)^\t.*\bpython3\b", mk_txt) == []
    assert "$(PYTHON) -c" not in mk_txt and "python3 -c" not in mk_txt
    help_p = subprocess.run(["make", "help"], cwd=str(orch_root), capture_output=True, text=True, check=False)
    assert help_p.returncode == 0 and all(tgt in help_p.stdout for tgt in qa_targets + cli_targets) and 'om_targets="002,004|all"' in help_p.stdout
    probes = (
        (["make", "-n", "check-q"], ("python3 -P tools/export_codebase.py --budget", "python3 -P -m mypy", "python3 -P -m pytest")),
        (["make", "-n", "batch-plan", "ids=001", "target=orchestrator", "om_targets=001,002"], ('python3 -P tools/batch_scheduler.py plan --ids "001"', '--target "orchestrator"', '--om-targets "001,002"', "--bg")),
        (["make", "-n", "batch-plan", "ids=001", "target=orchestrator", "om_targets=all"], ('python3 -P tools/batch_scheduler.py plan --ids "001"', '--target "orchestrator"', '--om-targets "all"', "--bg")),
        (["make", "-n", "om-read", "slug=sample_audit", "target=orchestrator", "dryrun=1"], ('SLUG="sample_audit"', 'python3 -P tools/om_manager.py read --slug "$SLUG"', '--target "orchestrator"', "--dryrun")),
        (["make", "-n", "batch-agy-clean", "keep_recent=50", "dry_run=1", "prune_orphans=1", "min_age_hours=48"], ("python3 -P tools/batch_scheduler.py agy-clean", '--keep-recent "50"', "--dry-run", "--prune-orphan-brains", '--min-age-hours "48"')),
        (["make", "-n", "batch-status", "lot=334.5"], ("python3 -P tools/batch_scheduler.py status", '--lot "334.5"')),
    )
    for cmd, expected_tokens in probes:
        proc = subprocess.run(cmd, cwd=str(orch_root), capture_output=True, text=True, check=False)
        assert proc.returncode == 0 and all(tok in proc.stdout for tok in expected_tokens), f"{cmd} failed: {proc.stderr}\n{proc.stdout}"
    mp_doc = yaml.safe_load((orch_root / "meta_prompt.yaml").read_text(encoding="utf-8"))
    assert mp_doc["ssot_governance"]["active_specs"] == ["ORCH-ARC-01", "ORCH-BATCH-01", "ORCH-AGY-01"] and mp_doc["ssot_governance"]["planned_specs"] == [] and mp_doc["paths"]["cutover_runbook"] == "docs/CUTOVER_RUNBOOK.md"
    assert all(tgt in str(mp_doc["cli_investigation_routing"]) for tgt in cli_targets + ("om_targets=",))
    agents_txt = (orch_root / "AGENTS.md").read_text(encoding="utf-8")
    assert all(tok in agents_txt for tok in ("ORCH-ARC-01", "ORCH-BATCH-01", "ORCH-AGY-01", "CUTOVER_RUNBOOK.md", "verify_workspace_trusted()")) and "status: planned" not in agents_txt
    rb_txt = (orch_root / "docs/CUTOVER_RUNBOOK.md").read_text(encoding="utf-8")
    assert rb_txt.strip() and rb_txt.splitlines()[0] == "<!-- docs/CUTOVER_RUNBOOK.md -->"


def _collect_make_targets(target_root: Path) -> Set[str]:
    """[ORCH-ARC-01] Collects explicit Make targets from Makefile and recursively included .mk files."""
    makefile = target_root / "Makefile"
    if not makefile.is_file():
        raise FileNotFoundError(f"[ORCH-ARC-01] Missing Makefile: {makefile}")
    targets: Set[str] = set()
    visited: Set[Path] = set()
    stack: List[Path] = [makefile.resolve()]
    while stack:
        cur = stack.pop()
        if cur in visited or not cur.is_file():
            continue
        visited.add(cur)
        txt = cur.read_text(encoding="utf-8")
        for m in re.finditer(r"(?m)^([A-Za-z0-9_.-]+(?:\s+[A-Za-z0-9_.-]+)*)\s*:(?![=:])", txt):
            targets.update(tok for tok in m.group(1).split() if not tok.startswith("."))
        for m in re.finditer(r"(?m)^\s*(?:-include|sinclude|include)\s+(.+)$", txt):
            stack.extend((target_root / inc).resolve() for inc in m.group(1).split("#", 1)[0].split())
    return targets


def _audit_contract_make_commands(contract: Dict[str, Any], repo_root: Path) -> List[str]:
    """[ORCH-ARC-01] Audits declared contract make commands against each target Makefile/include tree."""
    errs: List[str] = []
    for t_name, spec in contract["workspace_targets"]["targets"].items():
        t_root = (repo_root / spec["root_rel"]).resolve()
        if not (t_root / "Makefile").is_file():
            errs.append(f"{t_name}: missing Makefile in {t_root}")
            continue
        defined = _collect_make_targets(t_root)
        for key in _MAKE_CMD_KEYS:
            cmd = spec[key] if key in spec else None
            toks = cmd.split() if isinstance(cmd, str) else []
            if not toks or toks[0] != "make":
                continue
            for tgt in (t for t in toks[1:] if not t.startswith("-") and "=" not in t):
                if tgt not in defined:
                    errs.append(f"{t_name}.{key}: missing make target '{tgt}'")
    return errs


def test_contract_make_commands_exist_in_target_makefiles(tmp_path: Path) -> None:
    """[ORCH-ARC-01] Verifies multi-target contract make commands exist on real repo and lot356.0 fixture."""
    orch_root = resolve_orchestrator_root()
    repo_root = orch_root.parent
    contract = yaml.safe_load((orch_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
    assert _audit_contract_make_commands(contract, repo_root) == []
    for t_name in ("geo-etl", "orchestrator", "isfyou-builder"):
        t_root = (repo_root / contract["workspace_targets"]["targets"][t_name]["root_rel"]).resolve()
        assert {"tree", "check-q"} <= _collect_make_targets(t_root), f"Missing tree/check-q on '{t_name}'"

    mini_root = tmp_path / "modules/isfyou-builder"
    (mini_root / "makefiles").mkdir(parents=True)
    (mini_root / "Makefile").write_text("include makefiles/00_helpers.mk\n", encoding="utf-8")
    mk_helpers = mini_root / "makefiles/00_helpers.mk"
    mk_helpers.write_text(".PHONY: check-q\ncheck-q:\n\t@true\n", encoding="utf-8")
    mini_contract: Dict[str, Any] = {"workspace_targets": {"targets": {"isfyou-builder": {"root_rel": "modules/isfyou-builder", "tree_command": "make tree", "qa_command": "make check-q", "qa_stamp_command": None, "smoke_command": None, "sync_headers_command": None, "ssot_publish_command": "python3 tools/publish_ssot.py"}}}}
    errs = _audit_contract_make_commands(mini_contract, tmp_path)
    assert len(errs) == 1 and all(tok in errs[0] for tok in ("isfyou-builder", "tree_command", "tree"))
    mk_helpers.write_text(".PHONY: check-q tree\ncheck-q:\n\t@true\ntree:\n\t@true\n", encoding="utf-8")
    assert _audit_contract_make_commands(mini_contract, tmp_path) == []
