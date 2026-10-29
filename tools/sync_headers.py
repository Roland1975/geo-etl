# tools/sync_headers.py
# VERSION ID: 06

import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile",
    "previous"
}

TARGET_EXTS = {".py", ".yaml", ".yml", ".ini", ".sql", ".j2", ".sh", ".md", ".txt"}
TARGET_ROOT_FILES = {"Makefile", "Dockerfile", "docker-compose.yml", "requirements.txt", "README.md"}

LINE_COMMENT_RE = re.compile(
    r"^(?P<prefix>(?:#|;|--)\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+|Makefile|Dockerfile)\s*$"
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
            f"[GLOBAL-ARC-31] Fail-Fast Header Violation in '{rel_path}': File has fewer than {idx + 2} lines."
        )
    line1 = lines[idx].strip()
    line2 = lines[idx + 1].strip()
    valid_l1 = (
        line1 in (f"# {rel_path}", f"; {rel_path}", f"-- {rel_path}", f"<!-- {rel_path} -->")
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
            return f"{m_html.group('prefix')}{expected_path}{m_html.group('suffix')}", current_path
        return line, None

    return line, None


def sync_all_headers(root_dir: Path = Path("."), target_version: Optional[str] = None) -> int:
    """
    Synchronizes 2-line headers across all exportable files, auto-hydrates empty __init__.py files,
    and updates versioned docs/vX.XX references inside docs/<target_version>/ when target_version is provided.
    """
    updated_count = 0

    for root, dirs, files in os.walk(root_dir):
        dirs[:] = sorted([d for d in dirs if d not in EXCLUDED_DIRS])

        for file in sorted(files):
            fpath = Path(root) / file
            if fpath.suffix not in TARGET_EXTS and file not in TARGET_ROOT_FILES:
                continue
            if fpath.suffix == ".txt" and file not in ("requirements.txt", "prompt_initio.txt"):
                continue

            rel_path = fpath.relative_to(root_dir).as_posix()
            try:
                raw_text = fpath.read_text(encoding="utf-8")
            except Exception:
                continue

            if file == "__init__.py" and not raw_text.strip():
                fpath.write_text(f"# {rel_path}\n# VERSION ID: 01\n", encoding="utf-8")
                updated_count += 1
                continue

            text_to_check = raw_text
            if target_version and rel_path.startswith(f"docs/{target_version}/"):
                text_to_check = DOC_VER_RE.sub(f"docs/{target_version}", raw_text)

            lines: List[str] = text_to_check.splitlines()
            if not lines:
                continue

            target_idx = 1 if (lines[0].startswith("#!") and len(lines) > 1) else 0
            new_line, old_path = _sync_line(lines[target_idx], rel_path)

            if old_path is not None or text_to_check != raw_text:
                lines[target_idx] = new_line
                trailing_nl = "\n" if raw_text.endswith("\n") else ""
                fpath.write_text("\n".join(lines) + trailing_nl, encoding="utf-8")
                updated_count += 1
            elif rel_path.startswith("override/") and fpath.suffix == ".ini":
                if not lines[target_idx].startswith(f"; {rel_path}"):
                    pfx, sfx = _default_prefix(fpath)
                    header_lines = [f"{pfx}{rel_path}{sfx}", f"{pfx}VERSION ID: 01{sfx}"]
                    fpath.write_text("\n".join(header_lines + lines) + "\n", encoding="utf-8")
                    updated_count += 1

    return updated_count


if __name__ == "__main__":
    sync_all_headers()