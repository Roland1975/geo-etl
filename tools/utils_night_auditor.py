# tools/utils_night_auditor.py
# VERSION ID: 07

import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml

from config.settings import CONFIG
from core.utils_logging_cli import get_latest_doc_version
from steps.utils_execution import get_stage_run_dir

logger = logging.getLogger(__name__)

DEFAULT_AGY_MODEL = "gemini-4-argon-high"
DEFAULT_AGY_EFFORT = "high"
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_MISSIONS_DIR = Path("config/nights_missions")


def load_night_missions_contract(missions_dir: Path = DEFAULT_MISSIONS_DIR) -> Dict[str, Any]:
    if not missions_dir.exists() or not missions_dir.is_dir():
        raise FileNotFoundError(f"[GLOBAL-ARC-30] Night missions SSOT directory missing: {missions_dir.as_posix()}")
    yaml_files = sorted(missions_dir.glob("*.yaml"))
    if not yaml_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-30] No YAML files found in {missions_dir.as_posix()}")
    consolidated: Dict[str, Any] = {"defaults": {}, "missions": {}, "_source_files": {}}
    for yf in yaml_files:
        with open(yf, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not isinstance(data, dict):
            continue
        if "document" in data and "document" not in consolidated:
            consolidated["document"] = data["document"]
        if "defaults" in data and isinstance(data["defaults"], dict):
            consolidated["defaults"].update(data["defaults"])
            consolidated["_source_files"]["defaults"] = yf
        if "missions" in data and isinstance(data["missions"], dict):
            for m_id, m_cfg in data["missions"].items():
                consolidated["missions"][m_id] = m_cfg
                consolidated["_source_files"][m_id] = yf
    if not consolidated["defaults"] or not consolidated["missions"]:
        raise ValueError(f"[GLOBAL-ARC-30] Incomplete night missions contract in {missions_dir.as_posix()}")
    return consolidated


def _resolve_agy_binary() -> str:
    found = shutil.which("agy")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / "agy", Path("/usr/local/bin/agy")):
        if candidate.exists():
            return candidate.as_posix()
    return "agy"


def _ensure_high_thinking_settings(
    model: str = DEFAULT_AGY_MODEL, effort: str = DEFAULT_AGY_EFFORT, settings_path: Optional[Path] = None
) -> Path:
    clean_effort = effort.strip().lower()
    if clean_effort not in VALID_EFFORT_LEVELS:
        raise ValueError(f"[GLOBAL-ARC-25] Invalid effort level '{effort}'. Allowed: {VALID_EFFORT_LEVELS}")
    target = settings_path if settings_path is not None else (Path.home() / ".gemini" / "settings.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    data: Dict[str, Any] = {}
    if target.exists() and target.read_text(encoding="utf-8").strip():
        loaded = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    level = "LOW" if clean_effort == "low" else ("MEDIUM" if clean_effort == "medium" else "HIGH")
    t_cfg: Dict[str, Any] = {"includeThoughts": False, "thinkingLevel": level}
    data.update({"model": model, "effort": clean_effort, "temperature": 0.1, "thinkingConfig": dict(t_cfg)})
    m_cfgs = data["modelConfigs"] if "modelConfigs" in data and isinstance(data["modelConfigs"], dict) else {}
    raw_ov = m_cfgs["customOverrides"] if "customOverrides" in m_cfgs and isinstance(m_cfgs["customOverrides"], list) else []
    filtered = [
        it for it in raw_ov
        if isinstance(it, dict) and not (isinstance(it.get("match"), dict) and it["match"].get("model") == model) and it.get("model") != model
    ]
    filtered.append({
        "match": {"model": model}, "model": model, "effort": clean_effort, "temperature": 0.1,
        "thinkingConfig": dict(t_cfg), "generateContentConfig": {"temperature": 0.1, "thinkingConfig": dict(t_cfg)}
    })
    m_cfgs["customOverrides"] = filtered
    data["modelConfigs"] = m_cfgs
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return target


def extract_active_inbox_questions(inbox_path: Path) -> str:
    if not inbox_path.exists():
        return ""
    no_comments = re.sub(r"<!--.*?-->", "", inbox_path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return "\n".join([ln for ln in no_comments.splitlines() if ln.strip() and not ln.strip().startswith("#")]).strip()


def _fmt_block(label: str, path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    return f"\n========================================\nFILE : {label} ({path.as_posix()})\n========================================\n{path.read_text(encoding='utf-8')}\n"


def build_mission_payload(
    mission_id: str, run_dir: Path, root_dir: Path = Path("."),
    inbox_path: Optional[Path] = None, missions_contract: Optional[Dict[str, Any]] = None
) -> str:
    contract = missions_contract if missions_contract is not None else load_night_missions_contract()
    if mission_id not in contract["missions"]:
        raise KeyError(f"[GLOBAL-ARC-25] Unknown mission_id '{mission_id}' in nights_missions")
    m_cfg, defaults = contract["missions"][mission_id], contract["defaults"]
    chunks: List[str] = [_fmt_block("meta_prompt.yaml", root_dir / "meta_prompt.yaml")]
    q_block = ""
    if bool(m_cfg["requires_inbox"]):
        questions = extract_active_inbox_questions(inbox_path if inbox_path is not None else (root_dir / "docs" / "night_questions.md"))
        if not questions:
            return ""
        q_block = f"\n========================================\nNIGHT INBOX QUESTIONS (ACTIVE — MUST BE ANSWERED IN DETAIL)\n========================================\n{questions}\n"
        chunks.append(q_block)
    if bool(m_cfg["include_dag_audit"]):
        chunks.append(_fmt_block("dag_routing_audit.txt", run_dir / "dag_routing_audit.txt"))
    if bool(m_cfg["include_telemetry_log"]):
        dyn_log = run_dir / f"execution_{run_dir.name}.log"
        log_path = dyn_log if dyn_log.exists() else (run_dir / "execution.log")
        if log_path.exists():
            kw = ("📊", "⏳", "✅", "❌", "WARNING", "ERROR", "geo-etl:", "valhalla:", "Routing", "Partitioning")
            raw_ln = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            excerpt = "\n".join([ln for ln in raw_ln if any(k in ln for k in kw)][-int(defaults["telemetry_log_max_lines"]):])
            chunks.append(f"\n========================================\nFILE : {log_path.name} (Telemetry & Performance Excerpt)\n========================================\n{excerpt}\n")
    for stage_id in m_cfg["stages"]:
        cand = get_stage_run_dir(CONFIG, run_dir, str(stage_id))
        sdir = cand if cand.exists() else next(run_dir.glob(f"*_{stage_id}"), run_dir / str(stage_id))
        if sdir.exists() and sdir.is_dir():
            matched = sorted({af for pat in m_cfg["stage_audit_globs"] for af in sdir.glob(str(pat))})
            chunks.extend([_fmt_block(f"{sdir.name}/{af.name}", af) for af in matched])
    doc_ver = get_latest_doc_version(root_dir / "docs")
    for flag, sub in (("include_specs_yaml", "specs"), ("include_pipeline_yaml", "pipeline")):
        if bool(m_cfg[flag]) and (root_dir / "docs" / doc_ver / "yaml" / sub).exists():
            chunks.extend([_fmt_block(f"{sub}/{yf.name}", yf) for yf in sorted((root_dir / "docs" / doc_ver / "yaml" / sub).glob("*.yaml"))])
    if bool(m_cfg["include_all_run_yaml_audits"]):
        all_audits = sorted(set(run_dir.rglob("audit_*.yaml")) | set(run_dir.rglob("audit_*.txt")) | set(run_dir.glob("*_reduce_res8_reports/*.txt")))
        chunks.extend([_fmt_block(af.relative_to(run_dir).as_posix(), af) for af in all_audits])
    for pat in m_cfg["repo_globs"]:
        chunks.extend([_fmt_block(rf.relative_to(root_dir).as_posix(), rf) for rf in sorted(root_dir.glob(str(pat))) if rf.is_file()])
    if q_block:
        chunks.append(q_block)
    return "".join([c for c in chunks if c])


def invoke_gemini_headless(
    prompt: str, payload: str, model: str = DEFAULT_AGY_MODEL,
    effort: str = DEFAULT_AGY_EFFORT, log_file: Optional[Path] = None, mission_id: str = "audit"
) -> str:
    clean_effort = effort.strip().lower()
    if clean_effort not in VALID_EFFORT_LEVELS:
        raise ValueError(f"[GLOBAL-ARC-25] Invalid effort level '{effort}'. Allowed: {VALID_EFFORT_LEVELS}")
    tmp_p = Path(tempfile.gettempdir()) / f"geo_etl_night_payload_{mission_id}.txt"
    tmp_p.write_text(payload, encoding="utf-8")
    guard = (
        f"\n\n[CRITICAL EXECUTION INSTRUCTION: All required files and logs have already been consolidated "
        f"into the single file '{tmp_p.as_posix()}'. Read ONLY '{tmp_p.as_posix()}', "
        f"do NOT list, search, or read any other directories in /app or /datadisk, and output the complete "
        f"Markdown audit report directly.]"
    )
    base_p = prompt.strip() if prompt.strip().startswith("/NIGHT_AUDIT") else f"/NIGHT_AUDIT {prompt.strip()}"
    cmd = [_resolve_agy_binary(), "--disable-slash-commands", "--dangerously-skip-permissions", "--effort", clean_effort, "--model", model]
    if log_file is not None:
        cmd.extend(["--log-file", log_file.as_posix()])
    cmd.extend(["-p", f"{base_p}{guard}"])
    try:
        return subprocess.run(cmd, input=payload, text=True, capture_output=True, check=True).stdout.strip()
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Headless Antigravity CLI (agy) invocation failed for model '{model}': {e}")
        raise e
    finally:
        tmp_p.unlink(missing_ok=True)