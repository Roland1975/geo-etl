# tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py
"""[BUILDER-DEVEX-01] Autonomous container/QA harness, prompt KV-cache, and generic OM 001..006 contracts."""

from pathlib import Path
import re
from typing import List, Tuple
import pytest
import yaml

from config.settings import load_config
from tests import fixture_payloads as fp
from tools.repo_tree import write_repo_tree

MODULE_ROOT = Path(__file__).resolve().parent.parent
GIT_CMD_RE = re.compile(r"\bgit\s+(?:status|log|diff|add|commit|push|pull|checkout|reset|branch|fetch|merge|rebase|rev-parse|clone)\b")
CANONICAL_SECTIONS: List[str] = ["Contexte", "Faits & Mesures", "Rapports Sources", "Objectif & Invariants", "Pistes d'Exploration", "Validation"]
LEGACY_PRIVATE_TARGET = "build" + "-private"
FORBIDDEN_PARENT_TOOLS: Tuple[str, ...] = ("sync_headers.py", "make tree", "make budget", "make iso-activate", "make etl")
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


def _read(rel: str) -> str:
    """Read a UTF-8 text file relative to MODULE_ROOT."""
    return (MODULE_ROOT / rel).read_text(encoding="utf-8")


def _non_comment_lines(rel: str) -> List[str]:
    """Return stripped non-empty, non-comment lines from a module-relative file."""
    return [ln.strip() for ln in _read(rel).splitlines() if ln.strip() and not ln.strip().startswith("#")]


def _read_all_makefiles() -> str:
    """Return concatenated source of Makefile and modular makefiles/ fragments."""
    return "\n".join(_read(rel) for rel in ("Makefile", "makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk"))


def test_BUILDER_DEVEX_01_container_makefile_and_governance() -> None:
    """Validate container files, modular Makefiles, AGENTS.md, meta_prompt.yaml, and harness contract."""
    assert not (MODULE_ROOT / "tests/test_bootstrap_smoke.py").exists()
    missing = [rel for rel in fp.REQUIRED_HARNESS_FILES if not (MODULE_ROOT / rel).is_file()]
    if missing:
        pytest.fail(f"[BUILDER-DEVEX-01] Missing harness file(s): {missing}")

    # 1. Dockerfile hygiene: Python 3.11 slim, pinned AGY 1.5.30 SHA-512, ubuntu 1000, rsync, zero awscli/git
    dockerfile_txt = _read("Dockerfile")
    df_low = dockerfile_txt.lower()
    assert all(tok in dockerfile_txt for tok in ("FROM python:3.11-slim-bookworm", "AGY_VERSION=1.5.30", "sha512sum", "ubuntu", "1000", "rsync"))
    assert "aws-cli" not in df_low and "awscli" not in df_low and re.search(r"\bgit\b", df_low) is None

    # 2. Pinned requirements, strict mypy.ini, pytest.ini, and ignore files
    assert _non_comment_lines("requirements.txt") == ["Jinja2==3.1.6", "PyYAML==6.0.3", "pytest==9.1.1", "pytest-sugar==1.1.1", "mypy==2.4.0"]
    mypy_txt, pytest_txt = _read("mypy.ini"), _read("pytest.ini")
    assert "[mypy]" in mypy_txt and "^data|^tmp" in mypy_txt and "disallow_untyped_defs = True" in _non_comment_lines("mypy.ini")
    assert "[pytest]" in pytest_txt and "testpaths = tests" in pytest_txt
    for ignore_rel in (".gitignore", ".dockerignore"):
        assert "*.csv" not in _non_comment_lines(ignore_rel), f"Bare '*.csv' rule forbidden in {ignore_rel}"

    # 3. Modular container-native Makefiles (zero docker exec, 11 real targets, clean preserves tmp/)
    root_mk, helpers_mk, all_mk = _read("Makefile"), _read("makefiles/00_helpers.mk"), _read_all_makefiles()
    assert "PYTHON := python3" in root_mk and "DOCKER_ENV" not in root_mk and "docker exec" not in all_mk and LEGACY_PRIVATE_TARGET not in all_mk
    assert all(f"include {inc}" in root_mk for inc in ("makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk"))
    expected_targets = set(fp.EXPECTED_MAKE_TARGETS)
    assert len(fp.EXPECTED_MAKE_TARGETS) == 11 and len(expected_targets) == 11
    make_targets = set(re.findall(r"^([a-zA-Z0-9_-]+):(?!=)", all_mk, re.MULTILINE))
    assert make_targets == expected_targets, f"Makefile targets mismatch: {sorted(make_targets)} != {sorted(expected_targets)}"
    help_match = re.search(r"^help:\n((?:\t.*\n?)+)", helpers_mk, re.MULTILINE)
    assert help_match is not None
    help_targets = set(re.findall(r"\bmake\s+([a-zA-Z0-9_-]+)", help_match.group(1)))
    assert help_targets == expected_targets, f"help targets mismatch: {sorted(help_targets)} != {sorted(expected_targets)}"
    clean_match = re.search(r"^clean:\n((?:\t.*\n?)+)", helpers_mk, re.MULTILINE)
    assert clean_match is not None and re.search(r"\bfind\s+\.", clean_match.group(1)) is None
    assert "tmp" not in clean_match.group(1) and "data" not in clean_match.group(1)

    # 4. AGENTS.md governance, SSOT matrix mention, and IP/AWS confinement
    agents_txt = _read("AGENTS.md")
    assert len(agents_txt.encode("utf-8")) <= 8000 and LEGACY_PRIVATE_TARGET not in agents_txt
    assert all(tok in agents_txt for tok in fp.REQUIRED_AGENTS_TOKENS)

    # 5. meta_prompt.yaml & config/agent_harness_contract.yaml
    meta_txt = _read("meta_prompt.yaml")
    assert len(meta_txt.splitlines()) <= 135 and len(meta_txt.encode("utf-8")) <= 14000
    assert LEGACY_PRIVATE_TARGET not in meta_txt and "[BUILDER-DEVEX-01]" in meta_txt and "/app/tmp/repo_tree.txt" in meta_txt
    meta_doc = yaml.safe_load(meta_txt)
    expected_couple = _active_upstream_couple()
    assert isinstance(meta_doc, dict) and all(key in meta_doc for key in fp.REQUIRED_META_KEYS)
    assert meta_doc["ast_symbol_tree_guide"]["path"] == "/app/tmp/repo_tree.txt"
    assert meta_doc["ssot_governance"]["internal_specs_dir"] == "docs/ssot/yaml/specs/"
    assert meta_doc["ssot_governance"]["upstream_couple_ro"] == expected_couple
    routing_cfg = meta_doc["cli_investigation_routing"]
    avail_targets = str(routing_cfg["available_targets"])
    meta_targets = set(re.findall(r"\bmake\s+([a-zA-Z0-9_-]+)", avail_targets))
    assert meta_targets == expected_targets and "planned_portal_targets" not in routing_cfg

    contract_txt = _read("config/agent_harness_contract.yaml")
    contract_doc = yaml.safe_load(contract_txt)
    assert "[BUILDER-DEVEX-01]" in contract_txt and isinstance(contract_doc, dict)
    auto_cfg, scope_cfg = contract_doc["auto_spawn_read_only_contract"], contract_doc["module_scope_contract"]
    assert auto_cfg["target"] == "isfyou-builder"
    assert all(tok in str(auto_cfg["mission_catalog_conventions"]["generic_modes"]) for tok in ("001", "002", "003", "004", "005", "006", "READ_ONLY_PLAN", "om_plan", "READ_ONLY", "om_read"))
    assert all(tok in str(auto_cfg["fractal_header_3_lines"]["line_4"]) for tok in ("om_read", "om_plan", "om_write", *CANONICAL_SECTIONS))
    assert auto_cfg["manifest_markers"] == {"start": "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->", "end": "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"}
    tpl_doc = yaml.safe_load(str(auto_cfg["yaml_template"]))
    assert isinstance(tpl_doc, dict) and tpl_doc["mode"] == "WRITE_COMMIT"
    tpl_mission = tpl_doc["missions"][0]
    assert tpl_mission["target"] == "isfyou-builder" and tpl_mission["requires_etl_replay"] is False and tpl_mission["validation_cmd"] == "make check-q"
    assert scope_cfg["target"] == "isfyou-builder" and scope_cfg["module_spec_id"] == "BUILDER-DEVEX-01"
    assert scope_cfg["requires_etl_replay"] is False and scope_cfg["validation_cmd"] == "make check-q"
    assert scope_cfg["audit_cmd"] == "make audit-public" and scope_cfg["locked_upstream_couple_ro"] == expected_couple


def test_BUILDER_DEVEX_01_prompt_templates_and_kv_cache() -> None:
    """Validate prompt_initio.txt, OM templates, and inv/run KV-cache static prefix > 85%."""
    initio_txt = _read("docs/ssot/prompt_initio.txt")
    assert len(initio_txt.encode("utf-8")) < 2500
    assert "DÉBUT ZONE CUSTOM : MISSION BRIEF" in initio_txt and "FIN ZONE CUSTOM : MISSION BRIEF" in initio_txt

    for rel, (mode, mutations) in fp.OM_TEMPLATE_EXPECTED.items():
        om_txt = _read(rel)
        assert len(om_txt.encode("utf-8")) < 2500
        assert om_txt.splitlines()[:4] == [
            "# docs/missions/<id>_<slug>.md", f"# Mission <id> [{mode}] — <Titre>",
            f"<!-- MODE: {mode} | MUTATIONS: {mutations} | DELIVERABLE: final_report.md -->", f"<!-- OM_TEMPLATE: {Path(rel).stem} -->",
        ]
        assert re.findall(r"^##\s+(.+?)\s*$", om_txt, re.MULTILINE) == CANONICAL_SECTIONS and GIT_CMD_RE.search(om_txt) is None

    for rel, required_ph in fp.PROMPT_PLACEHOLDERS.items():
        p_txt = _read(rel)
        assert len(p_txt.encode("utf-8")) < 2500 and p_txt.startswith("[TÉLÉMÉTRIE DÉBUT]")
        assert GIT_CMD_RE.search(p_txt) is None and all(bad not in p_txt for bad in FORBIDDEN_PARENT_TOOLS)
        assert all(tok in p_txt for tok in ("START_TS", "END_TS", "Single-Writer", "/app/tmp/repo_tree.txt", "[TÉLÉMÉTRIE FIN]"))
        assert "\n- BUILD=" in p_txt
        static_prefix, dynamic_suffix = p_txt.split("\n- BUILD=", 1)
        assert "[TÉLÉMÉTRIE FIN]" in static_prefix and re.search(r"\{[A-Z0-9_]+\}", static_prefix) is None
        assert (len(static_prefix) / len(p_txt)) > 0.85 and all(ph in ("\n- BUILD=" + dynamic_suffix) for ph in required_ph)

    prompt_files = [MODULE_ROOT / "docs/ssot/prompt_initio.txt", *sorted((MODULE_ROOT / "docs/prompts").glob("*.txt"))]
    assert len(prompt_files) == 10, f"Expected 10 prompt files, found {len(prompt_files)}"
    for p_path in prompt_files:
        txt = p_path.read_text(encoding="utf-8")
        assert HARDCODED_VERSION_OR_BUILD_RE.findall(txt) == [], f"Hardcoded version/build token(s) in {p_path.name}"
        assert "<release_id>" not in txt and "<build_id>" not in txt, f"Forbidden angle couple in {p_path.name}"
    for bad_ver in ("v1.03", "v1.03.01", "v1.03_b747-lot320.5", "b775-lot327.2"):
        assert HARDCODED_VERSION_OR_BUILD_RE.findall(bad_ver), f"Regex failed to catch '{bad_ver}'"
    assert HARDCODED_VERSION_OR_BUILD_RE.findall("({release_id}, {build_id})") == []


def test_BUILDER_DEVEX_01_generic_om_catalog_001_to_006() -> None:
    """Validate structural compliance and dynamic upstream-couple parity of generic OMs 001..006."""
    expected_couple = _active_upstream_couple()
    assert yaml.safe_load(_read("meta_prompt.yaml"))["ssot_governance"]["upstream_couple_ro"] == expected_couple
    assert yaml.safe_load(_read("config/agent_harness_contract.yaml"))["module_scope_contract"]["locked_upstream_couple_ro"] == expected_couple

    aws_cmd_re = re.compile(r"\baws\s+(?:s3|sts|iam|configure)\b")
    om006_tokens = ("pytest", "config/templates/site", "config/site_public_catalog.yaml", "make audit-public", "{release_id}", "{build_id}")
    for rel, (om_id, mode, om_tpl) in fp.EXPECTED_GENERIC_OMS.items():
        path = MODULE_ROOT / rel
        assert path.is_file(), f"Missing generic OM: {rel}"
        txt = path.read_text(encoding="utf-8")
        lines = txt.splitlines()
        assert lines[0] == f"# {rel}" and lines[1].startswith(f"# Mission {om_id} [{mode}] — ")
        assert lines[2] == f"<!-- MODE: {mode} | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->" and lines[3] == f"<!-- OM_TEMPLATE: {om_tpl} -->"
        assert re.findall(r"^##\s+(.+?)\s*$", txt, re.MULTILINE) == CANONICAL_SECTIONS, f"Invalid sections in {rel}"
        assert GIT_CMD_RE.search(txt) is None and aws_cmd_re.search(txt) is None and LEGACY_PRIVATE_TARGET not in txt
        assert expected_couple in txt and OBSOLETE_RELEASE_RE.search(txt) is None and OBSOLETE_BUILD_RE.search(txt) is None
        assert all(c == expected_couple for c in EXPLICIT_COUPLE_RE.findall(txt)), f"Mismatched couple in {rel}"
        assert all(bad not in txt for bad in FORBIDDEN_PARENT_TOOLS) and PLACEHOLDER_RE.search(txt) is None
        assert all(tok in txt for tok in ("isfyou-builder", "requires_etl_replay: false", "make check-q"))
        if om_id == "002":
            assert re.search(r"(?:jamais|interdi\w+)[^\n]*latest|latest[^\n]*(?:jamais|interdi\w+)", txt, re.IGNORECASE)
        if om_id == "004":
            assert "make audit-public" in txt and re.search(r"(?:`?0`?|aucun)\s+manifeste", txt, re.IGNORECASE)
        if om_id == "005":
            assert "001..006" in txt and "docs/ssot/prompt_initio.txt" in txt and "docs/prompts/*" in txt
            assert re.search(r"(?:`?0`?|aucune)\s+alt[ée]ration[^\n]*prompt_initio\.txt", txt, re.IGNORECASE)
        if om_id == "006":
            assert all(tok in txt for tok in om006_tokens), f"Missing OM 006 business token(s) in {rel}"

    generic_om_paths = sorted((MODULE_ROOT / "docs/missions").glob("0[0-4][0-9]_*.md"))
    assert [p.relative_to(MODULE_ROOT).as_posix() for p in generic_om_paths] == sorted(fp.EXPECTED_GENERIC_OMS.keys())
    for om_path in generic_om_paths:
        angle_hits = ANGLE_PLACEHOLDER_RE.findall(HTML_COMMENT_RE.sub("", om_path.read_text(encoding="utf-8")))
        assert angle_hits == [], f"Unresolved angle-bracket placeholder(s) in {om_path.name}: {angle_hits}"
    for bad_sample in ("<release_id>", "<build_id>", "<à compléter>"):
        assert ANGLE_PLACEHOLDER_RE.findall(bad_sample) == [bad_sample]
    assert ANGLE_PLACEHOLDER_RE.findall(HTML_COMMENT_RE.sub("", "<!-- MODE: READ_ONLY --> <-> <= 12 >= 85 % {release_id}_{build_id}")) == []


def test_BUILDER_DEVEX_01_readme_and_guides_coherence() -> None:
    """Validate README.md and docs/guides/ parity, active upstream couple, Make targets, and secret hygiene."""
    cfg = load_config(MODULE_ROOT)
    release_id, build_id = str(cfg["sources.release_id"]), str(cfg["sources.build_id"])
    assert (MODULE_ROOT / "README.md").is_file(), "Missing module README.md"
    actual_guides = [p.relative_to(MODULE_ROOT).as_posix() for p in sorted((MODULE_ROOT / "docs/guides").glob("*.md"))]
    assert actual_guides == fp.EXPECTED_GUIDES, f"Guides parity mismatch: {actual_guides}"

    real_targets = set(re.findall(r"^([a-zA-Z0-9_-]+):(?!=)", _read_all_makefiles(), re.MULTILINE))
    assert real_targets == set(fp.EXPECTED_MAKE_TARGETS)
    readme_txt = _read("README.md")
    for guide_rel in fp.EXPECTED_GUIDES:
        link_re = re.compile(rf"\[[^\]]+\]\({re.escape(guide_rel)}\)")
        assert link_re.search(readme_txt) is not None, f"Missing clickable README link to {guide_rel}"
        assert link_re.search(f"- `{guide_rel}`") is None
    draft_re = re.compile(r"\b(?:sous-lot|TODO|TBD)\b", re.IGNORECASE)
    assert not draft_re.findall(readme_txt), f"Draft marker(s) in README.md: {draft_re.findall(readme_txt)}"
    assert draft_re.findall("sous-lot 2 TODO TBD") == ["sous-lot", "TODO", "TBD"]
    secret_re = re.compile(r"(?:/home/|/Users/|C:\\|\.aws/credentials|(?:AKIA|ASIA)[0-9A-Z]{16}|accessKeys|[A-Za-z0-9_/-]+\.(?:pem|key)\b)")
    for rel in ("README.md", *fp.EXPECTED_GUIDES):
        txt = _read(rel)
        assert release_id in txt and build_id in txt, f"Active couple ({release_id}, {build_id}) missing in {rel}"
        assert OBSOLETE_RELEASE_RE.search(txt) is None and OBSOLETE_BUILD_RE.search(txt) is None, f"Obsolete couple in {rel}"
        allowed = real_targets | ({"batch-plan"} if rel == "docs/guides/GUIDE_DEVEX_QA_AND_HARNESS.md" else set())
        bad_targets = sorted(set(re.findall(r"\bmake\s+([a-zA-Z0-9_-]+)", txt)) - allowed)
        assert not bad_targets, f"Unknown make target(s) in {rel}: {bad_targets}"
        assert not secret_re.findall(txt), f"Sensitive path or secret leak in {rel}"


def test_BUILDER_DEVEX_01_repo_tree_excludes_data_and_marks_fractals(tmp_path: Path) -> None:
    """Validate tools.repo_tree exclusions, !NEAR/!OVER markers, AST skeleton, and Make delegation."""
    for rel, content in fp.REPO_TREE_FIXTURE_FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(content, encoding="utf-8")
    out_path = tmp_path / "tmp/repo_tree.txt"
    stats = write_repo_tree(tmp_path, out_path)
    txt = out_path.read_text(encoding="utf-8")
    assert stats["files"] == 4 and stats["near"] == 2 and stats["over"] == 1
    assert "data/" not in txt and "tmp/" not in txt and "__pycache__" not in txt
    assert "core/near_mod.py (298/350L 85% !NEAR)" in txt and "  class SampleBox [1 defs]: run" in txt and "  def helper" in txt
    assert "docs/ssot/yaml/specs/BUILDER_TEST_01.yaml (40/45L 88% !NEAR)" in txt
    assert "tools/over_tool.py (251/250L 100% !OVER)" in txt and "core/ok_mod.py (10/350L 2%)\n" in txt
    assert "$(PYTHON) -m tools.repo_tree" in _read("makefiles/00_helpers.mk")
