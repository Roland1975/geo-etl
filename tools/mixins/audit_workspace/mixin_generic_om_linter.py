# tools/mixins/audit_workspace/mixin_generic_om_linter.py
"""[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Pure-stdlib generic OM header, section, placeholder & source report linter."""

from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

OM_CANONICAL_SECTIONS: Tuple[str, ...] = ("Contexte", "Faits & Mesures", "Rapports Sources", "Objectif & Invariants", "Pistes d'Exploration", "Validation")
OM_TEMPLATE_MARKER_RE = re.compile(r"^<!--\s*OM_TEMPLATE:\s*(om_(?:read|plan|write))\s*-->$", re.MULTILINE)
EXCLUDED_NANO_SENTINELS = ("uccle_churchill", "uccle_commune", "colfontaine_commune")

_OM_FILE_ID_RE = re.compile(r"^(\d{3})_")
_L2_MODE_RE = re.compile(r"\[(READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT)\]")
_L3_MODE_RE = re.compile(r"^<!--\s*MODE:\s*(READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT)\b(?:\s*\|\s*MUTATIONS:\s*(FORBIDDEN|ALLOWED)\b)?.*-->$")
_L3_STRICT_RE = re.compile(r"^<!-- MODE: (READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT) \| MUTATIONS: (FORBIDDEN|ALLOWED) \| DELIVERABLE: final_report\.md -->$")
_H2_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TODO_PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b")
_ELLIPSIS_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?\.\.\.\s*$", re.MULTILINE)
_ANGLE_PLACEHOLDER_RE = re.compile(r"<([A-Za-zÀ-ÿ][^<>\n]{0,80})>")
_ALLOWED_CLI_ANGLES = frozenset({"<new_run_id>", "<ref_run_id>", "<RUN_ID>", "<BATCH_ID>", "<STEP_DIR>", "<dag>", "<stage_id>"})
_NANO_SENTINEL_RE = re.compile(rf"(?<![a-z0-9])({'|'.join(EXCLUDED_NANO_SENTINELS)})(?![a-z0-9])", re.IGNORECASE)
_NA_ONLY_RE = re.compile(r"^(?:[-*]\s*)?N/A(?:\s*\([^)\n]*\))?\.?$", re.IGNORECASE)
_REPORT_PATH_RE = re.compile(r"((?:data/batches|docs/missions|tmp)/[^\s`'\"\)\],;]+\.(?:md|txt|yaml|json|parquet))")
_TPL_TO_MODE: Dict[str, str] = {"om_read": "READ_ONLY", "om_plan": "READ_ONLY_PLAN", "om_write": "WRITE_COMMIT"}


class GenericOmLinterMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Pure-stdlib linter for tracked generic missions (0 legacy harness imports)."""

    @staticmethod
    def lint_generic_mission_text(root_dir: Path, rel_path: str, text: str) -> List[str]:
        issues: List[str] = []
        lines = text.splitlines()
        m_id = _OM_FILE_ID_RE.match(Path(rel_path).name)
        mission_id = int(m_id.group(1)) if m_id is not None else None
        tpl_m = OM_TEMPLATE_MARKER_RE.search(text)
        tpl_name = tpl_m.group(1) if tpl_m is not None else None

        l2_line = lines[1].strip() if len(lines) >= 2 else ""
        l2_m = _L2_MODE_RE.search(l2_line)
        l2_mode = l2_m.group(1) if l2_m is not None else None
        l3_mode: Optional[str] = None
        l3_mut: Optional[str] = None
        for hln in [ln.strip() for ln in lines[:6] if ln.strip()][:5]:
            if (l3_m := _L3_MODE_RE.match(hln)) is not None:
                l3_mode, l3_mut = l3_m.group(1), l3_m.group(2)
                break

        if l2_mode is not None and l3_mode is not None and l2_mode != l3_mode:
            issues.append(f"inconsistent mode between L2 [{l2_mode}] and L3 MODE: {l3_mode}")
        if l3_mode is not None and l3_mut is not None:
            exp_mut = "ALLOWED" if l3_mode == "WRITE_COMMIT" else "FORBIDDEN"
            if l3_mut != exp_mut:
                issues.append(f"inconsistent MUTATIONS '{l3_mut}' for MODE '{l3_mode}' (expected '{exp_mut}')")
        eff_mode = l3_mode or l2_mode
        if tpl_name is not None and eff_mode is not None and _TPL_TO_MODE[tpl_name] != eff_mode:
            issues.append(f"inconsistent OM_TEMPLATE '{tpl_name}' for mode '{eff_mode}' (expected '{_TPL_TO_MODE[tpl_name]}')")

        expected_l1 = f"# {rel_path}"
        if not lines or lines[0].strip() != expected_l1:
            issues.append(f"invalid L1 fractal header (expected '{expected_l1}')")
        l2_pat = rf"^# Mission {mission_id:03d} \[(READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT)\] — .+$" if mission_id is not None else r"^# Mission \d{3} \[(READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT)\] — .+$"
        if not re.match(l2_pat, l2_line):
            issues.append("invalid L2 mission header (expected '# Mission <id> [<MODE>] — <Title>')")
        if _L3_STRICT_RE.match(lines[2].strip() if len(lines) >= 3 else "") is None:
            issues.append("invalid L3 mode header (expected '<!-- MODE: <MODE> | MUTATIONS: <FORBIDDEN|ALLOWED> | DELIVERABLE: final_report.md -->')")

        found_order: List[str] = []
        sec_lines: Dict[str, List[str]] = {}
        dup_secs: List[str] = []
        cur_sec: Optional[str] = None
        for ln in lines:
            if (hm := _H2_HEADING_RE.match(ln.strip())) is not None:
                sec = hm.group(1).strip()
                if sec in sec_lines:
                    dup_secs.append(sec)
                else:
                    sec_lines[sec] = []
                    found_order.append(sec)
                cur_sec = sec
            elif cur_sec is not None:
                sec_lines[cur_sec].append(ln)

        if dup_secs:
            issues.append(f"duplicate section(s): {sorted(set(dup_secs))}")
        missing_secs = [s for s in OM_CANONICAL_SECTIONS if s not in sec_lines]
        if missing_secs:
            issues.append(f"missing required section(s): {missing_secs}")
        seen_canonical = [s for s in found_order if s in OM_CANONICAL_SECTIONS]
        if not missing_secs and seen_canonical != list(OM_CANONICAL_SECTIONS):
            issues.append(f"canonical sections out of order (got {seen_canonical}, expected {list(OM_CANONICAL_SECTIONS)})")
        for sec in OM_CANONICAL_SECTIONS:
            if sec in sec_lines and not any(s_ln.strip() for s_ln in _HTML_COMMENT_RE.sub("", "\n".join(sec_lines[sec])).splitlines()):
                issues.append(f"empty section '## {sec}'")

        no_html = _HTML_COMMENT_RE.sub("", text)
        if kw_hits := sorted(set(_TODO_PLACEHOLDER_RE.findall(no_html))):
            issues.append(f"unresolved placeholder keyword(s): {kw_hits}")
        if _ELLIPSIS_LINE_RE.search(no_html):
            issues.append("unresolved ellipsis placeholder line ('...')")
        if bad_angles := sorted({f"<{m.group(1)}>" for m in _ANGLE_PLACEHOLDER_RE.finditer(no_html) if f"<{m.group(1)}>" not in _ALLOWED_CLI_ANGLES}):
            issues.append(f"unresolved angle placeholder(s): {bad_angles[:5]}")

        if "Rapports Sources" in sec_lines:
            rs_clean = _HTML_COMMENT_RE.sub("", "\n".join(sec_lines["Rapports Sources"])).strip()
            if rs_clean and not _NA_ONLY_RE.match(rs_clean):
                issues.extend(f"missing source report on disk: '{rp}'" for rp in sorted(set(_REPORT_PATH_RE.findall(rs_clean))) if not (root_dir / rp).is_file())
        if "Validation" in sec_lines:
            val_clean = _HTML_COMMENT_RE.sub("", "\n".join(sec_lines["Validation"]))
            if nano_hits := sorted({m.group(1).lower() for m in _NANO_SENTINEL_RE.finditer(val_clean)}):
                issues.append(f"excluded nano-sentinel(s) in '## Validation': {nano_hits} (use brussels_ring2_res6 / westhoek_rural_ring1_res6)")
        return issues
