# core/mixins/ingest_overture_transit/mixin_ingest_rail_fallback.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict
import duckdb

logger = logging.getLogger(__name__)


class IngestRailFallbackMixin:
    """[REG-DL-01] & [GLOBAL-ARC-31] Orthogonal Overture standard_gauge rail fallback mixin for SNCB routes[cite: 1]."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _inject_overture_rail_fallback_if_missing(self, raw_parquet_path: Path) -> None:
        rail_cnt_row = self.conn.execute(
            "SELECT COUNT(*) FROM tmp_ingest_mapped WHERE misc.route_type = 'route_rail'"
        ).fetchone()
        if rail_cnt_row and int(rail_cnt_row[0]) > 0:
            return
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
            self.conn.execute(f"""
                INSERT INTO tmp_ingest_mapped
                SELECT
                    ('SNCB_' || id)::VARCHAR AS id,
                    ST_Multi(geometry)::GEOMETRY('OGC:CRS84') AS geometry,
                    'transit'::VARCHAR AS theme,
                    'route'::VARCHAR AS type,
                    COALESCE(version, 1)::INTEGER AS version,
                    TRUE::BOOLEAN AS has_name,
                    {{
                        'operator': 'SNCB',
                        'route_short_name': 'SNCB',
                        'route_long_name': COALESCE(NULLIF(TRIM(names.primary), ''), 'SNCB Rail Line'),
                        'route_type': 'route_rail'
                    }} AS misc
                FROM read_parquet('{seg_str}')
                WHERE geometry IS NOT NULL
                  AND (
                      LOWER(COALESCE(CAST(subtype AS VARCHAR), '')) = 'rail'
                      OR LOWER(COALESCE(CAST("class" AS VARCHAR), '')) IN ('standard_gauge', 'rail', 'narrow_gauge')
                  )
            """)
        except duckdb.Error as e:
            logger.debug(f"[REG-DL-01] Overture rail segment fallback skipped: {e}")