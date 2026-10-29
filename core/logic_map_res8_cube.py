# core/logic_map_res8_cube.py
# VERSION ID: 29

import logging
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.mixin_cube_mappers import H3_AREA_KM2, CubeStageMapperMixin
from core.utils.utils_execution import log_perf
from core.utils.utils_stats import (
    ENTITY_STAGE_IDS,
    get_theme_dimensions,
    pad_dim_expressions,
    resolve_theme_dim_sql,
)

logger = logging.getLogger(__name__)

__all__ = ["H3_AREA_KM2", "Res8CubeMapProcessor"]


class Res8CubeMapProcessor(CubeStageMapperMixin, BaseProcessor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Map Phase: Sparse Multi-Resolution (H3 Res 8, 9, 10, 11) INT64 Cube Processor
    inheriting CubeStageMapperMixin and BaseProcessor.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _map_thematic_and_feature_store(
        self, run_dir: Path, resolution: int, theme_dims: Dict[str, List[str]], inputs_dict: Optional[Dict[str, Path]]
    ) -> None:
        h3_resolutions = [int(r) for r in self.config["global.h3_resolutions"]]
        all_schemas = list(theme_dims.keys())
        ent_dir = self._resolve_stage_dir(run_dir, "build_entity_store", inputs_dict)
        for schema_name, dims in theme_dims.items():
            ent_match = self._find_parquet(ent_dir, schema_name, all_schemas)
            ent_pq = ent_match.as_posix() if ent_match else None
            ent_cols = self.get_relation_columns(f"read_parquet('{ent_pq}')") if ent_pq else []
            for dag_id in ENTITY_STAGE_IDS:
                match_pq = self._find_parquet(self._resolve_stage_dir(run_dir, dag_id, inputs_dict), schema_name, all_schemas)
                if not match_pq:
                    continue
                pq_expr = f"read_parquet('{match_pq.as_posix()}')"
                cols = self.get_relation_columns(pq_expr)
                res_t = self.conn.execute(f"DESCRIBE SELECT misc FROM {pq_expr}").fetchone() if "misc" in cols else None
                struct_keys = set(get_top_level_struct_keys(str(res_t[1]))) if res_t else set()
                d_sql = ", ".join(pad_dim_expressions([resolve_theme_dim_sql(d, struct_keys, div_alias="div", root_cols=cols) for d in dims], 5))
                u_expr = "1 + len(COALESCE(siblings_ids, []::VARCHAR[]))" if "siblings_ids" in cols else "1"
                hn_col = "COALESCE(has_name, FALSE) AS has_name" if "has_name" in cols else "FALSE AS has_name"
                r9_own = (
                    "COALESCE(NULLIF(h3_cell, 0), h3_res9[1], 0)::BIGINT" if ("h3_cell" in cols and "h3_res9" in cols)
                    else ("COALESCE(h3_cell, 0)::BIGINT" if "h3_cell" in cols else ("COALESCE(h3_res9[1], 0)::BIGINT" if "h3_res9" in cols else "0::BIGINT"))
                )
                for r in h3_resolutions:
                    r_col = f"h3_res{r}"
                    if r_col in cols:
                        c_expr = f"COALESCE(NULLIF(h3_cell, 0), {r_col}[1], 0)::BIGINT" if (r == resolution and "h3_cell" in cols) else f"COALESCE({r_col}[1], 0)::BIGINT"
                        src_sql = f"(SELECT id, {c_expr} AS cell_r, {r9_own} AS cell_r9, {hn_col}, misc, {u_expr} AS u_cnt FROM {pq_expr})"
                    elif "h3_cell" in cols and r in (8, resolution):
                        src_sql = f"(SELECT id, {'h3_cell::BIGINT' if r == resolution else 'h3_parent_res8(h3_cell)'} AS cell_r, {r9_own} AS cell_r9, {hn_col}, misc, {u_expr} AS u_cnt FROM {pq_expr})"
                    elif ent_pq and r_col in ent_cols:
                        e_r9_sel = ", h3_res9" if ("h3_res9" in ent_cols and r_col != "h3_res9") else ""
                        e_r9_val = "COALESCE(e.h3_res9[1], 0)::BIGINT" if "h3_res9" in ent_cols else "0::BIGINT"
                        s_hn = "COALESCE(s.has_name, FALSE) AS has_name" if "has_name" in cols else "FALSE AS has_name"
                        src_sql = f"(SELECT s.id, COALESCE(e.{r_col}[1], 0)::BIGINT AS cell_r, {e_r9_val} AS cell_r9, {s_hn}, s.misc, 1 AS u_cnt FROM {pq_expr} s LEFT JOIN (SELECT id, {r_col}{e_r9_sel} FROM read_parquet('{ent_pq}')) e ON s.id = e.id)"
                    elif r == 8:
                        src_sql = f"(SELECT id, 0::BIGINT AS cell_r, {r9_own} AS cell_r9, {hn_col}, misc, {u_expr} AS u_cnt FROM {pq_expr})"
                    else:
                        continue
                    self.conn.execute(
                        f"INSERT INTO tmp_res8_cube SELECT {'src.cell_r' if r == 8 else 'h3_parent_res8(src.cell_r)'}, "
                        f"{r}::INTEGER, src.cell_r, '{schema_name}', '{dag_id}', 'multi_dim', {d_sql}, "
                        f"COUNT(*)::BIGINT, SUM(src.u_cnt)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] "
                        f"FROM {src_sql} src LEFT JOIN tmp_div_commune div ON src.cell_r9 = div.h3_cell GROUP BY 1, 2, 3, 7, 8, 9, 10, 11"
                    )
        fs_dir = self._resolve_stage_dir(run_dir, "build_feature_store", inputs_dict)
        for fs_pq in (sorted(fs_dir.glob("feature_store_res*.parquet")) if fs_dir.exists() else []):
            m_res = re.search(r"res(\d+)", fs_pq.stem)
            r_fs, fs_expr = (int(m_res.group(1)) if m_res else resolution), f"read_parquet('{fs_pq.as_posix()}')"
            fs_cols = self.get_relation_columns(fs_expr)
            p_e = "COALESCE(primary_cat, '<NULL>')" if "primary_cat" in fs_cols else "'<NULL>'"
            s_e = "COALESCE(secondary_cat, '<NULL>')" if "secondary_cat" in fs_cols else "'<NULL>'"
            self.conn.execute(
                f"WITH fs_dedup AS (SELECT h3_index, theme, type, {p_e} AS p_cat, {s_e} AS s_cat, "
                f"CASE WHEN row_number() OVER (PARTITION BY theme, type, {p_e}, {s_e}, entity_id ORDER BY h3_index) = 1 THEN 1 ELSE 0 END AS is_new_ent FROM {fs_expr}) "
                f"INSERT INTO tmp_res8_cube SELECT h3_parent_res8(h3_index), {r_fs}::INTEGER, h3_index::BIGINT, "
                f"'build_feature_store', 'build_feature_store', 'multi_dim', theme, type, p_cat, s_cat, '{r_fs}', "
                f"COUNT(*)::BIGINT, SUM(is_new_ent)::BIGINT, COUNT(DISTINCT h3_index)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] "
                f"FROM fs_dedup GROUP BY 1, 2, 3, 7, 8, 9, 10, 11"
            )

    def process_cube(
        self, run_dir: Path, output_table_name: str, resolution: Optional[int] = None, inputs_dict: Optional[Dict[str, Path]] = None
    ) -> None:
        active_res = int(resolution) if resolution is not None else int(self.config["global.active_h3_resolution"])
        t0 = time.time()
        self._init_cube_table(run_dir, inputs_dict)
        self._map_thematic_and_feature_store(run_dir, active_res, get_theme_dimensions(self.config), inputs_dict)
        self._map_origins_isochrones_metrics_topology(run_dir, active_res, inputs_dict)
        self._map_super_and_wide_context_stages(run_dir, active_res, inputs_dict)
        self.conn.execute(
            f"CREATE TABLE {output_table_name} AS SELECT * FROM tmp_res8_cube WHERE n_obs > 0 "
            f"ORDER BY macro_cell_res8, h3_res, h3_cell, report_id, stage_id, section_id, dim_1, dim_2, dim_3, dim_4, dim_5"
        )
        log_perf(f"1. Map Phase Multi-Resolution Sparse Cube (Res {active_res})", t0, f"map_res8_cube_res{active_res}", conn=self.conn)