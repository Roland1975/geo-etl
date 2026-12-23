# tools/mixins/batch_scheduler/mixin_agy_usage_hygiene.py
"""[ORCH-AGY-01] Orthogonal Antigravity CLI JSON /usage capture and conversations hygiene mixin."""

import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Dict, List, Optional

from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin

DEFAULT_CONVERSATIONS_KEEP_RECENT: int = 100
DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD: int = 250
_AGY_BRAIN_DIR_ENV: str = "AGY_BRAIN_DIR"
_ISOLATED_AWS_ENV: Dict[str, str] = {
    "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
    "AWS_CONFIG_FILE": "/dev/null",
    "AWS_EC2_METADATA_DISABLED": "true",
}
_PII_ACCOUNT_RE = re.compile(r"^\s*account\s*:", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_MODELS_QUOTA_RE = re.compile(r"Models\s*&\s*Quota", re.IGNORECASE)
_UNSUPPORTED_CONV_RE = re.compile(
    r"(?:unexpected argument [\"']conversations[\"']|unknown (?:sub)?command|unrecognized|usage of agy:)",
    re.IGNORECASE,
)


class AgyUsageHygieneMixin:
    """[ORCH-AGY-01] Orthogonal Antigravity CLI JSON /usage capture and conversations hygiene mixin."""

    @staticmethod
    def format_usage_summary(payload: Any) -> str:
        """[ORCH-AGY-01] Format a structured JSON /usage payload into a PII-free, chrome-safe quota summary."""
        if not isinstance(payload, dict):
            return ""
        groups: Any = payload.get("groups")
        if (not isinstance(groups, list) or not groups) and isinstance(payload.get("data"), dict):
            groups = payload["data"].get("groups")
        if (not isinstance(groups, list) or not groups) and isinstance(payload.get("command"), dict):
            cmd_data = payload["command"].get("data")
            if isinstance(cmd_data, dict):
                groups = cmd_data.get("groups")

        bucket_lines: List[str] = []
        if isinstance(groups, list) and groups:
            for grp in groups:
                if not isinstance(grp, dict) or not isinstance(grp.get("buckets"), list):
                    continue
                grp_name = _MODELS_QUOTA_RE.sub("Quota", str(grp.get("name") or grp.get("title") or grp.get("label") or "Quota")).strip() or "Quota"
                for bkt in grp["buckets"]:
                    if not isinstance(bkt, dict):
                        continue
                    b_name = _MODELS_QUOTA_RE.sub("Quota", str(bkt.get("name") or bkt.get("window") or bkt.get("label") or "bucket")).strip() or "bucket"
                    raw_frac, val_str = bkt.get("remaining_fraction"), "N/A"
                    if raw_frac is not None and not isinstance(raw_frac, bool):
                        try:
                            frac = float(raw_frac)
                            if math.isfinite(frac):
                                val_str = f"{int(round(frac * 100.0))}% (remaining_fraction={frac:.4f})"
                        except (TypeError, ValueError):
                            val_str = "N/A"
                    reset_raw = str(bkt.get("reset_time") or "").strip()
                    reset_part = f" | reset={reset_raw}" if reset_raw and reset_raw != "1970-01-01T00:00:00Z" else ""
                    line = f"{grp_name} | {b_name}: {val_str}{reset_part}"
                    if not _PII_ACCOUNT_RE.search(line) and not _EMAIL_RE.search(line):
                        bucket_lines.append(line)
        if bucket_lines:
            return "\n".join(["Quota Summary (JSON)", *bucket_lines])

        resp = payload.get("response")
        if isinstance(resp, str) and resp.strip():
            clean_lines = [
                ln for raw_ln in resp.splitlines()
                if (ln := raw_ln.strip()) and not _PII_ACCOUNT_RE.search(ln) and not _EMAIL_RE.search(ln) and not _MODELS_QUOTA_RE.search(ln)
            ]
            if clean_lines:
                return "\n".join(clean_lines)
        return ""

    @staticmethod
    def capture_usage_json(agy_bin: str, timeout_s: float = 15.0, cwd: Optional[Path] = None) -> Optional[str]:
        """[ORCH-AGY-01] Query Antigravity CLI quota via headless JSON subcommand with AWS-isolated environment."""
        bin_p = (agy_bin or "").strip()
        if not bin_p:
            return None
        eff_to = 15.0 if isinstance(timeout_s, bool) or not math.isfinite(float(timeout_s)) else max(1.0, min(float(timeout_s), 20.0))
        deadline = time.monotonic() + eff_to
        probe_env = {
            **{k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")},
            **_ISOLATED_AWS_ENV,
            "TZ": "Europe/Brussels",
            "AGY_CLI_HIDE_ACCOUNT_INFO": "1",
            "AGY_CLI_DISABLE_AUTO_UPDATE": "1",
        }
        for cmd in ([bin_p, "usage", "--output-format", "json"], [bin_p, "-p", "/usage", "--output-format", "json"]):
            rem_to = deadline - time.monotonic()
            if rem_to < 0.5:
                break
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=rem_to, check=False, cwd=str(cwd) if cwd is not None else None, env=probe_env)
            except (subprocess.TimeoutExpired, OSError):
                continue
            if res.returncode != 0 or not (raw_out := (res.stdout or "").strip()):
                continue
            try:
                data = json.loads(raw_out)
            except ValueError:
                continue
            if not isinstance(data, dict) or str(data.get("status") or "").strip().upper() in ("ERROR", "FAILED"):
                continue
            if summary := AgyUsageHygieneMixin.format_usage_summary(data):
                return summary
        return None

    @staticmethod
    def run_conversations_hygiene(
        agy_bin: Optional[str] = None,
        keep_recent: int = DEFAULT_CONVERSATIONS_KEEP_RECENT,
        compact: bool = False,
        dry_run: bool = False,
        timeout_s: float = 120.0,
    ) -> Dict[str, Any]:
        """[ORCH-AGY-01] Run bounded 'agy conversations clean' (and optional 'compact') in an AWS-isolated environment."""
        if isinstance(keep_recent, bool) or not isinstance(keep_recent, int) or keep_recent < 1:
            raise ValueError(f"[ORCH-AGY-01] keep_recent must be an integer >= 1, got {keep_recent!r}.")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not math.isfinite(float(timeout_s)) or float(timeout_s) <= 0.0:
            raise ValueError(f"[ORCH-AGY-01] timeout_s must be a finite positive number, got {timeout_s!r}.")
        bin_p = (agy_bin or "").strip() or AgySettingsMixin._resolve_agy_binary()
        cmds: List[List[str]] = [[bin_p, "conversations", "clean", "--keep-recent", str(int(keep_recent)), "--dry-run" if dry_run else "--yes"]]
        if compact:
            cmds.append([bin_p, "conversations", "compact", "--dry-run"] if dry_run else [bin_p, "conversations", "compact", "--yes", "--delete-backups"])
        base: Dict[str, Any] = {"keep_recent": int(keep_recent), "compact": bool(compact), "dry_run": bool(dry_run), "commands": cmds}
        if dry_run:
            return {**base, "status": "DRY_RUN", "supported": True, "returncode": 0, "stdout": "", "stderr": "", "message": f"[ORCH-AGY-01] Dry-run preview: {len(cmds)} conversation hygiene command(s) ready."}
        hyg_env = {
            **{k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")},
            **_ISOLATED_AWS_ENV,
            "AGY_CLI_DISABLE_AUTO_UPDATE": "1",
        }
        out_chunks: List[str] = []
        err_chunks: List[str] = []
        for cmd in cmds:
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=float(timeout_s), check=False, env=hyg_env)
            except (subprocess.TimeoutExpired, OSError) as exc:
                raise RuntimeError(f"[ORCH-AGY-01] Failed to execute '{' '.join(cmd)}': {exc}") from exc
            if res.stdout:
                out_chunks.append(res.stdout.strip())
            if res.stderr:
                err_chunks.append(res.stderr.strip())
            if res.returncode != 0:
                combined = f"{res.stdout or ''}\n{res.stderr or ''}".strip()
                if _UNSUPPORTED_CONV_RE.search(combined):
                    return {
                        **base,
                        "status": "UNSUPPORTED_AGY_VERSION",
                        "supported": False,
                        "returncode": int(res.returncode),
                        "stdout": "\n".join(out_chunks),
                        "stderr": "\n".join(err_chunks),
                        "message": "[ORCH-AGY-01] Installed agy CLI does not support 'agy conversations' subcommands (requires agy >= 1.5.15).",
                    }
                raise RuntimeError(f"[ORCH-AGY-01] Conversation hygiene command '{' '.join(cmd)}' failed (rc={res.returncode}): {combined or 'no output'}")
        return {**base, "status": "OK", "supported": True, "returncode": 0, "stdout": "\n".join(out_chunks), "stderr": "\n".join(err_chunks), "message": f"[ORCH-AGY-01] Executed {len(cmds)} conversation hygiene command(s) successfully."}

    @staticmethod
    def inspect_brain_store_hygiene(
        brain_dir: Optional[Path] = None,
        warn_threshold: int = DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD,
    ) -> Dict[str, Any]:
        """[ORCH-AGY-01] Count AGY conversations in O(1) os.scandir() and emit a PII-free warning."""
        if isinstance(warn_threshold, bool) or not isinstance(warn_threshold, int) or warn_threshold < 1:
            raise ValueError(f"[ORCH-AGY-01] warn_threshold must be an integer >= 1, got {warn_threshold!r}.")
        base_brain = (
            brain_dir
            if brain_dir is not None
            else (Path(env_b) if (env_b := os.environ.get(_AGY_BRAIN_DIR_ENV, "").strip()) else Path.home() / ".gemini/antigravity-cli/brain")
        )
        conv_dir = base_brain.parent / "conversations"
        brain_dirs_count = 0
        try:
            with os.scandir(base_brain) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            brain_dirs_count += 1
                    except OSError:
                        continue
        except OSError:
            brain_dirs_count = 0
        if conv_dir.is_dir():
            count_scope, conversations_count = "conversations_db", 0
            try:
                with os.scandir(conv_dir) as it:
                    for entry in it:
                        try:
                            if entry.name.endswith(".db") and entry.is_file(follow_symlinks=False):
                                conversations_count += 1
                        except OSError:
                            continue
            except OSError:
                conversations_count = 0
            orphan_brain_dirs = max(0, brain_dirs_count - conversations_count)
        else:
            count_scope, conversations_count, orphan_brain_dirs = "brain_dirs", brain_dirs_count, 0
        needs_clean = conversations_count > warn_threshold
        warning = f"🧹 [BRAIN HYGIENE] {conversations_count} AGY convs (>{warn_threshold}); run: make batch-agy-clean" if needs_clean else None
        return {
            "brain_dir": base_brain.as_posix(),
            "conversations_dir": conv_dir.as_posix(),
            "count_scope": count_scope,
            "conversations_count": conversations_count,
            "brain_dirs_count": brain_dirs_count,
            "orphan_brain_dirs": orphan_brain_dirs,
            "warn_threshold": int(warn_threshold),
            "needs_clean": needs_clean,
            "warning": warning,
        }
