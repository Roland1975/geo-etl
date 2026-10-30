# core/mixins/mixin_cube_mappers.py
# VERSION ID: 05

from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from core.mixins.mixin_cube_super_wide import CubeSuperWideMapperMixin
from core.mixins.mixin_introspection import SchemaIntrospectionMixin
from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_stats import METRIC_COLUMN_DOMAINS

H3_AREA_KM2 = {8: 0.7373276, 9: 0.1053325, 10: 0.0150475}


class CubeStageMapperMixin(CubeSuperWideMapperMixin, SchemaIntrospectionMixin):
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Analytical stage mappers mixin for Res8CubeMapProcessor."""
    config: Dict[str, Any]

    def _resolve_stage_dir(
        self, run_dir: Path, dag_id: str, inputs_dict: Optional[Dict[str, Path]] = None
    ) -> Path:
        if inputs_dict and dag_id in inputs_dict and inputs_dict[dag_id].exists():
            return inputs_dict[dag_id]
        cand = get_stage_run_dir(self.config, run_dir, dag_id)
        return cand if cand.exists() else (run_dir / dag_id)

    @staticmethod
    def _find_parquet(
        stage_dir: Path, stem: str, all_schemas: Optional[List[str]] = None
    ) -> Optional[Path]:
        if not stage_dir.exists():
            return None
        if (stage_dir / f"{stem}.parquet").exists():
            return stage_dir / f"{stem}.parquet"
        longer = [s for s in (all_schemas or []) if s != stem and s.startswith(f"{stem}_")]
        matches = [
            c for c in sorted(stage_dir.glob(f"{stem}_*.parquet"))
            if not any(c.stem.startswith(f"{lg}_") for lg in longer)
        ]
        return matches[0] if matches else None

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
                f"INSERT INTO tmp_div_commune SELECT DISTINCT h3_cell::BIGINT, "
                f"COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), NULLIF(TRIM(name), ''), '<NULL>')::VARCHAR "
                f"FROM read_parquet('{div_file.as_posix()}') WHERE hierarchy_level = {div_lvl} AND h3_cell IS NOT NULL AND h3_cell > 0"
            )

    def _map_origins_isochrones_metrics_topology(
        self, run_dir: Path, resolution: int, inputs_dict: Optional[Dict[str, Path]]
    ) -> None:
        orig_dir = self._resolve_stage_dir(run_dir, "build_isochrone_origins", inputs_dict)
        for orig_pq in (sorted(orig_dir.glob("routing_origins_res*.parquet")) if orig_dir.exists() else []):
            m_res = re.search(r"res(\d+)", orig_pq.stem)
            r_o = int(m_res.group(1)) if m_res else resolution
            self.conn.execute(
                f"INSERT INTO tmp_res8_cube SELECT h3_parent_res8(origin_h3_cell), {r_o}::INTEGER, "
                f"origin_h3_cell::BIGINT, 'build_isochrone_origins', 'build_isochrone_origins', "
                f"'multi_dim', 'res{r_o}', CASE WHEN infra LIKE 'route_%' OR infra LIKE 'transit_%' THEN 'transit' ELSE 'road' END, "
                f"infra, '', '', COUNT(*)::BIGINT, COUNT(DISTINCT origin_h3_cell)::BIGINT, 0, 0, 0, 0, []::BIGINT[] "
                f"FROM (SELECT origin_h3_cell, unnest(infra_types) AS infra FROM read_parquet('{orig_pq.as_posix()}')) GROUP BY 1, 2, 3, 7, 8, 9"
            )
        r_pairs = f"[STRUCT_PACK(r := {resolution}, c := origin_h3_cell::BIGINT), STRUCT_PACK(r := 8, c := h3_parent_res8(origin_h3_cell))]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := origin_h3_cell::BIGINT)]"
        c_area = H3_AREA_KM2.get(resolution, 0.1053325)
        for stg, cnt_sql, isl_sql, act_sql, grp_tail in [
            ("polyfill_isochrones", "COUNT(*)::BIGINT", "'false'", "SUM(cnt)::BIGINT", "GROUP BY origin_h3_cell, costing, contour"),
            ("build_isochrones", f"CAST(ROUND((ST_Area(geom_valhalla) / 1e6) / {c_area}) AS BIGINT)", "CAST(is_island AS VARCHAR)", "SUM(CASE WHEN isl = 'true' THEN 1 ELSE 0 END)::BIGINT", ""),
            ("smooth_isochrones", f"CAST(ROUND((ST_Area(geom_h3_hull) / 1e6) / {c_area}) AS BIGINT)", "'false'", "COUNT(*)::BIGINT", ""),
        ]:
            s_dir = self._resolve_stage_dir(run_dir, stg, inputs_dict)
            s_files = sorted(s_dir.glob("isochrones_*.parquet")) if s_dir.exists() else []
            if s_files:
                u_f = ", ".join(f"'{p.as_posix()}'" for p in s_files)
                self.conn.execute(
                    f"WITH iso_orig AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({r_pairs}) AS rc, costing, contour, {isl_sql} AS isl, {cnt_sql} AS cnt FROM read_parquet([{u_f}]) {grp_tail}) "
                    f"INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, '{stg}', '{stg}', 'multi_dim', costing, CAST(contour AS VARCHAR), isl, '', '', COUNT(*)::BIGINT, {act_sql}, SUM(cnt)::BIGINT, SUM(cnt * cnt)::BIGINT, MIN(cnt)::BIGINT, MAX(cnt)::BIGINT, list(cnt) FROM iso_orig GROUP BY 1, 2, 3, 7, 8, 9"
                )
        cm_dir = self._resolve_stage_dir(run_dir, "compute_metrics", inputs_dict)
        cm_files = sorted(cm_dir.glob("metrics_*.parquet")) if cm_dir.exists() else []
        if cm_files:
            u_cm = f"read_parquet([{', '.join(repr(p.as_posix()) for p in cm_files)}])"
            cm_cols = set(self.get_relation_columns(u_cm))
            for col_name, domain, cat_label in METRIC_COLUMN_DOMAINS:
                if col_name in cm_cols:
                    self.conn.execute(
                        f"WITH m_un AS (SELECT h3_parent_res8(origin_h3_cell) AS c8, unnest({r_pairs}) AS rc, costing, contour, {col_name}::BIGINT AS val FROM {u_cm}) "
                        f"INSERT INTO tmp_res8_cube SELECT c8, rc.r::INTEGER, rc.c::BIGINT, 'compute_metrics', 'compute_metrics', 'multi_dim', costing, CAST(contour AS VARCHAR), '{domain}', '{cat_label}', '', COUNT(*)::BIGINT, SUM(CASE WHEN val > 0 THEN 1 ELSE 0 END)::BIGINT, SUM(val), SUM(val * val), MIN(val), MAX(val), list(val) FROM m_un GROUP BY 1, 2, 3, 7, 8"
                    )
        topo_dir, flt_dir = self._resolve_stage_dir(run_dir, "topology_face_to_face", inputs_dict), self._resolve_stage_dir(run_dir, "filter_entity_store", inputs_dict)
        store_f, bld_f = self._find_parquet(topo_dir, "face_to_face_store"), self._find_parquet(flt_dir, "buildings_building")
        if store_f and bld_f:
            bld_expr = f"read_parquet('{bld_f.as_posix()}')"
            b_cols = self.get_relation_columns(bld_expr)
            c9_e = "COALESCE(FIRST(NULLIF(h3_cell, 0)), FIRST(h3_res9[1]), 0)::BIGINT" if ("h3_cell" in b_cols and "h3_res9" in b_cols) else ("COALESCE(FIRST(h3_res9[1]), 0)::BIGINT" if "h3_res9" in b_cols else "COALESCE(FIRST(h3_res8[1]), 0)::BIGINT")
            b_pairs = f"[STRUCT_PACK(r := {resolution}, c := c9), STRUCT_PACK(r := 8, c := c8)]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := c8)]"
            topo_sql = Path("core/sql/map_res8_cube_topology.sql").read_text(encoding="utf-8").format(b_id_col=self.resolve_entity_id_expr(bld_expr, cols=b_cols), c9_expr=c9_e, bld_expr=bld_expr, store_pq=store_f.as_posix(), b_pairs=b_pairs)
            self.conn.execute(topo_sql)