# tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py

from pathlib import Path
import re
from typing import Optional

DEFAULT_AGY_INV_MODEL = "gemini-4-neon-high"
DEFAULT_AGY_RUN_MODEL = "gemini-4-neon-medium"
DEFAULT_AGY_MODEL = DEFAULT_AGY_INV_MODEL
DEFAULT_AGY_EFFORT = "high"
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
_CUSTOM_BRIEF_RE = re.compile(
    r"(^[^\n]*DÉBUT ZONE CUSTOM : MISSION BRIEF[^\n]*\n)([\s\S]*?)(^[^\n]*FIN ZONE CUSTOM : MISSION BRIEF[^\n]*)",
    re.MULTILINE,
)
_IMMUTABLE_TEMPLATE_RE = re.compile(r"(^|/)docs/v[^/]+/prompt_initio\.txt$")
_AUTO_CONT_BLOCK_RE = re.compile(r"^--- \[AUTO-CONTINUATION #\d+/\d+\] ---\n[^\n]*(?:\n|$)", re.MULTILINE)
_NEUTRAL_PROMPT_SKELETON = "# prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n"


class AgyPromptContractMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-30] AGY prompt builder, isolated brief preparer, and deliverable readiness mixin."""

    @staticmethod
    def prepare_isolated_prompt_initio(template_path: Path, target_path: Path) -> Path:
        resolved_target, resolved_tpl = target_path.resolve(), template_path.resolve()
        if resolved_target == resolved_tpl or _IMMUTABLE_TEMPLATE_RE.search(resolved_target.as_posix()) or "/tmp/agy_logs/" in resolved_target.as_posix():
            raise ValueError(
                f"[TOOL-DEVEX-04] Refusing to write to immutable template or legacy tmp/agy_logs path '{target_path.as_posix()}'; "
                "use an isolated batch capsule path."
            )
        if template_path.is_file():
            raw = template_path.read_text(encoding="utf-8")
            sanitized = _CUSTOM_BRIEF_RE.sub(r"\1\n\3", raw)
        else:
            sanitized = _NEUTRAL_PROMPT_SKELETON
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(sanitized, encoding="utf-8")
        return target_path

    @staticmethod
    def has_custom_mission_brief(prompt_initio_path: Path) -> bool:
        if not prompt_initio_path.is_file():
            return False
        p_txt = prompt_initio_path.read_text(encoding="utf-8")
        if (m := _CUSTOM_BRIEF_RE.search(p_txt)) is not None:
            return bool(m.group(2).strip("=\n\r\t "))
        return bool(p_txt.strip())

    @staticmethod
    def build_consolidated_prompt(
        mode: str,
        version: str,
        om_slug: str,
        log_rel_path: str,
        draft_file: Optional[Path] = None,
        prompts_dir: Path = Path("docs/prompts"),
        prompt_file_rel: Optional[str] = None,
        report_file_rel: Optional[str] = None,
    ) -> str:
        if mode not in ("inv", "run"):
            raise ValueError(f"[TOOL-DEVEX-04] Unsupported mode '{mode}'. Expected 'inv' or 'run'.")
        if not prompt_file_rel or not prompt_file_rel.strip():
            raise ValueError("[TOOL-DEVEX-04] prompt_file_rel is required; standalone tmp/agy_logs/ fallback is removed.")
        eff_prompt_rel = prompt_file_rel.strip()
        norm_prompt = eff_prompt_rel.replace("\\", "/")
        if _IMMUTABLE_TEMPLATE_RE.search(norm_prompt) or norm_prompt.lstrip("./").startswith("tmp/"):
            raise ValueError(
                f"[TOOL-DEVEX-04] Refusing to bind immutable template or tmp/ path '{eff_prompt_rel}' as {mode} prompt_file; "
                "use an isolated batch capsule path."
            )
        eff_report_rel = (
            report_file_rel.strip()
            if (report_file_rel and report_file_rel.strip())
            else (Path(eff_prompt_rel).parent / "final_report.md").as_posix()
        )
        if eff_report_rel.replace("\\", "/").lstrip("./").startswith("tmp/"):
            raise ValueError(
                f"[TOOL-DEVEX-04] Refusing to bind tmp/ report path '{eff_report_rel}'; use an isolated batch capsule path."
            )
        tpl_path = prompts_dir / f"{mode}.txt"
        if not tpl_path.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-04] Prompt template not found: {tpl_path.as_posix()}")
        draft_content = ""
        if mode == "inv":
            if draft_file is None:
                raise ValueError("[TOOL-DEVEX-04] --draft-file is required in 'inv' mode.")
            if not draft_file.is_file():
                raise FileNotFoundError(f"[TOOL-DEVEX-04] Draft file not found: {draft_file.as_posix()}")
            draft_content = draft_file.read_text(encoding="utf-8").strip()
            if not draft_content:
                raise ValueError(f"[TOOL-DEVEX-04] Draft file is empty: {draft_file.as_posix()}")
        return (
            tpl_path.read_text(encoding="utf-8")
            .replace("{VERSION}", version)
            .replace("{OM_SLUG}", om_slug)
            .replace("{LOG_FILE}", log_rel_path)
            .replace("{DRAFT_CONTENT}", draft_content)
            .replace("{PROMPT_FILE}", eff_prompt_rel)
            .replace("{REPORT_FILE}", eff_report_rel)
        )

    @staticmethod
    def _is_mission_deliverable_ready(
        mode: str,
        om_slug: str,
        root_dir: Path,
        version: str,
        log_path: Path,
        session_start_epoch: float,
        prompt_initio_path: Optional[Path] = None,
        report_path: Optional[Path] = None,
    ) -> bool:
        log_txt = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        sep_idx = log_txt.find("=================================\n")
        body_txt = log_txt[sep_idx + 34 :] if sep_idx >= 0 else log_txt
        cont_matches = list(_AUTO_CONT_BLOCK_RE.finditer(body_txt))
        effective_body = _AUTO_CONT_BLOCK_RE.sub("", body_txt[cont_matches[-1].end() :]) if cont_matches else body_txt
        if mode == "inv":
            if prompt_initio_path is None:
                raise ValueError("[TOOL-DEVEX-04] prompt_initio_path is required in 'inv' mode.")
            if prompt_initio_path.is_file():
                return bool(
                    AgyPromptContractMixin.has_custom_mission_brief(prompt_initio_path)
                    and prompt_initio_path.stat().st_mtime >= session_start_epoch - 1.0
                )
            return "[TÉLÉMÉTRIE FIN]" in effective_body
        target_report = report_path if report_path is not None else (prompt_initio_path.parent / "final_report.md" if prompt_initio_path is not None else None)
        if target_report is None:
            raise ValueError("[TOOL-DEVEX-04] report_path or prompt_initio_path is required in 'run' mode.")
        rep_ok = any(
            p.is_file() and p.stat().st_size > 0 and p.stat().st_mtime >= session_start_epoch - 1.0
            for p in (target_report, target_report.parent / "audit_report.md")
        )
        return rep_ok and ("=== RAPPORT DE CLÔTURE ===" in effective_body or "[TÉLÉMÉTRIE FIN]" in effective_body)
