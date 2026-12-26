# tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py
"""[BUILDER-DEVEX-01] Autonomous container/QA harness, prompt KV-cache, and generic OM 001..007 contracts."""

from pathlib import Path
import re
import pytest
import yaml

from config.settings import load_config
from tests import devex_contract_helpers as dch
from tools.repo_tree import render_repo_tree, write_repo_tree


def test_BUILDER_DEVEX_01_container_makefile_and_governance() -> None:
    """Validate container files, modular Makefiles, AGENTS.md, meta_prompt.yaml, and harness contract."""
    assert not (dch.MODULE_ROOT / "tests/test_bootstrap_smoke.py").exists()
    missing = [rel for rel in dch.REQUIRED_HARNESS_FILES if not (dch.MODULE_ROOT / rel).is_file()]
    if missing:
        pytest.fail(f"[BUILDER-DEVEX-01] Missing harness file(s): {missing}")

    # 1. Dockerfile hygiene: Python 3.11 slim, pinned AGY 1.5.30 SHA-512, ubuntu 1000, rsync, zero awscli/git
    dockerfile_txt = dch.read_rel("Dockerfile")
    df_low = dockerfile_txt.lower()
    assert all(tok in dockerfile_txt for tok in ("FROM python:3.11-slim-bookworm", "AGY_VERSION=1.5.30", "sha512sum", "ubuntu", "1000", "rsync"))
    assert "aws-cli" not in df_low and "awscli" not in df_low and re.search(r"\bgit\b", df_low) is None

    # 2. Pinned requirements, strict mypy.ini, pytest.ini, and ignore files
    assert dch.non_comment_lines("requirements.txt") == ["Jinja2==3.1.6", "PyYAML==6.0.3", "pytest==9.1.1", "pytest-sugar==1.1.1", "mypy==2.4.0"]
    mypy_txt, pytest_txt = dch.read_rel("mypy.ini"), dch.read_rel("pytest.ini")
    assert "[mypy]" in mypy_txt and "^data|^tmp" in mypy_txt and "disallow_untyped_defs = True" in dch.non_comment_lines("mypy.ini")
    assert "[pytest]" in pytest_txt and "testpaths = tests" in pytest_txt
    for ignore_rel in (".gitignore", ".dockerignore"):
        assert "*.csv" not in dch.non_comment_lines(ignore_rel), f"Bare '*.csv' rule forbidden in {ignore_rel}"
    assert "!docs/guides/*.md" in dch.non_comment_lines(".gitignore")

    # 3. Modular container-native Makefiles (zero docker exec, 11 real targets, clean preserves tmp/)
    root_mk, helpers_mk, all_mk = dch.read_rel("Makefile"), dch.read_rel("makefiles/00_helpers.mk"), dch.read_all_makefiles()
    assert "PYTHON := python3" in root_mk and "DOCKER_ENV" not in root_mk and "docker exec" not in all_mk and dch.LEGACY_PRIVATE_TARGET not in all_mk
    assert all(f"include {inc}" in root_mk for inc in ("makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk"))
    expected_targets = set(dch.EXPECTED_MAKE_TARGETS)
    assert len(dch.EXPECTED_MAKE_TARGETS) == 11 and len(expected_targets) == 11
    assert "tree" in dch.EXPECTED_MAKE_TARGETS and "make tree" not in dch.FORBIDDEN_PARENT_TOOLS
    assert dch.FORBIDDEN_PARENT_TOOLS == ("sync_headers.py", "make budget", "make iso-activate", "make etl")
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
    agents_txt = dch.read_rel("AGENTS.md")
    assert len(agents_txt.encode("utf-8")) <= 3600 and dch.LEGACY_PRIVATE_TARGET not in agents_txt
    assert all(tok in agents_txt for tok in dch.REQUIRED_AGENTS_TOKENS)

    # 5. meta_prompt.yaml & config/agent_harness_contract.yaml
    meta_txt = dch.read_rel("meta_prompt.yaml")
    assert len(meta_txt.splitlines()) <= 135 and len(meta_txt.encode("utf-8")) <= 2600
    assert dch.LEGACY_PRIVATE_TARGET not in meta_txt and "[BUILDER-DEVEX-01]" in meta_txt and "/app/tmp/repo_tree.txt" in meta_txt
    meta_doc = yaml.safe_load(meta_txt)
    expected_couple = dch.active_upstream_couple()
    assert isinstance(meta_doc, dict) and all(key in meta_doc for key in dch.REQUIRED_META_KEYS)
    assert meta_doc["ast_symbol_tree_guide"]["path"] == "/app/tmp/repo_tree.txt"
    assert meta_doc["ssot_governance"]["internal_specs_dir"] == "docs/ssot/yaml/specs/"
    assert meta_doc["ssot_governance"]["upstream_couple_ro"] == expected_couple
    routing_cfg = meta_doc["cli_investigation_routing"]
    avail_targets = str(routing_cfg["available_targets"])
    meta_targets = set(re.findall(r"\bmake\s+([a-zA-Z0-9_-]+)", avail_targets))
    assert meta_targets == expected_targets and "planned_portal_targets" not in routing_cfg

    contract_txt = dch.read_rel("config/agent_harness_contract.yaml")
    contract_doc = yaml.safe_load(contract_txt)
    assert len(contract_txt.encode("utf-8")) <= 2400 and "[BUILDER-DEVEX-01]" in contract_txt and isinstance(contract_doc, dict)
    auto_cfg, scope_cfg = contract_doc["auto_spawn_read_only_contract"], contract_doc["module_scope_contract"]
    assert auto_cfg["target"] == "isfyou-builder"
    assert all(tok in str(auto_cfg["mission_catalog_conventions"]["generic_modes"]) for tok in ("001", "002", "003", "004", "005", "006", "007", "READ_ONLY_PLAN", "om_plan", "READ_ONLY", "om_read"))
    assert all(tok in str(auto_cfg["fractal_header_3_lines"]["line_4"]) for tok in ("om_read", "om_plan", "om_write", *dch.CANONICAL_SECTIONS))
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
    initio_txt = dch.read_rel("docs/ssot/prompt_initio.txt")
    assert len(initio_txt.encode("utf-8")) < 2500
    assert "DÉBUT ZONE CUSTOM : MISSION BRIEF" in initio_txt and "FIN ZONE CUSTOM : MISSION BRIEF" in initio_txt

    for rel, (mode, mutations) in dch.OM_TEMPLATE_EXPECTED.items():
        om_txt = dch.read_rel(rel)
        assert len(om_txt.encode("utf-8")) < 2500
        assert om_txt.splitlines()[:4] == [
            "# docs/missions/<id>_<slug>.md", f"# Mission <id> [{mode}] — <Titre>",
            f"<!-- MODE: {mode} | MUTATIONS: {mutations} | DELIVERABLE: final_report.md -->", f"<!-- OM_TEMPLATE: {Path(rel).stem} -->",
        ]
        assert re.findall(r"^##\s+(.+?)\s*$", om_txt, re.MULTILINE) == dch.CANONICAL_SECTIONS and dch.GIT_CMD_RE.search(om_txt) is None

    for rel, required_ph in dch.PROMPT_PLACEHOLDERS.items():
        p_txt = dch.read_rel(rel)
        assert len(p_txt.encode("utf-8")) < 2500 and p_txt.startswith("[TÉLÉMÉTRIE DÉBUT]")
        assert dch.GIT_CMD_RE.search(p_txt) is None and all(bad not in p_txt for bad in dch.FORBIDDEN_PARENT_TOOLS)
        assert all(tok in p_txt for tok in ("START_TS", "END_TS", "Single-Writer", "/app/tmp/repo_tree.txt", "[TÉLÉMÉTRIE FIN]"))
        assert "\n- BUILD=" in p_txt
        assert dch.AGENTS_REREAD_RE.search(p_txt) is None, f"Redundant O(1) AGENTS.md read in {rel}"
        static_prefix, dynamic_suffix = p_txt.split("\n- BUILD=", 1)
        assert "[TÉLÉMÉTRIE FIN]" in static_prefix and re.search(r"\{[A-Z0-9_]+\}", static_prefix) is None
        assert (len(static_prefix) / len(p_txt)) > 0.85 and all(ph in ("\n- BUILD=" + dynamic_suffix) for ph in required_ph)
    assert "Respecte `meta_prompt.yaml` et `AGENTS.md`" in dch.read_rel("docs/prompts/run_write.txt")
    assert all(dch.AGENTS_REREAD_RE.search(bad) is not None for bad in ("lis `meta_prompt.yaml` et `AGENTS.md`", "relis AGENTS.md"))
    assert all(dch.AGENTS_REREAD_RE.search(ok) is None for ok in ("Respecte `meta_prompt.yaml` et `AGENTS.md`", "lis `meta_prompt.yaml`"))

    prompt_files = [dch.MODULE_ROOT / "docs/ssot/prompt_initio.txt", *sorted((dch.MODULE_ROOT / "docs/prompts").glob("*.txt"))]
    assert len(prompt_files) == 10, f"Expected 10 prompt files, found {len(prompt_files)}"
    for p_path in prompt_files:
        txt = p_path.read_text(encoding="utf-8")
        assert dch.HARDCODED_VERSION_OR_BUILD_RE.findall(txt) == [], f"Hardcoded version/build token(s) in {p_path.name}"
        assert "<release_id>" not in txt and "<build_id>" not in txt, f"Forbidden angle couple in {p_path.name}"
    for bad_ver in ("v1.03", "v1.03.01", "v1.03_b747-lot320.5", "b775-lot327.2"):
        assert dch.HARDCODED_VERSION_OR_BUILD_RE.findall(bad_ver), f"Regex failed to catch '{bad_ver}'"
    assert dch.HARDCODED_VERSION_OR_BUILD_RE.findall("({release_id}, {build_id})") == []


def test_BUILDER_DEVEX_01_generic_om_catalog_001_to_007() -> None:
    """Validate structural compliance and dynamic upstream-couple parity of generic OMs 001..007."""
    expected_couple = dch.active_upstream_couple()
    assert yaml.safe_load(dch.read_rel("meta_prompt.yaml"))["ssot_governance"]["upstream_couple_ro"] == expected_couple
    assert yaml.safe_load(dch.read_rel("config/agent_harness_contract.yaml"))["module_scope_contract"]["locked_upstream_couple_ro"] == expected_couple

    assert set(dch.OM_REQUIRED_TOKENS) == {"001", "002", "003", "004", "005", "006", "007"}
    aws_cmd_re = re.compile(r"\baws\s+(?:s3|sts|iam|configure)\b")
    for rel, (om_id, mode, om_tpl) in dch.EXPECTED_GENERIC_OMS.items():
        path = dch.MODULE_ROOT / rel
        assert path.is_file(), f"Missing generic OM: {rel}"
        txt = path.read_text(encoding="utf-8")
        lines = txt.splitlines()
        assert lines[0] == f"# {rel}" and lines[1].startswith(f"# Mission {om_id} [{mode}] — ")
        assert lines[2] == f"<!-- MODE: {mode} | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->" and lines[3] == f"<!-- OM_TEMPLATE: {om_tpl} -->"
        assert re.findall(r"^##\s+(.+?)\s*$", txt, re.MULTILINE) == dch.CANONICAL_SECTIONS, f"Invalid sections in {rel}"
        assert dch.GIT_CMD_RE.search(txt) is None and aws_cmd_re.search(txt) is None and dch.LEGACY_PRIVATE_TARGET not in txt
        assert expected_couple in txt and dch.OBSOLETE_RELEASE_RE.search(txt) is None and dch.OBSOLETE_BUILD_RE.search(txt) is None
        assert all(c == expected_couple for c in dch.EXPLICIT_COUPLE_RE.findall(txt)), f"Mismatched couple in {rel}"
        assert all(bad not in txt for bad in dch.FORBIDDEN_PARENT_TOOLS) and dch.PLACEHOLDER_RE.search(txt) is None
        assert dch.LEGACY_GUIDE_REF_RE.findall(txt) == [], f"Legacy guide ref in {rel}"
        assert all(tok in txt for tok in ("isfyou-builder", "requires_etl_replay: false", "make check-q"))
        missing_toks = [tok for tok in dch.OM_REQUIRED_TOKENS[om_id] if tok not in txt]
        assert not missing_toks, f"Missing OM {om_id} token(s) in {rel}: {missing_toks}"
        if om_id == "001":
            assert re.search(r"(?:`?0`?|aucune)\s+alt[ée]ration[^\n]*prompt_initio\.txt", txt, re.IGNORECASE)
            assert dch.OM001_AUTO_EXCLUDE_RE.search(txt) is not None, "Missing OM 001 auto-exclusion rule for 002..007"
            assert dch.OM001_AUTO_EXCLUDE_RE.search("auto-exclut 001 pour auditer 002..007") is not None
            assert dch.OM001_AUTO_EXCLUDE_RE.search('om_targets="all" pour audit complet 001..007') is None
        if om_id == "002":
            assert re.search(r"(?:jamais|interdi\w+)[^\n]*latest|latest[^\n]*(?:jamais|interdi\w+)", txt, re.IGNORECASE)
        if om_id == "004":
            assert re.search(r"(?:`?0`?|aucun)\s+manifeste", txt, re.IGNORECASE)
        if om_id == "007":
            assert re.search(r"(?:jamais|interdi\w+)[^\n]*latest|latest[^\n]*(?:jamais|interdi\w+)", txt, re.IGNORECASE)
            assert "symlink" in txt.lower() and "chemin hôte" in txt.lower()

    generic_om_paths = sorted((dch.MODULE_ROOT / "docs/missions").glob("0[0-4][0-9]_*.md"))
    assert [p.relative_to(dch.MODULE_ROOT).as_posix() for p in generic_om_paths] == sorted(dch.EXPECTED_GENERIC_OMS.keys())
    for om_path in generic_om_paths:
        angle_hits = dch.ANGLE_PLACEHOLDER_RE.findall(dch.HTML_COMMENT_RE.sub("", om_path.read_text(encoding="utf-8")))
        assert angle_hits == [], f"Unresolved angle-bracket placeholder(s) in {om_path.name}: {angle_hits}"
    for bad_sample in ("<release_id>", "<build_id>", "<à compléter>"):
        assert dch.ANGLE_PLACEHOLDER_RE.findall(bad_sample) == [bad_sample]
    assert dch.ANGLE_PLACEHOLDER_RE.findall(dch.HTML_COMMENT_RE.sub("", "<!-- MODE: READ_ONLY --> <-> <= 12 >= 85 % {release_id}_{build_id}")) == []


def test_BUILDER_DEVEX_01_readme_and_guides_coherence() -> None:
    """Validate README.md and docs/guides/ parity, snake_case regex, logo doc, Make targets, and secrets."""
    cfg = load_config(dch.MODULE_ROOT)
    release_id, build_id = str(cfg["sources.release_id"]), str(cfg["sources.build_id"])
    assert (dch.MODULE_ROOT / "README.md").is_file(), "Missing module README.md"
    guide_files = sorted(p for p in (dch.MODULE_ROOT / "docs/guides").rglob("*") if p.is_file())
    assert [p.relative_to(dch.MODULE_ROOT).as_posix() for p in guide_files] == dch.EXPECTED_GUIDES
    assert all(dch.GUIDE_SNAKE_CASE_RE.fullmatch(p.name) for p in guide_files)
    assert all(dch.GUIDE_SNAKE_CASE_RE.fullmatch(ok) for ok in ("public_portal.md", "datarade_editorial_kit.md", "devex_qa_and_harness.md"))
    assert all(dch.GUIDE_SNAKE_CASE_RE.fullmatch(bad) is None for bad in ("GUIDE_PUBLIC_PORTAL.md", "Public_Portal.md", "public-portal.md", "1_guide.md", "public_portal.txt"))

    real_targets = set(re.findall(r"^([a-zA-Z0-9_-]+):(?!=)", dch.read_all_makefiles(), re.MULTILINE))
    assert real_targets == set(dch.EXPECTED_MAKE_TARGETS)
    readme_txt = dch.read_rel("README.md")
    for guide_rel in dch.EXPECTED_GUIDES:
        link_re = re.compile(rf"\[[^\]]+\]\({re.escape(guide_rel)}\)")
        assert link_re.search(readme_txt) is not None, f"Missing clickable README link to {guide_rel}"
        assert link_re.search(f"- `{guide_rel}`") is None
    draft_re = re.compile(r"\b(?:sous-lot|TODO|TBD)\b", re.IGNORECASE)
    assert draft_re.findall("sous-lot 2 TODO TBD") == ["sous-lot", "TODO", "TBD"]
    assert dch.LEGACY_GUIDE_REF_RE.findall("GUIDE_PUBLIC_PORTAL.md") == ["GUIDE_PUBLIC_PORTAL.md"]
    secret_re = re.compile(r"(?:/home/|/Users/|C:\\|\.aws/credentials|(?:AKIA|ASIA)[0-9A-Z]{16}|accessKeys|[A-Za-z0-9_/-]+\.(?:pem|key)\b)")
    for rel in ("README.md", *dch.EXPECTED_GUIDES):
        txt = dch.read_rel(rel)
        assert release_id in txt and build_id in txt, f"Active couple ({release_id}, {build_id}) missing in {rel}"
        assert dch.OBSOLETE_RELEASE_RE.search(txt) is None and dch.OBSOLETE_BUILD_RE.search(txt) is None, f"Obsolete couple in {rel}"
        assert not draft_re.findall(txt) and dch.LEGACY_GUIDE_REF_RE.findall(txt) == [], f"Draft/legacy ref in {rel}"
        allowed = real_targets | ({"batch-plan"} if rel == "docs/guides/devex_qa_and_harness.md" else set())
        bad_targets = sorted(set(re.findall(r"\bmake\s+([a-zA-Z0-9_-]+)", txt)) - allowed)
        assert not bad_targets, f"Unknown make target(s) in {rel}: {bad_targets}"
        assert not secret_re.findall(txt), f"Sensitive path or secret leak in {rel}"
    portal_doc = dch.read_rel("docs/guides/public_portal.md")
    logo_tokens = ("logo_master.jpeg", "config/static/img/logo.jpeg", "720x200", "100 000", "360x100", "3.4", "3.8", "SOF0", "SOF2")
    assert all(tok in portal_doc for tok in logo_tokens), "Missing logo guard/regeneration token(s) in public_portal.md"
    devex_doc = dch.read_rel("docs/guides/devex_qa_and_harness.md")
    assert "001..007" in readme_txt and "007_plan_medium_isolation_etancheite_module.md" in devex_doc
    assert dch.OM001_AUTO_EXCLUDE_RE.search(devex_doc) is not None and 'om_targets="001"' in devex_doc and "002..007" in devex_doc
    assert all(scope in devex_doc for scope in ("geo-etl", "modules/isfyou-builder", "../isfyou-site"))


def test_BUILDER_DEVEX_01_repo_tree_excludes_data_and_marks_fractals(tmp_path: Path) -> None:
    """Validate tools.repo_tree exclusions, !NEAR/!OVER markers, AST skeleton, and Make delegation."""
    for rel, content in dch.REPO_TREE_FIXTURE_FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(content, encoding="utf-8")
    out_path = tmp_path / "tmp/repo_tree.txt"
    stats = write_repo_tree(tmp_path, out_path)
    txt = out_path.read_text(encoding="utf-8")
    assert stats["files"] == 6 and stats["near"] == 2 and stats["over"] == 1
    assert "excluded=data,tmp,caches,oneshot_oms" in txt
    assert "data/" not in txt and "tmp/" not in txt and "__pycache__" not in txt
    for excluded_tok in (
        "docs/missions/_archive", "050_oneshot_lower.md", "099_oneshot_upper.md",
        "100_oneshot_three_digits.md", "999_oneshot_max.md", "001_archived.md", "055_archived.md",
    ):
        assert excluded_tok not in txt
    assert "docs/missions/001_plan_high_sample.md (1L)\n" in txt
    assert "docs/missions/049_generic_boundary.md (1L)\n" in txt
    assert "core/near_mod.py (298/350L 85% !NEAR)" in txt and "  class SampleBox [1 defs]: run" in txt and "  def helper" in txt
    assert "docs/ssot/yaml/specs/BUILDER_TEST_01.yaml (40/45L 88% !NEAR)" in txt
    assert "tools/over_tool.py (251/250L 100% !OVER)" in txt and "core/ok_mod.py (10/350L 2%)\n" in txt
    assert "$(PYTHON) -m tools.repo_tree" in dch.read_rel("makefiles/00_helpers.mk")
    real_txt, real_stats = render_repo_tree(dch.MODULE_ROOT)
    assert real_stats["lines"] <= 215 and real_stats["over"] == 0
    assert "excluded=data,tmp,caches,oneshot_oms" in real_txt and "docs/missions/_archive" not in real_txt
    assert re.search(r"^docs/missions/(?:0[5-9]\d|[1-9]\d{2})_", real_txt, re.MULTILINE) is None
    assert all(f"{rel} (" in real_txt for rel in dch.EXPECTED_GENERIC_OMS)
