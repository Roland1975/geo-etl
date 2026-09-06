# core/logic_step_1.py
import duckdb

class Step1Processor:
    """
    [GLOBAL-ARC-2] Clean Architecture: Core logic isolated from IO orchestration.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, toi_bbox: list[float]):
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.conn.execute("INSTALL spatial; LOAD spatial;")

    def _build_category_predicate(self, categories_filter: list[str] | None, column_name: str) -> str:
        """Helper to build dynamic SQL IN clause."""
        if not categories_filter or "*" in categories_filter:
            return ""
        cat_sql = ", ".join([f"'{c}'" for c in categories_filter])
        return f"AND {column_name} IN ({cat_sql})"

    def process_buildings(self, source_expression: str, output_table_name: str, categories_filter: list[str] | None = None, confidence_threshold: float = 0.70) -> None:
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        category_predicate = self._build_category_predicate(categories_filter, '"class"')

        sql_query = f"""
        WITH source_filtered AS (
            SELECT *, 'buildings' AS theme, 'building' AS type
            FROM {source_expression}
            WHERE bbox.xmin >= {min_lon} AND bbox.ymin >= {min_lat}
              AND bbox.xmax <= {max_lon} AND bbox.ymax <= {max_lat}
              AND confidence >= {confidence_threshold}
              {category_predicate}
        ),
        -- STREAMING_CHUNK:Executing spatial topologies for buildings...
        reprojected_geom AS (
            SELECT id, theme, type, version,
                ST_Multi(ST_MakeValid(ST_Transform(geometry, 'EPSG:4326', 'EPSG:3812'))) AS base_geom,
                * EXCLUDE (id, theme, type, version, geometry)
            FROM source_filtered
        ),
        simplified_geom AS (
            SELECT id, theme, type, version,
                ST_SimplifyPreserveTopology(base_geom, 1.0) AS geom,
                * EXCLUDE (id, theme, type, version, base_geom)
            FROM reprojected_geom
        ),
        final_schema AS (
            SELECT id, geom AS geometry, theme, type, version,
                {{ 'class': "class", 'subtype': subtype, 'height': height, 'num_floors': num_floors,
                   'level': level, 'is_underground': is_underground, 'has_parts': has_parts,
                   'names': names, 'sources': sources }} AS misc
            FROM simplified_geom
            WHERE ST_Area(geom) >= 20.0
        )
        SELECT * FROM final_schema;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")

    def process_transportation(self, source_expression: str, output_table_name: str, categories_filter: list[str] | None = None, confidence_threshold: float = 0.70) -> None:
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        category_predicate = self._build_category_predicate(categories_filter, '"class"')

        sql_query = f"""
        WITH source_filtered AS (
            SELECT *, 'transportation' AS theme, 'segment' AS type
            FROM {source_expression}
            WHERE bbox.xmin >= {min_lon} AND bbox.ymin >= {min_lat}
              AND bbox.xmax <= {max_lon} AND bbox.ymax <= {max_lat}
              AND confidence >= {confidence_threshold}
              {category_predicate}
        ),
        -- STREAMING_CHUNK:Executing spatial topologies for transportation...
        reprojected_geom AS (
            SELECT id, theme, type, version,
                ST_Multi(ST_MakeValid(ST_Transform(geometry, 'EPSG:4326', 'EPSG:3812'))) AS base_geom,
                * EXCLUDE (id, theme, type, version, geometry)
            FROM source_filtered
        ),
        simplified_geom AS (
            SELECT id, theme, type, version,
                ST_SimplifyPreserveTopology(base_geom, 1.0) AS geom,
                * EXCLUDE (id, theme, type, version, base_geom)
            FROM reprojected_geom
        ),
        final_schema AS (
            SELECT id, geom AS geometry, theme, type, version,
                {{ 'subtype': subtype, 'class': "class", 'subclass': subclass, 'connectors': connectors,
                   'routes': routes, 'access_restrictions': access_restrictions, 'level': level,
                   'surface': surface, 'flags': flags, 'names': names, 'sources': sources }} AS misc
            FROM simplified_geom
        )
        SELECT * FROM final_schema;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")


    def process_places(self, source_expression: str, output_table_name: str, categories_filter: list[str] | None = None, confidence_threshold: float = 0.70) -> None:
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        category_predicate = self._build_category_predicate(categories_filter, 'categories.primary')

        sql_query = f"""
        WITH source_filtered AS (
            SELECT *, 'places' AS theme, 'place' AS type
            FROM {source_expression}
            WHERE bbox.xmin >= {min_lon} AND bbox.ymin >= {min_lat}
              AND bbox.xmax <= {max_lon} AND bbox.ymax <= {max_lat}
              AND confidence >= {confidence_threshold}
              {category_predicate}
        ),
        -- STREAMING_CHUNK:Executing spatial topologies for places...
        final_schema AS (
            SELECT id,
                ST_Multi(ST_MakeValid(ST_Transform(geometry, 'EPSG:4326', 'EPSG:3812'))) AS geometry,
                theme, type, version,
                {{ 'confidence': confidence, 'categories': categories, 'brand': brand, 'addresses': addresses,
                   'phones': phones, 'websites': websites, 'emails': emails, 'socials': socials,
                   'names': names, 'sources': sources }} AS misc
            FROM source_filtered
        )
        SELECT * FROM final_schema;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")