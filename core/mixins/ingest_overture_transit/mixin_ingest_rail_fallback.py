# core/mixins/ingest_overture_transit/mixin_ingest_rail_fallback.py
# VERSION ID: 02

import logging
from pathlib import Path
from typing import Any, Dict
import duckdb

logger = logging.getLogger(__name__)
_RAIL_FALLBACK_SQL = Path("core/sql/ingest_overture_transit/01_sncb_rail_fallback.sql")


class IngestRailFallbackMixin:
    """[REG-DL-01] & [GLOBAL-ARC-31] Orthogonal Overture standard_gauge rail fallback mixin for SNCB routes."""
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
            sql_tpl = _RAIL_FALLBACK_SQL.read_text(encoding="utf-8")
            self.conn.execute(sql_tpl.format(seg_str=seg_str))
        except duckdb.Error as e:
            logger.debug(f"[REG-DL-01] Overture rail segment fallback skipped: {e}")