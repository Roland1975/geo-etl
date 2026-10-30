# tools/mixins/night_auditor/night_cli_runner.py
# VERSION ID: 01

import logging
from pathlib import Path
import subprocess
import tempfile
from typing import Optional

from tools.mixins.night_auditor.night_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    VALID_EFFORT_LEVELS,
)
from tools.mixins.night_auditor.night_settings import _resolve_agy_binary

logger = logging.getLogger(__name__)


def invoke_gemini_headless(
    prompt: str,
    payload: str,
    model: str = DEFAULT_AGY_MODEL,
    effort: str = DEFAULT_AGY_EFFORT,
    log_file: Optional[Path] = None,
    mission_id: str = "audit",
) -> str:
    """
    [TOOL-DEVEX-04] & [GLOBAL-ARC-27] Headless Antigravity CLI (agy) runner with Fail-Fast bubbling.
    """
    eff = effort.strip().lower()
    if eff not in VALID_EFFORT_LEVELS:
        raise ValueError(f"[GLOBAL-ARC-25] Invalid effort level '{effort}'.")
    tmp_p = Path(tempfile.gettempdir()) / f"geo_etl_night_payload_{mission_id}.txt"
    tmp_p.write_text(payload, encoding="utf-8")
    guard = f"\n\n[CRITICAL: Read ONLY '{tmp_p.as_posix()}' and output Markdown directly.]"
    base_p = prompt.strip() if prompt.strip().startswith("/NIGHT_AUDIT") else f"/NIGHT_AUDIT {prompt.strip()}"
    cmd = [
        _resolve_agy_binary(),
        "--disable-slash-commands",
        "--dangerously-skip-permissions",
        "--effort",
        eff,
        "--model",
        model,
    ]
    if log_file is not None:
        cmd.extend(["--log-file", log_file.as_posix()])
    cmd.extend(["-p", f"{base_p}{guard}"])
    try:
        return subprocess.run(cmd, input=payload, text=True, capture_output=True, check=True).stdout.strip()
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Headless agy invocation failed for model '{model}': {e}")
        raise e
    finally:
        tmp_p.unlink(missing_ok=True)