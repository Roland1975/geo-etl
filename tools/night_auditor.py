# tools/night_auditor.py
# VERSION ID: 10

import argparse
import logging
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

sys.path.append(str(Path(__file__).parent.parent))
from tools.utils_night_auditor import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
    VALID_EFFORT_LEVELS,
    _ensure_high_thinking_settings,
    build_mission_payload,
    extract_active_inbox_questions,
    invoke_gemini_headless,
    load_night_missions_contract,
)

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_AGY_MODEL",
    "DEFAULT_AGY_EFFORT",
    "DEFAULT_MISSIONS_DIR",
    "VALID_EFFORT_LEVELS",
    "load_night_missions_contract",
    "_ensure_high_thinking_settings",
    "extract_active_inbox_questions",
    "build_mission_payload",
    "invoke_gemini_headless",
    "resolve_target_run_dir",
    "run_night_auditor",
    "subprocess",
]


def _write_payload_manifest(
    manifest_path: Path,
    mission_id: str,
    model: str,
    effort: str,
    payload: str,
    inbox_path: Optional[Path] = None
) -> List[str]:
    """
    [TOOL-DEVEX-04] & [GLOBAL-ARC-4] Appends the exact list of files injected into the Gemini payload
    for a given mission into <run_dir>/night_audits/payload_manifest.log.
    """
    files_passed = re.findall(r"^FILE : (.+)$", payload, flags=re.MULTILINE)
    if inbox_path is not None and "NIGHT INBOX QUESTIONS" in payload:
        files_passed.insert(1, f"NIGHT_INBOX ({inbox_path.as_posix()})")

    payload_kb = len(payload.encode("utf-8")) / 1024.0
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "==================================================",
        f"[{ts}] MISSION: {mission_id} | MODEL: {model} | EFFORT: {effort}",
        f"PAYLOAD SIZE: {payload_kb:.1f} KB | FILES PASSED: {len(files_passed)}",
        "--------------------------------------------------",
    ]
    for idx, f_entry in enumerate(files_passed, start=1):
        lines.append(f"  {idx:02d}. {f_entry}")
    lines.append("==================================================\n")

    with open(manifest_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return files_passed


def resolve_target_run_dir(
    run_dir_override: Optional[str] = None,
    runs_base_dir: Path = Path("data/runs")
) -> Path:
    if run_dir_override:
        candidate = Path(run_dir_override)
        if not candidate.exists() or not candidate.is_dir():
            raise FileNotFoundError(f"[GLOBAL-ARC-27] Specified run directory does not exist: {candidate.as_posix()}")
        return candidate
    if not runs_base_dir.exists():
        raise FileNotFoundError(f"[GLOBAL-ARC-27] Runs base directory does not exist: {runs_base_dir.as_posix()}")
    iso_runs = sorted([d for d in runs_base_dir.glob("ISO_*") if d.is_dir()], key=lambda p: p.name, reverse=True)
    if not iso_runs:
        raise FileNotFoundError(f"[GLOBAL-ARC-27] No ISO_* run directories found in {runs_base_dir.as_posix()}")
    return iso_runs[0]


def run_night_auditor(
    run_dir_override: Optional[str] = None,
    missions_str: str = "all",
    model: str = DEFAULT_AGY_MODEL,
    effort: str = DEFAULT_AGY_EFFORT,
    root_dir: Path = Path("."),
    settings_path: Optional[Path] = None,
    inbox_path: Optional[Path] = None,
    missions_dir: Optional[Path] = None
) -> List[Path]:
    """
    [TOOL-DEVEX-04], [GLOBAL-ARC-4] & [GLOBAL-ARC-12] Data-Driven orchestrator loading fractal contracts
    from config/nights_missions/, freezing executed mission orders and payload_manifest.log in <run_dir>/night_audits/,
    and invoking Antigravity CLI (agy).
    """
    resolved_m_dir = (
        missions_dir if missions_dir is not None
        else ((root_dir / "config" / "nights_missions") if (root_dir / "config" / "nights_missions").exists() else DEFAULT_MISSIONS_DIR)
    )
    contract = load_night_missions_contract(resolved_m_dir)
    missions_map, source_files = contract["missions"], contract["_source_files"]
    clean_effort = effort.strip().lower()

    _ensure_high_thinking_settings(model=model, effort=clean_effort, settings_path=settings_path)
    run_dir = resolve_target_run_dir(run_dir_override, runs_base_dir=root_dir / "data" / "runs")
    out_dir = run_dir / "night_audits"
    out_dir.mkdir(parents=True, exist_ok=True)
    agy_log = out_dir / "agy_cli.log"
    manifest_log = out_dir / "payload_manifest.log"

    all_keys = list(missions_map.keys())
    selected = all_keys if missions_str.strip().lower() == "all" else [m.strip() for m in missions_str.split(",") if m.strip() in missions_map]

    generated_reports: List[Path] = []
    target_inbox = inbox_path if inbox_path is not None else (root_dir / "docs" / "night_questions.md")

    for m_id in selected:
        m_cfg = missions_map[m_id]
        mission_prompt = str(m_cfg["prompt"]).strip()
        if bool(m_cfg["requires_inbox"]):
            active_q = extract_active_inbox_questions(target_inbox)
            if not active_q:
                logger.info(f"   ⏭️ [GLOBAL-ARC-14] Night Inbox is empty. Skipping '{m_id}' mission.")
                continue
            shutil.copy2(target_inbox, out_dir / target_inbox.name)
            mission_prompt = f"{mission_prompt}\n\nACTIVE USER QUESTIONS TO ANSWER:\n{active_q}"

        for key in ("defaults", m_id):
            if key in source_files and Path(source_files[key]).exists():
                src_f = Path(source_files[key])
                shutil.copy2(src_f, out_dir / src_f.name)

        payload = build_mission_payload(m_id, run_dir, root_dir=root_dir, inbox_path=target_inbox, missions_contract=contract)
        passed_files = _write_payload_manifest(manifest_log, m_id, model, clean_effort, payload, inbox_path=target_inbox)
        logger.info(
            f"   🌙 Executing Night Audit '{m_id}' on {run_dir.name} "
            f"(Model: {model} | Effort: {clean_effort} | Files: {len(passed_files)})..."
        )
        t0 = time.time()
        report_md = invoke_gemini_headless(mission_prompt, payload, model=model, effort=clean_effort, log_file=agy_log, mission_id=m_id)
        out_file = out_dir / str(m_cfg["output_file"])
        out_file.write_text(report_md + "\n", encoding="utf-8")
        logger.info(f"   ✅ Night Audit report written to: {out_file.as_posix()} ({time.time() - t0:.1f}s)")
        generated_reports.append(out_file)

    return generated_reports


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Headless Nightly Auditor & Night Inbox (Antigravity CLI)")
    parser.add_argument("--run-dir", type=str, default=None, help="Explicit run directory (defaults to latest ISO_*)")
    parser.add_argument("--missions", type=str, default="all", help="Comma-separated missions or 'all'")
    parser.add_argument("--model", type=str, default=DEFAULT_AGY_MODEL, help="Target Antigravity CLI model")
    parser.add_argument("--effort", type=str, default=DEFAULT_AGY_EFFORT, choices=list(VALID_EFFORT_LEVELS), help="Reasoning effort level")
    args = parser.parse_args()
    run_night_auditor(run_dir_override=args.run_dir, missions_str=args.missions, model=args.model, effort=args.effort)