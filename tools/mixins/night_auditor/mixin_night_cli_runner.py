# tools/mixins/night_auditor/mixin_night_cli_runner.py
# VERSION ID: 04

from datetime import datetime
import logging
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any, List, Optional

from tools.mixins.night_auditor.mixin_night_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    VALID_EFFORT_LEVELS,
)

logger = logging.getLogger(__name__)


class NightCliRunnerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-27] Orthogonal headless Antigravity CLI runner and manifest writer mixin."""

    @classmethod
    def invoke_gemini_headless(
        cls: Any,
        prompt: str,
        payload: str,
        model: str = DEFAULT_AGY_MODEL,
        effort: str = DEFAULT_AGY_EFFORT,
        log_file: Optional[Path] = None,
        mission_id: str = "audit",
    ) -> str:
        eff = effort.strip().lower()
        if eff not in VALID_EFFORT_LEVELS:
            raise ValueError(f"[GLOBAL-ARC-25] Invalid effort level '{effort}'.")
        tmp_p = Path(tempfile.gettempdir()) / f"geo_etl_night_payload_{mission_id}.txt"
        tmp_p.write_text(payload, encoding="utf-8")
        guard = f"\n\n[CRITICAL: Read ONLY '{tmp_p.as_posix()}' and output Markdown directly.]"
        base_p = (
            prompt.strip()
            if prompt.strip().startswith("/NIGHT_AUDIT")
            else f"/NIGHT_AUDIT {prompt.strip()}"
        )
        has_sfx = model.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS
        cmd = [
            cls._resolve_agy_binary(),
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
            *(["--effort", eff] if not has_sfx else []),
            "--model",
            model,
        ]
        if log_file is not None:
            cmd.extend(["--log-file", log_file.as_posix()])
        cmd.extend(["-p", f"{base_p}{guard}"])
        try:
            return subprocess.run(
                cmd, input=payload, text=True, capture_output=True, check=True
            ).stdout.strip()
        except subprocess.CalledProcessError as e:
            logger.error(f"[GLOBAL-ARC-27] Headless agy invocation failed for model '{model}': {e}")
            raise subprocess.CalledProcessError(
                e.returncode, e.cmd, output=e.output, stderr=f"[GLOBAL-ARC-27] {e.stderr or e}"
            ) from e
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Headless agy invocation failed for model '{model}': {e}")
            raise RuntimeError(
                f"[GLOBAL-ARC-27] Headless agy invocation failed for model '{model}': {e}"
            ) from e
        finally:
            tmp_p.unlink(missing_ok=True)

    @staticmethod
    def _write_payload_manifest(
        manifest_path: Path,
        mission_id: str,
        model: str,
        effort: str,
        payload: str,
        inbox_path: Optional[Path] = None,
    ) -> List[str]:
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
            *[f"  {idx:02d}. {f_entry}" for idx, f_entry in enumerate(files_passed, start=1)],
            "==================================================\n",
        ]
        with open(manifest_path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return files_passed