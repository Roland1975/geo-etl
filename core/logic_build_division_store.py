# core/logic_build_division_store.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.base_processor import BaseProcessor
from core.mixins.build_division_store import DivisionAuditReportMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_polyfill_flat import polyfill_divisions_to_flat_arrow_table
from core.utils.utils_execution import log_perf
from core.utils.utils_geometry import (
    build_active_countries_sql_in,
    build_effective_toi_polygon_wkt,
    compute_halo_bbox,
)

logger = logging.getLogger(__name__)
_DIV_SQL_DIR = Path("core/sql/build_division_store")


class DivisionStoreProcessor(DivisionAuditReportMixin, BaseProcessor):
    """
    [REG-DL-01], [REG-DL-02], [GLOBAL-ARC-10], [GLOBAL-ARC-31], [GLOBAL-ARC-33], [GLOBAL-ARC-37],
    [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Regionalized Data-Driven Division Store Processor.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        toi_bbox: Optional[List[float]] = None,
        active_h3_resolution: Optional[int] = None,
        point_fallback_buffer_m: Optional[float] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        base_toi = list(toi_bbox) if toi_bbox is not None else [float(x) for x in self.config["global.toi"]]
        self._base_toi_bbox: List[float] = list(base_toi)
        self.toi_bbox: List[float] = compute_halo_bbox(base_toi, float(self.config["global.halo_buffer_km"]))
        self.active_h3_resolution: int = (
            int(active_h3_resolution)
            if active_h3_resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        self.point_fallback_buffer_m: float = (
            float(point_fallback_buffer_m)
            if point_fallback_buffer_m is not None
            else float(self.config["build_division_store.point_fallback_buffer_m"])
        )

    def _create_all_empty(self, level_tables: Dict[int, str], bridge_table_name: str) -> None:
        contour_contract = ParquetContractValidator.get_division_contour_contract(metric_crs=self.metric_crs)
        for tbl_name in level_tables.values():
            self.create_empty_contract_relation(tbl_name, contour_contract, is_view=False)
        self.create_empty_contract_relation(
            bridge_table_name, ParquetContractValidator.get_division_bridge_contract(), is_view=False
        )
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_reconciled_divisions AS "
            "SELECT ''::VARCHAR AS division_id, NULL::VARCHAR AS parent_division_id, "
            "1::INTEGER AS hierarchy_level, ''::VARCHAR AS subtype, NULL::INTEGER AS admin_level, "
            "''::VARCHAR AS country, ''::VARCHAR AS region, ''::VARCHAR AS name, "
            "''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, FALSE::BOOLEAN AS has_area_poly, "
            "''::VARCHAR AS parent_subtype, ''::VARCHAR AS rule_id, 25.0::DOUBLE AS applied_buffer_m, "
            f"NULL::GEOMETRY('{self.metric_crs}') AS geometry, NULL::BLOB AS geom_wkb_wgs84 WHERE 1=0"
        )

    def process_divisions(
        self,
        div_expr: Optional[str],
        area_expr: Optional[str],
        level_tables: Dict[int, str],
        bridge_table_name: str,
    ) -> None:
        t0 = time.time()
        self.get_division_levels_cfg()
        default_country = str(self.config["global.default_country_iso2"]).strip()
        default_region = str(self.config["global.default_region_scope"]).strip()
        if not default_country or not default_region:
            raise ValueError("[GLOBAL-ARC-25] [REG-DL-01] Empty global.default_country_iso2 or global.default_region_scope.")
        if not div_expr and not area_expr:
            self._create_all_empty(level_tables, bridge_table_name)
            return

        active_countries = self.config["global.active_countries"] if "global.active_countries" in self.config else [default_country]
        _, bbox_wkt, eff_bbox, is_rect = build_effective_toi_polygon_wkt(
            self.conn,
            area_expr if (area_expr and self.get_relation_columns(area_expr)) else None,
            self._base_toi_bbox,
            active_countries,
            halo_buffer_km=float(self.config["global.halo_buffer_km"]),
            metric_crs=self.metric_crs,
        )
        min_lon, min_lat, max_lon, max_lat = eff_bbox
        c_in = build_active_countries_sql_in(active_countries)
        c_flt = f" AND (NULLIF(TRIM(CAST(misc.country AS VARCHAR)), '') IS NULL OR UPPER(TRIM(CAST(misc.country AS VARCHAR))) IN ({c_in}))" if c_in else ""
        poly_flt = "" if is_rect else f" AND ST_Intersects(geometry, ST_GeomFromText('{bbox_wkt}'))"
        bbox_cond = (
            f"ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon} "
            f"AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}{poly_flt}{c_flt}"
        )

        if area_expr and self.get_relation_columns(area_expr):
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_div_areas AS "
                f"SELECT COALESCE(NULLIF(CAST(misc.division_id AS VARCHAR), ''), id) AS division_id, "
                f"FIRST(LOWER(TRIM(CAST(misc.subtype AS VARCHAR)))) AS subtype, "
                f"FIRST(CAST(misc.admin_level AS INTEGER)) AS admin_level, "
                f"FIRST(NULLIF(TRIM(CAST(misc.country AS VARCHAR)), '')) AS country, "
                f"FIRST(NULLIF(TRIM(CAST(misc.region AS VARCHAR)), '')) AS region, "
                f"FIRST(NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')) AS name, "
                f"FIRST(NULLIF(TRIM(CAST(misc.name_fr AS VARCHAR)), '')) AS name_fr, "
                f"FIRST(NULLIF(TRIM(CAST(misc.name_nl AS VARCHAR)), '')) AS name_nl, "
                f"ST_Multi(ST_Union_Agg(geometry)) AS area_geom_wgs84 "
                f"FROM {area_expr} WHERE geometry IS NOT NULL AND {bbox_cond} "
                f"AND ST_Intersects(geometry, ST_GeomFromText('{bbox_wkt}')) GROUP BY 1"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_div_areas AS "
                "SELECT ''::VARCHAR AS division_id, ''::VARCHAR AS subtype, 0::INTEGER AS admin_level, "
                "''::VARCHAR AS country, ''::VARCHAR AS region, ''::VARCHAR AS name, "
                "''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::GEOMETRY AS area_geom_wgs84 WHERE 1=0"
            )

        if div_expr and self.get_relation_columns(div_expr):
            nodes_sql = (_DIV_SQL_DIR / "01_nodes_and_links.sql").read_text(encoding="utf-8")
            self.conn.execute(self.render_sql(nodes_sql, div_expr=div_expr, bbox_cond=bbox_cond, default_country_iso2=default_country))
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_div_nodes AS "
                "SELECT ''::VARCHAR AS division_id, NULL::VARCHAR AS parent_division_id, "
                "''::VARCHAR AS subtype, 0::INTEGER AS admin_level, ''::VARCHAR AS country, "
                "''::VARCHAR AS region, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, "
                "''::VARCHAR AS name_nl, NULL::GEOMETRY AS node_geom_wgs84 WHERE 1=0; "
                "CREATE OR REPLACE TEMP TABLE tmp_hierarchy_links AS "
                "SELECT ''::VARCHAR AS child_id, ''::VARCHAR AS step_subtype, ''::VARCHAR AS step_name, "
                "''::VARCHAR AS parent_id, ''::VARCHAR AS parent_subtype, "
                "''::VARCHAR AS ancestor_locality_id, ''::VARCHAR AS ancestor_county_id, "
                "''::VARCHAR AS ancestor_localadmin_id, ''::VARCHAR AS ancestor_region_id, "
                "''::VARCHAR AS ancestor_country_id, ''::VARCHAR AS inferred_country, "
                "''::VARCHAR AS inferred_region, NULL::GEOMETRY AS synth_geom_wgs84 WHERE 1=0"
            )

        self.conn.execute(
            self.render_sql(
                (_DIV_SQL_DIR / "02_merged_filtered_view.sql").read_text(encoding="utf-8"),
                default_country_iso2=default_country,
                default_region_scope=default_region,
            )
        )
        self.conn.execute(
            self.render_sql(
                (_DIV_SQL_DIR / "03_reconcile_contours.sql").read_text(encoding="utf-8"),
                bbox_wkt=bbox_wkt,
            )
        )

        for lvl, _, _ in self.resolve_division_level_specs(self.config):
            tbl_name = level_tables[lvl]
            self.conn.execute(
                f"CREATE TABLE {tbl_name} AS "
                f"SELECT division_id, parent_division_id, hierarchy_level, subtype, admin_level, "
                f"country, region, name, name_fr, name_nl, geometry::GEOMETRY('{self.metric_crs}') AS geometry "
                f"FROM tmp_reconciled_divisions WHERE hierarchy_level = {lvl} ORDER BY division_id"
            )
            enforce_strict_multipart_geometry(self.conn, tbl_name, "geometry", "MULTIPOLYGON")

        arrow_divs = self.conn.execute(
            "SELECT division_id, parent_division_id, hierarchy_level, subtype, name, name_fr, name_nl, "
            "geom_wkb_wgs84 FROM tmp_reconciled_divisions WHERE geom_wkb_wgs84 IS NOT NULL "
            "ORDER BY hierarchy_level, division_id"
        ).to_arrow_table()
        arrow_bridge = polyfill_divisions_to_flat_arrow_table(
            arrow_divs, target_res=self.active_h3_resolution, parent_res=max(0, self.active_h3_resolution - 1)
        )
        self.conn.register("tmp_arrow_div_bridge", arrow_bridge)
        try:
            self.conn.execute(
                f"CREATE TABLE {bridge_table_name} AS "
                f"SELECT h3_cell::BIGINT AS h3_cell, parent_h3_cell::BIGINT AS parent_h3_cell, "
                f"hierarchy_level::INTEGER AS hierarchy_level, division_id::VARCHAR AS division_id, "
                f"parent_division_id::VARCHAR AS parent_division_id, subtype::VARCHAR AS subtype, "
                f"name::VARCHAR AS name, name_fr::VARCHAR AS name_fr, name_nl::VARCHAR AS name_nl "
                f"FROM tmp_arrow_div_bridge ORDER BY h3_cell, hierarchy_level, division_id"
            )
        finally:
            self.conn.unregister("tmp_arrow_div_bridge")
        log_perf("1. 5-Level Division Contours & Flat H3 Res 9 Bridge", t0, "build_division_store", conn=self.conn)
