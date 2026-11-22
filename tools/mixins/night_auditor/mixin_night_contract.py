# tools/mixins/night_auditor/mixin_night_contract.py
# VERSION ID: 03

from pathlib import Path
import re
from typing import Any, Dict, Optional
import yaml

DEFAULT_AGY_INV_MODEL = "gemini-4-neon-high"
DEFAULT_AGY_RUN_MODEL = "gemini-4-neon-medium"
DEFAULT_AGY_MODEL = DEFAULT_AGY_INV_MODEL
DEFAULT_AGY_EFFORT = "high"
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_MISSIONS_DIR = Path("config/nights_missions")
_CUSTOM_BRIEF_RE = re.compile(
    r"(^[^\n]*DÉBUT ZONE CUSTOM : MISSION BRIEF[^\n]*\n)([\s\S]*?)(^[^\n]*FIN ZONE CUSTOM : MISSION BRIEF[^\n]*)",
    re.MULTILINE,
)


class NightContractMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-30] Fractal night mission YAML contract loader and prompt builder mixin."""

    @staticmethod
    def load_night_missions_contract(
        missions_dir: Path = DEFAULT_MISSIONS_DIR,
    ) -> Dict[str, Any]:
        if not missions_dir.exists() or not missions_dir.is_dir():
            raise FileNotFoundError(f"[GLOBAL-ARC-30] Missing: {missions_dir.as_posix()}")
        yaml_files = sorted(missions_dir.glob("*.yaml"))
        if not yaml_files:
            raise FileNotFoundError(f"[GLOBAL-ARC-30] Empty: {missions_dir.as_posix()}")

        out: Dict[str, Any] = {"defaults": {}, "missions": {}, "_source_files": {}}
        for yf in yaml_files:
            data = yaml.safe_load(yf.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            if "document" in data and "document" not in out:
                out["document"] = data["document"]
            if isinstance(data.get("defaults"), dict):
                out["defaults"].update(data["defaults"])
                out["_source_files"]["defaults"] = yf
            for m_id, m_cfg in (data.get("missions") or {}).items():
                out["missions"][m_id] = m_cfg
                out["_source_files"][m_id] = yf

        if not out["defaults"] or not out["missions"]:
            raise ValueError(f"[GLOBAL-ARC-30] Incomplete: {missions_dir.as_posix()}")
        return out

    @staticmethod
    def purge_custom_mission_brief(prompt_initio_path: Path) -> None:
        if not prompt_initio_path.is_file():
            return
        raw = prompt_initio_path.read_text(encoding="utf-8")
        purged = _CUSTOM_BRIEF_RE.sub(r"\1\n\3", raw)
        if purged != raw:
            prompt_initio_path.write_text(purged, encoding="utf-8")

    @staticmethod
    def build_consolidated_prompt(
        mode: str,
        version: str,
        om_slug: str,
        log_rel_path: str,
        draft_file: Optional[Path] = None,
        prompts_dir: Path = Path("docs/prompts"),
    ) -> str:
        if mode not in ("inv", "run"):
            raise ValueError(f"[TOOL-DEVEX-04] Unsupported mode '{mode}'. Expected 'inv' or 'run'.")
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
        )

    @staticmethod
    def _is_mission_deliverable_ready(
        mode: str,
        om_slug: str,
        root_dir: Path,
        version: str,
        log_path: Path,
        session_start_epoch: float,
    ) -> bool:
        log_txt = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        sep_idx = log_txt.find("=================================\n")
        body_txt = log_txt[sep_idx + 34 :] if sep_idx >= 0 else log_txt
        if mode == "inv":
            p_init = root_dir / f"docs/v{version}/prompt_initio.txt"
            if p_init.is_file():
                p_txt = p_init.read_text(encoding="utf-8")
                m = _CUSTOM_BRIEF_RE.search(p_txt)
                has_brief = bool(m.group(2).strip("=\n\r\t ")) if m is not None else bool(p_txt.strip())
                return bool(has_brief and p_init.stat().st_mtime >= session_start_epoch - 1.0)
            return "[TÉLÉMÉTRIE FIN]" in body_txt
        rep_ok = any(
            p.is_file() and p.stat().st_size > 0 and p.stat().st_mtime >= session_start_epoch - 1.0
            for p in (root_dir / f"tmp/audit_report_{om_slug}.md", root_dir / f"tmp/report_{om_slug}.md")
        )
        return rep_ok and ("=== RAPPORT DE CLÔTURE ===" in body_txt or "[TÉLÉMÉTRIE FIN]" in body_txt)