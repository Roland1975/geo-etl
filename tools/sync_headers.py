# tools/sync_headers.py
# VERSION ID: 07

import logging
import os
from pathlib import Path
import sys
from typing import List, Optional

sys.path.append(str(Path(__file__).parent.parent))
from tools.mixins.header_validator import (
    DOC_VER_RE,
    HTML_COMMENT_RE,
    LINE_COMMENT_RE,
    VERSION_LINE_RE,
    _default_prefix,
    _sync_line,
    validate_file_header,
)

logger = logging.getLogger(__name__)

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile",
    "previous",
}

TARGET_EXTS = {".py", ".yaml", ".yml", ".ini", ".sql", ".j2", ".sh", ".md", ".txt", ".mk"}
TARGET_ROOT_FILES = {
    "Makefile", "Dockerfile", "docker-compose.yml", "requirements.txt", "README.md",
}

__all__ = [
    "EXCLUDED_DIRS",
    "TARGET_EXTS",
    "TARGET_ROOT_FILES",
    "LINE_COMMENT_RE",
    "HTML_COMMENT_RE",
    "VERSION_LINE_RE",
    "DOC_VER_RE",
    "_default_prefix",
    "validate_file_header",
    "_sync_line",
    "sync_all_headers",
]


def sync_all_headers(root_dir: Path = Path("."), target_version: Optional[str] = None) -> int:
    """
    Synchronizes 2-line headers across all exportable files, auto-hydrates empty __init__.py,
    and updates versioned docs/vX.XX references inside docs/<target_version>/.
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
            except (OSError, UnicodeDecodeError) as e:
                logger.warning(f"Skipping unreadable file {rel_path}: {e}")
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