# tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py

from pathlib import Path
import re
from typing import Dict, List, Set

from tools.mixins.om_manager import OM_TEMPLATE_MARKER_RE
from tools.om_manager import OmManagerTool

_FORBIDDEN_DOC_REFS = (
    "tools/run_patches.py", "tools/night_auditor.py", "tools/run_om_agy.py",
    "config/nights_missions", "make night-audit", "export_table_to_parquet",
    "make agy-inv", "make agy-run", "make agy-tail", "make agy-stop", "make batch-migrate-lots",
    "make update-paths", "update_paths",
    "tmp/agy_logs/", "tmp/audit_report_", "[cite:", "17-Stage",
    "GEO_SANDBOX_TEST_GUIDE.md", "AGY_BATCH_DEBUGGING_AND_RECOVERY.md",
)
_EXPLICIT_REPO_PATH_RE = re.compile(
    r"(?<![a-zA-Z0-9_./-])((?:core|executors|tools|config|tests)/[a-zA-Z0-9_/-]+\.(?:py|sql|yaml|ini|csv|sh)|docs/guides/[a-zA-Z0-9_/-]+\.md)\b"
)
_OBSOLETE_VER_RE = re.compile(r"\bv1\.(?:5\d|60|61|62)\b")
_VERSIONED_DOCS_PATH_RE = re.compile(r"docs/v\d+\.\d+/")
_BANNED_OFF_RE = re.compile(r"(?:`OFF`|\"OFF\"|'OFF'|OFF\|OFF)")
_OBSOLETE_COUNT_RE = re.compile(
    r"(?:\b(?:23/23|23\s+CSV|26(?:[\s-]+|/26\s+)CSV|FK\s+26/26|25\s+guides?|26\s+guides?|01\.\.25"
    r"|21\s+(?:Stages?|[ée]tapes?)|30\s+(?:stages?|[ée]tapes?)\s+multi-DAG"
    r"|(?:14|19)\s+(?:stages?|[ée]tapes?)\s+ISO|21\s+dossiers?\s+SQL"
    r"|0\s+NEAR|TEST\s*<=\s*212L?|90\s+specs?)\b"
    r"|\b17\s+specs?\s+`?TOOL|\b238\s+fichiers?\s+`?test_\*\.py"
    r"|`21`\s+(?:Stages?|[ée]tapes?)\b|`(?:14|19)`\s+(?:stages?|[ée]tapes?)\s+ISO\b|`21`\s+dossiers?\s+SQL\b"
    r"|`0\s+NEAR`|`TEST<=212L`|`90`\s+specs?\b|`17`\s+specs?\s+`?TOOL|`238`\s+fichiers?\s+`?test_\*\.py"
    r"|(?:28[\s_]500|32[\s_]000|40[\s_]000|42[\s_]000)\s*B\b)",
    re.IGNORECASE,
)
_LEGACY_ACTIVATE_RE = re.compile(r"\bmake\s+(?:(?:etl-)?activate\b|[a-z-]+-activate\b[^\n`]*\baliases=)")
_MAKE_CMD_RE = re.compile(r"(?:`|^\s*(?:\$\s*)?|&&\s*)make\s+([a-zA-Z][a-zA-Z0-9_-]*)\b", re.MULTILINE)
_MK_TARGET_RE = re.compile(r"^([a-zA-Z0-9_-]+)\s*:(?!=)", re.MULTILINE)
_MISSION_L2_RE = re.compile(r"^# Mission (\d{3}) \[(READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT)\] — .+$")
_MISSION_L3_RE = re.compile(
    r"^<!-- MODE: (READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT) \| MUTATIONS: (FORBIDDEN|ALLOWED) \| DELIVERABLE: final_report\.md -->$"
)
_TARGET_RUNS_START = "<!-- >>> [TARGET_RUNS_START] -->"
_TARGET_RUNS_END = "<!-- <<< [TARGET_RUNS_END] -->"
_HARDCODED_VER_RE = re.compile(r"(?:docs/v\d+\.\d+/|\bv\d+\.\d+\b)")
_LEGACY_INI_RE = re.compile(
    r"\b(?:00_global\.ini|01_global_routing_cube\.ini|02_crossborder_perimeters\.ini|00_infra_dag\.ini|00_overture_dag\.ini)\b"
)
_PURGED_MISSION_REFS = (
    "tools/build_datalake.py", "make datalake-build", "make datalake-status",
    "data/datalake/", "datalake_v1", "datalake_base_dir",
    "data/exports/active", "docs/business_sql/", "docs/portal/routes/",
)
_BANNED_CRS_RE = re.compile(r"\bEPSG:(?:3812|4326)\b", re.IGNORECASE)
_GENERIC_OM_STALE_RE = re.compile(
    r"(?:\b2x12\b|pillars_memory_limit_gb\s*=\s*32\b|\b24/24\b|`?001`?\.\.`?024`?"
    r"|telemetry_heartbeats\.parquet[`\s(]*`?29\b)",
    re.IGNORECASE,
)
_META_PROMPT_MAX_BYTES = 20000
_AGENTS_MD_MAX_BYTES = 8000
_STRUCTURED_MISSION_NAME_RE = re.compile(r"^(\d{3})_(read|plan|write)_(high|medium)_[a-z0-9_]+\.md$")
_FILENAME_MODE_MAP = {"read": "READ_ONLY", "plan": "READ_ONLY_PLAN", "write": "WRITE_COMMIT"}
_GUIDE_CATEGORIES = frozenset({"infra", "theory", "ssot_csv", "pipeline_iso", "qa_and_exports", "devex_batch"})
_GUIDE_SNAKE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*\.md$")


class DocCoherenceAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Mechanical documentation coherence auditor (versions, sentinels, counts, Makefile targets)."""

    @staticmethod
    def _collect_makefile_targets(root_dir: Path) -> Set[str]:
        targets: Set[str] = set()
        mk_files = [root_dir / "Makefile"] if (root_dir / "Makefile").is_file() else []
        if (root_dir / "makefiles").is_dir():
            mk_files.extend(sorted((root_dir / "makefiles").glob("*.mk")))
        for mf in mk_files:
            targets.update(_MK_TARGET_RE.findall(mf.read_text(encoding="utf-8", errors="replace")))
        return targets

    @staticmethod
    def _collect_guide_layout_issues(root_dir: Path) -> List[str]:
        guides_dir = root_dir / "docs/guides"
        if not guides_dir.is_dir():
            return []
        issues: List[str] = []
        allowed = sorted(_GUIDE_CATEGORIES)
        for entry in sorted(guides_dir.iterdir()):
            if entry.is_file():
                issues.append(f"docs/guides/{entry.name}: flat file forbidden in docs/guides/ (must reside under one of {allowed})")
            elif entry.is_dir() and entry.name not in _GUIDE_CATEGORIES:
                issues.append(f"docs/guides/{entry.name}: invalid guide category '{entry.name}' (allowed: {allowed})")
            elif entry.is_dir():
                for child in sorted(entry.rglob("*")):
                    rel = child.relative_to(root_dir).as_posix()
                    if child.is_dir():
                        issues.append(f"{rel}: nested subdirectory forbidden under docs/guides/{entry.name}/")
                    elif child.is_file() and child.parent == entry and _GUIDE_SNAKE_NAME_RE.match(child.name) is None:
                        issues.append(f"{rel}: invalid guide filename '{child.name}' (expected strict snake_case '^[a-z][a-z0-9_]*\\.md$')")
        return issues

    @classmethod
    def _collect_generic_mission_issues(cls, root_dir: Path, mk_targets: Set[str], check_disk: bool) -> List[str]:
        missions_dir = root_dir / "docs/missions"
        if not missions_dir.is_dir():
            return []
        issues: List[str] = []
        seen_ids: Dict[str, str] = {}
        om_linter = OmManagerTool(root_dir=root_dir)
        for mf in sorted(missions_dir.glob("0[0-4][0-9]_*.md")):
            if not mf.is_file():
                continue
            rel = mf.relative_to(root_dir).as_posix()
            txt = mf.read_text(encoding="utf-8", errors="replace")
            lines = txt.splitlines()
            expected_id = mf.name[:3]
            if expected_id in seen_ids:
                issues.append(f"{rel}: duplicate generic mission ID '{expected_id}' (already used by '{seen_ids[expected_id]}')")
            else:
                seen_ids[expected_id] = rel
            if len(lines) < 3 or lines[0].strip() != f"# {rel}":
                issues.append(f"{rel}: invalid L1 fractal header (expected '# {rel}')")
            l2_match = _MISSION_L2_RE.match(lines[1].strip()) if len(lines) >= 2 else None
            if l2_match is None or l2_match.group(1) != expected_id:
                issues.append(f"{rel}: invalid L2 mission header (expected '# Mission {expected_id} [<MODE>] — <Title>')")
            l3_match = _MISSION_L3_RE.match(lines[2].strip()) if len(lines) >= 3 else None
            if l3_match is None:
                issues.append(f"{rel}: invalid L3 mode comment (expected '<!-- MODE: ... | MUTATIONS: ... | DELIVERABLE: final_report.md -->')")
            if l2_match is not None and l3_match is not None:
                l2_mode = l2_match.group(2)
                l3_mode, l3_mut = l3_match.group(1), l3_match.group(2)
                expected_mut = "ALLOWED" if l3_mode == "WRITE_COMMIT" else "FORBIDDEN"
                if l2_mode != l3_mode or l3_mut != expected_mut:
                    issues.append(f"{rel}: inconsistent header mode/mutations (L2={l2_mode}, L3={l3_mode}/{l3_mut}, expected {l3_mode}/{expected_mut})")
            name_m = _STRUCTURED_MISSION_NAME_RE.match(mf.name)
            if name_m is None:
                issues.append(f"{rel}: invalid structured generic mission filename (expected '0XX_{{read|plan|write}}_{{high|medium}}_{{slug}}.md')")
            elif l3_match is not None:
                expected_fn_mode = _FILENAME_MODE_MAP[name_m.group(2)]
                if l3_match.group(1) != expected_fn_mode:
                    issues.append(f"{rel}: inconsistent filename mode prefix '{name_m.group(2)}' vs L3 MODE '{l3_match.group(1)}' (expected '{expected_fn_mode}')")
            l4_line = lines[3].strip() if len(lines) >= 4 else ""
            if OM_TEMPLATE_MARKER_RE.match(l4_line) is None:
                issues.append(f"{rel}: missing or invalid L4 OM_TEMPLATE marker (expected '<!-- OM_TEMPLATE: om_<read|plan|write> -->')")
            start_pos, end_pos = txt.find(_TARGET_RUNS_START), txt.find(_TARGET_RUNS_END)
            if start_pos == -1 or end_pos == -1 or start_pos >= end_pos:
                issues.append(f"{rel}: missing or malformed TARGET_RUNS markers")
            issues.extend(f"{rel}: hardcoded version '{m}' forbidden in generic mission" for m in sorted(set(_HARDCODED_VER_RE.findall(txt))))
            issues.extend(f"{rel}: legacy INI filename '{m}' forbidden in generic mission" for m in sorted(set(_LEGACY_INI_RE.findall(txt))))
            issues.extend(f"{rel}: purged tool/reference '{b}' forbidden in generic mission" for b in _FORBIDDEN_DOC_REFS + _PURGED_MISSION_REFS if b in txt)
            issues.extend(f"{rel}: banned CRS '{m}' forbidden in generic mission" for m in sorted(set(_BANNED_CRS_RE.findall(txt))))
            issues.extend(f"{rel}: obsolete counter '{m}'" for m in sorted(set(_OBSOLETE_COUNT_RE.findall(txt))))
            issues.extend(f"{rel}: stale generic mission constant '{m}'" for m in sorted(set(_GENERIC_OM_STALE_RE.findall(txt))))
            if any(_LEGACY_ACTIVATE_RE.search(ln) for ln in txt.splitlines() if "alias silencieux" not in ln.lower()):
                issues.append(f"{rel}: legacy 'make activate'/'make etl-activate' or 'aliases=' CLI syntax forbidden in generic mission")
            if mk_targets:
                for m_tgt in sorted(set(_MAKE_CMD_RE.findall(txt))):
                    if m_tgt not in mk_targets and m_tgt not in ("curl", "gcc", "install"):
                        issues.append(f"{rel}: unknown Makefile target 'make {m_tgt}'")
            if check_disk:
                issues.extend(f"{rel}: dangling file path '{p}'" for p in sorted(set(_EXPLICIT_REPO_PATH_RE.findall(txt))) if not (root_dir / p).exists())
            for lint_msg in om_linter.lint_mission_text(rel, txt, preflight=False):
                entry = f"{rel}: {lint_msg}"
                if entry not in issues:
                    issues.append(entry)
        return issues

    @classmethod
    def collect_doc_coherence_issues(cls, root_dir: Path) -> List[str]:
        check_disk = (root_dir / "Makefile").is_file()
        mk_targets = cls._collect_makefile_targets(root_dir) if check_disk else set()
        issues: List[str] = []
        targets = [
            root_dir / p
            for p in ("meta_prompt.yaml", "AGENTS.md", "README.md", "docs/ssot/prompt_initio.txt")
            if (root_dir / p).is_file()
        ] + [
            f
            for sub, pat in (("docs/prompts", "*.txt"), ("docs/guides", "*.md"), ("docs/ssot/yaml", "*.yaml"))
            if (root_dir / sub).is_dir()
            for f in sorted((root_dir / sub).rglob(pat))
        ]
        for tf in targets:
            rel, txt = tf.relative_to(root_dir).as_posix(), tf.read_text(encoding="utf-8", errors="replace")
            if rel == "meta_prompt.yaml" and (size_b := tf.stat().st_size) > _META_PROMPT_MAX_BYTES:
                issues.append(f"{rel}: size {size_b} B exceeds _META_PROMPT_MAX_BYTES={_META_PROMPT_MAX_BYTES} B (single read_file <= 46080 B)")
            elif rel == "AGENTS.md" and (size_b := tf.stat().st_size) > _AGENTS_MD_MAX_BYTES:
                issues.append(f"{rel}: size {size_b} B exceeds _AGENTS_MD_MAX_BYTES={_AGENTS_MD_MAX_BYTES} B")
            issues.extend(
                f"{rel}: obsolete version path '{m}' (expected 'docs/ssot/')"
                for m in sorted(set(_VERSIONED_DOCS_PATH_RE.findall(txt)))
            )
            issues.extend(
                f"{rel}: obsolete version mention '{m}' (use dynamic build_id or docs/ssot/)"
                for m in sorted(set(_OBSOLETE_VER_RE.findall(txt)))
            )
            issues.extend(f"{rel}: obsolete removed reference '{b}'" for b in _FORBIDDEN_DOC_REFS if b in txt)
            for m_off in sorted(set(_BANNED_OFF_RE.findall(txt))):
                if "interdit" not in txt.lower() and "forbidden" not in txt.lower() and "banni" not in txt.lower():
                    issues.append(f"{rel}: banned OFF sentinel '{m_off}' (use NONE)")
            issues.extend(f"{rel}: obsolete counter '{m}'" for m in sorted(set(_OBSOLETE_COUNT_RE.findall(txt))))
            if any(_LEGACY_ACTIVATE_RE.search(ln) for ln in txt.splitlines() if "alias silencieux" not in ln.lower()):
                issues.append(f"{rel}: legacy 'make activate'/'make etl-activate' or 'aliases=' CLI syntax (use 'make <dag>-activate stages=...')")
            if mk_targets:
                for m_tgt in sorted(set(_MAKE_CMD_RE.findall(txt))):
                    if m_tgt not in mk_targets and m_tgt not in ("curl", "gcc", "install"):
                        issues.append(f"{rel}: unknown Makefile target 'make {m_tgt}'")
            if check_disk:
                issues.extend(f"{rel}: dangling file path '{p}'" for p in sorted(set(_EXPLICIT_REPO_PATH_RE.findall(txt))) if not (root_dir / p).exists())
        issues.extend(cls._collect_generic_mission_issues(root_dir, mk_targets, check_disk))
        issues.extend(cls._collect_guide_layout_issues(root_dir))
        return issues
