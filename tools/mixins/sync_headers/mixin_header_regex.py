# tools/mixins/sync_headers/mixin_header_regex.py

from pathlib import Path
import re
from typing import Tuple

LINE_COMMENT_RE = re.compile(
    r"^(?P<prefix>(?:#|;|--)\s*)"
    r"(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+|Makefile|Dockerfile)\s*$"
)
HTML_COMMENT_RE = re.compile(
    r"^(?P<prefix><!--\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+)(?P<suffix>\s*-->)\s*$"
)
VERSION_LINE_RE = re.compile(r"^(?:#|;|--|<!--)\s*VERSION ID:\s*\S+")


class HeaderRegexMixin:
    """[GLOBAL-ARC-31] Comment prefix & regex helper mixin for 1-line path headers and obsolete VERSION ID detection."""

    @staticmethod
    def _default_prefix(fpath: Path) -> Tuple[str, str]:
        if fpath.suffix in {".j2", ".html"}:
            return "<!-- ", " -->"
        if fpath.suffix == ".sql":
            return "-- ", ""
        if fpath.suffix == ".ini" and fpath.name != "mypy.ini":
            return "; ", ""
        return "# ", ""