# core/mixins/ingest_overture_transit/mixin_ingest_rail_fallback.py
# VERSION ID: 07

import logging
from pathlib import Path
from typing import Any, Dict, List
import duckdb

logger = logging.getLogger(__name__)
_RAIL_FALLBACK_SQL = Path("core/sql/ingest_overture_transit/01_sncb_rail_fallback.sql")


class IngestRailFallbackMixin:
    """[REG-DL-01], [REG-DL-02], [GLOBAL-DEF-TOI] & [GLOBAL-ARC-31] Overture standard_gauge rail replacement mixin for SNCB routes."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _inject_overture_rail_fallback_if_missing(self: Any, raw_parquet_path: Path) -> None:
        try:
            base_dir = raw_parquet_path.parents[2]
            overture_base = str(self.config["global.overture_base_dir"])
            release_ver = str(self.config["ingest_overture_transit.overture_release"])
            src_dataset = str(self.config["ingest_overture_transit.overture_source_dataset"])
            seg_file = (
                base_dir / overture_base / release_ver / src_dataset
                / f"raw_transportation_segment_{src_dataset}.parquet"
            )
            if not seg_file.exists():
                seg_file = (
                    Path(overture_base) / release_ver / src_dataset
                    / f"raw_transportation_segment_{src_dataset}.parquet"
                )
        except (KeyError, IndexError):
            return
        if not seg_file.exists():
            return

        seg_str = seg_file.as_posix()
        try:
            seg_cols = set(self.get_relation_columns(f"read_parquet('{seg_str}')"))
            extra_clauses: List[str] = []
            centroid_geom = "geometry"
            if "global.toi" in self.config:
                min_lon, min_lat, max_lon, max_lat = [float(x) for x in self.config["global.toi"]]
                toi_env = f"ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat})"
                extra_clauses.append(
                    f"AND ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon} "
                    f"AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}"
                )
                centroid_geom = (
                    f"CASE WHEN ST_Intersects(geometry, {toi_env}) "
                    f"THEN ST_Intersection(geometry, {toi_env}) ELSE geometry END"
                )
            if "subclass" in seg_cols:
                extra_clauses.append(
                    "AND LOWER(COALESCE(CAST(subclass AS VARCHAR), '')) "
                    "NOT IN ('tram', 'light_rail', 'subway', 'monorail', 'funicular', 'siding', 'spur', 'yard', 'crossover')"
                )
            if "service" in seg_cols:
                extra_clauses.append("AND service IS NULL")
            sql_tpl = _RAIL_FALLBACK_SQL.read_text(encoding="utf-8")
            self.conn.execute(
                self.render_sql(
                    sql_tpl,
                    seg_str=seg_str,
                    centroid_geom=centroid_geom,
                    extra_rail_filters=" ".join(extra_clauses),
                )
            )
        except duckdb.Error as e:
            logger.debug(f"[REG-DL-01] Overture rail segment replacement skipped: {e}")
