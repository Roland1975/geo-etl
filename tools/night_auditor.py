# tools/night_auditor.py
# VERSION ID: 07

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).parent.parent))
from core.utils_logging_cli import get_latest_doc_version

logger = logging.getLogger(__name__)

DEFAULT_AGY_MODEL = "gemini-4-argon-high"
DEFAULT_AGY_EFFORT = "high"
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

MISSION_SEMANTIC_STAGES = [
    ("00_ingest_overture_transit", "ingest_overture_transit"),
    ("10_build_entity_store", "build_entity_store"),
    ("11_filter_entity_store", "filter_entity_store"),
    ("20_build_feature_store", "build_feature_store"),
]

MISSION_SPATIAL_STAGES = [
    ("30_build_isochrone_origins", "build_isochrone_origins"),
    ("31_build_isochrones", "build_isochrones"),
    ("32_polyfill_isochrones", "polyfill_isochrones"),
    ("33_smooth_isochrones", "smooth_isochrones"),
    ("41_assemble_metrics", "assemble_metrics"),
    ("50_topology_face_to_face", "topology_face_to_face"),
]

MISSION_PROMPTS: Dict[str, str] = {
    "mission_1": (
        "/NIGHT_AUDIT Mission 1 — Semantic & Telemetry Run Health Audit. "
        "Analyze the attached DAG routing audit, execution telemetry logs, and YAML semantic audits for "
        "ingest_overture_transit, build_entity_store, filter_entity_store, and build_feature_store. "
        "Identify volumetric anomalies, NULL spikes, H3 coverage drops, or RAM/CPU bottlenecks. "
        "Cite exact [GLOBAL-ARC-X] and [REG-X] tags."
    ),
    "mission_2": (
        "/NIGHT_AUDIT Mission 2 — Spatial, Routing & Topology Run Health Audit. "
        "Analyze the attached YAML and TXT audits for build_isochrone_origins, build_isochrones, "
        "polyfill_isochrones, smooth_isochrones, assemble_metrics, and topology_face_to_face. "
        "Evaluate H3 Res 12 ring anchoring, topological island rates, Z-Order flat H3 distribution, "
        "zero-access deserts, and 1-N building occlusion ratios. Cite exact [GLOBAL-ARC-X] and [REG-X] tags."
    ),
    "mission_3": (
        "/NIGHT_AUDIT Mission 3 — Static Architectural & Scale-Up Review. "
        "Audit the attached core/*.py and executors/*.py modules against the SSOT specifications "
        "([GLOBAL-ARC-01] through [GLOBAL-ARC-50]). Identify any subtle memory retention, C++ thread "
        "oversubscription risks, DuckDB type erosion, or PyArrow zero-copy optimization opportunities."
    ),
    "mission_4": (
        "/NIGHT_AUDIT Mission 4 — Test Coverage & Edge-Case Gap Analysis. "
        "Cross-reference the attached SSOT specification test_binding declarations with the physical "
        "pytest suite in tests/. Pinpoint untested edge cases, missing negative assertions, or "
        "contract boundaries that require stronger unit test coverage under [GLOBAL-ARC-28]."
    ),
    "inbox": (
        "/NIGHT_AUDIT Mission 5 — Night Inbox Deep Architectural Consultation. "
        "Answer each question in the 'NIGHT INBOX QUESTIONS' section thoroughly using the attached "
        "SSOT specifications, run audit artifacts, and core codebase. Provide concrete, tag-referenced "
        "architectural guidance and concise (< 25 lines) SQL/Python snippets where relevant."
    ),
}

MISSION_OUTPUT_FILES: Dict[str, str] = {
    "mission_1": "01_run_semantic_health.md",
    "mission_2": "02_spatial_routing_health.md",
    "mission_3": "03_codebase_arc_review.md",
    "mission_4": "04_test_coverage_gaps.md",
    "inbox": "05_night_inbox_answers.md",
}


def _resolve_agy_binary() -> str:
    """
    [TOOL-DEVEX-04] Resolves the Antigravity CLI ('agy') binary path across interactive
    and headless non-login Docker shells.
    """
    found = shutil.which("agy")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / "agy", Path("/usr/local/bin/agy")):
        if candidate.exists():
            return candidate.as_posix()
    return "agy"


def _map_effort_to_thinking_level(effort: str) -> str:
    clean = effort.strip().lower()
    if clean == "low":
        return "LOW"
    if clean == "medium":
        return "MEDIUM"
    return "HIGH"


def _ensure_high_thinking_settings(
    model: str = DEFAULT_AGY_MODEL,
    effort: str = DEFAULT_AGY_EFFORT,
    settings_path: Optional[Path] = None
) -> Path:
    """
    [TOOL-DEVEX-04] Idempotently configures ~/.gemini/settings.json with the requested
    `model`, `effort` ('low'|'medium'|'high'|'xhigh'|'max'), and `temperature: 0.1`
    while preserving existing OAuth credentials and user keys.
    """
    clean_effort = effort.strip().lower()
    if clean_effort not in VALID_EFFORT_LEVELS:
        raise ValueError(
            f"[GLOBAL-ARC-25] Invalid effort level '{effort}'. Allowed values: {VALID_EFFORT_LEVELS}"
        )

    target_path = (
        settings_path
        if settings_path is not None
        else (Path.home() / ".gemini" / "settings.json")
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)

    settings_data: Dict[str, Any] = {}
    if target_path.exists():
        try:
            raw_text = target_path.read_text(encoding="utf-8").strip()
            if raw_text:
                loaded = json.loads(raw_text)
                if isinstance(loaded, dict):
                    settings_data = loaded
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to parse existing settings at {target_path}: {e}")
            raise e

    thinking_cfg: Dict[str, Any] = {
        "includeThoughts": False,
        "thinkingLevel": _map_effort_to_thinking_level(clean_effort)
    }
    settings_data["model"] = model
    settings_data["effort"] = clean_effort
    settings_data["temperature"] = 0.1
    settings_data["thinkingConfig"] = dict(thinking_cfg)

    model_configs = (
        settings_data["modelConfigs"]
        if "modelConfigs" in settings_data and isinstance(settings_data["modelConfigs"], dict)
        else {}
    )
    raw_overrides = (
        model_configs["customOverrides"]
        if "customOverrides" in model_configs and isinstance(model_configs["customOverrides"], list)
        else []
    )

    filtered_overrides: List[Dict[str, Any]] = [
        item for item in raw_overrides
        if isinstance(item, dict) and not (
            isinstance(item.get("match"), dict) and item["match"].get("model") == model
        ) and item.get("model") != model
    ]

    filtered_overrides.append({
        "match": {"model": model},
        "model": model,
        "effort": clean_effort,
        "temperature": 0.1,
        "thinkingConfig": dict(thinking_cfg),
        "generateContentConfig": {
            "temperature": 0.1,
            "thinkingConfig": dict(thinking_cfg)
        }
    })

    model_configs["customOverrides"] = filtered_overrides
    settings_data["modelConfigs"] = model_configs

    target_path.write_text(json.dumps(settings_data, indent=2) + "\n", encoding="utf-8")
    return target_path


def resolve_target_run_dir(
    run_dir_override: Optional[str] = None,
    runs_base_dir: Path = Path("data/runs")
) -> Path:
    """
    [TOOL-DEVEX-04] Resolves the explicit run directory or automatically selects the latest ISO_* run.
    """
    if run_dir_override:
        candidate = Path(run_dir_override)
        if not candidate.exists() or not candidate.is_dir():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Specified run directory does not exist: {candidate.as_posix()}"
            )
        return candidate

    if not runs_base_dir.exists():
        raise FileNotFoundError(
            f"[GLOBAL-ARC-27] Runs base directory does not exist: {runs_base_dir.as_posix()}"
        )

    iso_runs = sorted(
        [d for d in runs_base_dir.glob("ISO_*") if d.is_dir()],
        key=lambda p: p.name,
        reverse=True
    )
    if not iso_runs:
        raise FileNotFoundError(
            f"[GLOBAL-ARC-27] No ISO_* run directories found in {runs_base_dir.as_posix()}"
        )
    return iso_runs[0]


def extract_active_inbox_questions(inbox_path: Path) -> str:
    """
    [TOOL-DEVEX-04] & [GLOBAL-ARC-14] Extracts active user questions from docs/night_questions.md.
    Strips HTML comments (<!-- ... -->) and markdown section headers (# ...).
    Returns an empty string if no active question is present.
    """
    if not inbox_path.exists():
        return ""
    raw_content = inbox_path.read_text(encoding="utf-8")
    no_comments = re.sub(r"<!--.*?-->", "", raw_content, flags=re.DOTALL)
    active_lines: List[str] = []
    for line in no_comments.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        active_lines.append(line)
    return "\n".join(active_lines).strip()


def _format_file_block(label: str, path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    return (
        f"\n========================================\n"
        f"FILE : {label} ({path.as_posix()})\n"
        f"========================================\n"
        f"{path.read_text(encoding='utf-8')}\n"
    )


def _resolve_stage_dir(run_dir: Path, prefixed: str, unprefixed: str) -> Optional[Path]:
    cand_prefixed = run_dir / prefixed
    if cand_prefixed.exists() and cand_prefixed.is_dir():
        return cand_prefixed
    cand_plain = run_dir / unprefixed
    if cand_plain.exists() and cand_plain.is_dir():
        return cand_plain
    return None


def _extract_telemetry_log_excerpt(log_path: Path, max_lines: int = 250) -> str:
    if not log_path.exists():
        return ""
    keywords = ("📊", "⏳", "✅", "❌", "WARNING", "ERROR", "geo-etl:", "valhalla:", "Routing", "Partitioning")
    lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    selected = [ln for ln in lines if any(k in ln for k in keywords)]
    excerpt = "\n".join(selected[-max_lines:])
    return (
        f"\n========================================\n"
        f"FILE : execution.log (Telemetry & Performance Excerpt)\n"
        f"========================================\n"
        f"{excerpt}\n"
    )


def build_mission_payload(
    mission_id: str,
    run_dir: Path,
    root_dir: Path = Path("."),
    inbox_path: Optional[Path] = None
) -> str:
    """
    [TOOL-DEVEX-04] Assembles the targeted context payload for each nightly audit mission.
    """
    chunks: List[str] = []
    meta_path = root_dir / "meta_prompt.yaml"
    chunks.append(_format_file_block("meta_prompt.yaml", meta_path))
    doc_ver = get_latest_doc_version(root_dir / "docs")
    specs_dir = root_dir / "docs" / doc_ver / "yaml" / "specs"
    pipeline_dir = root_dir / "docs" / doc_ver / "yaml" / "pipeline"

    if mission_id == "mission_1":
        chunks.append(_format_file_block("dag_routing_audit.txt", run_dir / "dag_routing_audit.txt"))
        chunks.append(_extract_telemetry_log_excerpt(run_dir / "execution.log"))
        for pref, unpref in MISSION_SEMANTIC_STAGES:
            sdir = _resolve_stage_dir(run_dir, pref, unpref)
            if sdir is not None:
                for yf in sorted(sdir.glob("audit_*.yaml")):
                    chunks.append(_format_file_block(f"{pref}/{yf.name}", yf))

    elif mission_id == "mission_2":
        chunks.append(_format_file_block("dag_routing_audit.txt", run_dir / "dag_routing_audit.txt"))
        for pref, unpref in MISSION_SPATIAL_STAGES:
            sdir = _resolve_stage_dir(run_dir, pref, unpref)
            if sdir is not None:
                for af in sorted(list(sdir.glob("audit_*.yaml")) + list(sdir.glob("audit_*.txt"))):
                    chunks.append(_format_file_block(f"{pref}/{af.name}", af))

    elif mission_id == "mission_3":
        for yf in sorted(specs_dir.glob("*.yaml")) if specs_dir.exists() else []:
            chunks.append(_format_file_block(f"specs/{yf.name}", yf))
        for yf in sorted(pipeline_dir.glob("*.yaml")) if pipeline_dir.exists() else []:
            chunks.append(_format_file_block(f"pipeline/{yf.name}", yf))
        for pyf in sorted((root_dir / "core").glob("*.py")) + sorted((root_dir / "executors").glob("*.py")):
            chunks.append(_format_file_block(pyf.relative_to(root_dir).as_posix(), pyf))

    elif mission_id == "mission_4":
        for yf in sorted(specs_dir.glob("*.yaml")) if specs_dir.exists() else []:
            chunks.append(_format_file_block(f"specs/{yf.name}", yf))
        for tf in sorted((root_dir / "tests").rglob("*.py")) if (root_dir / "tests").exists() else []:
            chunks.append(_format_file_block(tf.relative_to(root_dir).as_posix(), tf))

    elif mission_id == "inbox":
        target_inbox = inbox_path if inbox_path is not None else (root_dir / "docs" / "night_questions.md")
        questions = extract_active_inbox_questions(target_inbox)
        if not questions:
            return ""
        questions_block = (
            f"\n========================================\n"
            f"NIGHT INBOX QUESTIONS (ACTIVE — MUST BE ANSWERED IN DETAIL)\n"
            f"========================================\n{questions}\n"
        )
        chunks.append(questions_block)
        for yf in sorted(specs_dir.glob("*.yaml")) if specs_dir.exists() else []:
            chunks.append(_format_file_block(f"specs/{yf.name}", yf))
        for af in sorted(run_dir.rglob("audit_*.yaml")):
            chunks.append(_format_file_block(af.relative_to(run_dir).as_posix(), af))
        for folder in ("core", "executors", "steps"):
            folder_path = root_dir / folder
            if folder_path.exists():
                for pyf in sorted(folder_path.glob("*.py")):
                    chunks.append(_format_file_block(pyf.relative_to(root_dir).as_posix(), pyf))
        chunks.append(questions_block)

    return "".join([c for c in chunks if c])


def invoke_gemini_headless(
    prompt: str,
    payload: str,
    model: str = DEFAULT_AGY_MODEL,
    effort: str = DEFAULT_AGY_EFFORT,
    log_file: Optional[Path] = None
) -> str:
    """
    [TOOL-DEVEX-04] & [GLOBAL-ARC-27] Executes Google Antigravity CLI ('agy') in headless non-interactive mode.
    Writes the pre-assembled payload to a temporary file so 'agy' reads it in a single step
    without hitting Linux MAX_ARG_STRLEN (128 KB) or scanning the workspace across 40 tool steps.
    """
    clean_effort = effort.strip().lower()
    if clean_effort not in VALID_EFFORT_LEVELS:
        raise ValueError(
            f"[GLOBAL-ARC-25] Invalid effort level '{effort}'. Allowed values: {VALID_EFFORT_LEVELS}"
        )

    tmp_payload_file = Path(tempfile.gettempdir()) / "geo_etl_night_audit_payload.txt"
    tmp_payload_file.write_text(payload, encoding="utf-8")

    strict_guard = (
        f"\n\n[CRITICAL EXECUTION INSTRUCTION: All required files and logs have already been consolidated "
        f"into the single file '{tmp_payload_file.as_posix()}'. Read ONLY '{tmp_payload_file.as_posix()}', "
        f"do NOT list, search, or read any other directories in /app or /datadisk, and output the complete "
        f"Markdown audit report directly.]"
    )
    base_prompt = prompt if prompt.strip().startswith("/NIGHT_AUDIT") else f"/NIGHT_AUDIT {prompt}"
    clean_prompt = f"{base_prompt}{strict_guard}"

    agy_bin = _resolve_agy_binary()
    cmd = [
        agy_bin,
        "--disable-slash-commands",
        "--dangerously-skip-permissions",
        "--effort",
        clean_effort,
        "--model",
        model,
    ]
    if log_file is not None:
        cmd.extend(["--log-file", log_file.as_posix()])
    cmd.extend(["-p", clean_prompt])

    try:
        res = subprocess.run(
            cmd,
            input=payload,
            text=True,
            capture_output=True,
            check=True
        )
        return res.stdout.strip()
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Headless Antigravity CLI (agy) invocation failed for model '{model}': {e}")
        raise e
    finally:
        tmp_payload_file.unlink(missing_ok=True)


def run_night_auditor(
    run_dir_override: Optional[str] = None,
    missions_str: str = "all",
    model: str = DEFAULT_AGY_MODEL,
    effort: str = DEFAULT_AGY_EFFORT,
    root_dir: Path = Path("."),
    settings_path: Optional[Path] = None,
    inbox_path: Optional[Path] = None
) -> List[Path]:
    """
    [TOOL-DEVEX-04] Main orchestrator configuring model & thinking effort, resolving the target run,
    and executing the requested nightly audit missions + Night Inbox via Antigravity CLI (agy).
    """
    clean_effort = effort.strip().lower()
    _ensure_high_thinking_settings(model=model, effort=clean_effort, settings_path=settings_path)
    run_dir = resolve_target_run_dir(run_dir_override, runs_base_dir=root_dir / "data" / "runs")
    out_dir = run_dir / "night_audits"
    out_dir.mkdir(parents=True, exist_ok=True)
    agy_log = out_dir / "agy_cli.log"
    tmp_payload_file = Path(tempfile.gettempdir()) / "geo_etl_night_audit_payload.txt"

    logger.info(f"   📂 Target Run Directory : {run_dir.as_posix()}")
    logger.info(f"   🗂️  Temp Payload File    : {tmp_payload_file.as_posix()}")
    logger.info(f"   📝 Reports Output Dir   : {out_dir.as_posix()}")

    all_keys = ["mission_1", "mission_2", "mission_3", "mission_4", "inbox"]
    if missions_str.strip().lower() == "all":
        selected_missions = all_keys
    else:
        selected_missions = [m.strip() for m in missions_str.split(",") if m.strip() in MISSION_PROMPTS]

    generated_reports: List[Path] = []
    target_inbox = inbox_path if inbox_path is not None else (root_dir / "docs" / "night_questions.md")

    for m_id in selected_missions:
        mission_prompt = MISSION_PROMPTS[m_id]
        if m_id == "inbox":
            active_q = extract_active_inbox_questions(target_inbox)
            if not active_q:
                logger.info("   ⏭️ [GLOBAL-ARC-14] Night Inbox is empty. Skipping 'inbox' mission.")
                continue
            logger.info(f"   📬 Active Night Inbox Question(s): {active_q}")
            mission_prompt = (
                f"{mission_prompt}\n\n"
                f"ACTIVE USER QUESTIONS TO ANSWER:\n{active_q}"
            )

        payload = build_mission_payload(m_id, run_dir, root_dir=root_dir, inbox_path=target_inbox)
        payload_kb = len(payload.encode("utf-8")) / 1024.0
        logger.info(
            f"   🌙 Executing Night Audit '{m_id}' on {run_dir.name} "
            f"(Model: {model} | Effort: {clean_effort} | Payload: {payload_kb:.1f} KB)..."
        )
        t0 = time.time()
        report_md = invoke_gemini_headless(
            mission_prompt,
            payload,
            model=model,
            effort=clean_effort,
            log_file=agy_log
        )
        elapsed = time.time() - t0

        out_file = out_dir / MISSION_OUTPUT_FILES[m_id]
        out_file.write_text(report_md + "\n", encoding="utf-8")
        logger.info(
            f"   ✅ Night Audit report written to: {out_file.as_posix()} ({elapsed:.1f}s)"
        )
        generated_reports.append(out_file)

    return generated_reports


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Headless Nightly Auditor & Night Inbox (Antigravity CLI)")
    parser.add_argument("--run-dir", type=str, default=None, help="Explicit run directory (defaults to latest ISO_*)")
    parser.add_argument("--missions", type=str, default="all", help="Comma-separated missions or 'all'")
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_AGY_MODEL,
        help=f"Target Antigravity CLI model (default: {DEFAULT_AGY_MODEL}; lightweight test: gemini-3.8-flash-low)"
    )
    parser.add_argument(
        "--effort",
        type=str,
        default=DEFAULT_AGY_EFFORT,
        choices=list(VALID_EFFORT_LEVELS),
        help=f"Reasoning effort level {VALID_EFFORT_LEVELS} (default: {DEFAULT_AGY_EFFORT})"
    )
    args = parser.parse_args()

    run_night_auditor(
        run_dir_override=args.run_dir,
        missions_str=args.missions,
        model=args.model,
        effort=args.effort
    )