# tools/mixins/night_payload.py
# VERSION ID: 01

from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from config.settings import CONFIG
from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_logging_cli import get_latest_doc_version
from tools.mixins.night_contract import load_night_missions_contract

_SEP = "=" * 40


def extract_active_inbox_questions(inbox_path: Path) -> str:
    if not inbox_path.exists():
        return ""
    no_c = re.sub(r"<!--.*?-->", "", inbox_path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return "\n".join(
        ln for ln in no_c.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ).strip()


def _fmt_block(label: str, path: Path) -> str:
    if not path.is_file():
        return ""
    body = path.read_text(encoding="utf-8")
    return f"\n{_SEP}\nFILE : {label} ({path.as_posix()})\n{_SEP}\n{body}\n"


def build_mission_payload(
    mission_id: str,
    run_dir: Path,
    root_dir: Path = Path("."),
    inbox_path: Optional[Path] = None,
    missions_contract: Optional[Dict[str, Any]] = None,
) -> str:
    """
    [TOOL-DEVEX-04] Assembles the consolidated text payload for a night audit mission.
    """
    contract = missions_contract or load_night_missions_contract()
    if mission_id not in contract["missions"]:
        raise KeyError(f"[GLOBAL-ARC-25] Unknown mission_id '{mission_id}'")
    m_cfg, defaults = contract["missions"][mission_id], contract["defaults"]
    chunks: List[str] = [_fmt_block("meta_prompt.yaml", root_dir / "meta_prompt.yaml")]
    q_blk = ""
    if bool(m_cfg["requires_inbox"]):
        q_txt = extract_active_inbox_questions(inbox_path or (root_dir / "docs/night_questions.md"))
        if not q_txt:
            return ""
        q_blk = f"\n{_SEP}\nNIGHT INBOX QUESTIONS (ACTIVE — MUST BE ANSWERED IN DETAIL)\n{_SEP}\n{q_txt}\n"
        chunks.append(q_blk)
    if bool(m_cfg["include_dag_audit"]):
        chunks.append(_fmt_block("dag_routing_audit.txt", run_dir / "dag_routing_audit.txt"))
    if bool(m_cfg["include_telemetry_log"]):
        lp = run_dir / f"execution_{run_dir.name}.log"
        lp = lp if lp.exists() else (run_dir / "execution.log")
        if lp.is_file():
            kw = ("📊", "⏳", "✅", "❌", "WARNING", "ERROR", "geo-etl:", "valhalla:", "Routing", "Partitioning")
            raw_l = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
            lns = [ln for ln in raw_l if any(k in ln for k in kw)][-int(defaults["telemetry_log_max_lines"]):]
            chunks.append(f"\n{_SEP}\nFILE : {lp.name}\n{_SEP}\n" + "\n".join(lns) + "\n")
    for stg in m_cfg["stages"]:
        cand = get_stage_run_dir(CONFIG, run_dir, str(stg))
        sdir = cand if cand.exists() else next(run_dir.glob(f"*_{stg}"), run_dir / str(stg))
        if sdir.is_dir():
            afs = sorted({af for pat in m_cfg["stage_audit_globs"] for af in sdir.glob(str(pat))})
            chunks.extend(_fmt_block(f"{sdir.name}/{af.name}", af) for af in afs)
    y_root = root_dir / "docs" / get_latest_doc_version(root_dir / "docs") / "yaml"
    for flag, sub in (("include_specs_yaml", "specs"), ("include_pipeline_yaml", "pipeline")):
        if bool(m_cfg[flag]) and (y_root / sub).exists():
            yfs = sorted((y_root / sub).rglob("*.yaml"))
            chunks.extend(_fmt_block(yf.relative_to(y_root).as_posix(), yf) for yf in yfs)
    if bool(m_cfg["include_all_run_yaml_audits"]):
        auds = sorted(
            set(run_dir.rglob("audit_*.yaml"))
            | set(run_dir.rglob("audit_*.txt"))
            | set(run_dir.glob("*_reduce_res8_reports/*.txt"))
        )
        chunks.extend(_fmt_block(af.relative_to(run_dir).as_posix(), af) for af in auds)
    for pat in m_cfg["repo_globs"]:
        rfs = [rf for rf in sorted(root_dir.glob(str(pat))) if rf.is_file()]
        chunks.extend(_fmt_block(rf.relative_to(root_dir).as_posix(), rf) for rf in rfs)
    return "".join(c for c in (chunks + ([q_blk] if q_blk else [])) if c)