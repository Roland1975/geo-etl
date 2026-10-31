# core/mixins/map_res8_cube/mixin_cube_init.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Callable, Dict, Optional
import duckdb

_INIT_CUBE_SQL = Path("core/sql/map_res8_cube/00_init_cube.sql")


class CubeInitMixin:
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Initializes tmp_res8_cube and 1:1 deterministic tmp_div_commune."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    _resolve_stage_dir: Callable[..., Path]
    _find_parquet: Callable[..., Optional[Path]]

    def _init_cube_table(
        self, run_dir: Path, inputs_dict: Optional[Dict[str, Path]] = None
    ) -> None:
        self.conn.execute(_INIT_CUBE_SQL.read_text(encoding="utf-8"))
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