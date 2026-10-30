# core/mixins/build_context_store_res10/__init__.py
# VERSION ID: 01

from core.mixins.build_context_store_res10.mixin_res10_accessibility import (
    Res10AccessibilityMixin,
)
from core.mixins.build_context_store_res10.mixin_res10_diag_bld import (
    Res10DiagBldMixin,
)


class ContextStoreRes10Mixin(Res10DiagBldMixin, Res10AccessibilityMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Helper mixin for Stage 51[cite: 1]."""


__all__ = [
    "Res10DiagBldMixin",
    "Res10AccessibilityMixin",
    "ContextStoreRes10Mixin",
]