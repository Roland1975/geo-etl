# core/logic_overture_build_division_store.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.base_processor import BaseProcessor
from core.mixins.overture_build_division_store import OvertureDivisionAuditMixin
from core.udfs.udfs_polyfill_flat import polyfill_divisions_to_flat_arrow_table
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_DIV_SQL_DIR = Path("core/sql/overture_build_division_store")


class OvertureDivisionStoreProcessor(OvertureDivisionAuditMixin, BaseProcessor):
    """
    [REG-DL-01], [REG-DL-02], [REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-31],
    [GLOBAL-ARC-33], [GLOBAL-ARC-37], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-52]
    OVERTURE Stage 30 Dataset-Scoped Administrative Division Store & Country Envelopes Processor.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        dataset_bbox: List[float],
        active_h3_resolution: Optional[int] = None,
        point_fallback_buffer_m: Optional[float] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        if len(dataset_bbox) != 4:
            raise ValueError(f"[GLOBAL-CFG-2] [REG-DL-03] Invalid dataset_bbox (expected 4 coords): {dataset_bbox}")
        self.dataset_bbox: List[float] = [float(x) for x in dataset_bbox]
        self.active_h3_resolution: int = (
            int(active_h3_resolution)
            if active_h3_resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        self.point_fallback_buffer_m: float = (
            float(point_fallback_buffer_m)
            if point_fallback_buffer_m is not None
            else float(self.config["overture_build_division_store.point_fallback_buffer_m"])
        )

    def _build_raw_areas_table(self, area_expr: str, dataset_bbox_wkt: str) -> None:
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_div_areas AS "
            f"SELECT COALESCE(NULLIF(CAST(division_id AS VARCHAR), ''), id)::VARCHAR AS division_id, "
            f"FIRST(LOWER(TRIM(CAST(subtype AS VARCHAR))) ORDER BY id ASC) AS subtype, "
            f"FIRST(CAST(admin_level AS INTEGER) ORDER BY id ASC) AS admin_level, "
            f"FIRST(NULLIF(TRIM(CAST(country AS VARCHAR)), '') ORDER BY id ASC) AS country, "
            f"FIRST(NULLIF(TRIM(CAST(region AS VARCHAR)), '') ORDER BY id ASC) AS region, "
            f"FIRST(NULLIF(TRIM(CAST(names.\"primary\" AS VARCHAR)), '') ORDER BY id ASC) AS name, "
            f"FIRST(NULLIF(TRIM(CAST(element_at(names.common, 'fr')[1] AS VARCHAR)), '') ORDER BY id ASC) AS name_fr, "
            f"FIRST(NULLIF(TRIM(CAST(element_at(names.common, 'nl')[1] AS VARCHAR)), '') ORDER BY id ASC) AS name_nl, "
            f"FIRST(NULLIF(TRIM(CAST(element_at(names.common, 'de')[1] AS VARCHAR)), '') ORDER BY id ASC) AS name_de, "
            f"FIRST(NULLIF(TRIM(CAST(element_at(names.common, 'lb')[1] AS VARCHAR)), '') ORDER BY id ASC) AS name_lb, "
            f"ST_Multi(ST_Union_Agg(geometry)) AS area_geom_wgs84 "
            f"FROM {area_expr} WHERE geometry IS NOT NULL "
            f"AND COALESCE(is_land, TRUE) = TRUE "
            f"AND LOWER(COALESCE(CAST(\"class\" AS VARCHAR), '')) != 'maritime' "
            f"AND ST_Intersects(geometry, ST_GeomFromText('{dataset_bbox_wkt}')) GROUP BY 1"
        )

    def process_overture_divisions(
        self,
        div_expr: str,
        area_expr: str,
        level_tables: Dict[int, str],
        bridge_table_name: str,
        envelopes_table_name: str,
    ) -> Dict[str, int]:
        t0 = time.time()
        self.load_all_division_levels_cfg()
        min_lon, min_lat, max_lon, max_lat = self.dataset_bbox
        dataset_bbox_wkt = (
            f"POLYGON(({min_lon} {min_lat}, {max_lon} {min_lat}, "
            f"{max_lon} {max_lat}, {min_lon} {max_lat}, {min_lon} {min_lat}))"
        )

        self._build_raw_areas_table(area_expr, dataset_bbox_wkt)
        nodes_sql = (_OV_DIV_SQL_DIR / "01_nodes_and_links.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(nodes_sql, div_expr=div_expr, dataset_bbox_wkt=dataset_bbox_wkt))

        filter_sql = (_OV_DIV_SQL_DIR / "02_merged_filtered_view.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(filter_sql))

        reconcile_sql = (_OV_DIV_SQL_DIR / "03_reconcile_contours.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(reconcile_sql, dataset_bbox_wkt=dataset_bbox_wkt))

        counts: Dict[str, int] = {}
        for lvl, slug, _ in self.resolve_overture_division_level_specs(self.config):
            tbl_name = level_tables[lvl]
            self.conn.execute(
                f"CREATE OR REPLACE TABLE {tbl_name} AS "
                f"SELECT division_id, parent_division_id, hierarchy_level, subtype, admin_level, "
                f"country, region, language_zone, name, name_fr, name_nl, name_de, name_lb, "
                f"name_local, local_type, geometry::GEOMETRY('{self.metric_crs}') AS geometry "
                f"FROM tmp_reconciled_divisions WHERE hierarchy_level = {lvl} ORDER BY division_id"
            )
            enforce_strict_multipart_geometry(self.conn, tbl_name, "geometry", "MULTIPOLYGON")
            c_row = self.conn.execute(f"SELECT COUNT(*) FROM {tbl_name}").fetchone()
            counts[slug] = int(c_row[0]) if c_row else 0

        self.conn.execute(
            f"CREATE OR REPLACE TABLE {envelopes_table_name} AS "
            f"SELECT country_iso2::VARCHAR AS country_iso2, division_id::VARCHAR AS division_id, "
            f"area_km2::DOUBLE AS area_km2, geometry::GEOMETRY('{self.metric_crs}') AS geometry "
            f"FROM tmp_country_envelopes ORDER BY country_iso2 ASC"
        )
        enforce_strict_multipart_geometry(self.conn, envelopes_table_name, "geometry", "MULTIPOLYGON")
        e_row = self.conn.execute(f"SELECT COUNT(*) FROM {envelopes_table_name}").fetchone()
        counts["country_envelopes"] = int(e_row[0]) if e_row else 0

        arrow_divs = self.conn.execute(
            "SELECT division_id, parent_division_id, hierarchy_level, subtype, name, name_fr, name_nl, "
            "geom_wkb_wgs84 FROM tmp_reconciled_divisions WHERE geom_wkb_wgs84 IS NOT NULL "
            "ORDER BY hierarchy_level, division_id"
        ).to_arrow_table()
        arrow_bridge = polyfill_divisions_to_flat_arrow_table(
            arrow_divs, target_res=self.active_h3_resolution, parent_res=max(0, self.active_h3_resolution - 1)
        )
        self.conn.register("tmp_arrow_ov_div_bridge", arrow_bridge)
        try:
            self.conn.execute(
                f"CREATE OR REPLACE TABLE {bridge_table_name} AS "
                f"SELECT b.h3_cell::BIGINT AS h3_cell, b.parent_h3_cell::BIGINT AS parent_h3_cell, "
                f"b.hierarchy_level::INTEGER AS hierarchy_level, b.division_id::VARCHAR AS division_id, "
                f"b.parent_division_id::VARCHAR AS parent_division_id, b.subtype::VARCHAR AS subtype, "
                f"r.country::VARCHAR AS country_iso2, r.region::VARCHAR AS region_scope, "
                f"r.language_zone::VARCHAR AS language_zone, b.name::VARCHAR AS name, "
                f"b.name_fr::VARCHAR AS name_fr, b.name_nl::VARCHAR AS name_nl, "
                f"r.name_de::VARCHAR AS name_de, r.name_lb::VARCHAR AS name_lb, "
                f"r.name_local::VARCHAR AS name_local "
                f"FROM tmp_arrow_ov_div_bridge AS b "
                f"JOIN tmp_reconciled_divisions AS r ON b.division_id = r.division_id "
                f"ORDER BY b.h3_cell, b.hierarchy_level, b.division_id"
            )
        finally:
            self.conn.unregister("tmp_arrow_ov_div_bridge")
        b_row = self.conn.execute(f"SELECT COUNT(*) FROM {bridge_table_name}").fetchone()
        counts["bridge"] = int(b_row[0]) if b_row else 0

        log_perf(
            "1. OVERTURE Stage 30 L1..L5 Contours, H3 Res 9 Bridge & Country Envelopes",
            t0,
            "overture_build_division_store",
            conn=self.conn,
        )
        return counts
