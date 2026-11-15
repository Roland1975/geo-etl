# core/mixins/ingest_overture_transit/__init__.py
# VERSION ID: 02

from core.mixins.ingest_overture_transit.mixin_ingest_audit_report import (
    IngestAuditReportMixin,
)
from core.mixins.ingest_overture_transit.mixin_ingest_rail_fallback import (
    IngestRailFallbackMixin,
)
from core.mixins.ingest_overture_transit.mixin_ingest_safe_path import (
    IngestSafePathMixin,
)


class IngestOvertureTransitMixin(
    IngestAuditReportMixin, IngestSafePathMixin, IngestRailFallbackMixin
):
    """[REG-DL-01] & [GLOBAL-ARC-31] Composite orthogonal mixin for Stage 00 (ingest_overture_transit)."""


__all__ = [
    "IngestAuditReportMixin",
    "IngestSafePathMixin",
    "IngestRailFallbackMixin",
    "IngestOvertureTransitMixin",
]
