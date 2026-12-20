# tools/mixins/audit_workspace/__init__.py

from typing import TYPE_CHECKING, Any, Dict, List, Tuple

from tools.mixins.audit_workspace.mixin_csv_footprint_auditor import (
    CsvFootprintAuditorMixin,
)
from tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor import (
    CsvSovereigntyAuditorMixin,
)
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import (
    DocCoherenceAuditorMixin,
)
from tools.mixins.audit_workspace.mixin_exception_sig_auditor import (
    ExceptionAndSignatureAuditorMixin,
)
from tools.mixins.audit_workspace.mixin_line_header_auditor import (
    LineHeaderAuditorMixin,
)
from tools.mixins.audit_workspace.mixin_stem_ast_auditor import StemAstAuditorMixin
from tools.mixins.audit_workspace.mixin_stray_scanner import StrayScannerMixin

if TYPE_CHECKING:
    LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...]
    TOOL_MIXIN_SUBDIRS: Tuple[str, ...]
    EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...]
    FORBIDDEN_DEFAULT_SIGNATURES: Dict[Tuple[str, str], Tuple[str, ...]]

_LAZY_EXPORTS = frozenset({
    "LEGACY_FILES_TO_ELIMINATE",
    "TOOL_MIXIN_SUBDIRS",
    "EXPECTED_MIXIN_SUBDIRS",
    "FORBIDDEN_DEFAULT_SIGNATURES",
})


def __getattr__(name: str) -> Any:
    if name == "LEGACY_FILES_TO_ELIMINATE":
        return StrayScannerMixin._load_stray_rules()[0]
    if name == "TOOL_MIXIN_SUBDIRS":
        return StrayScannerMixin._load_stray_rules()[1]
    if name == "EXPECTED_MIXIN_SUBDIRS":
        return StrayScannerMixin.resolve_expected_mixin_subdirs()
    if name == "FORBIDDEN_DEFAULT_SIGNATURES":
        return ExceptionAndSignatureAuditorMixin._load_exception_sig_rules()[0]
    raise AttributeError(f"[GLOBAL-ARC-31] module '{__name__}' has no attribute '{name}'")


def __dir__() -> List[str]:
    return sorted(set(globals().keys()) | set(_LAZY_EXPORTS))


__all__ = [
    "LEGACY_FILES_TO_ELIMINATE",
    "TOOL_MIXIN_SUBDIRS",
    "EXPECTED_MIXIN_SUBDIRS",
    "FORBIDDEN_DEFAULT_SIGNATURES",
    "StrayScannerMixin",
    "StemAstAuditorMixin",
    "LineHeaderAuditorMixin",
    "ExceptionAndSignatureAuditorMixin",
    "CsvFootprintAuditorMixin",
    "CsvSovereigntyAuditorMixin",
    "DocCoherenceAuditorMixin",
]