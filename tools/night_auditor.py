# tools/night_auditor.py
# VERSION ID: 13

import argparse
import logging
from pathlib import Path
import subprocess
import sys
from typing import Any, List

sys.path.append(str(Path(__file__).parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.night_auditor import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
    VALID_EFFORT_LEVELS,
    NightCliRunnerMixin,
    NightContractMixin,
    NightInboxMixin,
    NightOrchestratorMixin,
    NightPayloadMixin,
    NightSettingsMixin,
)


class NightAuditorTool(
    NightOrchestratorMixin,
    NightCliRunnerMixin,
    NightPayloadMixin,
    NightInboxMixin,
    NightContractMixin,
    NightSettingsMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-04], [GLOBAL-ARC-4] & [GLOBAL-ARC-12] OOP Headless Night Auditor & Night Inbox tool."""

    def execute(self, *args: Any, **kwargs: Any) -> List[Path]:
        return self.run_night_auditor(*args, **kwargs)


load_night_missions_contract = NightAuditorTool.load_night_missions_contract
_resolve_agy_binary = NightAuditorTool._resolve_agy_binary
_ensure_high_thinking_settings = NightAuditorTool._ensure_high_thinking_settings
extract_active_inbox_questions = NightAuditorTool.extract_active_inbox_questions
_fmt_block = NightAuditorTool._fmt_block
build_mission_payload = NightAuditorTool.build_mission_payload
invoke_gemini_headless = NightAuditorTool.invoke_gemini_headless
resolve_target_run_dir = NightAuditorTool.resolve_target_run_dir
run_night_auditor = NightAuditorTool.run_night_auditor

__all__ = [
    "NightAuditorTool",
    "DEFAULT_AGY_MODEL",
    "DEFAULT_AGY_EFFORT",
    "DEFAULT_MISSIONS_DIR",
    "VALID_EFFORT_LEVELS",
    "load_night_missions_contract",
    "_resolve_agy_binary",
    "_ensure_high_thinking_settings",
    "extract_active_inbox_questions",
    "_fmt_block",
    "build_mission_payload",
    "invoke_gemini_headless",
    "resolve_target_run_dir",
    "run_night_auditor",
    "subprocess",
]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Headless Nightly Auditor & Night Inbox (Antigravity CLI)")
    parser.add_argument("--run-dir", type=str, default=None)
    parser.add_argument("--missions", type=str, default="all")
    parser.add_argument("--model", type=str, default=DEFAULT_AGY_MODEL)
    parser.add_argument("--effort", type=str, default=DEFAULT_AGY_EFFORT, choices=list(VALID_EFFORT_LEVELS))
    args = parser.parse_args()
    run_night_auditor(
        run_dir_override=args.run_dir,
        missions_str=args.missions,
        model=args.model,
        effort=args.effort,
    )