# tools/mixins/header_validator.py
# VERSION ID: 01

from pathlib import Path
import re
from typing import Optional, Tuple

LINE_COMMENT_RE = re.compile(
    r"^(?P<prefix>(?:#|;|--)\s*)"
    r"(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+|Makefile|Dockerfile)\s*$"
)
HTML_COMMENT_RE = re.compile(
    r"^(?P<prefix><!--\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+)(?P<suffix>\s*-->)\s*$"
)
VERSION_LINE_RE = re.compile(r"^(?:#|;|--|<!--)\s*VERSION ID:\s*\S+")
DOC_VER_RE = re.compile(r"docs/v[0-9]+\.[0-9]+[a-z]?")


def _default_prefix(fpath: Path) -> Tuple[str, str]:
    if fpath.suffix in {".j2", ".html"}:
        return "<!-- ", " -->"
    if fpath.suffix == ".sql":
        return "-- ", ""
    if fpath.suffix == ".ini" and fpath.name != "mypy.ini":
        return "; ", ""
    return "# ", ""


def validate_file_header(rel_path: str, content: str) -> None:
    """
    [GLOBAL-ARC-31] & [DECOUPLED_MICRO_VERSIONING] Fail-Fast 2-line header validator.
    Verifies that the file begins with its exact relative path and VERSION ID marker,
    and rejects any duplicate VERSION ID header pasted inside the file body.
    """
    lines = content.splitlines()
    idx = 1 if (lines and lines[0].startswith("#!")) else 0
    if len(lines) < idx + 2:
        raise ValueError(
            f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': "
            f"File has fewer than {idx + 2} lines."
        )
    line1 = lines[idx].strip()
    line2 = lines[idx + 1].strip()
    valid_l1 = line1 in (
        f"# {rel_path}",
        f"; {rel_path}",
        f"-- {rel_path}",
        f"<!-- {rel_path} -->",
    )
    if not valid_l1 or not VERSION_LINE_RE.match(line2):
        raise ValueError(
            f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': "
            f"Expected 2-line header ('<prefix> {rel_path}' + '<prefix> VERSION ID: XX'), "
            f"got '{line1}' / '{line2}'."
        )
    for extra_idx, raw_ln in enumerate(lines[idx + 2:], start=idx + 3):
        if VERSION_LINE_RE.match(raw_ln.strip()):
            raise ValueError(
                f"[GLOBAL-ARC-31] Duplicate Header Violation in '{rel_path}' at line {extra_idx}: "
                f"Found stray '{raw_ln.strip()}' inside file body."
            )


def _sync_line(line: str, expected_path: str) -> Tuple[str, Optional[str]]:
    m_line = LINE_COMMENT_RE.match(line)
    if m_line:
        current_path = m_line.group("path")
        if current_path != expected_path:
            return f"{m_line.group('prefix')}{expected_path}", current_path
        return line, None

    m_html = HTML_COMMENT_RE.match(line)
    if m_html:
        current_path = m_html.group("path")
        if current_path != expected_path:
            return (
                f"{m_html.group('prefix')}{expected_path}{m_html.group('suffix')}",
                current_path,
            )
        return line, None

    return line, None