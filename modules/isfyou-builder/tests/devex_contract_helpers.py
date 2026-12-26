# tests/devex_contract_helpers.py
"""[BUILDER-DEVEX-01] Shared DevEx contract tables, regexes, and helpers for harness and OM tests."""

from pathlib import Path
import re
from typing import Dict, List, Tuple

from config.settings import load_config
from tests.fixture_payloads import BUILD_ID, RELEASE_ID

MODULE_ROOT = Path(__file__).resolve().parent.parent
GIT_CMD_RE = re.compile(r"\bgit\s+(?:status|log|diff|add|commit|push|pull|checkout|reset|branch|fetch|merge|rebase|rev-parse|clone)\b")
CANONICAL_SECTIONS: List[str] = ["Contexte", "Faits & Mesures", "Rapports Sources", "Objectif & Invariants", "Pistes d'Exploration", "Validation"]
LEGACY_PRIVATE_TARGET = "build" + "-private"
FORBIDDEN_PARENT_TOOLS: Tuple[str, ...] = ("sync_headers.py", "make budget", "make iso-activate", "make etl")
OBSOLETE_RELEASE_RE = re.compile(r"\bv1\.03(?![.\d])")
OBSOLETE_BUILD_RE = re.compile(r"\bb747-lot320\.5\b")
EXPLICIT_COUPLE_RE = re.compile(r"\(v\d+\.\d+(?:\.\d+)?,\s*b\d+-lot\d+(?:\.\d+)?\)")
PLACEHOLDER_RE = re.compile(r"<\s*[àa]\s+compl[ée]ter", re.IGNORECASE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
ANGLE_PLACEHOLDER_RE = re.compile(r"<[A-Za-zÀ-ÿ0-9_][A-Za-zÀ-ÿ0-9_.|/\s-]*>")
HARDCODED_VERSION_OR_BUILD_RE = re.compile(r"(?<![A-Za-z0-9])(?:v\d+\.\d+(?:\.\d+)?|b\d+-lot\d+(?:\.\d+)?)(?![0-9])")
GUIDE_SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*\.md$")
LEGACY_GUIDE_REF_RE = re.compile(r"\bGUIDE_[A-Z0-9_]+\.md\b")
AGENTS_REREAD_RE = re.compile(r"\b(?:lis|lire|relis|relire)\b[^\n]*AGENTS\.md", re.IGNORECASE)
OM001_AUTO_EXCLUDE_RE = re.compile(r"auto-exclu\w*[^\n]*001[^\n]*002\.\.007|001[^\n]*auto-exclu\w*[^\n]*002\.\.007", re.IGNORECASE)

REQUIRED_HARNESS_FILES: Tuple[str, ...] = (
    "Dockerfile", "requirements.txt", "mypy.ini", "pytest.ini", ".gitignore", ".dockerignore",
    "Makefile", "makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk",
    "config/agent_harness_contract.yaml", "AGENTS.md", "meta_prompt.yaml",
    "docs/ssot/prompt_initio.txt", "docs/ssot/yaml/specs/00_document.yaml",
    *(f"docs/prompts/{p}_{m}.txt" for p in ("om", "inv", "run") for m in ("read", "plan", "write")),
)
EXPECTED_MAKE_TARGETS: Tuple[str, ...] = (
    "help", "mypy", "test", "check-q", "tree", "clean",
    "build-public", "build-datarade", "build-all", "audit-public", "publish-public",
)
REQUIRED_AGENTS_TOKENS: Tuple[str, ...] = (
    "build-public", "build-datarade", RELEASE_ID, BUILD_ID,
    "4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489",
    "29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0",
    "~/.aws", "AWS_*", "docs/ssot/yaml/specs/", "[BUILDER-DEVEX-01]", "001..007", "orchestrator/",
)
REQUIRED_META_KEYS: Tuple[str, ...] = (
    "document", "ai_directives", "ast_symbol_tree_guide", "cli_investigation_routing",
    "ssot_governance", "paths", "agent_harness_contract",
)
OM_TEMPLATE_EXPECTED: Dict[str, Tuple[str, str]] = {
    "docs/prompts/om_read.txt": ("READ_ONLY", "FORBIDDEN"),
    "docs/prompts/om_plan.txt": ("READ_ONLY_PLAN", "FORBIDDEN"),
    "docs/prompts/om_write.txt": ("WRITE_COMMIT", "ALLOWED"),
}
_BASE_PH: Tuple[str, ...] = ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}")
PROMPT_PLACEHOLDERS: Dict[str, Tuple[str, ...]] = {
    "docs/prompts/inv_read.txt": (*_BASE_PH, "{REPORT_FILE}", "{DRAFT_CONTENT}"),
    "docs/prompts/inv_plan.txt": (*_BASE_PH, "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}", "{DRAFT_CONTENT}"),
    "docs/prompts/inv_write.txt": (*_BASE_PH, "{DRAFT_CONTENT}"),
    "docs/prompts/run_read.txt": (*_BASE_PH, "{REPORT_FILE}"),
    "docs/prompts/run_plan.txt": (*_BASE_PH, "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}"),
    "docs/prompts/run_write.txt": (*_BASE_PH, "{REPORT_FILE}"),
}
EXPECTED_GENERIC_OMS: Dict[str, Tuple[str, str, str]] = {
    "docs/missions/001_plan_high_synchronisation_missions_generiques_module.md": ("001", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/002_plan_high_mise_a_niveau_release_geo_etl.md": ("002", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/003_plan_medium_synchronisation_ssot_et_specs.md": ("003", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/004_read_medium_audit_ip_seo_et_liens_portail.md": ("004", "READ_ONLY", "om_read"),
    "docs/missions/005_plan_medium_hygiene_ast_et_fractales.md": ("005", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/006_plan_medium_tests_templates_et_ux_portails.md": ("006", "READ_ONLY_PLAN", "om_plan"),
    "docs/missions/007_plan_medium_isolation_etancheite_module.md": ("007", "READ_ONLY_PLAN", "om_plan"),
}
OM_REQUIRED_TOKENS: Dict[str, Tuple[str, ...]] = {
    "001": (
        "001..007", "002..007", 'om_targets="001"', "geo-etl", "modules/isfyou-builder", "../isfyou-site",
        "docs/ssot/prompt_initio.txt", "docs/prompts/*", "om_targets",
    ),
    "002": (
        "tests/devex_contract_helpers.py", "tests/site_audit_helpers.py", "om_targets", "near=0, over=0",
        "docs/guides/public_portal.md", "docs/guides/datarade_editorial_kit.md", "docs/guides/devex_qa_and_harness.md",
        "720x200", ".badge-private",
    ),
    "003": (
        "docs/guides/public_portal.md", "docs/guides/datarade_editorial_kit.md", "docs/guides/devex_qa_and_harness.md",
        "README.md", "!docs/guides/*.md", r"^[a-z][a-z0-9_]*\.md$", "om_targets", "near=0, over=0",
    ),
    "004": (
        "make audit-public", "core/mini_portal_rewriter.py", "core/portal_guards.py", "tests/site_audit_helpers.py",
        "meta description", "canonical", ".badge-private", "parse_jpeg_dimensions", "audit_public_logo",
        "SOF0", "SOF1", "SOF2", "100 000", "360x100", "3.4", "3.8",
        "config/static/img/logo.jpeg", "720x200", "25 340", "logo_master.jpeg",
    ),
    "005": ("tests/ast_guard_helpers.py", "tests/devex_contract_helpers.py", "tests/site_audit_helpers.py", "near=0, over=0"),
    "006": (
        "pytest", "config/templates/site", "config/site_public_catalog.yaml", "make audit-public", "{release_id}", "{build_id}",
        "tests/site_audit_helpers.py", "tests/devex_contract_helpers.py", "om_targets", "near=0, over=0",
        "docs/guides/public_portal.md", "720x200", "core/mini_portal_rewriter.py", ".badge-private",
    ),
    "007": (
        "HANDS_OFF_INI", "make audit-public", "core/portal_guards.py", "tests/ast_guard_helpers.py",
        "720x200", ".badge-private", "/site_out", "data/pins", "data/common", "data/ssot",
        "orchestrator", "near=0, over=0",
    ),
}
EXPECTED_GUIDES: List[str] = [
    "docs/guides/datarade_editorial_kit.md",
    "docs/guides/devex_qa_and_harness.md",
    "docs/guides/public_portal.md",
]
REPO_TREE_FIXTURE_FILES: Dict[str, str] = {
    "data/batches/x.txt": "skip\n", "tmp/old.txt": "skip\n", "core/__pycache__/x.pyc": "skip\n",
    "core/near_mod.py": "class SampleBox:\n    def run(self) -> None:\n        pass\n\ndef helper() -> None:\n    pass\n" + "# x\n" * 292,
    "docs/ssot/yaml/specs/BUILDER_TEST_01.yaml": "# s\n" * 40,
    "tools/over_tool.py": "# o\n" * 251, "core/ok_mod.py": "# ok\n" * 10,
    "docs/missions/001_plan_high_sample.md": "# generic\n",
    "docs/missions/049_generic_boundary.md": "# generic\n",
    "docs/missions/050_oneshot_lower.md": "# oneshot\n",
    "docs/missions/099_oneshot_upper.md": "# oneshot\n",
    "docs/missions/100_oneshot_three_digits.md": "# oneshot\n",
    "docs/missions/999_oneshot_max.md": "# oneshot\n",
    "docs/missions/_archive/001_archived.md": "# archived\n",
    "docs/missions/_archive/nested/055_archived.md": "# archived\n",
}


def active_upstream_couple() -> str:
    """Return the active locked upstream (release_id, build_id) tuple from portal_build.ini."""
    cfg = load_config(MODULE_ROOT)
    return f"({cfg['sources.release_id']}, {cfg['sources.build_id']})"


def read_rel(rel: str) -> str:
    """Read a UTF-8 text file relative to MODULE_ROOT."""
    return (MODULE_ROOT / rel).read_text(encoding="utf-8")


def non_comment_lines(rel: str) -> List[str]:
    """Return stripped non-empty, non-comment lines from a module-relative file."""
    return [ln.strip() for ln in read_rel(rel).splitlines() if ln.strip() and not ln.strip().startswith("#")]


def read_all_makefiles() -> str:
    """Return concatenated source of Makefile and modular makefiles/ fragments."""
    return "\n".join(read_rel(rel) for rel in ("Makefile", "makefiles/00_helpers.mk", "makefiles/01_build.mk", "makefiles/02_publish.mk"))
