# tools/run_om_agy.py
# VERSION ID: 01

import argparse
import logging
from pathlib import Path
import subprocess
import sys
from typing import List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.night_auditor import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    VALID_EFFORT_LEVELS,
    NightCliRunnerMixin,
    NightOmRunnerMixin,
    NightSettingsMixin,
)


class OmAgyRunnerTool(
    NightOmRunnerMixin,
    NightCliRunnerMixin,
    NightSettingsMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Headless Antigravity CLI OM multi-batch ZIP & auto-patch runner."""

    def execute(
        self,
        export_file: Optional[str] = None,
        model: str = DEFAULT_AGY_MODEL,
        effort: str = DEFAULT_AGY_EFFORT,
        session: Optional[str] = None,
        interactive: bool = False,
        no_patch: bool = False,
        max_retries: int = 2,
        settings_path: Optional[Path] = None,
    ) -> List[Path]:
        return self.run_om_agy(
            export_file=export_file,
            model=model,
            effort=effort,
            session=session,
            interactive=interactive,
            no_patch=no_patch,
            max_retries=max_retries,
            root_dir=self.root_dir,
            config=self.config,
            settings_path=settings_path,
        )


resolve_om_export_file = OmAgyRunnerTool.resolve_om_export_file
parse_om_agent_json = OmAgyRunnerTool.parse_om_agent_json
write_om_batch_zip = OmAgyRunnerTool.write_om_batch_zip
run_om_agy = OmAgyRunnerTool.run_om_agy


def main(argv: Optional[List[str]] = None) -> List[Path]:
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(
        description="Headless OM Orchestrator via Antigravity CLI (FIFO ZIP + Auto-Patch)"
    )
    parser.add_argument("--export-file", type=str, default=None)
    parser.add_argument("--model", type=str, default=DEFAULT_AGY_MODEL)
    parser.add_argument(
        "--effort", type=str, default=DEFAULT_AGY_EFFORT, choices=list(VALID_EFFORT_LEVELS)
    )
    parser.add_argument("--session", type=str, default=None)
    parser.add_argument("--interactive", action="store_true", default=False)
    parser.add_argument("--no-patch", action="store_true", default=False)
    parser.add_argument("--max-retries", type=int, default=2)
    args = parser.parse_args(argv)
    return OmAgyRunnerTool().execute(
        export_file=args.export_file,
        model=args.model,
        effort=args.effort,
        session=args.session,
        interactive=bool(args.interactive),
        no_patch=bool(args.no_patch),
        max_retries=int(args.max_retries),
    )


__all__ = [
    "OmAgyRunnerTool",
    "DEFAULT_AGY_MODEL",
    "DEFAULT_AGY_EFFORT",
    "VALID_EFFORT_LEVELS",
    "resolve_om_export_file",
    "parse_om_agent_json",
    "write_om_batch_zip",
    "run_om_agy",
    "main",
    "subprocess",
]


if __name__ == "__main__":
    main()
