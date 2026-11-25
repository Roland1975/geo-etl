# tools/mixins/sync_headers/mixin_header_synchronizer.py

import logging
import os
from pathlib import Path
from typing import List, Optional, Tuple

from tools.mixins.sync_headers.mixin_header_regex import (
    DOC_VER_RE,
    HTML_COMMENT_RE,
    LINE_COMMENT_RE,
    VERSION_LINE_RE,
    HeaderRegexMixin,
)

logger = logging.getLogger(__name__)

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile", "previous", "_archive",
}
TARGET_EXTS = {".py", ".yaml", ".yml", ".ini", ".sql", ".j2", ".sh", ".md", ".txt", ".mk", ".csv"}
TARGET_ROOT_FILES = {"Makefile", "Dockerfile", "docker-compose.yml", "requirements.txt", "README.md"}


class HeaderSynchronizerMixin:
    """[GLOBAL-ARC-31] 1-line relative-path header synchronization & obsolete VERSION ID stripping mixin."""

    @staticmethod
    def _sync_line(line: str, expected_path: str) -> Tuple[str, Optional[str]]:
        m_line = LINE_COMMENT_RE.match(line)
        if m_line:
            cur = m_line.group("path")
            return (f"{m_line.group('prefix')}{expected_path}", cur) if cur != expected_path else (line, None)
        m_html = HTML_COMMENT_RE.match(line)
        if m_html:
            cur = m_html.group("path")
            return (
                (f"{m_html.group('prefix')}{expected_path}{m_html.group('suffix')}", cur)
                if cur != expected_path else (line, None)
            )
        return line, None

    @classmethod
    def sync_all_headers(cls, root_dir: Path = Path("."), target_version: Optional[str] = None) -> int:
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
                except (OSError, UnicodeDecodeError) as e:
                    logger.warning(f"Skipping unreadable file {rel_path}: {e}")
                    continue
                if file == "__init__.py" and not raw_text.strip():
                    fpath.write_text(f"# {rel_path}\n", encoding="utf-8")
                    updated_count += 1
                    continue
                text_to_check = (
                    DOC_VER_RE.sub(f"docs/{target_version}", raw_text)
                    if (target_version and rel_path.startswith(f"docs/{target_version}/")) else raw_text
                )
                lines: List[str] = text_to_check.splitlines()
                if not lines:
                    continue
                target_idx = 1 if (lines[0].startswith("#!") and len(lines) > 1) else 0
                new_line, old_path = cls._sync_line(lines[target_idx], rel_path)
                has_obsolete_ver = len(lines) > target_idx + 1 and bool(
                    VERSION_LINE_RE.match(lines[target_idx + 1].strip())
                )
                if old_path is not None or has_obsolete_ver or text_to_check != raw_text:
                    lines[target_idx] = new_line
                    if has_obsolete_ver:
                        del lines[target_idx + 1]
                    fpath.write_text("\n".join(lines) + ("\n" if raw_text.endswith("\n") else ""), encoding="utf-8")
                    updated_count += 1
                elif rel_path.startswith("override/") and fpath.suffix == ".ini":
                    if not lines[target_idx].startswith(f"; {rel_path}"):
                        pfx, sfx = HeaderRegexMixin._default_prefix(fpath)
                        hdr = [f"{pfx}{rel_path}{sfx}"]
                        fpath.write_text("\n".join(hdr + lines) + "\n", encoding="utf-8")
                        updated_count += 1
        return updated_count
