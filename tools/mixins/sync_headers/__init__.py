# tools/mixins/sync_headers/__init__.py
# VERSION ID: 02

from tools.mixins.sync_headers.mixin_header_regex import (
    DOC_VER_RE,
    HTML_COMMENT_RE,
    LINE_COMMENT_RE,
    VERSION_LINE_RE,
    HeaderRegexMixin,
)
from tools.mixins.sync_headers.mixin_header_synchronizer import (
    EXCLUDED_DIRS,
    TARGET_EXTS,
    TARGET_ROOT_FILES,
    HeaderSynchronizerMixin,
)
from tools.mixins.sync_headers.mixin_header_validator import HeaderValidatorMixin

_default_prefix = HeaderRegexMixin._default_prefix
validate_file_header = HeaderValidatorMixin.validate_file_header
_sync_line = HeaderSynchronizerMixin._sync_line

__all__ = [
    "EXCLUDED_DIRS",
    "TARGET_EXTS",
    "TARGET_ROOT_FILES",
    "LINE_COMMENT_RE",
    "HTML_COMMENT_RE",
    "VERSION_LINE_RE",
    "DOC_VER_RE",
    "HeaderRegexMixin",
    "HeaderValidatorMixin",
    "HeaderSynchronizerMixin",
    "_default_prefix",
    "validate_file_header",
    "_sync_line",
]