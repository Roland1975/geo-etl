# core/mixins/ingest_overture_transit/mixin_ingest_rail_fallback.py

import logging
from pathlib import Path
from typing import Any, Dict, List
import duckdb

from core.utils.utils_execution import resolve_active_overture_release
from core.utils.utils_geometry import compute_halo_bbox

logger = logging.getLogger(__name__)
_RAIL_FALLBACK_SQL = Path("core/sql/ingest_overture_transit/01_standard_gauge_rail_fallback.sql")


class IngestRailFallbackMixin:
    """[REG-DL-01], [REG-DL-02], [GLOBAL-DEF-TOI] & [GLOBAL-ARC-31] CSV-driven Overture standard_gauge rail replacement mixin."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _inject_overture_rail_fallback_if_missing(self: Any, raw_parquet_path: Path) -> None:
        try:
            base_dir = raw_parquet_path.parents[2]
            overture_base = str(self.config["global.overture_base_dir"])
            release_ver = resolve_active_overture_release(self.config)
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
        except (KeyError, IndexError, FileNotFoundError, ValueError):
            return
        if not seg_file.exists():
            return

        gtfs_sources = self.load_cfg_csv_to_temp_table(
            "ingest_overture_transit.gtfs_sources_cfg_csv", "tmp_cfg_gtfs_sources_00"
        )
        fallback_ops = [
            row_cfg
            for row_cfg in gtfs_sources.values()
            if str(row_cfg["enabled"]).strip().lower() == "true"
            and str(row_cfg["rail_fallback_mode"]).strip() == "OVERTURE_STANDARD_GAUGE"
        ]
        if not fallback_ops:
            return

        seg_str = seg_file.as_posix()
        try:
            seg_cols = set(self.get_relation_columns(f"read_parquet('{seg_str}')"))
            base_clauses: List[str] = []
            centroid_geom = "geometry"
            if "global.toi" in self.config:
                min_lon, min_lat, max_lon, max_lat = compute_halo_bbox(
                    self.config["global.toi"], float(self.config["global.halo_buffer_km"])
                )
                toi_env = f"ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat})"
                base_clauses.append(
                    f"AND ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon} "
                    f"AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}"
                )
                centroid_geom = (
                    f"CASE WHEN ST_Intersects(geometry, {toi_env}) "
                    f"THEN ST_Intersection(geometry, {toi_env}) ELSE geometry END"
                )
            if "service" in seg_cols:
                base_clauses.append("AND service IS NULL")
            sql_tpl = _RAIL_FALLBACK_SQL.read_text(encoding="utf-8")
            for row_cfg in fallback_ops:
                extra_clauses = list(base_clauses)
                raw_excl = str(row_cfg["rail_fallback_exclude_subclasses_pipe"]).strip()
                if "subclass" in seg_cols and raw_excl.upper() != "NONE":
                    excl_vals = [v.strip().lower() for v in raw_excl.split("|") if v.strip()]
                    if excl_vals:
                        in_list = ", ".join(f"'{v}'" for v in excl_vals)
                        extra_clauses.append(
                            f"AND LOWER(COALESCE(CAST(subclass AS VARCHAR), '')) NOT IN ({in_list})"
                        )
                op_name = str(row_cfg["operator_name"]).strip()
                self.conn.execute(
                    self.render_sql(
                        sql_tpl,
                        seg_str=seg_str,
                        centroid_geom=centroid_geom,
                        extra_rail_filters=" ".join(extra_clauses),
                        operator_name=op_name,
                        id_prefix=str(row_cfg["id_prefix"]).strip(),
                        default_route_label=str(row_cfg["default_route_label"]).strip(),
                        fallback_line_label=f"{op_name} Rail Line",
                    )
                )
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] [REG-DL-01] Overture rail segment replacement failed: {e}")
            raise duckdb.Error(f"[GLOBAL-ARC-27] [REG-DL-01] Overture rail segment replacement failed: {e}") from e
