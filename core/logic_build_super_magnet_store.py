# core/logic_build_super_magnet_store.py
# VERSION ID: 01

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_super_magnet_store import (
    MagnetDaasVariablesMixin,
    MagnetFacadeLinksMixin,
    MagnetGridMixin,
    MagnetReportsMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_MAG_SQL_DIR = Path("core/sql/super_magnet")

__all__ = ["SuperMagnetStoreProcessor"]


class SuperMagnetStoreProcessor(
    MagnetReportsMixin,
    MagnetDaasVariablesMixin,
    MagnetFacadeLinksMixin,
    MagnetGridMixin,
    BaseProcessor,
):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [GLOBAL-ARC-50]
    H3 Resolution 12 1:1 Road Magnet, 1-M Facade Linker & 24-Variable DaaS Engine.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(
        self,
        out_div_lookup_table: str,
        out_magnet_index_table: str,
        out_magnet_features_table: str,
        out_highway_targets_table: str,
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.create_empty_contract_relation(
            out_div_lookup_table, ParquetContractValidator.get_division_lookup_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_magnet_index_table, ParquetContractValidator.get_super_magnet_index_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_magnet_features_table, ParquetContractValidator.get_super_magnet_features_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_highway_targets_table, ParquetContractValidator.get_highway_access_targets_contract(), is_view=False
        )

    def process_super_magnets(
        self,
        flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str],
        clip_road_expr: Optional[str],
        div_bridge_expr: Optional[str],
        div_contour_exprs: Dict[int, str],
        orig_res9_expr: Optional[str],
        orig_res8_expr: Optional[str],
        out_div_lookup_table: str,
        out_magnet_index_table: str,
        out_magnet_features_table: str,
        out_highway_targets_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """
        1. Builds 1:1 H3 Res 12 road magnets and 0D Point-in-Polygon xxh64 administrative divisions.
        2. Computes 1-M facade links, 24 DaaS variables, 4 Parquet tables, and 4 direct ASCII reports.
        """
        t0 = time.time()
        road_src = (
            clip_road_expr
            if (clip_road_expr and self.get_relation_columns(clip_road_expr))
            else (flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else "")
        )
        if not road_src or self._build_magnets_and_divisions(
            road_src, div_bridge_expr, div_contour_exprs, orig_res9_expr, orig_res8_expr
        ) == 0:
            logger.warning("[GLOBAL-ARC-14] Empty state detected in build_super_magnet_store.")
            self._create_all_empty_outputs(
                out_div_lookup_table, out_magnet_index_table,
                out_magnet_features_table, out_highway_targets_table,
            )
            return []

        t0 = log_perf("1. H3 Res 12 1:1 Road Magnets & 0D xxh64 Divisions", t0, "build_super_magnet_store", conn=self.conn)
        self._build_transit_and_land_use_links(flt_tables)
        self._build_buildings_addresses_and_pois_links(flt_tables, ent_bld_expr)
        t0 = log_perf("2. 1-M Facade Snapping (Transit, Parks, Buildings, BOSA, POIs)", t0, "build_super_magnet_store", conn=self.conn)

        self._build_daas_morpho_and_road_canopy(flt_tables, road_src)
        sc_neutral = self._build_daas_nuisance_and_socio_poi(
            flt_tables, clip_road_expr, out_highway_targets_table
        )
        s14 = (_MAG_SQL_DIR / "14_super_magnet_index.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s14.format(
                out_div_lookup_table=out_div_lookup_table,
                out_magnet_index_table=out_magnet_index_table,
                score_neutral=sc_neutral,
            )
        )
        s15 = (_MAG_SQL_DIR / "15_super_magnet_features.sql").read_text(encoding="utf-8")
        self.conn.execute(s15.format(out_magnet_features_table=out_magnet_features_table))
        log_perf("3. 24 DaaS Variables & 4-Table Materialization", t0, "build_super_magnet_store", conn=self.conn)

        export_rep = bool(self.config["build_super_magnet_store.export_ascii_reports"])
        if export_rep and reports_out_dir is not None:
            return self.generate_super_magnet_ascii_reports(
                reports_out_dir, out_magnet_index_table, out_magnet_features_table
            )
        return []
