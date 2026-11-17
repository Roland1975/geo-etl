#!/usr/bin/env python3
# tools/agy_run.py
# VERSION ID: 01
"""
Non-interactive PTY runner for Antigravity CLI (`agy --dangerously-skip-permissions`).

1. Spawns `agy --dangerously-skip-permissions` inside a dedicated pseudo-terminal
   (`pty.openpty()`) configured with `TIOCSWINSZ` (`50x160` geometry).
2. Dynamically resolves the active documentation version (`VERSION` without the
   leading `v`, e.g. `"1.48"`) by scanning `docs/v*/` in ascending numeric order.
3. Injects multi-line prompts (`docs/prompts/inv.txt` or `docs/prompts/run.txt`)
   using terminal bracketed-paste (`\\x1b[200~` + prompt + `\\x1b[201~`) followed by
   a short settle delay (`0.2s`) and `\\r` to avoid premature newline submission.
4. Detects prompt readiness (`>` or `❯` + PTY silence window), captures `/usage\\r`
   before (`--- [USAGE DÉBUT] ---`) and after (`--- [USAGE FIN] ---`) execution,
   strips ANSI/VT100/OSC sequences, streams live output to `stdout` and
   `tmp/agy_logs/v${VERSION}_${OM_SLUG}_${MODE}_${TS}.log`, and archives the
   consolidated prompt at the top of the log (`=== [PROMPT CONSOLIDÉ ENVOYÉ] ===`).
"""

import argparse
from datetime import datetime
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import termios
import time
from typing import IO, List, Optional, Tuple

_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_CSI_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_VER_DIR_RE = re.compile(r"^v(\d+)\.(\d+)([a-z]?)$")


def detect_latest_version(docs_dir: Path = Path("docs")) -> str:
    """Scan docs/v*/ directories and return the latest version string without leading 'v'."""
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"[TOOL-DEVEX-04] Documentation directory not found: {docs_dir.as_posix()}")
    candidates: List[Tuple[Tuple[int, ...], str, str]] = [
        (tuple(int(x) for x in re.findall(r"\d+", e.name)), re.sub(r"^v\d+\.\d+", "", e.name), e.name[1:])
        for e in docs_dir.iterdir()
        if e.is_dir() and _VER_DIR_RE.match(e.name)
    ]
    if not candidates:
        raise FileNotFoundError("[TOOL-DEVEX-04] No versioned directory docs/v*/ found.")
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[-1][2]


def clean_ansi(raw_text: str) -> str:
    """Strip OSC and CSI/VT100 escape sequences, normalize newlines, and remove control chars."""
    no_csi = _CSI_RE.sub("", _OSC_RE.sub("", raw_text))
    return _CTRL_RE.sub("", no_csi.replace("\r\n", "\n").replace("\r", "\n"))


def build_consolidated_prompt(
    mode: str,
    version: str,
    om_slug: str,
    log_rel_path: str,
    draft_file: Optional[Path] = None,
    prompts_dir: Path = Path("docs/prompts"),
) -> str:
    """Load prompt template for `inv` or `run` and substitute runtime placeholders."""
    if mode not in ("inv", "run"):
        raise ValueError(f"[TOOL-DEVEX-04] Unsupported mode '{mode}'. Expected 'inv' or 'run'.")
    tpl_path = prompts_dir / f"{mode}.txt"
    if not tpl_path.is_file():
        raise FileNotFoundError(f"[TOOL-DEVEX-04] Prompt template not found: {tpl_path.as_posix()}")
    draft_content = ""
    if mode == "inv":
        if draft_file is None:
            raise ValueError("[TOOL-DEVEX-04] --draft-file is required in 'inv' mode.")
        if not draft_file.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-04] Draft file not found: {draft_file.as_posix()}")
        draft_content = draft_file.read_text(encoding="utf-8").strip()
        if not draft_content:
            raise ValueError(f"[TOOL-DEVEX-04] Draft file is empty: {draft_file.as_posix()}")
    return (
        tpl_path.read_text(encoding="utf-8")
        .replace("{VERSION}", version)
        .replace("{OM_SLUG}", om_slug)
        .replace("{LOG_FILE}", log_rel_path)
        .replace("{DRAFT_CONTENT}", draft_content)
    )


def resolve_agy_bin() -> str:
    """Resolve the `agy` executable path from PATH or standard local installation."""
    found = shutil.which("agy")
    fallback = Path.home() / ".local/bin/agy"
    return found if found else (fallback.as_posix() if fallback.is_file() else "agy")


def _write_all(fd: int, payload: bytes) -> None:
    """Write all bytes to a file descriptor, handling partial writes."""
    view, offset = memoryview(payload), 0
    while offset < len(view):
        written = os.write(fd, view[offset : offset + 4096])
        if written <= 0:
            raise RuntimeError("[GLOBAL-ARC-27] Zero bytes written to PTY master descriptor.")
        offset += written


def _emit_dual(log_f: IO[str], text: str) -> None:
    """Write text to both stdout and the active log file handle with immediate flush."""
    sys.stdout.write(text)
    sys.stdout.flush()
    log_f.write(text)
    log_f.flush()


def _read_until_prompt_ready(
    master_fd: int,
    proc: subprocess.Popen[bytes],
    idle_timeout: float,
    max_timeout: float,
    log_handle: Optional[IO[str]] = None,
) -> str:
    """Read PTY stream until prompt (`>` or `❯`) is observed followed by `idle_timeout` silence."""
    chunks: List[str] = []
    start_ts = last_data_ts = time.monotonic()
    prompt_seen = False
    while True:
        if time.monotonic() - start_ts > max_timeout:
            raise TimeoutError(f"[TOOL-DEVEX-04] PTY session timed out after {max_timeout}s waiting for prompt.")
        rlist, _, _ = select.select([master_fd], [], [], 0.1)
        if rlist:
            try:
                data = os.read(master_fd, 4096)
            except OSError:
                break
            if not data:
                break
            last_data_ts = time.monotonic()
            cleaned = clean_ansi(data.decode("utf-8", errors="replace"))
            chunks.append(cleaned)
            if log_handle is not None and cleaned:
                _emit_dual(log_handle, cleaned)
            tail = "".join(chunks[-8:]).strip()
            if tail.endswith((">", "❯")) or ">" in tail.splitlines()[-1:]:
                prompt_seen = True
        else:
            if "".join(chunks).strip().endswith((">", "❯")):
                prompt_seen = True
            if (prompt_seen and (time.monotonic() - last_data_ts) >= idle_timeout) or proc.poll() is not None:
                break
    return "".join(chunks)


def run_pty_session(
    mode: str,
    om_slug: str,
    draft_file: Optional[Path] = None,
    root_dir: Path = Path("."),
    agy_cmd: Optional[List[str]] = None,
    idle_timeout: float = 1.5,
    max_timeout: float = 1800.0,
) -> Path:
    """Execute a complete non-interactive PTY session (`inv` or `run`) with `/usage` telemetry."""
    clean_slug = om_slug.strip()
    if not clean_slug:
        raise ValueError("[TOOL-DEVEX-04] --om slug must not be empty.")
    version = detect_latest_version(root_dir / "docs")
    (root_dir / "tmp/agy_logs").mkdir(parents=True, exist_ok=True)
    log_rel = f"tmp/agy_logs/v{version}_{clean_slug}_{mode}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    log_path = root_dir / log_rel
    prompt_text = build_consolidated_prompt(
        mode, version, clean_slug, log_rel, draft_file=draft_file, prompts_dir=root_dir / "docs/prompts"
    )
    start_wall = time.monotonic()
    master_fd, slave_fd = pty.openpty()
    fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 160, 0, 0))
    cmd = agy_cmd if agy_cmd is not None else [resolve_agy_bin(), "--dangerously-skip-permissions"]
    proc = subprocess.Popen(cmd, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, cwd=str(root_dir), close_fds=True)
    os.close(slave_fd)
    try:
        with open(log_path, "w", encoding="utf-8") as log_f:
            log_f.write(f"=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n{prompt_text.rstrip()}\n=================================\n")
            log_f.flush()
            _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout)
            _write_all(master_fd, b"/usage\r")
            usage_init = _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout).strip()
            _emit_dual(log_f, f"--- [USAGE DÉBUT] ---\n{usage_init}\n")
            _write_all(master_fd, f"\x1b[200~{prompt_text}\x1b[201~".encode("utf-8"))
            time.sleep(0.2)
            _write_all(master_fd, b"\r")
            _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout, log_handle=log_f)
            if proc.poll() is None:
                _write_all(master_fd, b"/usage\r")
                usage_final = _read_until_prompt_ready(master_fd, proc, idle_timeout, max_timeout).strip()
            else:
                usage_final = "N/A (process exited before final /usage)"
            _emit_dual(log_f, f"\n--- [USAGE FIN] ---\n{usage_final}\n")
            if proc.poll() is None:
                _write_all(master_fd, b"/exit\r")
            duration, end_str = time.monotonic() - start_wall, datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _emit_dual(log_f, f"=== [TÉLÉMÉTRIE FIN] END={end_str} | DURATION={duration:.2f}s | LOG={log_rel} ===\n")
    finally:
        try:
            os.close(master_fd)
        except OSError as close_err:
            sys.stderr.write(f"[TOOL-DEVEX-04] PTY master close notice: {close_err}\n")
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
    return log_path


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI ArgumentParser with full usage examples."""
    epilog = (
        "Examples:\n"
        "  1. Investigation & OM Drafting: python3 tools/agy_run.py inv --om om6 --draft-file tmp/draft_om6.md\n"
        "     Makefile shortcut:           make agy-inv om=om6 draft=tmp/draft_om6.md\n"
        "  2. Autonomous Execution & QA:   python3 tools/agy_run.py run --om om6\n"
        "     Makefile shortcut:           make agy-run om=om6\n"
    )
    parser = argparse.ArgumentParser(
        description="Non-interactive PTY runner for Antigravity CLI (inv / run workflows).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=epilog,
    )
    parser.add_argument("mode", choices=("inv", "run"), help="Workflow phase: 'inv' or 'run'.")
    parser.add_argument("--om", required=True, type=str, help="Short mission identifier (e.g. om6, om_tool_agy).")
    parser.add_argument("--draft-file", default=None, type=str, help="Path to draft file (required when mode='inv').")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint for `tools/agy_run.py`."""
    args = build_arg_parser().parse_args(argv)
    run_pty_session(mode=args.mode, om_slug=args.om, draft_file=Path(args.draft_file) if args.draft_file else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
