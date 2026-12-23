# tests/test_bootstrap_smoke.py
"""Bootstrap smoke test validating the autonomous isfyou-builder skeleton and prompt contracts."""

from pathlib import Path
import re
from typing import Dict, List, Tuple
import pytest
import yaml


def test_bootstrap_smoke() -> None:
    """Verify all 21 bootstrap files, Docker/QA hygiene, governance YAML, and prompt invariants."""
    module_root = Path(__file__).resolve().parent.parent

    non_doc_files: Tuple[str, ...] = (
        "Dockerfile",
        "requirements.txt",
        "mypy.ini",
        "pytest.ini",
        ".gitignore",
        ".dockerignore",
        "Makefile",
        "config/agent_harness_contract.yaml",
        "AGENTS.md",
        "meta_prompt.yaml",
        "tests/test_bootstrap_smoke.py",
    )
    doc_files: Tuple[str, ...] = (
        "docs/ssot/prompt_initio.txt",
        "docs/prompts/om_read.txt",
        "docs/prompts/om_plan.txt",
        "docs/prompts/om_write.txt",
        "docs/prompts/inv_read.txt",
        "docs/prompts/inv_plan.txt",
        "docs/prompts/inv_write.txt",
        "docs/prompts/run_read.txt",
        "docs/prompts/run_plan.txt",
        "docs/prompts/run_write.txt",
    )
    all_files: Tuple[str, ...] = non_doc_files + doc_files
    assert len(non_doc_files) == 11
    assert len(doc_files) == 10
    assert len(all_files) == 21
    missing = [rel for rel in all_files if not (module_root / rel).is_file()]
    if missing:
        pytest.fail(f"Missing bootstrap skeleton file(s): {missing}")

    # 1. Dockerfile hygiene: Python 3.11 slim, pinned AGY 1.5.30 SHA-512, ubuntu 1000, zero awscli/git
    dockerfile_txt = (module_root / "Dockerfile").read_text(encoding="utf-8")
    for token in (
        "FROM python:3.11-slim-bookworm",
        "AGY_VERSION=1.5.30",
        "sha512sum",
        "ubuntu",
        "1000",
        "rsync",
    ):
        assert token in dockerfile_txt, f"Missing expected token '{token}' in Dockerfile"
    dockerfile_lower = dockerfile_txt.lower()
    assert "aws-cli" not in dockerfile_lower and "awscli" not in dockerfile_lower
    assert re.search(r"\bgit\b", dockerfile_lower) is None

    # 2. Python QA & ignore files
    req_lines = [
        ln.strip()
        for ln in (module_root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    expected_reqs: List[str] = [
        "Jinja2==3.1.6",
        "PyYAML==6.0.3",
        "pytest==9.1.1",
        "pytest-sugar==1.1.1",
        "mypy==2.4.0",
    ]
    assert req_lines == expected_reqs

    mypy_txt = (module_root / "mypy.ini").read_text(encoding="utf-8")
    assert "[mypy]" in mypy_txt and "^data|^tmp" in mypy_txt
    pytest_txt = (module_root / "pytest.ini").read_text(encoding="utf-8")
    assert "[pytest]" in pytest_txt and "testpaths = tests" in pytest_txt

    for ignore_rel in (".gitignore", ".dockerignore"):
        ignore_lines = [
            ln.strip()
            for ln in (module_root / ignore_rel).read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        assert "*.csv" not in ignore_lines, f"Bare '*.csv' rule forbidden in {ignore_rel}"

    # 3. Autonomous Makefile (zero docker exec, 5 targets, clean preserves tmp/)
    makefile_txt = (module_root / "Makefile").read_text(encoding="utf-8")
    assert "docker exec" not in makefile_txt
    for target in ("help", "mypy", "test", "check-q", "clean"):
        assert re.search(rf"^{re.escape(target)}:", makefile_txt, re.MULTILINE) is not None
    clean_match = re.search(r"^clean:\n((?:\t.*\n?)+)", makefile_txt, re.MULTILINE)
    assert clean_match is not None and "tmp" not in clean_match.group(1)

    # 4. AGENTS.md governance & IP/AWS confinement
    agents_path = module_root / "AGENTS.md"
    agents_txt = agents_path.read_text(encoding="utf-8")
    assert len(agents_txt.encode("utf-8")) <= 8000
    assert "build-private" not in agents_txt
    for token in ("build-public", "build-datarade", "v1.03", "b747-lot320.5", "~/.aws", "AWS_*"):
        assert token in agents_txt, f"Missing expected token '{token}' in AGENTS.md"

    # 5. meta_prompt.yaml & config/agent_harness_contract.yaml validity
    meta_path = module_root / "meta_prompt.yaml"
    meta_txt = meta_path.read_text(encoding="utf-8")
    assert len(meta_txt.splitlines()) <= 135
    assert len(meta_txt.encode("utf-8")) <= 14000
    meta_doc = yaml.safe_load(meta_txt)
    assert isinstance(meta_doc, dict)
    for key in ("document", "ai_directives", "ast_symbol_tree_guide", "cli_investigation_routing", "paths", "agent_harness_contract"):
        assert key in meta_doc, f"Missing top-level key '{key}' in meta_prompt.yaml"
    assert meta_doc["ast_symbol_tree_guide"]["path"] == "/app/tmp/repo_tree.txt"
    assert "/app/tmp/repo_tree.txt" in meta_txt

    contract_path = module_root / "config/agent_harness_contract.yaml"
    contract_txt = contract_path.read_text(encoding="utf-8")
    contract_doc = yaml.safe_load(contract_txt)
    assert isinstance(contract_doc, dict)
    auto_cfg = contract_doc["auto_spawn_read_only_contract"]
    assert auto_cfg["target"] == "isfyou-builder"
    assert auto_cfg["manifest_markers"]["start"] == "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
    assert auto_cfg["manifest_markers"]["end"] == "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
    tpl_doc = yaml.safe_load(str(auto_cfg["yaml_template"]))
    assert isinstance(tpl_doc, dict) and tpl_doc["mode"] == "WRITE_COMMIT"
    tpl_mission = tpl_doc["missions"][0]
    assert tpl_mission["target"] == "isfyou-builder"
    assert tpl_mission["requires_etl_replay"] is False
    assert tpl_mission["validation_cmd"] == "make check-q"
    scope_cfg = contract_doc["module_scope_contract"]
    assert scope_cfg["target"] == "isfyou-builder"
    assert scope_cfg["requires_etl_replay"] is False
    assert scope_cfg["validation_cmd"] == "make check-q"

    # 6. docs/ssot/prompt_initio.txt markers & size budget
    initio_txt = (module_root / "docs/ssot/prompt_initio.txt").read_text(encoding="utf-8")
    assert len(initio_txt.encode("utf-8")) < 2500
    assert "DÉBUT ZONE CUSTOM : MISSION BRIEF" in initio_txt
    assert "FIN ZONE CUSTOM : MISSION BRIEF" in initio_txt

    # 7. OM templates (4-line header, 6 canonical sections in order, zero git commands)
    git_cmd_re = re.compile(
        r"\bgit\s+(?:status|log|diff|add|commit|push|pull|checkout|reset|branch|fetch|merge|rebase|rev-parse|clone)\b"
    )
    canonical_sections: List[str] = [
        "Contexte",
        "Faits & Mesures",
        "Rapports Sources",
        "Objectif & Invariants",
        "Pistes d'Exploration",
        "Validation",
    ]
    om_expected: Dict[str, Tuple[str, str]] = {
        "docs/prompts/om_read.txt": ("READ_ONLY", "FORBIDDEN"),
        "docs/prompts/om_plan.txt": ("READ_ONLY_PLAN", "FORBIDDEN"),
        "docs/prompts/om_write.txt": ("WRITE_COMMIT", "ALLOWED"),
    }
    for rel, (mode, mutations) in om_expected.items():
        om_txt = (module_root / rel).read_text(encoding="utf-8")
        assert len(om_txt.encode("utf-8")) < 2500
        om_lines = om_txt.splitlines()
        assert om_lines[0] == "# docs/missions/<id>_<slug>.md"
        assert om_lines[1] == f"# Mission <id> [{mode}] — <Titre>"
        assert om_lines[2] == f"<!-- MODE: {mode} | MUTATIONS: {mutations} | DELIVERABLE: final_report.md -->"
        assert om_lines[3] == f"<!-- OM_TEMPLATE: {Path(rel).stem} -->"
        found_sections = re.findall(r"^##\s+(.+?)\s*$", om_txt, re.MULTILINE)
        assert found_sections == canonical_sections, f"Invalid section order in {rel}: {found_sections}"
        assert git_cmd_re.search(om_txt) is None, f"Forbidden git command found in {rel}"

    # 8. Ad-hoc inv/run prompts (KV-cache static prefix > 85%, zero git/geo-etl tools, suffix placeholders)
    forbidden_parent_tools: Tuple[str, ...] = (
        "sync_headers.py",
        "make tree",
        "make budget",
        "make iso-activate",
        "make etl",
    )
    prompt_placeholders: Dict[str, Tuple[str, ...]] = {
        "docs/prompts/inv_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{DRAFT_CONTENT}"),
        "docs/prompts/inv_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}", "{DRAFT_CONTENT}"),
        "docs/prompts/inv_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{DRAFT_CONTENT}"),
        "docs/prompts/run_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"),
        "docs/prompts/run_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}"),
        "docs/prompts/run_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"),
    }
    for rel, required_ph in prompt_placeholders.items():
        p_txt = (module_root / rel).read_text(encoding="utf-8")
        assert len(p_txt.encode("utf-8")) < 2500, f"{rel} exceeds 2500 B"
        assert p_txt.startswith("[TÉLÉMÉTRIE DÉBUT]"), f"{rel} must start with [TÉLÉMÉTRIE DÉBUT]"
        assert git_cmd_re.search(p_txt) is None, f"Forbidden git command in {rel}"
        for bad_tool in forbidden_parent_tools:
            assert bad_tool not in p_txt, f"Forbidden geo-etl tool '{bad_tool}' in {rel}"
        for req_tok in ("START_TS", "END_TS", "Single-Writer", "/app/tmp/repo_tree.txt", "[TÉLÉMÉTRIE FIN]"):
            assert req_tok in p_txt, f"Missing '{req_tok}' in {rel}"
        assert "\n- BUILD=" in p_txt, f"Missing '\\n- BUILD=' delimiter in {rel}"
        static_prefix, dynamic_suffix = p_txt.split("\n- BUILD=", 1)
        assert "[TÉLÉMÉTRIE FIN]" in static_prefix, f"[TÉLÉMÉTRIE FIN] must precede '\\n- BUILD=' in {rel}"
        assert re.search(r"\{[A-Z0-9_]+\}", static_prefix) is None, f"Dynamic placeholder leaked into static prefix of {rel}"
        static_ratio = len(static_prefix) / len(p_txt)
        assert static_ratio > 0.85, f"Static prefix ratio too low in {rel}: {static_ratio:.3f}"
        full_suffix = "\n- BUILD=" + dynamic_suffix
        for ph in required_ph:
            assert ph in full_suffix, f"Missing suffix placeholder '{ph}' in {rel}"
