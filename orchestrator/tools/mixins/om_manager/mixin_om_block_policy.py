# tools/mixins/om_manager/mixin_om_block_policy.py
"""[ORCH-BATCH-01] Dynamic multi-block OM prompt policy, placeholder hygiene, and validation linter mixin."""

from pathlib import Path
import re
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from tools.mixins.om_manager import OM_CANONICAL_SECTIONS

FORBIDDEN_PLACEHOLDER_KEYWORDS: Tuple[str, ...] = ("TODO", "TBD", "FIXME", "XXX", "à compléter", "a completer")
UNFILLED_ANGLE_TOKENS: FrozenSet[str] = frozenset({"id", "titre", "title", "path/to/file"})

_DEFAULT_EXCLUDED_NANOS: Tuple[str, ...] = ("uccle_churchill", "uccle_commune", "colfontaine_commune")
_H2_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_FORBIDS_GIT_RE = re.compile(
    r"(?:`?0`?|aucune|z[eé]ro)\s+commandes?\s+`?git`?(?!\s+(?:mutante?s?|mutating))(?![a-z0-9_])",
    re.IGNORECASE,
)
_BACKTICK_CMD_RE = re.compile(r"`([^`\n]+)`")
_FORBIDDEN_KW_RE = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b|(?i:(?:à|a)\s+compl[eé]ter)")
_ELLIPSIS_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?\.\.\.\s*$")
_ANGLE_TOKEN_RE = re.compile(r"<([A-Za-zÀ-ÿ][^<>\n]{0,80})>")
_VALID_VAR_IDENT_RE = re.compile(r"^(?:[a-z][a-z0-9_]*|[A-Z][A-Z0-9_]*)$")
_DUMMY_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])path/to/file(?![A-Za-z0-9_])", re.IGNORECASE)
_GIT_CLI_CMD_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])git\s+(?:status|diff|log|add|commit|push|pull|fetch|checkout|switch|"
    r"branch|rev-parse|show|reset|rebase|merge|stash|tag|clean|rm|mv|-C)\b"
)
_ETL_CMD_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(make\s+iso-activate|make\s+infra-activate|make\s+overture-activate|"
    r"make\s+exp-activate|make\s+exp-docs|make\s+overture|make\s+exports|make\s+infra|"
    r"make\s+etl|valhalla-restart|valhalla-stop)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)


class OmBlockPolicyMixin:
    """[ORCH-BATCH-01] Resolves per-block OM templates/policies and lints placeholders and Validation sections."""

    def resolve_block_prompt_template(self: Any, tpl_filename: str) -> Tuple[Path, bool]:
        """[ORCH-BATCH-01] Resolves block OM template from ssot_dir, prompts_rel/root_dir, or orchestrator fallback."""
        if self.ssot_dir is not None:
            cands = (
                (self.ssot_dir.parent / "prompts" / tpl_filename,)
                if (self.ssot_dir.name == "ssot" and self.ssot_dir.parent.name == "docs")
                else (self.ssot_dir / "docs/prompts" / tpl_filename, self.ssot_dir / "prompts" / tpl_filename, self.ssot_dir / tpl_filename)
            )
            tpl_path = next((p for p in cands if p.is_file()), None)
            if tpl_path is None:
                raise FileNotFoundError(f"[ORCH-BATCH-01] OM template not found in explicit ssot_dir '{self.ssot_dir}': {tpl_filename}")
            return tpl_path, False

        repo_root = getattr(self, "repo_root", None)
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        target_spec = getattr(self, "target_spec", None)
        primary: List[Path] = []
        if repo_root is not None and isinstance(target_spec, dict) and target_spec.get("prompts_rel"):
            primary.append(Path(repo_root) / str(target_spec["prompts_rel"]) / tpl_filename)
        primary.append(self.root_dir / "docs/prompts" / tpl_filename)
        for cand in primary:
            if cand.is_file():
                return cand, False

        fallbacks = (Path(orch_root) / "docs/prompts" / tpl_filename, Path(__file__).resolve().parents[3] / "docs/prompts" / tpl_filename)
        t_name = str(getattr(self, "target_name", "") or "").strip()
        spec_name = str(target_spec.get("name") or "").strip() if isinstance(target_spec, dict) else ""
        is_orch = t_name == "orchestrator" or spec_name == "orchestrator" or self.root_dir.resolve() == Path(orch_root).resolve()
        for fb in fallbacks:
            if fb.is_file():
                return fb, not is_orch
        raise FileNotFoundError(f"[ORCH-BATCH-01] OM template not found: docs/prompts/{tpl_filename}")

    def load_block_om_policy(self: Any, tpl_name: Optional[str] = None) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Builds dynamic per-block OM policy from resolved template and target_spec."""
        tpl_filename = f"{tpl_name}.txt" if tpl_name in ("om_read", "om_plan", "om_write") else "om_write.txt"
        tpl_path, is_fallback = self.resolve_block_prompt_template(tpl_filename)
        tpl_text = tpl_path.read_text(encoding="utf-8")

        sections_list: List[str] = []
        val_lines: List[str] = []
        in_val = False
        for ln in tpl_text.splitlines():
            hm = _H2_HEADING_RE.match(ln.strip())
            if hm is not None:
                sec = hm.group(1).strip()
                if sec not in sections_list:
                    sections_list.append(sec)
                in_val = sec == "Validation"
            elif in_val:
                val_lines.append(ln)
        sections: Tuple[str, ...] = tuple(sections_list) if sections_list else OM_CANONICAL_SECTIONS

        forbids_git = False
        if not is_fallback:
            inspect_paths = [tpl_path] + [
                sib for sib_n in ("om_read.txt", "om_plan.txt", "om_write.txt")
                if (sib := tpl_path.parent / sib_n).is_file() and sib != tpl_path
            ]
            for path in inspect_paths:
                raw = tpl_text if path == tpl_path else path.read_text(encoding="utf-8")
                if _FORBIDS_GIT_RE.search(_HTML_COMMENT_RE.sub("", raw)):
                    forbids_git = True
                    break

        target_spec = getattr(self, "target_spec", None)
        supports_etl = bool(target_spec["supports_etl_replay"]) if isinstance(target_spec, dict) and "supports_etl_replay" in target_spec else True
        if not supports_etl:
            excluded_nanos: Tuple[str, ...] = ()
        else:
            rp = target_spec.get("replay_policy") if isinstance(target_spec, dict) else None
            raw_nanos = rp["excluded_nano_sentinels"] if isinstance(rp, dict) and rp.get("excluded_nano_sentinels") else _DEFAULT_EXCLUDED_NANOS
            excluded_nanos = tuple(str(s).strip().lower() for s in raw_nanos if str(s).strip())

        val_clean = _HTML_COMMENT_RE.sub("", "\n".join(val_lines)).strip()
        m_bt = _BACKTICK_CMD_RE.search(val_clean)
        if m_bt is not None and m_bt.group(1).strip():
            default_validation: Optional[str] = m_bt.group(1).strip()
        else:
            first_val = next((re.sub(r"^[-*]\s*", "", ln.strip()).strip() for ln in val_clean.splitlines() if ln.strip()), "")
            default_validation = first_val or None

        return {
            "template_path": tpl_path, "is_fallback": is_fallback, "sections": sections,
            "forbids_git": forbids_git, "supports_etl_replay": supports_etl,
            "excluded_nano_sentinels": excluded_nanos, "default_validation": default_validation,
        }

    @staticmethod
    def lint_placeholders(text: str) -> List[str]:
        """[ORCH-BATCH-01] Lints placeholders with exact line numbers while allowing snake_case/UPPER_SNAKE_CASE vars."""
        issues: List[str] = []
        masked = _HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
        for line_no, line in enumerate(masked.splitlines(), start=1):
            kw_hits = sorted({m.group(0) for m in _FORBIDDEN_KW_RE.finditer(line)})
            if kw_hits:
                issues.append(f"L{line_no}: unresolved placeholder keyword(s): {kw_hits}")
            if _ELLIPSIS_LINE_RE.match(line):
                issues.append(f"L{line_no}: unresolved ellipsis placeholder line ('...')")
            bad_angles = sorted({
                f"<{m.group(1)}>" for m in _ANGLE_TOKEN_RE.finditer(line)
                if m.group(1).strip().lower() in UNFILLED_ANGLE_TOKENS or _FORBIDDEN_KW_RE.search(m.group(1)) is not None or _VALID_VAR_IDENT_RE.match(m.group(1)) is None
            })
            if bad_angles:
                issues.append(f"L{line_no}: unresolved angle placeholder(s): {bad_angles[:5]}")
            rem_line = line
            for tok in bad_angles:
                rem_line = rem_line.replace(tok, "")
            if _DUMMY_PATH_RE.search(rem_line):
                issues.append(f"L{line_no}: unresolved placeholder path ('path/to/file')")
        return issues

    @staticmethod
    def lint_validation_section(val_lines: List[Tuple[int, str]], policy: Dict[str, Any]) -> List[str]:
        """[ORCH-BATCH-01] Lints ## Validation lines against per-block git, ETL, and nano-sentinel policies."""
        issues: List[str] = []
        forbids_git, supports_etl = bool(policy["forbids_git"]), bool(policy["supports_etl_replay"])
        excl_nanos = [str(s).strip() for s in policy["excluded_nano_sentinels"] if str(s).strip()]
        nano_re = re.compile(rf"(?<![a-z0-9])({'|'.join(re.escape(s) for s in excl_nanos)})(?![a-z0-9])", re.IGNORECASE) if supports_etl and excl_nanos else None
        for line_no, raw_ln in val_lines:
            clean_ln = _HTML_COMMENT_RE.sub("", raw_ln)
            if forbids_git and _GIT_CLI_CMD_RE.search(clean_ln):
                issues.append(f"L{line_no}: forbidden git command in '## Validation' for block declaring 0 git command")
            if not supports_etl:
                for hit in dict.fromkeys(re.sub(r"\s+", " ", m.group(1).strip().lower()) for m in _ETL_CMD_RE.finditer(clean_ln)):
                    issues.append(f"L{line_no}: forbidden ETL command '{hit}' in '## Validation' for target with supports_etl_replay=false")
            if nano_re is not None and (nano_hits := sorted({m.group(1).lower() for m in nano_re.finditer(clean_ln)})):
                issues.append(f"L{line_no}: excluded nano-sentinel(s) in '## Validation': {nano_hits} (use brussels_ring2_res6 / westhoek_rural_ring1_res6)")
        return issues
