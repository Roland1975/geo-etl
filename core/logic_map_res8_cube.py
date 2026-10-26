# core/logic_map_res8_cube.py
# VERSION ID: 20

import re
import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.utils_execution import log_perf
from core.utils_stats import (
    ENTITY_STAGE_IDS,
    METRIC_COLUMN_DOMAINS,
    get_stage_cube_dimensions,
    get_theme_dimensions,
    pad_dim_expressions,
    resolve_context_res10_dim_sql,
    resolve_theme_dim_sql,
    resolve_wide_res11_dim_sql,
)
from steps.utils_audit_txt import get_top_level_struct_keys
from steps.utils_execution import get_stage_run_dir

logger = logging.getLogger(__name__)

H3_AREA_KM2 = {8: 0.7373276, 9: 0.1053325, 10: 0.0150475}


class Res8CubeMapProcessor(BaseProcessor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Map Phase: Sparse Multi-Resolution (H3 Res 8, 9, 10, 11) INT64 Cube Processor
    inheriting BaseProcessor.
    Aggregates non-zero combinations (dim_1..dim_5) per (macro_cell_res8, h3_res, h3_cell) across all active DAG stages.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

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
                d_sql = ", ".join(pad_dim_expressions([resolve_theme_dim_sql(d, struct_keys, div_alias="div") for d in dims], 5))
                u_expr = "1 + len(COALESCE(siblings_ids, []::VARCHAR[]))" if "siblings_ids" in cols else "1"
                r9_own = "COALESCE(NULLIF(h3_cell, 0), h3_res9[1], 0)::BIGINT" if ("h3_cell" in cols and "h3_res9" in cols) else ("COALESCE(h3_cell, 0)::BIGINT" if "h3_cell" in cols else ("COALESCE(h3_res9[1], 0)::BIGINT" if "h3_res9" in cols else "0::BIGINT"))
                for r in h3_resolutions:
                    r_col = f"h3_res{r}"
                    if r_col in cols:
                        c_expr = f"COALESCE(NULLIF(h3_cell, 0), {r_col}[1], 0)::BIGINT" if (r == resolution and "h3_cell" in cols) else f"COALESCE({r_col}[1], 0)::BIGINT"
                        src_sql = f"(SELECT id, {c_expr} AS cell_r, {r9_own} AS cell_r9, misc, {u_expr} AS u_cnt FROM {pq_expr})"
                    elif "h3_cell" in cols and r in (8, resolution):
                        src_sql = f"(SELECT id, {'h3_cell::BIGINT' if r == resolution else 'h3_parent_res8(h3_cell)'} AS cell_r, {r9_own} AS cell_r9, misc, {u_expr} AS u_cnt FROM {pq_expr})"
                    elif ent_pq and r_col in ent_cols:
                        e_r9_sel = ", h3_res9" if ("h3_res9" in ent_cols and r_col != "h3_res9") else ""
                        e_r9_val = "COALESCE(e.h3_res9[1], 0)::BIGINT" if "h3_res9" in ent_cols else "0::BIGINT"
                        src_sql = f"(SELECT s.id, COALESCE(e.{r_col}[1], 0)::BIGINT AS cell_r, {e_r9_val} AS cell_r9, s.misc, 1 AS u_cnt FROM {pq_expr} s LEFT JOIN (SELECT id, {r_col}{e_r9_sel} FROM read_parquet('{ent_pq}')) e ON s.id = e.id)"
                    elif r == 8:
                        src_sql = f"(SELECT id, 0::BIGINT AS cell_r, {r9_own} AS cell_r9, misc, {u_expr} AS u_cnt FROM {pq_expr})"
                    else:
                        continue
                    self.conn.execute(f"INSERT INTO tmp_res8_cube SELECT {'src.cell_r' if r == 8 else 'h3_parent_res8(src.cell_r)'}, {r}::INTEGER, src.cell_r, '{schema_name}', '{dag_id}', 'multi_dim', {d_sql}, COUNT(*)::BIGINT, SUM(src.u_cnt)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM {src_sql} src LEFT JOIN tmp_div_commune div ON src.cell_r9 = div.h3_cell GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")
        fs_dir = self._resolve_stage_dir(run_dir, "build_feature_store", inputs_dict)
        for fs_pq in (sorted(fs_dir.glob("feature_store_res*.parquet")) if fs_dir.exists() else []):
            m_res = re.search(r"res(\d+)", fs_pq.stem)
            r_fs, fs_expr = (int(m_res.group(1)) if m_res else resolution), f"read_parquet('{fs_pq.as_posix()}')"
            fs_cols = self.get_relation_columns(fs_expr)
            p_e, s_e = ("COALESCE(primary_cat, '<NULL>')" if "primary_cat" in fs_cols else "'<NULL>'"), ("COALESCE(secondary_cat, '<NULL>')" if "secondary_cat" in fs_cols else "'<NULL>'")
            self.conn.execute(f"INSERT INTO tmp_res8_cube SELECT h3_parent_res8(h3_index), {r_fs}::INTEGER, h3_index::BIGINT, 'build_feature_store', 'build_feature_store', 'multi_dim', theme, type, {p_e}, {s_e}, '{r_fs}', COUNT(*)::BIGINT, COUNT(DISTINCT entity_id)::BIGINT, COUNT(DISTINCT h3_index)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM {fs_expr} GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")
            
    def _map_origins_isochrones_metrics_topology(self, run_dir: Path, resolution: int, inputs_dict: Optional[Dict[str, Path]]) -> None:
        orig_dir = self._resolve_stage_dir(run_dir, "build_isochrone_origins", inputs_dict)
        for orig_pq in (sorted(orig_dir.glob("routing_origins_res*.parquet")) if orig_dir.exists() else []):
            m_res = re.search(r"res(\d+)", orig_pq.stem)
            r_orig = int(m_res.group(1)) if m_res else resolution
            self.conn.execute(f"INSERT INTO tmp_res8_cube SELECT h3_parent_res8(origin_h3_cell), {r_orig}::INTEGER, origin_h3_cell::BIGINT, 'build_isochrone_origins', 'build_isochrone_origins', 'multi_dim', 'res{r_orig}', CASE WHEN infra LIKE 'route_%' OR infra LIKE 'transit_%' THEN 'transit' ELSE 'road' END, infra, '', '', COUNT(*)::BIGINT, COUNT(DISTINCT origin_h3_cell)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM (SELECT origin_h3_cell, unnest(infra_types) AS infra FROM read_parquet('{orig_pq.as_posix()}')) GROUP BY 1, 2, 3, 7, 8, 9")
        res_pairs = f"[STRUCT_PACK(r := {resolution}, c := origin_h3_cell::BIGINT), STRUCT_PACK(r := 8, c := h3_parent_res8(origin_h3_cell))]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := origin_h3_cell::BIGINT)]"
        cell_area = H3_AREA_KM2[resolution] if resolution in H3_AREA_KM2 else 0.1053325
        poly_dir = self._resolve_stage_dir(run_dir, "polyfill_isochrones", inputs_dict)
        poly_files = sorted(poly_dir.glob("isochrones_*.parquet")) if poly_dir.exists() else []
        if poly_files:
            u_poly = ", ".join(f"'{p.as_posix()}'" for p in poly_files)
            self.conn.execute(f"WITH poly_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({res_pairs}) AS rc, costing, contour, COUNT(*)::BIGINT AS cnt FROM read_parquet([{u_poly}]) GROUP BY origin_h3_cell, costing, contour) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'polyfill_isochrones', 'polyfill_isochrones', 'multi_dim', costing, CAST(contour AS VARCHAR), 'false', '', '', COUNT(*)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt) FROM poly_orig GROUP BY 1, 2, 3, 7, 8")
        raw_dir = self._resolve_stage_dir(run_dir, "build_isochrones", inputs_dict)
        raw_files = sorted(raw_dir.glob("isochrones_*.parquet")) if raw_dir.exists() else []
        if raw_files:
            u_raw = ", ".join(f"'{p.as_posix()}'" for p in raw_files)
            self.conn.execute(f"WITH raw_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({res_pairs}) AS rc, costing, contour, CAST(is_island AS VARCHAR) AS isl, CAST(ROUND((ST_Area(geom_valhalla) / 1e6) / {cell_area}) AS BIGINT) AS cnt FROM read_parquet([{u_raw}])) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'build_isochrones', 'build_isochrones', 'multi_dim', costing, CAST(contour AS VARCHAR), isl, '', '', COUNT(*)::BIGINT, SUM(CASE WHEN isl = 'true' THEN 1 ELSE 0 END)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt) FROM raw_orig GROUP BY 1, 2, 3, 7, 8, 9")
        smooth_dir = self._resolve_stage_dir(run_dir, "smooth_isochrones", inputs_dict)
        smooth_files = sorted(smooth_dir.glob("isochrones_*.parquet")) if smooth_dir.exists() else []
        if smooth_files:
            u_smooth = ", ".join(f"'{p.as_posix()}'" for p in smooth_files)
            self.conn.execute(f"WITH smooth_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({res_pairs}) AS rc, costing, contour, CAST(ROUND((ST_Area(geom_h3_hull) / 1e6) / {cell_area}) AS BIGINT) AS cnt FROM read_parquet([{u_smooth}])) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'smooth_isochrones', 'smooth_isochrones', 'multi_dim', costing, CAST(contour AS VARCHAR), 'false', '', '', COUNT(*)::BIGINT, COUNT(*)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt) FROM smooth_orig GROUP BY 1, 2, 3, 7, 8")
        asm_dir = self._resolve_stage_dir(run_dir, "assemble_metrics", inputs_dict)
        asm_files = sorted(asm_dir.glob("metrics_*.parquet")) if asm_dir.exists() else []
        if asm_files:
            u_asm = f"read_parquet([{', '.join(repr(p.as_posix()) for p in asm_files)}])"
            asm_cols = set(self.get_relation_columns(u_asm))
            for col_name, domain, cat_label in METRIC_COLUMN_DOMAINS:
                if col_name in asm_cols:
                    self.conn.execute(f"WITH m_un AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({res_pairs}) AS rc, costing, contour, {col_name}::BIGINT AS val FROM {u_asm}) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'assemble_metrics', 'assemble_metrics', 'multi_dim', costing, CAST(contour AS VARCHAR), '{domain}', '{cat_label}', '', COUNT(*)::BIGINT, SUM(CASE WHEN val > 0 THEN 1 ELSE 0 END)::BIGINT, SUM(val), SUM(val * val), MIN(val), MAX(val), list(val) FROM m_un GROUP BY 1, 2, 3, 7, 8")
        topo_dir, flt_dir = self._resolve_stage_dir(run_dir, "topology_face_to_face", inputs_dict), self._resolve_stage_dir(run_dir, "filter_entity_store", inputs_dict)
        store_file, bld_file = self._find_parquet(topo_dir, "face_to_face_store"), self._find_parquet(flt_dir, "buildings_building")
        if store_file and bld_file:
            store_pq, bld_expr = store_file.as_posix(), f"read_parquet('{bld_file.as_posix()}')"
            b_cols = self.get_relation_columns(bld_expr)
            b_id_col = self.resolve_entity_id_expr(bld_expr, cols=b_cols)
            c9_expr = "COALESCE(FIRST(NULLIF(h3_cell, 0)), FIRST(h3_res9[1]), 0)::BIGINT" if ("h3_cell" in b_cols and "h3_res9" in b_cols) else ("COALESCE(FIRST(h3_res9[1]), 0)::BIGINT" if "h3_res9" in b_cols else "COALESCE(FIRST(h3_res8[1]), 0)::BIGINT")
            b_pairs = f"[STRUCT_PACK(r := {resolution}, c := c9), STRUCT_PACK(r := 8, c := c8)]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := c8)]"
            self.conn.execute(f"WITH bld_entities AS (SELECT {b_id_col} AS building_id, COALESCE(FIRST(h3_res8[1]), 0)::BIGINT AS c8, {c9_expr} AS c9, COALESCE(CAST(FIRST(misc.subtype) AS VARCHAR), '<NULL>') AS subtype, COALESCE(CAST(FIRST(misc.class) AS VARCHAR), '<NULL>') AS bld_class FROM {bld_expr} GROUP BY 1), topo_norm AS (SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id, facing_segments FROM read_parquet('{store_pq}') WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0), joined_topo AS (SELECT b.c8, unnest({b_pairs}) AS rc, b.subtype, b.bld_class, s.facing_segments FROM bld_entities b LEFT JOIN topo_norm s ON b.building_id = s.building_id) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'topology_face_to_face', 'topology_face_to_face', 'multi_dim', subtype, bld_class, COALESCE((SELECT seg.class FROM unnest(facing_segments) AS t(seg) ORDER BY seg.distance_pass ASC, seg.class ASC LIMIT 1), 'ISOLATED'), COALESCE(CAST((SELECT MIN(seg.distance_pass) FROM unnest(facing_segments) AS t(seg)) AS VARCHAR), 'NONE'), CAST(COALESCE(len(facing_segments), 0) AS VARCHAR), COUNT(*)::BIGINT, SUM(CASE WHEN facing_segments IS NOT NULL AND len(facing_segments) > 0 THEN 1 ELSE 0 END)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM joined_topo GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")

    def _map_wide_context_stages(self, run_dir: Path, inputs_dict: Optional[Dict[str, Path]]) -> None:
        div_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_division_store", inputs_dict), "division_h3_res9_bridge")
        if div_file:
            p_div = "[STRUCT_PACK(r := 9, c := h3_cell), STRUCT_PACK(r := 8, c := parent_h3_cell)]"
            self.conn.execute(
                f"WITH div_raw AS (SELECT COALESCE(parent_h3_cell, h3_parent_res8(h3_cell))::BIGINT AS c8, unnest({p_div}) AS rc, division_id, CAST(hierarchy_level AS VARCHAR) AS d1, COALESCE(subtype, '<NULL>') AS d2, COALESCE(NULLIF(name_fr, ''), NULLIF(name_nl, ''), NULLIF(name, ''), '<NULL>') AS d3 FROM read_parquet('{div_file.as_posix()}')), "
                f"div_un AS (SELECT FIRST(c8) AS c8, rc.r::INTEGER AS r, COALESCE(rc.c, 0)::BIGINT AS c, division_id, FIRST(d1) AS d1, FIRST(d2) AS d2, FIRST(d3) AS d3, CASE WHEN row_number() OVER (PARTITION BY rc.r, division_id ORDER BY rc.c) = 1 THEN 1 ELSE 0 END AS is_new_div FROM div_raw GROUP BY rc.r, rc.c, division_id) "
                f"INSERT INTO tmp_res8_cube SELECT c8, r, c, 'build_division_store', 'build_division_store', 'multi_dim', d1, d2, d3, '', '', COUNT(*)::BIGINT, SUM(is_new_div)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM div_un GROUP BY 1, 2, 3, 7, 8, 9"
            )
        s51_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_context_store_res10", inputs_dict), "context_store_res10")
        if s51_file:
            e51 = pad_dim_expressions([resolve_context_res10_dim_sql(d) for d in get_stage_cube_dimensions(self.config, "build_context_store_res10")], 5)
            p51 = "[STRUCT_PACK(r := 10, c := h3_res10), STRUCT_PACK(r := 9, c := h3_res9), STRUCT_PACK(r := 8, c := h3_res8)]"
            self.conn.execute(f"WITH c10_un AS (SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT AS c8, unnest({p51}) AS rc, is_eligible_for_res11, {e51[0]} AS d1, {e51[1]} AS d2, {e51[2]} AS d3, {e51[3]} AS d4, {e51[4]} AS d5 FROM read_parquet('{s51_file.as_posix()}')) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, COALESCE(rc.c, 0)::BIGINT, 'build_context_store_res10', 'build_context_store_res10', 'multi_dim', d1, d2, d3, d4, d5, COUNT(*)::BIGINT, SUM(CASE WHEN is_eligible_for_res11 THEN 1 ELSE 0 END)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM c10_un GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")
        s52_file = self._find_parquet(self._resolve_stage_dir(run_dir, "build_wide_feature_table_res11", inputs_dict), "wide_feature_table_res11")
        if s52_file:
            s52_expr = f"read_parquet('{s52_file.as_posix()}')"
            c52 = self.get_relation_columns(s52_expr)
            e52 = pad_dim_expressions([resolve_wide_res11_dim_sql(d, c52) for d in get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")], 5)
            p52 = "[STRUCT_PACK(r := 11, c := h3_res11), STRUCT_PACK(r := 10, c := h3_res10), STRUCT_PACK(r := 9, c := h3_res9), STRUCT_PACK(r := 8, c := h3_res8)]"
            self.conn.execute(f"WITH c11_un AS (SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT AS c8, unnest({p52}) AS rc, h3_res10, {e52[0]} AS d1, {e52[1]} AS d2, {e52[2]} AS d3, {e52[3]} AS d4, {e52[4]} AS d5 FROM {s52_expr}) INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, COALESCE(rc.c, 0)::BIGINT, 'build_wide_feature_table_res11', 'build_wide_feature_table_res11', 'multi_dim', d1, d2, d3, d4, d5, COUNT(*)::BIGINT, COUNT(DISTINCT h3_res10)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[] FROM c11_un GROUP BY 1, 2, 3, 7, 8, 9, 10, 11")
            
    def process_cube(
        self, run_dir: Path, output_table_name: str, resolution: Optional[int] = None, inputs_dict: Optional[Dict[str, Path]] = None
    ) -> None:
        active_res = int(resolution) if resolution is not None else int(self.config["global.active_h3_resolution"])
        t0 = time.time()
        self._init_cube_table(run_dir, inputs_dict)
        self._map_thematic_and_feature_store(run_dir, active_res, get_theme_dimensions(self.config), inputs_dict)
        self._map_origins_isochrones_metrics_topology(run_dir, active_res, inputs_dict)
        self._map_wide_context_stages(run_dir, inputs_dict)
        self.conn.execute(
            f"CREATE TABLE {output_table_name} AS SELECT * FROM tmp_res8_cube WHERE n_obs > 0 "
            f"ORDER BY macro_cell_res8, h3_res, h3_cell, report_id, stage_id, section_id, dim_1, dim_2, dim_3, dim_4, dim_5"
        )
        log_perf(f"1. Map Phase Multi-Resolution Sparse Cube (Res {active_res})", t0, f"map_res8_cube_res{active_res}", conn=self.conn)