# tools/mixins/build_transit_baseline/mixin_gtfs_queries.py

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.logic_infra_build_transit_baseline import InfraBuildTransitBaselineProcessor
from core.utils.config.ssot_footprint_preflight import (
    load_gtfs_route_types_cfg as _core_load_gtfs_route_types_cfg,
    load_gtfs_sources_cfg as _core_load_gtfs_sources_cfg,
)


class GtfsQueriesMixin:
    """[REG-GTFS-01] Compatibility facade delegating GTFS CSV loaders and DuckDB SQL projections to core."""

    @staticmethod
    def load_gtfs_sources_cfg(config: Dict[str, Any]) -> List[Dict[str, str]]:
        return _core_load_gtfs_sources_cfg(config)

    @staticmethod
    def load_gtfs_route_types_cfg(config: Dict[str, Any]) -> List[Dict[str, str]]:
        return _core_load_gtfs_route_types_cfg(config)

    @staticmethod
    def build_operator_stop_query(
        conn: duckdb.DuckDBPyConnection,
        operator_name: str,
        op_dir: Path,
        stop_cases: str,
        id_prefix: str,
        default_stop_label: str,
    ) -> str:
        return InfraBuildTransitBaselineProcessor.build_operator_stop_query(
            conn, operator_name, op_dir, stop_cases, id_prefix, default_stop_label
        )

    @staticmethod
    def build_operator_route_query(
        operator_name: str,
        op_dir: Path,
        route_cases: str,
        id_prefix: str,
        default_route_label: str,
        min_stops_per_trip: int,
    ) -> Optional[str]:
        return InfraBuildTransitBaselineProcessor.build_operator_route_query(
            operator_name, op_dir, route_cases, id_prefix, default_route_label, min_stops_per_trip
        )
