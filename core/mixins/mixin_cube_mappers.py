# core/mixins/mixin_cube_mappers.py
# VERSION ID: 02

from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from core.mixins.mixin_introspection import SchemaIntrospectionMixin
from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_stats import (
    METRIC_COLUMN_DOMAINS,
    get_stage_cube_dimensions,
    pad_dim_expressions,
    resolve_context_res10_dim_sql,
    resolve_wide_res11_dim_sql,
)

H3_AREA_KM2 = {8: 0.7373276, 9: 0.1053325, 10: 0.0150475}


class CubeStageMapperMixin(SchemaIntrospectionMixin):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Analytical stage mappers mixin for Res8CubeMapProcessor.
    """
    config: Dict[str, Any]

    def _resolve_stage_dir(self, run_dir: Path, dag_id: str, inputs_dict: Optional[Dict[str, Path]] = None) -> Path:
        if inputs_dict and dag_id in inputs_dict and inputs_dict[dag_id].exists():
            return inputs_dict[dag_id]
        cand_stage = get_stage_run_dir(self.config, run_dir, dag_id)
        return cand_stage if cand_stage.exists() else (run_dir / dag_id)

    @staticmethod
    def _find_parquet(stage_dir: Path, stem: str, all_schemas: Optional[List[str]] = None) -> Optional[Path]:
        if not stage_dir.exists():
            return None
        exact = stage_dir / f"{stem}.parquet"
        if exact.exists():
            return exact
        longer = [s for s in (all_schemas or []) if s != stem and s.startswith(f"{stem}_")]
        matches = [
            c for c in sorted(stage_dir.glob(f"{stem}_*.parquet"))
            if not any(c.stem.startswith(f"{lg}_") for lg in longer)
        ]
        return matches[0] if matches else None

    def _init_cube_table(self, run_dir: Path, inputs_dict: Optional[Dict[str, Path]] = None) -> None:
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
        div_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_division_store", inputs_dict), "division_h3_res9_bridge")
        if div_file:
            self.conn.execute(
                f"INSERT INTO tmp_div_commune SELECT DISTINCT h3_cell::BIGINT, "
                f"COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), NULLIF(TRIM(name), ''), '<NULL>')::VARCHAR "
                f"FROM read_parquet('{div_file.as_posix()}') WHERE hierarchy_level = {div_lvl} AND h3_cell IS NOT NULL AND h3_cell > 0"
            )

    def _map_origins_isochrones_metrics_topology(self, run_dir: Path, resolution: int, inputs_dict: Optional[Dict[str, Path]]) -> None:
        orig_dir = self._resolve_stage_dir(run_dir, "build_isochrone_origins", inputs_dict)
        for orig_pq in (sorted(orig_dir.glob("routing_origins_res*.parquet")) if orig_dir.exists() else []):
            m_res = re.search(r"res(\d+)", orig_pq.stem)
            r_orig = int(m_res.group(1)) if m_res else resolution
            self.conn.execute(f"INSERT INTO tmp_res8_cube SELECT h3_parent_res8(origin_h3_cell), {r_orig}::INTEGER, origin_h3_cell::BIGINT, 'build_isochrone_origins', 'build_isochrone_origins', 'multi_dim', 'res{r_orig}', CASE WHEN infra LIKE 'route_%' OR infra LIKE 'transit_%' THEN 'transit' ELSE 'road' END, infra, '', '', COUNT(*)::BIGINT, COUNT(DISTINCT origin_h3_cell)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM (SELECT origin_h3_cell, unnest(infra_types) AS infra FROM read_parquet('{orig_pq.as_posix()}')) GROUP BY 1, 2, 3, 7, 8, 9")
        res_pairs = f"[STRUCT_PACK(r := {resolution}, c := origin_h3_cell::BIGINT), STRUCT_PACK(r := 8, c := h3_parent_res8(origin_h3_cell))]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := origin_h3_cell::BIGINT)]"
        cell_area = H3_AREA_KM2[resolution] if resolution in H3_AREA_KM2 else 0.1053325
        for stg, cnt_sql, isl_sql, act_sql, grp_tail in [
            ("polyfill_isochrones", "COUNT(*)::BIGINT", "'false'", "SUM(cnt)::BIGINT", "GROUP BY origin_h3_cell, costing, contour"),
            ("build_isochrones", f"CAST(ROUND((ST_Area(geom_valhalla) / 1e6) / {cell_area}) AS BIGINT)", "CAST(is_island AS VARCHAR)", "SUM(CASE WHEN isl = 'true' THEN 1 ELSE 0 END)::BIGINT", ""),
            ("smooth_isochrones", f"CAST(ROUND((ST_Area(geom_h3_hull) / 1e6) / {cell_area}) AS BIGINT)", "'false'", "COUNT(*)::BIGINT", ""),
        ]:
            s_dir = self._resolve_stage_dir(run_dir, stg, inputs_dict)
            s_files = sorted(s_dir.glob("isochrones_*.parquet")) if s_dir.exists() else []
            if s_files:
                u_f = ", ".join(f"'{p.as_posix()}'" for p in s_files)
                self.conn.execute(f"WITH iso_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({res_pairs}) AS rc, costing, contour, {isl_sql} AS isl, {cnt_sql} AS cnt FROM read_parquet([{u_f}]) {grp_tail}) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, '{stg}', '{stg}', 'multi_dim', costing, CAST(contour AS VARCHAR), isl, '', '', COUNT(*)::BIGINT, {act_sql}, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt) FROM iso_orig GROUP BY 1, 2, 3, 7, 8, 9")
        cm_dir = self._resolve_stage_dir(run_dir, "compute_metrics", inputs_dict)
        cm_files = sorted(cm_dir.glob("metrics_*.parquet")) if cm_dir.exists() else []
        if cm_files:
            u_cm = f"read_parquet([{', '.join(repr(p.as_posix()) for p in cm_files)}])"
            cm_cols = set(self.get_relation_columns(u_cm))
            for col_name, domain, cat_label in METRIC_COLUMN_DOMAINS:
                if col_name in cm_cols:
                    self.conn.execute(f"WITH m_un AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({res_pairs}) AS rc, costing, contour, {col_name}::BIGINT AS val FROM {u_cm}) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'compute_metrics', 'compute_metrics', 'multi_dim', costing, CAST(contour AS VARCHAR), '{domain}', '{cat_label}', '', COUNT(*)::BIGINT, SUM(CASE WHEN val > 0 THEN 1 ELSE 0 END)::BIGINT, SUM(val), SUM(val * val), MIN(val), MAX(val), list(val) FROM m_un GROUP BY 1, 2, 3, 7, 8")
        topo_dir, flt_dir = self._resolve_stage_dir(run_dir, "topology_face_to_face", inputs_dict), self._resolve_stage_dir(run_dir, "filter_entity_store", inputs_dict)
        store_file, bld_file = self._find_parquet(topo_dir, "face_to_face_store"), self._find_parquet(flt_dir, "buildings_building")
        if store_file and bld_file:
            bld_expr = f"read_parquet('{bld_file.as_posix()}')"
            b_cols = self.get_relation_columns(bld_expr)
            c9_expr = "COALESCE(FIRST(NULLIF(h3_cell, 0)), FIRST(h3_res9[1]), 0)::BIGINT" if ("h3_cell" in b_cols and "h3_res9" in b_cols) else ("COALESCE(FIRST(h3_res9[1]), 0)::BIGINT" if "h3_res9" in b_cols else "COALESCE(FIRST(h3_res8[1]), 0)::BIGINT")
            b_pairs = f"[STRUCT_PACK(r := {resolution}, c := c9), STRUCT_PACK(r := 8, c := c8)]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := c8)]"
            topo_sql = Path("core/sql/map_res8_cube_topology.sql").read_text(encoding="utf-8").format(
                b_id_col=self.resolve_entity_id_expr(bld_expr, cols=b_cols), c9_expr=c9_expr,
                bld_expr=bld_expr, store_pq=store_file.as_posix(), b_pairs=b_pairs
            )
            self.conn.execute(topo_sql)

    def _map_super_and_wide_context_stages(self, run_dir: Path, resolution: int, inputs_dict: Optional[Dict[str, Path]]) -> None:
        div_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_division_store", inputs_dict), "division_h3_res9_bridge")
        if div_file:
            p_div = "[STRUCT_PACK(r := 9, c := h3_cell), STRUCT_PACK(r := 8, c := parent_h3_cell)]"
            self.conn.execute(f"WITH div_raw AS (SELECT COALESCE(parent_h3_cell, h3_parent_res8(h3_cell))::BIGINT AS c8, unnest({p_div}) AS rc, division_id, CAST(hierarchy_level AS VARCHAR) AS d1, COALESCE(subtype, '<NULL>') AS d2, COALESCE(NULLIF(name_fr, ''), NULLIF(name_nl, ''), NULLIF(name, ''), '<NULL>') AS d3 FROM read_parquet('{div_file.as_posix()}')), div_un AS (SELECT FIRST(c8) AS c8, rc.r::INTEGER AS r, COALESCE(rc.c, 0)::BIGINT AS c, division_id, FIRST(d1) AS d1, FIRST(d2) AS d2, FIRST(d3) AS d3, CASE WHEN row_number() OVER (PARTITION BY rc.r, division_id ORDER BY rc.c) = 1 THEN 1 ELSE 0 END AS is_new_div FROM div_raw GROUP BY rc.r, rc.c, division_id) INSERT INTO tmp_res8_cube SELECT c8, r, c, 'build_division_store', 'build_division_store', 'multi_dim', d1, d2, d3, '', '', COUNT(*)::BIGINT, SUM(is_new_div)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM div_un GROUP BY 1, 2, 3, 7, 8, 9")
        s18_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_super_entity_store", inputs_dict), "super_entities_atomic")
        if s18_file:
            low_score_th = float(self.config["build_super_entity_store.scoring_weights"]["anomaly_low_score_threshold"])
            p18 = f"[STRUCT_PACK(r := {resolution}, c := h3_cell::BIGINT), STRUCT_PACK(r := 8, c := h3_parent_res8(h3_cell))]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := h3_cell::BIGINT)]"
            self.conn.execute(Path("core/sql/map_res8_cube_super_entity.sql").read_text(encoding="utf-8").format(p18=p18, s18_pq=s18_file.as_posix(), resolution=resolution, anomaly_low_score_threshold=low_score_th))
        s51_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_context_store_res10", inputs_dict), "context_store_res10")
        if s51_file:
            e51 = pad_dim_expressions([resolve_context_res10_dim_sql(d) for d in get_stage_cube_dimensions(self.config, "build_context_store_res10")], 5)
            p51 = "[STRUCT_PACK(r := 10, c := h3_res10), STRUCT_PACK(r := 9, c := h3_res9), STRUCT_PACK(r := 8, c := h3_res8)]"
            self.conn.execute(f"WITH c10_un AS (SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT AS c8, unnest({p51}) AS rc, is_eligible_for_res11, {e51[0]} AS d1, {e51[1]} AS d2, {e51[2]} AS d3, {e51[3]} AS d4, {e51[4]} AS d5 FROM read_parquet('{s51_file.as_posix()}')) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, COALESCE(rc.c, 0)::BIGINT, 'build_context_store_res10', 'build_context_store_res10', 'multi_dim', d1, d2, d3, d4, d5, COUNT(*)::BIGINT, SUM(CASE WHEN is_eligible_for_res11 THEN 1 ELSE 0 END)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM c10_un GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")
        s52_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_wide_feature_table_res11", inputs_dict), "wide_feature_table_res11")
        if s52_file:
            s52_expr = f"read_parquet('{s52_file.as_posix()}')"
            e52 = pad_dim_expressions([resolve_wide_res11_dim_sql(d, self.get_relation_columns(s52_expr)) for d in get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")], 5)
            p52 = "[STRUCT_PACK(r := 11, c := h3_res11), STRUCT_PACK(r := 10, c := h3_res10), STRUCT_PACK(r := 9, c := h3_res9), STRUCT_PACK(r := 8, c := h3_res8)]"
            self.conn.execute(f"WITH c11_raw AS (SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT AS c8, unnest({p52}) AS rc, h3_res10, {e52[0]} AS d1, {e52[1]} AS d2, {e52[2]} AS d3, {e52[3]} AS d4, {e52[4]} AS d5 FROM {s52_expr}), c11_un AS (SELECT c8, rc.r::INTEGER AS r, COALESCE(rc.c, 0)::BIGINT AS c, h3_res10, d1, d2, d3, d4, d5, CASE WHEN row_number() OVER (PARTITION BY rc.r, h3_res10, d1, d2, d3, d4, d5 ORDER BY rc.c) = 1 THEN 1 ELSE 0 END AS is_new_r10 FROM c11_raw) INSERT INTO tmp_res8_cube SELECT c8, r, c, 'build_wide_feature_table_res11', 'build_wide_feature_table_res11', 'multi_dim', d1, d2, d3, d4, d5, COUNT(*)::BIGINT, SUM(is_new_r10)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM c11_un GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")