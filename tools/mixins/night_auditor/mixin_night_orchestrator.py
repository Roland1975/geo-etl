# tools/mixins/night_auditor/mixin_night_orchestrator.py
# VERSION ID: 04

import logging
from pathlib import Path
import shutil
import time
from typing import Any, List, Optional

from tools.mixins.night_auditor.mixin_night_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
)

logger = logging.getLogger(__name__)


class NightOrchestratorMixin:
    """[TOOL-DEVEX-04], [GLOBAL-ARC-4] & [GLOBAL-ARC-12] Orthogonal Headless Night Auditor mission orchestrator mixin."""

    @staticmethod
    def resolve_target_run_dir(
        run_dir_override: Optional[str] = None, runs_base_dir: Path = Path("data/runs")
    ) -> Path:
        if run_dir_override:
            cand = Path(run_dir_override)
            if not cand.exists() or not cand.is_dir():
                raise FileNotFoundError(f"[GLOBAL-ARC-27] Specified run directory does not exist: {cand.as_posix()}")
            return cand
        if not runs_base_dir.exists():
            raise FileNotFoundError(f"[GLOBAL-ARC-27] Runs base directory does not exist: {runs_base_dir.as_posix()}")
        iso_runs = sorted([d for d in runs_base_dir.glob("ISO_*") if d.is_dir()], key=lambda p: p.name, reverse=True)
        if not iso_runs:
            raise FileNotFoundError(f"[GLOBAL-ARC-27] No ISO_* run directories found in {runs_base_dir.as_posix()}")
        return iso_runs[0]

    @classmethod
    def run_night_auditor(
        cls: Any,
        run_dir_override: Optional[str] = None,
        missions_str: str = "all",
        model: str = DEFAULT_AGY_MODEL,
        effort: str = DEFAULT_AGY_EFFORT,
        root_dir: Path = Path("."),
        settings_path: Optional[Path] = None,
        inbox_path: Optional[Path] = None,
        missions_dir: Optional[Path] = None,
    ) -> List[Path]:
        resolved_m_dir = missions_dir or (
            (root_dir / "config/nights_missions") if (root_dir / "config/nights_missions").exists() else DEFAULT_MISSIONS_DIR
        )
        contract = cls.load_night_missions_contract(resolved_m_dir)
        missions_map, source_files = contract["missions"], contract["_source_files"]
        clean_effort = effort.strip().lower()
        cls._ensure_high_thinking_settings(model=model, effort=clean_effort, settings_path=settings_path)
        run_dir = cls.resolve_target_run_dir(run_dir_override, runs_base_dir=root_dir / "data/runs")
        out_dir = run_dir / "night_audits"
        out_dir.mkdir(parents=True, exist_ok=True)
        agy_log, manifest_log = out_dir / "agy_cli.log", out_dir / "payload_manifest.log"
        selected = (
            list(missions_map.keys())
            if missions_str.strip().lower() == "all"
            else [m.strip() for m in missions_str.split(",") if m.strip() in missions_map]
        )
        generated_reports: List[Path] = []
        target_inbox = inbox_path or (root_dir / "docs/night_questions.md")

        for m_id in selected:
            m_cfg = missions_map[m_id]
            mission_prompt = str(m_cfg["prompt"]).strip()
            if bool(m_cfg["requires_inbox"]):
                active_q = cls.extract_active_inbox_questions(target_inbox)
                if not active_q:
                    logger.info(f"   ⏭️ [GLOBAL-ARC-14] Night Inbox is empty. Skipping '{m_id}'.")
                    continue
                shutil.copy2(target_inbox, out_dir / target_inbox.name)
                mission_prompt = f"{mission_prompt}\n\nACTIVE USER QUESTIONS TO ANSWER:\n{active_q}"
            for key in ("defaults", m_id):
                if key in source_files and Path(source_files[key]).exists():
                    shutil.copy2(Path(source_files[key]), out_dir / Path(source_files[key]).name)
            payload = cls.build_mission_payload(m_id, run_dir, root_dir=root_dir, inbox_path=target_inbox, missions_contract=contract)
            cls._write_payload_manifest(manifest_log, m_id, model, clean_effort, payload, inbox_path=target_inbox)
            t0 = time.time()
            report_md = cls.invoke_gemini_headless(mission_prompt, payload, model=model, effort=clean_effort, log_file=agy_log, mission_id=m_id)
            out_file = out_dir / str(m_cfg["output_file"])
            out_file.write_text(report_md + "\n", encoding="utf-8")
            logger.info(f"   ✅ Night Audit report written to: {out_file.as_posix()} ({time.time() - t0:.1f}s)")
            generated_reports.append(out_file)
        return generated_reports