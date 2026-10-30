# core/mixins/reduce_res8_reports/__init__.py
# VERSION ID: 01

from core.mixins.reduce_res8_reports.mixin_reduce_analytical import (
    ReduceAnalyticalRendererMixin,
)
from core.mixins.reduce_res8_reports.mixin_reduce_renderers import (
    ReduceReportRendererMixin,
)

__all__ = ["ReduceAnalyticalRendererMixin", "ReduceReportRendererMixin"]