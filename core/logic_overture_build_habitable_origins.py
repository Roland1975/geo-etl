# core/logic_overture_build_habitable_origins.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.overture_build_habitable_origins import OvertureOriginsAuditMixin
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_ORIGINS_SQL_DIR = Path("core/sql/overture_build_habitable_origins")
_STAGE_ID = "overture_build_habitable_origins"


class OvertureHabitableOriginsProcessor(OvertureOriginsAuditMixin, BaseProcessor):
    """
    [REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50],
    [GLOBAL-ARC-51] & [GLOBAL-ARC-52]
    OVERTURE Stage 58: Dataset-scoped 7-class habitable origins (Res 10/9/8/7/6) and 1:1 Res 12 -> Res 11 offset map.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        habitable_origins_memory_limit_gb: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        raw_mem = (
            int(habitable_origins_memory_limit_gb)
            if habitable_origins_memory_limit_gb is not None
            else int(self.config[f"{_STAGE_ID}.habitable_origins_memory_limit_gb"])
        )
        self.habitable_origins_memory_limit_gb: int = max(1, raw_mem)
        self.conn.execute(f"SET memory_limit = '{self.habitable_origins_memory_limit_gb}GB'")

    def process_overture_habitable_origins(
        self, morph_exprs: Dict[str, str], out_tables: Dict[str, str]
    ) -> Dict[str, int]:
        """[REG-DL-03] [REG-VAL-08] Builds both Overture Stage 58 habitable origins scalar 1NF tables."""
        t0 = time.time()
        self.load_habitable_origins_cfgs()

        topo_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {morph_exprs['ov_road_topology_res12']}").fetchone() or (0,))[0])
        mag_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {morph_exprs['ov_road_magnets_res12']}").fetchone() or (0,))[0])
        if topo_cnt == 0 and mag_cnt == 0:
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}

        topo_expr = morph_exprs["ov_road_topology_res12"]
        mag_expr = morph_exprs["ov_road_magnets_res12"]
        if topo_cnt == 0:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_empty_topo AS "
                f"SELECT * EXCLUDE (geometry), NULL::GEOMETRY('{self.metric_crs}') AS geometry FROM {topo_expr} WHERE 1=0"
            )
            topo_expr = "tmp_ov_empty_topo"
        if mag_cnt == 0:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_empty_mag AS "
                f"SELECT * EXCLUDE (geometry), NULL::GEOMETRY('{self.metric_crs}') AS geometry FROM {mag_expr} WHERE 1=0"
            )
            mag_expr = "tmp_ov_empty_mag"

        sql_01 = (_OV_ORIGINS_SQL_DIR / "01_ov_habitable_origins.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(sql_01, road_topo_expr=topo_expr, magnets_src_expr=mag_expr)
        )
        self.conn.execute("DROP TABLE IF EXISTS tmp_ov_r12_cells;")

        orig_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {out_tables['ov_origins_res11']}").fetchone() or (0,))[0])
        if orig_cnt == 0:
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}

        log_perf("58.1 Habitable Origins (7 Classes + H3 Res 10..6) & Res 12->11 Map", t0, _STAGE_ID, conn=self.conn)
        return {
            cid: int((self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone() or (0,))[0])
            for cid, tbl in out_tables.items()
        }
