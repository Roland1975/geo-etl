# core/logic_map_res8_cube.py
# VERSION ID: 04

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
    resolve_wide_res11_dim_sql,
)

logger = logging.getLogger(__name__)

H3_AREA_KM2 = {8: 0.7373276, 9: 0.1053325, 10: 0.0150475}


class Res8CubeMapProcessor(BaseProcessor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Map Phase: Sparse Multi-Factor INT64 H3 Res 8 Cube Processor
    inheriting BaseProcessor.
    Aggregates non-zero combinations (dim_1..dim_5) per macro_cell_res8 across all active DAG stages (00 to 52).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    @staticmethod
    def _resolve_stage_dir(
        run_dir: Path,
        dag_id: str,
        prefixed_label: str,
        inputs_dict: Optional[Dict[str, Path]] = None
    ) -> Path:
        if inputs_dict and dag_id in inputs_dict and inputs_dict[dag_id].exists():
            return inputs_dict[dag_id]
        cand_prefixed = run_dir / prefixed_label
        if cand_prefixed.exists():
            return cand_prefixed
        return run_dir / dag_id

    def _init_cube_table(self) -> None:
        self.conn.execute("""
            CREATE OR REPLACE MACRO h3_parent_res8(h) AS (
                CASE WHEN h IS NULL OR h <= 0 THEN 0::BIGINT
                     ELSE ((h & (-67553994410557441::BIGINT)) | 36028797018963968::BIGINT | 2097151::BIGINT) END
            );
            CREATE OR REPLACE TEMP TABLE tmp_res8_cube (
                macro_cell_res8 BIGINT, report_id VARCHAR, stage_id VARCHAR, section_id VARCHAR,
                dim_1 VARCHAR, dim_2 VARCHAR, dim_3 VARCHAR, dim_4 VARCHAR, dim_5 VARCHAR,
                n_obs BIGINT, n_active BIGINT, sum_val BIGINT, sum_sq_val BIGINT,
                min_val BIGINT, max_val BIGINT, val_list BIGINT[]
            );
        """)

    def _map_thematic_and_feature_store(
        self,
        run_dir: Path,
        resolution: int,
        theme_dims: Dict[str, List[str]],
        inputs_dict: Optional[Dict[str, Path]]
    ) -> None:
        ent_dir = self._resolve_stage_dir(run_dir, "build_entity_store", "10_build_entity_store", inputs_dict)
        for schema_name, dims in theme_dims.items():
            ent_matches = sorted(ent_dir.glob(f"{schema_name}_*.parquet")) if ent_dir.exists() else []
            ent_pq = ent_matches[0].as_posix() if ent_matches else None
            dim_sqls = pad_dim_expressions([f"COALESCE(CAST({d} AS VARCHAR), '<NULL>')" for d in dims], 5)

            for dag_id, stage_label in ENTITY_STAGE_IDS:
                s_dir = self._resolve_stage_dir(run_dir, dag_id, stage_label, inputs_dict)
                matches = sorted(s_dir.glob(f"{schema_name}_*.parquet")) if s_dir.exists() else []
                if not matches:
                    continue
                pq = matches[0].as_posix()
                cols = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq}')").fetchall()]
                unpacked_expr = "1 + len(COALESCE(siblings_ids, []::VARCHAR[]))" if "siblings_ids" in cols else "1"

                if "h3_cell" in cols:
                    src_sql = f"(SELECT id, h3_parent_res8(h3_cell) AS cell8, misc, {unpacked_expr} AS u_cnt FROM read_parquet('{pq}'))"
                elif "h3_res8" in cols:
                    src_sql = f"(SELECT id, COALESCE(h3_res8[1], 0)::BIGINT AS cell8, misc, {unpacked_expr} AS u_cnt FROM read_parquet('{pq}'))"
                elif ent_pq:
                    src_sql = f"(SELECT s.id, COALESCE(e.h3_res8[1], 0)::BIGINT AS cell8, s.misc, 1 AS u_cnt FROM read_parquet('{pq}') s LEFT JOIN (SELECT id, h3_res8 FROM read_parquet('{ent_pq}')) e ON s.id = e.id)"
                else:
                    src_sql = f"(SELECT id, 0::BIGINT AS cell8, misc, 1 AS u_cnt FROM read_parquet('{pq}'))"

                self.conn.execute(f"""
                    INSERT INTO tmp_res8_cube
                    SELECT cell8 AS macro_cell_res8, '{schema_name}', '{stage_label}', 'multi_dim',
                           {dim_sqls[0]}, {dim_sqls[1]}, {dim_sqls[2]}, {dim_sqls[3]}, {dim_sqls[4]},
                           COUNT(*)::BIGINT, SUM(u_cnt)::BIGINT, COUNT(*)::BIGINT,
                           0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
                    FROM {src_sql} GROUP BY 1, 5, 6, 7, 8, 9
                """)

        fs_dir = self._resolve_stage_dir(run_dir, "build_feature_store", "20_build_feature_store", inputs_dict)
        fs_files = sorted(fs_dir.glob(f"feature_store_res{resolution}_*.parquet")) if fs_dir.exists() else []
        if fs_files:
            fs_pq = fs_files[0].as_posix()
            fs_cols = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{fs_pq}')").fetchall()]
            p_expr = "COALESCE(primary_cat, '<NULL>')" if "primary_cat" in fs_cols else "'<NULL>'"
            s_expr = "COALESCE(secondary_cat, '<NULL>')" if "secondary_cat" in fs_cols else "'<NULL>'"

            self.conn.execute(f"""
                INSERT INTO tmp_res8_cube
                SELECT h3_parent_res8(h3_index), 'stage_20', '20_build_feature_store', 'multi_dim',
                       theme, type, {p_expr}, {s_expr}, '{resolution}',
                       COUNT(*)::BIGINT, COUNT(DISTINCT entity_id)::BIGINT, COUNT(DISTINCT h3_index)::BIGINT,
                       0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
                FROM read_parquet('{fs_pq}') GROUP BY 1, 5, 6, 7, 8, 9
            """)

    def _map_origins_isochrones_metrics_topology(self, run_dir: Path, resolution: int, inputs_dict: Optional[Dict[str, Path]]) -> None:
        orig_dir = self._resolve_stage_dir(run_dir, "build_isochrone_origins", "30_build_isochrone_origins", inputs_dict)
        for orig_pq in (sorted(orig_dir.glob("routing_origins_res*.parquet")) if orig_dir.exists() else []):
            res_tag = orig_pq.stem.split("_")[2] if "res" in orig_pq.stem else f"res{resolution}"
            self.conn.execute(f"""
                INSERT INTO tmp_res8_cube
                SELECT h3_parent_res8(origin_h3_cell), 'stage_30', '30_build_isochrone_origins', 'multi_dim',
                       '{res_tag}', CASE WHEN infra LIKE 'route_%' OR infra LIKE 'transit_%' THEN 'transit' ELSE 'road' END,
                       infra, '', '', COUNT(*)::BIGINT, COUNT(DISTINCT origin_h3_cell)::BIGINT,
                       0::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
                FROM (SELECT origin_h3_cell, unnest(infra_types) AS infra FROM read_parquet('{orig_pq.as_posix()}')) GROUP BY 1, 5, 6, 7
            """)

        poly_dir = self._resolve_stage_dir(run_dir, "polyfill_isochrones", "32_polyfill_isochrones", inputs_dict)
        poly_files = sorted(poly_dir.glob("isochrones_*.parquet")) if poly_dir.exists() else []
        if poly_files:
            u_poly = ", ".join(f"'{p.as_posix()}'" for p in poly_files)
            self.conn.execute(f"""
                WITH poly_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, origin_h3_cell, costing, contour, COUNT(*)::BIGINT AS cnt FROM read_parquet([{u_poly}]) GROUP BY 1, 2, 3, 4)
                INSERT INTO tmp_res8_cube
                SELECT c8, 'stage_32', '32_polyfill_isochrones', 'multi_dim', costing, CAST(contour AS VARCHAR), 'false', '', '',
                       COUNT(*)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt)
                FROM poly_orig GROUP BY 1, 5, 6
            """)

        raw_dir = self._resolve_stage_dir(run_dir, "build_isochrones", "31_build_isochrones", inputs_dict)
        raw_files = sorted(raw_dir.glob("isochrones_*.parquet")) if raw_dir.exists() else []
        if raw_files:
            u_raw, cell_area = ", ".join(f"'{p.as_posix()}'" for p in raw_files), H3_AREA_KM2.get(resolution, 0.1053325)
            self.conn.execute(f"""
                WITH raw_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, costing, contour, CAST(is_island AS VARCHAR) AS isl, CAST(ROUND((ST_Area(geom_valhalla) / 1e6) / {cell_area}) AS BIGINT) AS cnt FROM read_parquet([{u_raw}]))
                INSERT INTO tmp_res8_cube
                SELECT c8, 'stage_31', '31_build_isochrones', 'multi_dim', costing, CAST(contour AS VARCHAR), isl, '', '',
                       COUNT(*)::BIGINT, SUM(CASE WHEN isl = 'true' THEN 1 ELSE 0 END)::BIGINT, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt)
                FROM raw_orig GROUP BY 1, 5, 6, 7
            """)

        asm_dir = self._resolve_stage_dir(run_dir, "assemble_metrics", "41_assemble_metrics", inputs_dict)
        asm_files = sorted(asm_dir.glob("metrics_*.parquet")) if asm_dir.exists() else []
        if asm_files:
            u_asm = ", ".join(f"'{p.as_posix()}'" for p in asm_files)
            asm_cols = {str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet([{u_asm}])").fetchall()}
            for col_name, domain, cat_label in METRIC_COLUMN_DOMAINS:
                if col_name in asm_cols:
                    self.conn.execute(f"""
                        INSERT INTO tmp_res8_cube
                        SELECT h3_parent_res8(origin_h3_cell), 'stage_41', '41_assemble_metrics', 'multi_dim', costing, CAST(contour AS VARCHAR), '{domain}', '{cat_label}', '',
                               COUNT(*)::BIGINT, SUM(CASE WHEN {col_name} > 0 THEN 1 ELSE 0 END)::BIGINT, SUM({col_name}::BIGINT), SUM(({col_name}::BIGINT) * ({col_name}::BIGINT)), MIN({col_name}::BIGINT), MAX({col_name}::BIGINT), list({col_name}::BIGINT)
                        FROM read_parquet([{u_asm}]) GROUP BY 1, 5, 6
                    """)

        topo_dir = self._resolve_stage_dir(run_dir, "topology_face_to_face", "50_topology_face_to_face", inputs_dict)
        flt_dir = self._resolve_stage_dir(run_dir, "filter_entity_store", "12_filter_entity_store", inputs_dict)
        store_files = sorted(topo_dir.glob("face_to_face_store_*.parquet")) if topo_dir.exists() else []
        bld_files = sorted(flt_dir.glob("buildings_building_*.parquet")) if flt_dir.exists() else []
        if store_files and bld_files:
            store_pq, bld_pq = store_files[0].as_posix(), bld_files[0].as_posix()
            bld_cols = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{bld_pq}')").fetchall()]
            b_id_col = "COALESCE(entity_id, id)" if "entity_id" in bld_cols else "id"
            self.conn.execute(f"""
                WITH bld_entities AS (SELECT {b_id_col} AS building_id, COALESCE(FIRST(h3_res8[1]), 0)::BIGINT AS c8, COALESCE(CAST(FIRST(misc.subtype) AS VARCHAR), '<NULL>') AS subtype, COALESCE(CAST(FIRST(misc.class) AS VARCHAR), '<NULL>') AS bld_class FROM read_parquet('{bld_pq}') GROUP BY 1)
                INSERT INTO tmp_res8_cube
                SELECT b.c8, 'stage_50', '50_topology_face_to_face', 'multi_dim', b.subtype, b.bld_class, COALESCE(s.facing_segments[1].class, 'UNMATCHED'),
                       CAST(COALESCE((SELECT MIN(seg.distance_pass) FROM unnest(s.facing_segments) AS t(seg)), 0) AS VARCHAR), CAST(COALESCE(len(s.facing_segments), 0) AS VARCHAR),
                       COUNT(*)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
                FROM bld_entities b LEFT JOIN read_parquet('{store_pq}') s ON b.building_id = s.building_id GROUP BY 1, 5, 6, 7, 8, 9
            """)

    def _map_wide_context_stages(self, run_dir: Path, inputs_dict: Optional[Dict[str, Path]]) -> None:
        s51_dir = self._resolve_stage_dir(run_dir, "build_context_store_res10", "51_build_context_store_res10", inputs_dict)
        s51_files = sorted(s51_dir.glob("context_store_res10_*.parquet")) if s51_dir.exists() else []
        if s51_files:
            s51_pq = s51_files[0].as_posix()
            e51 = pad_dim_expressions([resolve_context_res10_dim_sql(d) for d in get_stage_cube_dimensions(self.config, "build_context_store_res10")], 5)
            self.conn.execute(f"""
                INSERT INTO tmp_res8_cube
                SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT, 'stage_51', '51_build_context_store_res10', 'multi_dim',
                       {e51[0]}, {e51[1]}, {e51[2]}, {e51[3]}, {e51[4]}, COUNT(*)::BIGINT, SUM(CASE WHEN is_eligible_for_res11 THEN 1 ELSE 0 END)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
                FROM read_parquet('{s51_pq}') GROUP BY 1, 5, 6, 7, 8, 9
            """)
        s52_dir = self._resolve_stage_dir(run_dir, "build_wide_feature_table_res11", "52_build_wide_feature_table_res11", inputs_dict)
        s52_files = sorted(s52_dir.glob("wide_feature_table_res11_*.parquet")) if s52_dir.exists() else []
        if s52_files:
            s52_pq = s52_files[0].as_posix()
            c52 = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{s52_pq}')").fetchall()]
            e52 = pad_dim_expressions([resolve_wide_res11_dim_sql(d, c52) for d in get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")], 5)
            self.conn.execute(f"""
                INSERT INTO tmp_res8_cube
                SELECT COALESCE(h3_res8, h3_parent_res8(h3_res10))::BIGINT, 'stage_52', '52_build_wide_feature_table_res11', 'multi_dim',
                       {e52[0]}, {e52[1]}, {e52[2]}, {e52[3]}, {e52[4]}, COUNT(*)::BIGINT, COUNT(DISTINCT h3_res10)::BIGINT, COUNT(*)::BIGINT, 0::BIGINT, 0::BIGINT, 0::BIGINT, []::BIGINT[]
                FROM read_parquet('{s52_pq}') GROUP BY 1, 5, 6, 7, 8, 9
            """)

    def process_cube(
        self,
        run_dir: Path,
        output_table_name: str,
        resolution: Optional[int] = None,
        inputs_dict: Optional[Dict[str, Path]] = None
    ) -> None:
        active_res = int(resolution) if resolution is not None else int(self.config["global.active_h3_resolution"])
        t0 = time.time()
        self._init_cube_table()
        self._map_thematic_and_feature_store(run_dir, active_res, get_theme_dimensions(self.config), inputs_dict)
        self._map_origins_isochrones_metrics_topology(run_dir, active_res, inputs_dict)
        self._map_wide_context_stages(run_dir, inputs_dict)
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT * FROM tmp_res8_cube WHERE n_obs > 0
            ORDER BY macro_cell_res8, report_id, stage_id, section_id, dim_1, dim_2, dim_3, dim_4, dim_5
        """)
        log_perf(f"1. Map Phase Sparse Multi-Factor Cube (Res {active_res})", t0, f"map_res8_cube_res{active_res}", conn=self.conn)