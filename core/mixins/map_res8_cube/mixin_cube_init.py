# core/mixins/map_res8_cube/mixin_cube_init.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Callable, Dict, Optional
import duckdb


class CubeInitMixin:
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Initializes tmp_res8_cube and 1:1 deterministic tmp_div_commune[cite: 1]."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    _resolve_stage_dir: Callable[..., Path]
    _find_parquet: Callable[..., Optional[Path]]

    def _init_cube_table(
        self, run_dir: Path, inputs_dict: Optional[Dict[str, Path]] = None
    ) -> None:
        self.conn.execute("""
            CREATE OR REPLACE MACRO h3_parent_res8(h) AS (
                CASE WHEN h IS NULL OR h <= 0 THEN 0::BIGINT
                     ELSE ((h & (-67553994410557441::BIGINT)) | 36028797018963968::BIGINT | 2097151::BIGINT) END
            );
            CREATE OR REPLACE TEMP TABLE tmp_res8_cube (
                macro_cell_res8 BIGINT, h3_res INTEGER, h3_cell BIGINT, report_id VARCHAR, stage_id VARCHAR, section_id VARCHAR,
                dim_1 VARCHAR, dim_2 VARCHAR, dim_3 VARCHAR, dim_4 VARCHAR, dim_5 VARCHAR,
                n_obs BIGINT, n_active BIGINT, sum_val BIGINT, sum_sq_val BIGINT, min_val BIGINT, max_val BIGINT, val_list BIGINT[]
            );
            CREATE OR REPLACE TEMP TABLE tmp_div_commune (h3_cell BIGINT, division VARCHAR);
        """)
        div_lvl = int(self.config["global.cube_division_level"])
        div_dir = self._resolve_stage_dir(run_dir, "build_division_store", inputs_dict)
        div_file = self._find_parquet(div_dir, "division_h3_res9_bridge")
        if div_file:
            self.conn.execute(
                f"INSERT INTO tmp_div_commune SELECT h3_cell::BIGINT, "
                f"FIRST(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), NULLIF(TRIM(name), ''), '<NULL>') ORDER BY division_id)::VARCHAR "
                f"FROM read_parquet('{div_file.as_posix()}') "
                f"WHERE hierarchy_level = {div_lvl} AND h3_cell IS NOT NULL AND h3_cell > 0 "
                f"GROUP BY h3_cell"
            )