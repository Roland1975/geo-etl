# core/logic_map_res8_cube.py
# VERSION ID: 32

import logging
from pathlib import Path
import time
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.mixin_cube_mappers import H3_AREA_KM2, CubeStageMapperMixin
from core.mixins.mixin_cube_thematic import CubeThematicMapperMixin
from core.utils.utils_execution import log_perf
from core.utils.utils_stats import get_theme_dimensions

logger = logging.getLogger(__name__)

__all__ = ["H3_AREA_KM2", "Res8CubeMapProcessor"]


class Res8CubeMapProcessor(CubeThematicMapperMixin, CubeStageMapperMixin, BaseProcessor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Map Phase: Sparse Multi-Resolution (H3 Res 8, 9, 10, 11)
    INT64 Cube Processor inheriting CubeThematicMapperMixin and CubeStageMapperMixin.
    """
    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_cube(
        self,
        run_dir: Path,
        output_table_name: str,
        resolution: Optional[int] = None,
        inputs_dict: Optional[Dict[str, Path]] = None,
    ) -> None:
        active_res = (
            int(resolution)
            if resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        t0 = time.time()
        self._init_cube_table(run_dir, inputs_dict)
        self._map_thematic_and_feature_store(
            run_dir, active_res, get_theme_dimensions(self.config), inputs_dict
        )
        self._map_origins_isochrones_metrics_topology(run_dir, active_res, inputs_dict)
        self._map_super_and_wide_context_stages(run_dir, active_res, inputs_dict)
        self.conn.execute(
            f"CREATE TABLE {output_table_name} AS SELECT * FROM tmp_res8_cube WHERE n_obs > 0 "
            f"ORDER BY macro_cell_res8, h3_res, h3_cell, report_id, stage_id, section_id, "
            f"dim_1, dim_2, dim_3, dim_4, dim_5"
        )
        log_perf(
            f"1. Map Phase Multi-Resolution Sparse Cube (Res {active_res})",
            t0,
            f"map_res8_cube_res{active_res}",
            conn=self.conn,
        )