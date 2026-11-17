# core/mixins/build_daas_index_res12/__init__.py
# VERSION ID: 01

from core.mixins.build_daas_index_res12.mixin_daas_index_reports import (
    DaasIndexReportsMixin,
)
from core.mixins.build_daas_index_res12.mixin_daas_index_variables import (
    DaasIndexVariablesMixin,
)

__all__ = ["DaasIndexReportsMixin", "DaasIndexVariablesMixin"]
