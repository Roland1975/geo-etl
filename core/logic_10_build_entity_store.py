# core/logic_10_build_entity_store.py
# VERSION ID: 20
import duckdb
import logging
import time
from typing import List, Dict

from core.udfs_spatial import register_core_spatial_udfs
from core.utils_execution import log_perf
from core.utils_assertions import enforce_strict_multipart_geometry

logger = logging.getLogger(__name__)


class SpatialIndexingProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for all schemas.
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Exploits vectorized PyArrow spatial & H3 UDFs.
    [REG-GEO-04] Computes exhaustive H3 polyfill + boundary vertex tracing directly from WGS84 WKB.
    """

    SCHEMA_MAPPING: Dict[str, Dict[str, str]] = {
        "addresses_address": {"geom": "MULTIPOINT", "strategy": "point"},
        "base_land_use": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "base_water": {"geom": "GEOMETRY", "strategy": "mixed"},
        "buildings_building": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "places_place": {"geom": "MULTIPOINT", "strategy": "point"},
        "transportation_segment": {"geom": "MULTILINESTRING", "strategy": "line"},
        "transit_stop": {"geom": "MULTIPOINT", "strategy": "point"},
        "transit_route": {"geom": "MULTILINESTRING", "strategy": "line"}
    }

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        toi_bbox: List[float],
        h3_resolutions: List[int],
        segmentize_step_m: float = 5.0
    ):
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.h3_resolutions = h3_resolutions
        self.segmentize_step_m = segmentize_step_m

        self.conn.execute("LOAD spatial;")
        register_core_spatial_udfs(self.conn)

    def _generate_h3_columns(self, strategy: str) -> str:
        cols = []
        for res in self.h3_resolutions:
            if strategy == "point":
                h3_val = f"[h3_latlng_to_cell_udf(ST_Y(centroid_wgs84), ST_X(centroid_wgs84), {res})]"
            else:
                h3_val = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(clipped_wgs84), {res})"
            cols.append(f"{h3_val} AS h3_res{res}")
        return ",\n".join(cols)

    def process_feature(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str
    ) -> None:
        schema_key = f"{theme}_{feature_type}"

        try:
            mapping = self.SCHEMA_MAPPING[schema_key]
        except KeyError:
            mapping = {"geom": "GEOMETRY", "strategy": "mixed"}

        # [GLOBAL-ARC-14] Empty State Resilience
        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Spatial Indexing phase.")
            h3_cols_empty = [f"[]::BIGINT[] AS h3_res{res_val}" for res_val in self.h3_resolutions]
            h3_sql = ", ".join(h3_cols_empty)

            # [GLOBAL-ARC-37] Strict CRS preservation for GEOMETRY
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS
                SELECT
                    id::VARCHAR AS id,
                    NULL::GEOMETRY('EPSG:3812') AS geometry,
                    theme::VARCHAR AS theme,
                    type::VARCHAR AS type,
                    version::INTEGER AS version,
                    misc,
                    {h3_sql}
                FROM {source_expression}
                WHERE 1=0
            """)
            return

        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = (
            f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, "
            f"{max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"
        )

        geom_filter = ""
        if "POLYGON" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POLYGON', 'MULTIPOLYGON')"
        elif "LINE" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('LINESTRING', 'MULTILINESTRING')"
        elif "POINT" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POINT', 'MULTIPOINT')"

        if mapping["strategy"] == "line":
            self._process_lines(
                source_expression, output_table_name, theme, feature_type,
                min_lon, min_lat, max_lon, max_lat, bbox_wkt, schema_key, geom_filter
            )
            return

        t0 = time.time()

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_{schema_key} AS
            SELECT *
            FROM {source_expression}
            WHERE ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon}
              AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}
        """)
        t0 = log_perf("1. Spatial Pre-Filtering", t0, schema_key, conn=self.conn)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_{schema_key} AS
            SELECT id, theme, type, version, misc,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84
            FROM tmp_filtered_{schema_key}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_filtered_{schema_key}")
        t0 = log_perf("2. Spatial Intersection", t0, schema_key, conn=self.conn)

        centroid_projection = (
            ", ST_Centroid(clipped_wgs84) AS centroid_wgs84"
            if mapping["strategy"] == "point"
            else ""
        )

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_reprojected_{schema_key} AS
            SELECT id, theme, type, version, misc,
                ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry,
                clipped_wgs84
                {centroid_projection}
            FROM tmp_intersected_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_intersected_{schema_key}")
        t0 = log_perf("3. Reprojection", t0, schema_key, conn=self.conn)

        h3_cols_sql = self._generate_h3_columns(mapping["strategy"])

        # [GLOBAL-ARC-37] Strict CRS preservation for GEOMETRY
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT id, geometry::GEOMETRY('EPSG:3812') AS geometry, theme, type, version, misc, {h3_cols_sql}
            FROM tmp_reprojected_{schema_key}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_reprojected_{schema_key}")
        log_perf("4. Vectorized H3 Indexing", t0, schema_key, conn=self.conn)

        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", mapping["geom"])

    def _process_lines(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str,
        min_lon: float,
        min_lat: float,
        max_lon: float,
        max_lat: float,
        bbox_wkt: str,
        schema_key: str,
        geom_filter: str
    ) -> None:
        h3_agg_cols, h3_select_cols = [], []
        for res in self.h3_resolutions:
            h3_agg_cols.append(f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS h3_res{res}")
            h3_select_cols.append(f"h.h3_res{res}")

        t0 = time.time()

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_lines_{schema_key} AS
            SELECT * FROM {source_expression}
            WHERE ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon}
              AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}
        """)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_lines_{schema_key} AS
            SELECT id, theme, type, version, misc,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84
            FROM tmp_filtered_lines_{schema_key}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_filtered_lines_{schema_key}")

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_base_lines_{schema_key} AS
            SELECT id, theme, type, version, misc,
                   ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_lines_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_intersected_lines_{schema_key}")
        t0 = log_perf("1-3. Line Clipping & Reprojection", t0, schema_key, conn=self.conn)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_densified_{schema_key} AS
            SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geometry), {self.segmentize_step_m})) AS geom_densified
            FROM tmp_base_lines_{schema_key}
        """)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_unnested_{schema_key} AS
            SELECT id, ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom_densified)))), 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84
            FROM tmp_densified_{schema_key}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_densified_{schema_key}")

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_h3_{schema_key} AS
            SELECT id, {", ".join(h3_agg_cols)} FROM tmp_unnested_{schema_key} GROUP BY id
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_unnested_{schema_key}")

        # [GLOBAL-ARC-37] Strict CRS preservation for GEOMETRY
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT s.id, s.geometry::GEOMETRY('EPSG:3812') AS geometry, s.theme, s.type, s.version, s.misc, {", ".join(h3_select_cols)}
            FROM tmp_base_lines_{schema_key} s
            LEFT JOIN tmp_h3_{schema_key} h ON s.id = h.id
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_base_lines_{schema_key}")
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_h3_{schema_key}")
        log_perf("4. Line Densification & Vectorized H3 Indexing", t0, schema_key, conn=self.conn)

        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", "MULTILINESTRING")