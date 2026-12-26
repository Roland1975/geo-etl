# tests/test_ORCH_BATCH_01_generic_om_catalog.py
"""[ORCH-BATCH-01] CI guards for orchestrator generic OM catalog 001..007, contract parity, and governance sync."""

from pathlib import Path
import re
from typing import Any, Dict, List, Tuple

import yaml

from tools.base_tool import resolve_orchestrator_root
from tools.mixins.om_manager import OM_CANONICAL_SECTIONS
from tools.om_manager import OmManagerTool

ORCH_ROOT: Path = resolve_orchestrator_root()
MISSIONS_DIR: Path = ORCH_ROOT / "docs/missions"

EXPECTED_GENERIC_OMS: Tuple[Tuple[str, str, str, str], ...] = (
    ("001", "001_plan_high_synchronisation_missions_generiques_orchestrator.md", "READ_ONLY_PLAN", "om_plan"),
    ("002", "002_plan_high_durcissement_scheduler_et_self_heal.md", "READ_ONLY_PLAN", "om_plan"),
    ("003", "003_plan_medium_agy_run_isolation_aws_et_kv_cache.md", "READ_ONLY_PLAN", "om_plan"),
    ("004", "004_plan_medium_ssot_tests_makefile_et_contrats.md", "READ_ONLY_PLAN", "om_plan"),
    ("005", "005_plan_medium_hygiene_ast_et_fractales.md", "READ_ONLY_PLAN", "om_plan"),
    ("006", "006_read_medium_audit_sante_file_kv_et_quotas.md", "READ_ONLY", "om_read"),
    ("007", "007_plan_high_isolation_etancheite_orchestrator.md", "READ_ONLY_PLAN", "om_plan"),
)

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_ANGLE_PLACEHOLDER_RE = re.compile(r"<([A-Za-zÀ-ÿ][^<>\n]{0,80})>")
_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_BANNED_ETL_RE = re.compile(
    r"(?<![a-z0-9_-])(make\s+iso-activate|make\s+infra-activate|make\s+overture-activate|"
    r"make\s+exp-activate|make\s+exp-docs|make\s+overture|make\s+exports|"
    r"make\s+infra|make\s+etl|valhalla-restart|valhalla-stop)(?![a-z0-9_-])",
    re.IGNORECASE,
)
_BANNED_AWS_CMD_RE = re.compile(r"\baws\s+(?:s3|sts|iam|configure|ec2|secretsmanager)\b", re.IGNORECASE)
_FORBIDS_MANIFEST_RE = re.compile(r"(?:`?0`?|aucun)\s+manifeste", re.IGNORECASE)
_IMMUTABLE_PROMPT_INITIO_RE = re.compile(r"(?:`?0`?|aucune)\s+alt[ée]ration[^\n]*prompt_initio\.txt", re.IGNORECASE)


def _strip_html_comments(text: str) -> str:
    return _HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _parse_h2_sections(text: str) -> Tuple[List[str], Dict[str, List[str]]]:
    order: List[str] = []
    bodies: Dict[str, List[str]] = {}
    current: str = ""
    for line in _strip_html_comments(text).splitlines():
        match = _H2_RE.match(line.strip())
        if match is not None:
            current = match.group(1).strip()
            order.append(current)
            bodies[current] = []
        elif current:
            bodies[current].append(line)
    return order, bodies


def test_generic_om_catalog_exact_inventory_headers_sections_and_om_lint() -> None:
    """[ORCH-BATCH-01] Verifies exact 001..007 inventory, 4-line headers, 6 canonical sections, and 0-issue om-lint."""
    discovered = sorted(p.name for p in MISSIONS_DIR.glob("0[0-4][0-9]_*.md") if p.is_file())
    expected_names = [fname for _, fname, _, _ in EXPECTED_GENERIC_OMS]
    assert discovered == expected_names, f"[ORCH-BATCH-01] Generic OM inventory mismatch: {discovered} != {expected_names}"

    tool = OmManagerTool(target="orchestrator", orchestrator_root=ORCH_ROOT, repo_root=ORCH_ROOT.parent)
    for om_id, fname, mode, tpl in EXPECTED_GENERIC_OMS:
        om_path = MISSIONS_DIR / fname
        rel = f"docs/missions/{fname}"
        txt = om_path.read_text(encoding="utf-8")
        lines = txt.splitlines()

        assert len(lines) >= 4, f"[ORCH-BATCH-01] '{rel}' must have at least 4 header lines."
        assert lines[0] == f"# {rel}", f"[ORCH-BATCH-01] Invalid L1 header in '{rel}': {lines[0]!r}"
        assert re.match(rf"^# Mission {om_id} \[{mode}\] — .+$", lines[1]), f"[ORCH-BATCH-01] Invalid L2 in '{rel}': {lines[1]!r}"
        assert lines[2] == f"<!-- MODE: {mode} | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->", f"[ORCH-BATCH-01] Invalid L3 in '{rel}'"
        assert lines[3] == f"<!-- OM_TEMPLATE: {tpl} -->", f"[ORCH-BATCH-01] Invalid L4 in '{rel}': {lines[3]!r}"

        order, bodies = _parse_h2_sections(txt)
        assert order == list(OM_CANONICAL_SECTIONS), f"[ORCH-BATCH-01] Sections out of canonical order in '{rel}': {order}"
        source_non_empty = [ln.strip() for ln in bodies["Rapports Sources"] if ln.strip()]
        assert source_non_empty == ["- N/A"], f"[ORCH-BATCH-01] Expected '- N/A' in '{rel}', got {source_non_empty}"

        assert tool.lint_mission_file(om_path, preflight=False) == [], f"[ORCH-BATCH-01] om-lint failed on '{rel}'"
        assert tool.lint_mission_file(om_path, preflight=True) == [], f"[ORCH-BATCH-01] preflight om-lint failed on '{rel}'"


def test_generic_om_catalog_security_etl_angle_guard_and_clauses() -> None:
    """[ORCH-BATCH-01] Enforces zero ETL/AWS commands, dynamic anti-chevron guard, and mission-specific clauses."""
    for positive in ("<id>", "<slug>", "<path/to/file>", "<Titre>", "<RUN_ID>"):
        assert _ANGLE_PLACEHOLDER_RE.search(positive) is not None, f"[ORCH-BATCH-01] Missed positive {positive!r}"
    for negative in ("{id}", "{slug}", "<= 12", "> 85 %", _strip_html_comments("<!-- MODE: READ_ONLY -->")):
        assert _ANGLE_PLACEHOLDER_RE.search(negative) is None, f"[ORCH-BATCH-01] False match {negative!r}"

    all_generic_paths = sorted(p for p in MISSIONS_DIR.glob("0[0-4][0-9]_*.md") if p.is_file())
    assert len(all_generic_paths) == len(EXPECTED_GENERIC_OMS)
    for om_path in all_generic_paths:
        angle_hits = _ANGLE_PLACEHOLDER_RE.findall(_strip_html_comments(om_path.read_text(encoding="utf-8")))
        assert angle_hits == [], f"[ORCH-BATCH-01] Forbidden angle placeholder(s) in '{om_path.name}': {angle_hits}"

    for om_id, fname, _, _ in EXPECTED_GENERIC_OMS:
        txt = (MISSIONS_DIR / fname).read_text(encoding="utf-8")
        assert _BANNED_ETL_RE.findall(txt) == [], f"[ORCH-BATCH-01] Banned ETL command(s) in '{fname}'"
        assert _BANNED_AWS_CMD_RE.findall(txt) == [], f"[ORCH-BATCH-01] Banned AWS command(s) in '{fname}'"
        for req_tok in ("orchestrator", "requires_etl_replay: false", "make check-q"):
            assert req_tok in txt, f"[ORCH-BATCH-01] Missing required token '{req_tok}' in '{fname}'"

        if om_id in {"001", "002", "003", "004", "005", "007"}:
            assert "AUTO_PLAN_MANIFEST" in txt and "NO_OP_CLEAN" in txt, (
                f"[ORCH-BATCH-01] Plan mission '{fname}' must reference AUTO_PLAN_MANIFEST and NO_OP_CLEAN"
            )
        if om_id == "001":
            assert _IMMUTABLE_PROMPT_INITIO_RE.search(txt) is not None, "[ORCH-BATCH-01] Mission 001 must enforce prompt_initio.txt immutability"
            assert "docs/ssot/prompt_initio.txt" in txt and "docs/prompts/*" in txt, "[ORCH-BATCH-01] Mission 001 must protect prompt templates"
            assert "om_targets=" in txt and 'om_targets="all"' in txt, '[ORCH-BATCH-01] Mission 001 must document om_targets="all"'
        if om_id == "006":
            assert _FORBIDS_MANIFEST_RE.search(txt) is not None, "[ORCH-BATCH-01] Mission 006 must explicitly forbid manifest emission"
            assert "AUTO_PLAN_MANIFEST" not in txt, "[ORCH-BATCH-01] READ_ONLY mission 006 must not reference AUTO_PLAN_MANIFEST"
            assert "make batch-status" in txt and "make batch-agy-clean dry_run=1" in txt, "[ORCH-BATCH-01] Mission 006 missing read-only commands"
        if om_id == "007":
            for tok in (
                "GLOBAL-ARC-31", "ORCH-ARC-01", "python3 -P", "orch_py()", "workspace_targets",
                "allowed_git_prefixes", "check-scope", "build_isolated_agy_env", "redact_aws_secrets",
                "trustedWorkspaces", "verify_workspace_trusted()", "docker_container: null",
                "supports_etl_replay: false", "sys.path", "site.addsitedir",
            ):
                assert tok in txt, f"[ORCH-BATCH-01] Missing isolation token '{tok}' in OM 007"


def test_generic_om_catalog_contract_and_governance_parity() -> None:
    """[ORCH-BATCH-01] Verifies declarative parity across agent_harness_contract.yaml, ORCH_BATCH_01, ORCH_ARC_01, AGENTS, meta_prompt."""
    contract_raw = (ORCH_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8")
    assert len(contract_raw.encode("utf-8")) <= 10_500
    contract_doc: Any = yaml.safe_load(contract_raw)
    assert isinstance(contract_doc, dict) and set(contract_doc.keys()) == {
        "auto_spawn_read_only_contract", "workspace_targets", "ssot_publication_contract",
    }

    auto_c = contract_doc["auto_spawn_read_only_contract"]
    conv = auto_c["mission_catalog_conventions"]
    assert conv["header_lines"] == 4 and conv["canonical_sections"] == list(OM_CANONICAL_SECTIONS)
    expected_modes: Dict[str, Dict[str, str]] = {om_id: {"mode": mode, "template": tpl} for om_id, _, mode, tpl in EXPECTED_GENERIC_OMS}
    assert conv["generic_modes"] == expected_modes

    line_4 = str(auto_c["fractal_header_3_lines"]["line_4"])
    assert "om_read|om_plan|om_write" in line_4
    for sec in OM_CANONICAL_SECTIONS:
        assert sec in line_4, f"[ORCH-BATCH-01] Missing canonical section '{sec}' in fractal_header_3_lines.line_4"
    masked_l4 = _strip_html_comments(line_4)
    assert "<" not in masked_l4 and ">" not in masked_l4 and _ANGLE_PLACEHOLDER_RE.findall(masked_l4) == []

    spec_raw = (ORCH_ROOT / "docs/ssot/yaml/specs/ORCH_BATCH_01.yaml").read_text(encoding="utf-8")
    assert len(spec_raw.splitlines()) <= 45 and len(spec_raw.encode("utf-8")) <= 24_576
    spec_entry = yaml.safe_load(spec_raw)["specifications"][0]
    assert "docs/missions/001..007_*.md" in str(spec_entry["description"])
    assert "docs/missions/001..007_*.md" in str(spec_entry["implementation"])
    assert len(spec_entry["test_binding"]) == 7 and "test_ORCH_BATCH_01_generic_om_catalog.py" in spec_entry["test_binding"]

    arc_raw = (ORCH_ROOT / "docs/ssot/yaml/specs/ORCH_ARC_01.yaml").read_text(encoding="utf-8")
    assert len(arc_raw.splitlines()) <= 45 and len(arc_raw.encode("utf-8")) <= 24_576
    arc_entry = yaml.safe_load(arc_raw)["specifications"][0]
    assert "007_plan_high_isolation_etancheite_orchestrator.md" in str(arc_entry["description"])
    assert "007_plan_high_isolation_etancheite_orchestrator.md" in str(arc_entry["implementation"])

    agents_txt = (ORCH_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(agents_txt.encode("utf-8")) <= 5_500
    for tok in ("`12` suites hermétiques", "`ORCH_BATCH_01.yaml` (`7` suites)", "`ORCH_AGY_01.yaml` (`2` suites)", "docs/missions/001..007_*.md", "om_plan", "om_read"):
        assert tok in agents_txt, f"[ORCH-BATCH-01] Missing '{tok}' in AGENTS.md"

    mp_raw = (ORCH_ROOT / "meta_prompt.yaml").read_text(encoding="utf-8")
    assert len(mp_raw.splitlines()) <= 135 and len(mp_raw.encode("utf-8")) <= 5_500
    mp_doc: Any = yaml.safe_load(mp_raw)
    assert mp_doc["paths"]["generic_om_catalog"] == "docs/missions/001..007_*.md"
    assert "12 suites hermétiques" in mp_raw and "ORCH-BATCH-01 : 7" in mp_raw and "ORCH-AGY-01 : 2" in mp_raw
    role_txt = str(mp_doc["agent_harness_contract"]["role"])
    assert "001..007" in role_txt and "om_plan" in role_txt and "om_read" in role_txt


def test_om_003_and_orch_agy_01_parity() -> None:
    """[ORCH-BATCH-01] Verifies OM 003, ORCH_AGY_01.yaml, and AGENTS.md parity on agy_run_helpers and invariants."""
    om_003_txt = (MISSIONS_DIR / "003_plan_medium_agy_run_isolation_aws_et_kv_cache.md").read_text(encoding="utf-8")
    for tok in (
        "tools/agy_run_helpers.py", "tools/agy_hygiene_helpers.py", "tools/batch_runs_script_renderer.py",
        "config/ini/orchestrator.ini", "tests/test_ORCH_BATCH_01_materializer_om_targets_and_5a.py",
        "AgyDockerExecMixin", "AGY_DOCKER_SESSION_ID", "format_usage_summary",
    ):
        assert tok in om_003_txt, f"[ORCH-BATCH-01] Missing '{tok}' in OM 003"

    agy_spec_raw = (ORCH_ROOT / "docs/ssot/yaml/specs/ORCH_AGY_01.yaml").read_text(encoding="utf-8")
    assert len(agy_spec_raw.splitlines()) <= 45 and len(agy_spec_raw.encode("utf-8")) <= 24_576
    agy_impl = str(yaml.safe_load(agy_spec_raw)["specifications"][0]["implementation"])
    assert "tools/agy_run_helpers.py" in agy_impl and "tools/agy_hygiene_helpers.py" in agy_impl

    agents_txt = (ORCH_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "tools/agy_run_helpers.py" in agents_txt, "[ORCH-BATCH-01] AGENTS.md must reference tools/agy_run_helpers.py"


def test_om_005_and_orch_arc_01_parity() -> None:
    """[ORCH-BATCH-01] Verifies OM 005 parity on 7 fractal categories, AST/homonym/cycle guards, and tooling."""
    om_005_txt = (MISSIONS_DIR / "005_plan_medium_hygiene_ast_et_fractales.md").read_text(encoding="utf-8")
    for tok in (
        "PYTHON<=400L", "tools/export_codebase.py", "tools/sync_headers.py",
        "tests/test_ORCH_ARC_01_contract_and_tooling.py", "bare except",
        "import relatif sortant d'`orchestrator/`", "homonymes `core`, `config`, `tools`, `main`",
        "standalone sans cycle", "PYTHONPATH",
    ):
        assert tok in om_005_txt, f"[ORCH-BATCH-01] Missing '{tok}' in OM 005"
