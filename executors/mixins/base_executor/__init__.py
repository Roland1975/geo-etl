# executors/mixins/base_executor/__init__.py
# VERSION ID: 01

from executors.mixins.base_executor.mixin_active_schemas import ActiveSchemasMixin
from executors.mixins.base_executor.mixin_export_audit import ExportAndAuditMixin
from executors.mixins.base_executor.mixin_upstream_files import UpstreamFilesMixin


class UpstreamDiscoveryMixin(UpstreamFilesMixin, ActiveSchemasMixin):
    """[GLOBAL-ARC-31] & [REG-GEN-SRC-01] Composite upstream discovery mixin for BaseExecutor."""


__all__ = ["UpstreamDiscoveryMixin", "ExportAndAuditMixin"]