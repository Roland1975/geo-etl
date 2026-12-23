# tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py
"""[BUILDER-DEVEX-01] Autonomous container/QA harness, prompt KV-cache, and generic OM 001..005 contracts."""

from pathlib import Path
import re
from typing import Dict, List, Tuple
import pytest
import yaml

from config.settings import load_config

MODULE_ROOT = Path(__file__).resolve().parent.parent
GIT_CMD_RE = re.compile(
    r"\bgit\s+(?:status|log|diff|add|commit|push|pull|checkout|reset|branch|fetch|merge|rebase|rev-parse|clone)\b"
)
CANONICAL_SECTIONS: List[str] = [
    "Contexte", "Faits & Mesures", "Rapports Sources",
    "Objectif & Invariants", "Pistes d'Exploration", "Validation",
]
LEGACY_PRIVATE_TARGET = "build" + "-private"
FORBIDDEN_PARENT_TOOLS: Tuple[str, ...] = (
    "sync_headers.py", "make tree", "make budget", "make iso-activate", "make etl",
)
OBSOLETE_RELEASE_RE = re.compile(r"\bv1\.03(?![.\d])")
OBSOLETE_BUILD_RE = re.compile(r"\bb747-lot320\.5\b")
EXPLICIT_COUPLE_RE = re.compile(r"\(v\d+\.\d+(?:\.\d+)?,\s*b\d+-lot\d+(?:\.\d+)?\)")
PLACEHOLDER_RE = re.compile(r"<\s*[àa]\s+compl[ée]ter", re.IGNORECASE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
ANGLE_PLACEHOLDER_RE = re.compile(r"<[A-Za-zÀ-ÿ0-9_][A-Za-zÀ-ÿ0-9_.|/\s-]*>")
HARDCODED_VERSION_OR_BUILD_RE = re.compile(r"(?<![A-Za-z0-9])(?:v\d+\.\d+(?:\.\d+)?|b\d+-lot\d+(?:\.\d+)?)(?![0-9])")


def _active_upstream_couple() -> str:
    """Return the active locked upstream (release_id, build_id) tuple from portal_build.ini."""
    cfg = load_config(MODULE_ROOT)
    return f"({cfg['sources.release_id']}, {cfg['sources.build_id']})"


def test_BUILDER_DEVEX_01_container_makefile_and_governance() -> None:
    """Validate container files, modular Makefiles, AGENTS.md, meta_prompt.yaml, and harness contract."""
    assert not (MODULE_ROOT / "tests/test_bootstrap_smoke.py").exists()

    required_files: Tuple[str, ...] = (
        "Dockerfile", "requirements.txt", "mypy.ini", "pytest.ini", ".gitignore", ".dockerignore",
        "Makefile", "makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk",
        "config/agent_harness_contract.yaml", "AGENTS.md", "meta_prompt.yaml",
        "docs/ssot/prompt_initio.txt", "docs/ssot/yaml/specs/00_document.yaml",
        "docs/prompts/om_read.txt", "docs/prompts/om_plan.txt", "docs/prompts/om_write.txt",
        "docs/prompts/inv_read.txt", "docs/prompts/inv_plan.txt", "docs/prompts/inv_write.txt",
        "docs/prompts/run_read.txt", "docs/prompts/run_plan.txt", "docs/prompts/run_write.txt",
    )
    missing = [rel for rel in required_files if not (MODULE_ROOT / rel).is_file()]
    if missing:
        pytest.fail(f"[BUILDER-DEVEX-01] Missing harness file(s): {missing}")

    # 1. Dockerfile hygiene: Python 3.11 slim, pinned AGY 1.5.30 SHA-512, ubuntu 1000, rsync, zero awscli/git
    dockerfile_txt = (MODULE_ROOT / "Dockerfile").read_text(encoding="utf-8")
    for token in ("FROM python:3.11-slim-bookworm", "AGY_VERSION=1.5.30", "sha512sum", "ubuntu", "1000", "rsync"):
        assert token in dockerfile_txt, f"Missing expected token '{token}' in Dockerfile"
    dockerfile_lower = dockerfile_txt.lower()
    assert "aws-cli" not in dockerfile_lower and "awscli" not in dockerfile_lower
    assert re.search(r"\bgit\b", dockerfile_lower) is None

    # 2. Pinned requirements, mypy.ini, pytest.ini, and ignore files
    req_lines = [
        ln.strip()
        for ln in (MODULE_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert req_lines == ["Jinja2==3.1.6", "PyYAML==6.0.3", "pytest==9.1.1", "pytest-sugar==1.1.1", "mypy==2.4.0"]
    mypy_txt = (MODULE_ROOT / "mypy.ini").read_text(encoding="utf-8")
    assert "[mypy]" in mypy_txt and "^data|^tmp" in mypy_txt
    pytest_txt = (MODULE_ROOT / "pytest.ini").read_text(encoding="utf-8")
    assert "[pytest]" in pytest_txt and "testpaths = tests" in pytest_txt
    for ignore_rel in (".gitignore", ".dockerignore"):
        ignore_lines = [
            ln.strip()
            for ln in (MODULE_ROOT / ignore_rel).read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        assert "*.csv" not in ignore_lines, f"Bare '*.csv' rule forbidden in {ignore_rel}"

    # 3. Modular container-native Makefiles (zero docker exec, 10 real targets, clean preserves tmp/)
    root_mk = (MODULE_ROOT / "Makefile").read_text(encoding="utf-8")
    helpers_mk = (MODULE_ROOT / "makefiles/00_helpers.mk").read_text(encoding="utf-8")
    build_mk = (MODULE_ROOT / "makefiles/01_build.mk").read_text(encoding="utf-8")
    pub_mk = (MODULE_ROOT / "makefiles/02_publish.mk").read_text(encoding="utf-8")
    assert "PYTHON := python3" in root_mk and "DOCKER_ENV" not in root_mk
    for inc in ("makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk"):
        assert f"include {inc}" in root_mk
    all_mk = "\n".join((root_mk, helpers_mk, build_mk, pub_mk))
    assert "docker exec" not in all_mk and LEGACY_PRIVATE_TARGET not in all_mk
    for target in (
        "help", "mypy", "test", "check-q", "clean",
        "build-public", "build-datarade", "build-all", "audit-public", "publish-public",
    ):
        assert re.search(rf"^{re.escape(target)}:", all_mk, re.MULTILINE) is not None, f"Missing target '{target}'"
    assert "make build-datarade" in helpers_mk and "make audit-public" in helpers_mk
    clean_match = re.search(r"^clean:\n((?:\t.*\n?)+)", helpers_mk, re.MULTILINE)
    assert clean_match is not None
    clean_recipe = clean_match.group(1)
    assert re.search(r"\bfind\s+\.", clean_recipe) is None
    assert "tmp" not in clean_recipe and "data" not in clean_recipe

    # 4. AGENTS.md governance, SSOT matrix mention, and IP/AWS confinement
    agents_txt = (MODULE_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(agents_txt.encode("utf-8")) <= 8000 and LEGACY_PRIVATE_TARGET not in agents_txt
    for token in (
        "build-public", "build-datarade", "v1.03.01", "b775-lot327.2",
        "4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489",
        "29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0",
        "~/.aws", "AWS_*", "docs/ssot/yaml/specs/", "[BUILDER-DEVEX-01]",
    ):
        assert token in agents_txt, f"Missing expected token '{token}' in AGENTS.md"

    # 5. meta_prompt.yaml & config/agent_harness_contract.yaml
    meta_txt = (MODULE_ROOT / "meta_prompt.yaml").read_text(encoding="utf-8")
    assert len(meta_txt.splitlines()) <= 135 and len(meta_txt.encode("utf-8")) <= 14000
    assert LEGACY_PRIVATE_TARGET not in meta_txt and "[BUILDER-DEVEX-01]" in meta_txt
    meta_doc = yaml.safe_load(meta_txt)
    assert isinstance(meta_doc, dict)
    for key in (
        "document", "ai_directives", "ast_symbol_tree_guide", "cli_investigation_routing",
        "ssot_governance", "paths", "agent_harness_contract",
    ):
        assert key in meta_doc, f"Missing top-level key '{key}' in meta_prompt.yaml"
    assert meta_doc["ast_symbol_tree_guide"]["path"] == "/app/tmp/repo_tree.txt"
    assert meta_doc["ssot_governance"]["internal_specs_dir"] == "docs/ssot/yaml/specs/"
    expected_couple = _active_upstream_couple()
    assert meta_doc["ssot_governance"]["upstream_couple_ro"] == expected_couple
    assert "/app/tmp/repo_tree.txt" in meta_txt
    routing_cfg = meta_doc["cli_investigation_routing"]
    avail_targets = str(routing_cfg["available_targets"])
    assert "make build-datarade" in avail_targets and "make audit-public" in avail_targets
    assert "planned_portal_targets" not in routing_cfg

    contract_txt = (MODULE_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8")
    assert "[BUILDER-DEVEX-01]" in contract_txt
    contract_doc = yaml.safe_load(contract_txt)
    assert isinstance(contract_doc, dict)
    auto_cfg = contract_doc["auto_spawn_read_only_contract"]
    assert auto_cfg["target"] == "isfyou-builder"
    generic_modes = str(auto_cfg["mission_catalog_conventions"]["generic_modes"])
    for tok in ("001", "002", "003", "004", "005", "READ_ONLY_PLAN", "om_plan", "READ_ONLY", "om_read"):
        assert tok in generic_modes, f"Missing '{tok}' in generic_modes"
    line_4 = str(auto_cfg["fractal_header_3_lines"]["line_4"])
    for tok in ("om_read", "om_plan", "om_write", *CANONICAL_SECTIONS):
        assert tok in line_4, f"Missing '{tok}' in fractal_header_3_lines.line_4"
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
    assert scope_cfg["module_spec_id"] == "BUILDER-DEVEX-01"
    assert scope_cfg["requires_etl_replay"] is False
    assert scope_cfg["validation_cmd"] == "make check-q"
    assert scope_cfg["audit_cmd"] == "make audit-public"
    assert scope_cfg["locked_upstream_couple_ro"] == expected_couple


def test_BUILDER_DEVEX_01_prompt_templates_and_kv_cache() -> None:
    """Validate prompt_initio.txt, OM templates, and inv/run KV-cache static prefix > 85%."""
    initio_txt = (MODULE_ROOT / "docs/ssot/prompt_initio.txt").read_text(encoding="utf-8")
    assert len(initio_txt.encode("utf-8")) < 2500
    assert "DÉBUT ZONE CUSTOM : MISSION BRIEF" in initio_txt
    assert "FIN ZONE CUSTOM : MISSION BRIEF" in initio_txt

    om_expected: Dict[str, Tuple[str, str]] = {
        "docs/prompts/om_read.txt": ("READ_ONLY", "FORBIDDEN"),
        "docs/prompts/om_plan.txt": ("READ_ONLY_PLAN", "FORBIDDEN"),
        "docs/prompts/om_write.txt": ("WRITE_COMMIT", "ALLOWED"),
    }
    for rel, (mode, mutations) in om_expected.items():
        om_txt = (MODULE_ROOT / rel).read_text(encoding="utf-8")
        assert len(om_txt.encode("utf-8")) < 2500
        om_lines = om_txt.splitlines()
        assert om_lines[0] == "# docs/missions/<id>_<slug>.md"
        assert om_lines[1] == f"# Mission <id> [{mode}] — <Titre>"
        assert om_lines[2] == f"<!-- MODE: {mode} | MUTATIONS: {mutations} | DELIVERABLE: final_report.md -->"
        assert om_lines[3] == f"<!-- OM_TEMPLATE: {Path(rel).stem} -->"
        found_sections = re.findall(r"^##\s+(.+?)\s*$", om_txt, re.MULTILINE)
        assert found_sections == CANONICAL_SECTIONS, f"Invalid section order in {rel}: {found_sections}"
        assert GIT_CMD_RE.search(om_txt) is None, f"Forbidden git command found in {rel}"

    prompt_placeholders: Dict[str, Tuple[str, ...]] = {
        "docs/prompts/inv_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{DRAFT_CONTENT}"),
        "docs/prompts/inv_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}", "{DRAFT_CONTENT}"),
        "docs/prompts/inv_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{DRAFT_CONTENT}"),
        "docs/prompts/run_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"),
        "docs/prompts/run_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}"),
        "docs/prompts/run_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"),
    }
    for rel, required_ph in prompt_placeholders.items():
        p_txt = (MODULE_ROOT / rel).read_text(encoding="utf-8")
        assert len(p_txt.encode("utf-8")) < 2500
        assert p_txt.startswith("[TÉLÉMÉTRIE DÉBUT]")
        assert GIT_CMD_RE.search(p_txt) is None
        for bad_tool in FORBIDDEN_PARENT_TOOLS:
            assert bad_tool not in p_txt
        for req_tok in ("START_TS", "END_TS", "Single-Writer", "/app/tmp/repo_tree.txt", "[TÉLÉMÉTRIE FIN]"):
            assert req_tok in p_txt
        assert "\n- BUILD=" in p_txt
        static_prefix, dynamic_suffix = p_txt.split("\n- BUILD=", 1)
        assert "[TÉLÉMÉTRIE FIN]" in static_prefix
        assert re.search(r"\{[A-Z0-9_]+\}", static_prefix) is None
        assert (len(static_prefix) / len(p_txt)) > 0.85
        full_suffix = "\n- BUILD=" + dynamic_suffix
        for ph in required_ph:
            assert ph in full_suffix

    prompt_files = [MODULE_ROOT / "docs/ssot/prompt_initio.txt", *sorted((MODULE_ROOT / "docs/prompts").glob("*.txt"))]
    assert len(prompt_files) == 10, f"Expected 10 prompt files, found {len(prompt_files)}"
    for p_path in prompt_files:
        txt = p_path.read_text(encoding="utf-8")
        hits = HARDCODED_VERSION_OR_BUILD_RE.findall(txt)
        assert hits == [], f"Hardcoded version/build token(s) in {p_path.name}: {hits}"
        assert "<release_id>" not in txt and "<build_id>" not in txt, f"Forbidden angle couple in {p_path.name}"

    for bad_ver in ("v1.03", "v1.03.01", "v1.03_b747-lot320.5", "b775-lot327.2"):
        assert HARDCODED_VERSION_OR_BUILD_RE.findall(bad_ver), f"Regex failed to catch '{bad_ver}'"
    assert HARDCODED_VERSION_OR_BUILD_RE.findall("({release_id}, {build_id})") == []


def test_BUILDER_DEVEX_01_generic_om_catalog_001_to_005() -> None:
    """Validate structural compliance and dynamic upstream-couple parity of generic OMs 001..005."""
    expected_couple = _active_upstream_couple()
    meta_doc = yaml.safe_load((MODULE_ROOT / "meta_prompt.yaml").read_text(encoding="utf-8"))
    contract_doc = yaml.safe_load((MODULE_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
    assert meta_doc["ssot_governance"]["upstream_couple_ro"] == expected_couple
    assert contract_doc["module_scope_contract"]["locked_upstream_couple_ro"] == expected_couple

    expected_oms: Dict[str, Tuple[str, str, str]] = {
        "docs/missions/001_plan_medium_hygiene_ast_et_fractales.md": ("001", "READ_ONLY_PLAN", "om_plan"),
        "docs/missions/002_plan_high_mise_a_niveau_release_geo_etl.md": ("002", "READ_ONLY_PLAN", "om_plan"),
        "docs/missions/003_plan_medium_synchronisation_ssot_et_specs.md": ("003", "READ_ONLY_PLAN", "om_plan"),
        "docs/missions/004_read_medium_audit_ip_seo_et_liens_portail.md": ("004", "READ_ONLY", "om_read"),
        "docs/missions/005_plan_high_synchronisation_missions_generiques_module.md": ("005", "READ_ONLY_PLAN", "om_plan"),
    }
    aws_cmd_re = re.compile(r"\baws\s+(?:s3|sts|iam|configure)\b")

    for rel, (om_id, mode, om_tpl) in expected_oms.items():
        path = MODULE_ROOT / rel
        assert path.is_file(), f"Missing generic OM: {rel}"
        txt = path.read_text(encoding="utf-8")
        lines = txt.splitlines()
        assert lines[0] == f"# {rel}"
        assert lines[1].startswith(f"# Mission {om_id} [{mode}] — ")
        assert lines[2] == f"<!-- MODE: {mode} | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->"
        assert lines[3] == f"<!-- OM_TEMPLATE: {om_tpl} -->"

        found_sections = re.findall(r"^##\s+(.+?)\s*$", txt, re.MULTILINE)
        assert found_sections == CANONICAL_SECTIONS, f"Invalid section order in {rel}: {found_sections}"
        assert GIT_CMD_RE.search(txt) is None, f"Forbidden git command in {rel}"
        assert aws_cmd_re.search(txt) is None, f"Forbidden AWS command in {rel}"
        assert LEGACY_PRIVATE_TARGET not in txt, f"Forbidden legacy target in {rel}"
        assert expected_couple in txt, f"Missing active upstream couple '{expected_couple}' in {rel}"
        assert OBSOLETE_RELEASE_RE.search(txt) is None, f"Obsolete release v1.03 token in {rel}"
        assert OBSOLETE_BUILD_RE.search(txt) is None, f"Obsolete build b747-lot320.5 token in {rel}"
        for found_couple in EXPLICIT_COUPLE_RE.findall(txt):
            assert found_couple == expected_couple, f"Mismatched upstream couple '{found_couple}' in {rel}"
        for bad_tool in FORBIDDEN_PARENT_TOOLS:
            assert bad_tool not in txt, f"Forbidden parent tool '{bad_tool}' in {rel}"
        assert PLACEHOLDER_RE.search(txt) is None, f"Unresolved placeholder in {rel}"
        for req_tok in ("isfyou-builder", "requires_etl_replay: false", "make check-q"):
            assert req_tok in txt, f"Missing '{req_tok}' in {rel}"

        if om_id == "002":
            assert re.search(r"(?:jamais|interdi\w+)[^\n]*latest|latest[^\n]*(?:jamais|interdi\w+)", txt, re.IGNORECASE)
        if om_id == "004":
            assert "make audit-public" in txt, f"Missing 'make audit-public' in {rel}"
            assert re.search(r"(?:`?0`?|aucun)\s+manifeste", txt, re.IGNORECASE)
        if om_id == "005":
            assert "docs/ssot/prompt_initio.txt" in txt and "docs/prompts/*" in txt
            assert re.search(r"(?:`?0`?|aucune)\s+alt[ée]ration[^\n]*prompt_initio\.txt", txt, re.IGNORECASE)

    # Dynamic anti-chevron guard across all generic OMs (000..049) excluding HTML comments
    generic_om_paths = sorted((MODULE_ROOT / "docs/missions").glob("0[0-4][0-9]_*.md"))
    assert generic_om_paths, "No generic OM files matched docs/missions/0[0-4][0-9]_*.md"
    for om_path in generic_om_paths:
        stripped = HTML_COMMENT_RE.sub("", om_path.read_text(encoding="utf-8"))
        angle_hits = ANGLE_PLACEHOLDER_RE.findall(stripped)
        assert angle_hits == [], f"Unresolved angle-bracket placeholder(s) in {om_path.name}: {angle_hits}"

    for bad_sample in ("<release_id>", "<build_id>", "<à compléter>"):
        assert ANGLE_PLACEHOLDER_RE.findall(bad_sample) == [bad_sample]
    safe_sample = HTML_COMMENT_RE.sub("", "<!-- MODE: READ_ONLY --> <-> <= 12 >= 85 % {release_id}_{build_id}")
    assert ANGLE_PLACEHOLDER_RE.findall(safe_sample) == []
