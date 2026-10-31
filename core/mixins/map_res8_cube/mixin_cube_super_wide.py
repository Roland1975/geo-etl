# core/mixins/map_res8_cube/mixin_cube_super_wide.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import duckdb

from core.utils.utils_stats import (
    get_stage_cube_dimensions,
    pad_dim_expressions,
    resolve_context_res10_dim_sql,
    resolve_wide_res11_dim_sql,
)

_CUBE_SQL_DIR = Path("core/sql/map_res8_cube")


class CubeSuperWideMapperMixin:
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Maps Stage 15, 18, 51 & 52 into tmp_res8_cube[cite: 1]."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    get_relation_columns: Callable[..., List[str]]
    _resolve_stage_dir: Callable[..., Path]
    _find_parquet: Callable[..., Optional[Path]]

    def _map_super_and_wide_context_stages(
        self, run_dir: Path, resolution: int, inputs_dict: Optional[Dict[str, Path]]
    ) -> None:
        div_dir = self._resolve_stage_dir(run_dir, "build_division_store", inputs_dict)
        div_file = self._find_parquet(div_dir, "division_h3_res9_bridge")
        if div_file:
            div_tpl = Path("core/sql/map_res8_cube_stages.sql").read_text(encoding="utf-8")
            self.conn.execute(div_tpl.format(div_pq=div_file.as_posix()))

        s18_dir = self._resolve_stage_dir(run_dir, "build_super_entity_store", inputs_dict)
        s18_file = self._find_parquet(s18_dir, "super_entities_atomic")
        if s18_file:
            weights = self.config["build_super_entity_store.scoring_weights"]
            low_th = float(weights["anomaly_low_score_threshold"])
            p18 = (
                f"[STRUCT_PACK(r := {resolution}, c := h3_cell::BIGINT), "
                f"STRUCT_PACK(r := 8, c := h3_parent_res8(h3_cell))]"
                if resolution != 8 else "[STRUCT_PACK(r := 8, c := h3_cell::BIGINT)]"
            )
            for fname in ("01_super_multi_and_dist.sql", "02_super_topo_and_anomalies.sql"):
                s18_tpl = (_CUBE_SQL_DIR / fname).read_text(encoding="utf-8")
                self.conn.execute(
                    s18_tpl.format(
                        p18=p18, s18_pq=s18_file.as_posix(),
                        resolution=resolution, anomaly_low_score_threshold=low_th,
                    )
                )

        s51_dir = self._resolve_stage_dir(run_dir, "build_context_store_res10", inputs_dict)
        s51_file = self._find_parquet(s51_dir, "context_store_res10")
        if s51_file:
            d51 = get_stage_cube_dimensions(self.config, "build_context_store_res10")
            e51 = pad_dim_expressions([resolve_context_res10_dim_sql(d) for d in d51], 5)
            p51 = "[STRUCT_PACK(r := 10, c := h3_res10), STRUCT_PACK(r := 9, c := h3_res9), STRUCT_PACK(r := 8, c := h3_res8)]"
            self.conn.execute(
                f"WITH c10_un AS (SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT AS c8, unnest({p51}) AS rc, is_eligible_for_res11, "
                f"{e51[0]} AS d1, {e51[1]} AS d2, {e51[2]} AS d3, {e51[3]} AS d4, {e51[4]} AS d5 FROM read_parquet('{s51_file.as_posix()}')) "
                f"INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, COALESCE(rc.c, 0)::BIGINT, 'build_context_store_res10', 'build_context_store_res10', 'multi_dim', "
                f"d1, d2, d3, d4, d5, COUNT(*)::BIGINT, SUM(CASE WHEN is_eligible_for_res11 THEN 1 ELSE 0 END)::BIGINT, COUNT(*)::BIGINT, 0, 0, 0, []::BIGINT[] FROM c10_un GROUP BY 1, 2, 3, 7, 8, 9, 10, 11"
            )

        s52_dir = self._resolve_stage_dir(run_dir, "build_wide_feature_table_res11", inputs_dict)
        s52_file = self._find_parquet(s52_dir, "wide_feature_table_res11")
        if s52_file:
            s52_expr = f"read_parquet('{s52_file.as_posix()}')"
            cols_52 = self.get_relation_columns(s52_expr)
            d52 = get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")
            e52 = pad_dim_expressions([resolve_wide_res11_dim_sql(d, cols_52) for d in d52], 5)
            p52 = "[STRUCT_PACK(r := 11, c := h3_res11), STRUCT_PACK(r := 10, c := h3_res10), STRUCT_PACK(r := 9, c := h3_res9), STRUCT_PACK(r := 8, c := h3_res8)]"
            self.conn.execute(
                f"WITH c11_raw AS (SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT AS c8, unnest({p52}) AS rc, h3_res10, {e52[0]} AS d1, {e52[1]} AS d2, {e52[2]} AS d3, {e52[3]} AS d4, {e52[4]} AS d5 FROM {s52_expr}), "
                f"c11_un AS (SELECT c8, rc.r::INTEGER AS r, COALESCE(rc.c, 0)::BIGINT AS c, h3_res10, d1, d2, d3, d4, d5, CASE WHEN row_number() OVER (PARTITION BY rc.r, h3_res10, d1, d2, d3, d4, d5 ORDER BY rc.c) = 1 THEN 1 ELSE 0 END AS is_new_r10 FROM c11_raw) "
                f"INSERT INTO tmp_res8_cube SELECT c8, r, c, 'build_wide_feature_table_res11', 'build_wide_feature_table_res11', 'multi_dim', d1, d2, d3, d4, d5, COUNT(*)::BIGINT, SUM(is_new_r10)::BIGINT, COUNT(*)::BIGINT, 0, 0, 0, []::BIGINT[] FROM c11_un GROUP BY 1, 2, 3, 7, 8, 9, 10, 11"
            )