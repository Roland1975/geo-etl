# tools/mixins/sync_headers/__init__.py
# VERSION ID: 01

from tools.mixins.sync_headers.header_regex import (
    DOC_VER_RE,
    HTML_COMMENT_RE,
    LINE_COMMENT_RE,
    VERSION_LINE_RE,
    _default_prefix,
    validate_file_header,
)
from tools.mixins.sync_headers.header_sync import _sync_line

__all__ = [
    "LINE_COMMENT_RE",
    "HTML_COMMENT_RE",
    "VERSION_LINE_RE",
    "DOC_VER_RE",
    "_default_prefix",
    "validate_file_header",
    "_sync_line",
]