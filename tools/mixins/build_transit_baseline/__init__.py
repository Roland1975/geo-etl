# tools/mixins/build_transit_baseline/__init__.py

from core.utils.execution.exec_gtfs_catalog import (
    compute_feed_sha256,
    resolve_all_operator_sources,
    resolve_operator_gtfs_source,
    validate_gtfs_feed_quality,
)
from tools.mixins.build_transit_baseline.mixin_gtfs_exporter import GtfsExporterMixin
from tools.mixins.build_transit_baseline.mixin_gtfs_pruner import GtfsPrunerMixin
from tools.mixins.build_transit_baseline.mixin_gtfs_queries import GtfsQueriesMixin
from tools.mixins.build_transit_baseline.mixin_infra_cache_admin import InfraCacheAdminMixin
from tools.mixins.build_transit_baseline.mixin_infra_cache_purge import InfraCachePurgeMixin
from tools.mixins.build_transit_baseline.mixin_infra_lifecycle import InfraLifecycleMixin


class GtfsCatalogMixin:
    """[REG-GTFS-01] Compatibility facade delegating GTFS catalog operations to core.utils.execution.exec_gtfs_catalog."""

    compute_feed_sha256 = staticmethod(compute_feed_sha256)
    validate_gtfs_feed_quality = staticmethod(validate_gtfs_feed_quality)
    resolve_operator_gtfs_source = staticmethod(resolve_operator_gtfs_source)
    resolve_all_operator_sources = staticmethod(resolve_all_operator_sources)

load_gtfs_sources_cfg = GtfsQueriesMixin.load_gtfs_sources_cfg
load_gtfs_route_types_cfg = GtfsQueriesMixin.load_gtfs_route_types_cfg
build_operator_stop_query = GtfsQueriesMixin.build_operator_stop_query
build_operator_route_query = GtfsQueriesMixin.build_operator_route_query

__all__ = [
    "InfraCachePurgeMixin",
    "InfraCacheAdminMixin",
    "InfraLifecycleMixin",
    "GtfsCatalogMixin",
    "GtfsPrunerMixin",
    "GtfsQueriesMixin",
    "GtfsExporterMixin",
    "load_gtfs_sources_cfg",
    "load_gtfs_route_types_cfg",
    "build_operator_stop_query",
    "build_operator_route_query",
]