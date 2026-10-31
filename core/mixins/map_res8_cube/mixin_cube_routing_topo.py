# core/mixins/map_res8_cube/mixin_cube_routing_topo.py
# VERSION ID: 02

from pathlib import Path
import re
from typing import Callable, Dict, List, Optional
import duckdb

from core.utils.utils_stats import METRIC_COLUMN_DOMAINS

H3_AREA_KM2 = {8: 0.7373276, 9: 0.1053325, 10: 0.0150475}
_CUBE_SQL_DIR = Path("core/sql/map_res8_cube")


class CubeRoutingTopoMixin:
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Maps Origins, Isochrones, Metrics & Topology into tmp_res8_cube."""
    conn: duckdb.DuckDBPyConnection
    get_relation_columns: Callable[..., List[str]]
    resolve_entity_id_expr: Callable[..., str]
    _resolve_stage_dir: Callable[..., Path]
    _find_parquet: Callable[..., Optional[Path]]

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
        r_pairs = (
            f"[STRUCT_PACK(r := {resolution}, c := origin_h3_cell::BIGINT), STRUCT_PACK(r := 8, c := h3_parent_res8(origin_h3_cell))]"
            if resolution != 8
            else "[STRUCT_PACK(r := 8, c := origin_h3_cell::BIGINT)]"
        )
        c_area = H3_AREA_KM2.get(resolution, 0.1053325)
        for stg, cnt_sql, isl_sql, act_sql, grp_tail in [
            ("polyfill_isochrones", "COUNT(*)::BIGINT", "'false'", "SUM(cnt)::BIGINT", "GROUP BY origin_h3_cell, costing, contour"),
            ("build_isochrones", f"CAST(ROUND((ST_Area(geom_valhalla) / 1e6) / {c_area}) AS BIGINT)", "CAST(is_island AS VARCHAR)", "COUNT(*)::BIGINT", ""),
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
        topo_dir = self._resolve_stage_dir(run_dir, "topology_face_to_face", inputs_dict)
        flt_dir = self._resolve_stage_dir(run_dir, "filter_entity_store", inputs_dict)
        s18_dir = self._resolve_stage_dir(run_dir, "build_super_entity_store", inputs_dict)
        store_f = self._find_parquet(topo_dir, "face_to_face_store")
        bld_f = self._find_parquet(flt_dir, "buildings_building")
        s18_f = self._find_parquet(s18_dir, "super_entities_atomic")
        if store_f and bld_f:
            bld_expr = f"read_parquet('{bld_f.as_posix()}')"
            b_cols = self.get_relation_columns(bld_expr)
            c9_e = (
                "COALESCE(FIRST(NULLIF(h3_cell, 0)), FIRST(h3_res9[1]), 0)::BIGINT"
                if ("h3_cell" in b_cols and "h3_res9" in b_cols)
                else ("COALESCE(FIRST(h3_res9[1]), 0)::BIGINT" if "h3_res9" in b_cols else "COALESCE(FIRST(h3_res8[1]), 0)::BIGINT")
            )
            b_pairs = f"[STRUCT_PACK(r := {resolution}, c := c9), STRUCT_PACK(r := 8, c := c8)]" if resolution != 8 else "[STRUCT_PACK(r := 8, c := c8)]"
            super_bld_cte = (
                f"SELECT entity_id::VARCHAR AS building_id, NULLIF(NULLIF(TRIM(primary_cat), ''), '<NULL>') AS imputed_cat "
                f"FROM read_parquet('{s18_f.as_posix()}') WHERE entity_role = 'BUILDING'"
                if s18_f
                else "SELECT ''::VARCHAR AS building_id, NULL::VARCHAR AS imputed_cat WHERE 1=0"
            )
            s3 = (_CUBE_SQL_DIR / "03_topology_joined_view.sql").read_text(encoding="utf-8")
            s4 = (_CUBE_SQL_DIR / "04_topology_cube_insert.sql").read_text(encoding="utf-8")
            self.conn.execute(s3.format(b_id_col=self.resolve_entity_id_expr(bld_expr, cols=b_cols), c9_expr=c9_e, bld_expr=bld_expr, store_pq=store_f.as_posix(), b_pairs=b_pairs, super_bld_cte=super_bld_cte))
            self.conn.execute(s4)