# tools/sync_headers.py
# VERSION ID: 02

import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile",
    "previous"
}

TARGET_EXTS = {".py", ".yaml", ".ini", ".sql", ".j2", ".sh", ".md"}
TARGET_ROOT_FILES = {"Makefile"}

LINE_COMMENT_RE = re.compile(
    r"^(?P<prefix>(?:#|;|--)\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+|Makefile)\s*$"
)
HTML_COMMENT_RE = re.compile(
    r"^(?P<prefix><!--\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+)(?P<suffix>\s*-->)\s*$"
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


def sync_all_headers(root_dir: Path = Path(".")) -> int:
    updated_count = 0

    for root, dirs, files in os.walk(root_dir):
        dirs[:] = sorted([d for d in dirs if d not in EXCLUDED_DIRS])

        for file in sorted(files):
            fpath = Path(root) / file
            if fpath.suffix not in TARGET_EXTS and file not in TARGET_ROOT_FILES:
                continue

            rel_path = fpath.relative_to(root_dir).as_posix()
            try:
                raw_text = fpath.read_text(encoding="utf-8")
            except Exception:
                continue

            lines: List[str] = raw_text.splitlines()
            if not lines:
                continue

            target_idx = 1 if (lines[0].startswith("#!") and len(lines) > 1) else 0
            new_line, old_path = _sync_line(lines[target_idx], rel_path)

            if old_path is not None:
                lines[target_idx] = new_line
                trailing_nl = "\n" if raw_text.endswith("\n") else ""
                fpath.write_text("\n".join(lines) + trailing_nl, encoding="utf-8")
                print(f"🔧 Updated header in {rel_path}: '{old_path}' -> '{rel_path}'")
                updated_count += 1

    print(f"\n✅ Header synchronization complete: {updated_count} file(s) updated.")
    return updated_count


if __name__ == "__main__":
    sync_all_headers()