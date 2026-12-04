# core/logic_build_entity_store.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.audit.utils_parquet_contracts import validate_metric_crs
from core.base_processor import BaseMapReduceProcessor
from core.mixins.base_mapreduce import BatchSpillMapReduceMixin
from core.mixins.build_entity_store import EntityStoreAuditMixin
from core.utils.utils_execution import log_perf
from core.utils.utils_geometry import compute_halo_bbox

logger = logging.getLogger(__name__)
_LINE_H3_SQL = Path("core/sql/build_entity_store/01_line_h3.sql")


class SpatialIndexingProcessor(EntityStoreAuditMixin, BatchSpillMapReduceMixin, BaseMapReduceProcessor):
    """[GLOBAL-ARC-12], [GLOBAL-ARC-20], [GLOBAL-ARC-31], [REG-GEO-04] & [REG-DL-02] Data-Driven Spatial Indexing."""

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        toi_bbox: Optional[List[float]] = None,
        h3_resolutions: Optional[List[int]] = None,
        segmentize_step_m: Optional[float] = None,
        config: Optional[Dict[str, Any]] = None,
        building_min_area_m2: Optional[float] = None,
        simplify_tolerance_m: Optional[float] = None,
        clip_poly_wkt: Optional[str] = None,
        clip_poly_bbox: Optional[List[float]] = None,
        clip_poly_is_rect: bool = True,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        c = self.config
        self._explicit_step = segmentize_step_m is not None
        self._explicit_area = building_min_area_m2 is not None
        self._explicit_tol = simplify_tolerance_m is not None
        base_toi = list(toi_bbox) if toi_bbox is not None else [float(x) for x in c["global.toi"]]
        self.toi_bbox = list(clip_poly_bbox) if clip_poly_bbox is not None else compute_halo_bbox(base_toi, float(c["global.halo_buffer_km"]))
        self.clip_poly_wkt = clip_poly_wkt
        self.clip_poly_is_rect = bool(clip_poly_is_rect) or (clip_poly_wkt is None)
        self.h3_resolutions = list(h3_resolutions or [int(r) for r in c["global.h3_resolutions"]])
        self.segmentize_step_m = float(segmentize_step_m if segmentize_step_m is not None else c["global.segmentize_step_m"])
        self.building_min_area_m2 = float(building_min_area_m2 if building_min_area_m2 is not None else c["build_entity_store.building_min_area_m2"])
        self.simplify_tolerance_m = float(simplify_tolerance_m if simplify_tolerance_m is not None else c["build_entity_store.simplify_tolerance_m"])

    def _create_empty_output(self, src: str, out_tbl: str, stream_view: bool) -> None:
        h3_s = ", ".join([f"[]::BIGINT[] AS h3_res{r}" for r in self.h3_resolutions])
        kw = "VIEW" if stream_view else "TABLE"
        self.conn.execute(f"CREATE {kw} {out_tbl} AS SELECT id::VARCHAR AS id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('{self.metric_crs}') AS geometry, theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, FALSE::BOOLEAN AS has_name, misc, {h3_s} FROM {src} WHERE 1=0")

    @staticmethod
    def _process_chunk(
        batch_ids: List[int], chunk_id: int, config: Dict[str, Any], prepped_expr: str,
        chunks_dir: Path, strategy: str, h3_resolutions: List[int], step_m: float, sk: str
    ) -> Tuple[int, int]:
        conn_w, rg = BaseMapReduceProcessor.init_worker_connection(config, f"idx_worker_{sk}_{chunk_id}")
        try:
            b_str, c_path = ", ".join(str(b) for b in batch_ids), chunks_dir / f"chunk_{chunk_id}.parquet"
            act_res = int(config["global.active_h3_resolution"])
            crs = validate_metric_crs(str(config["global.metric_crs"]))
            t_res = act_res if act_res in h3_resolutions else h3_resolutions[0]
            if strategy == "line":
                tpl = _LINE_H3_SQL.read_text(encoding="utf-8").strip().rstrip(";")
                h3_a = ", ".join([f"list_sort(list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {r}))) AS h3_res{r}" for r in h3_resolutions])
                sel = BaseMapReduceProcessor.render_sql(tpl, prepped_expr=prepped_expr, batch_ids_str=b_str, segmentize_step_m=step_m, h3_agg_cols=h3_a, h3_select_cols=", ".join([f"h.h3_res{r}" for r in h3_resolutions]), metric_crs=crs)
            else:
                h3_c = ", ".join([
                    (f"[h3_cell::BIGINT]::BIGINT[] AS h3_res{r}" if (strategy == "point" and r == t_res) else (f"[h3_latlng_to_cell_udf(pt_lat, pt_lon, {r})] AS h3_res{r}" if strategy == "point" else f"h3_polygon_wkb_to_cells_udf(clipped_wkb, {r}) AS h3_res{r}"))
                    for r in h3_resolutions
                ])
                sel = f"SELECT id, h3_cell::BIGINT AS h3_cell, geometry::GEOMETRY('{crs}') AS geometry, theme, type, version, has_name::BOOLEAN AS has_name, misc, {h3_c} FROM {prepped_expr} WHERE batch_id IN ({b_str})"
            conn_w.execute(f"COPY ({sel}) TO '{c_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg})")
            return chunk_id, 0
        finally:
            conn_w.close()

    def process_feature(self, src: str, out_tbl: str, theme: str, ftype: str, stream_view: bool = False) -> None:
        sk, t0 = f"{theme}_{ftype}", time.time()
        ent_cfg = self.get_entity_cfg()
        if sk not in ent_cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Schema '{sk}' missing from build_entity_store_cfg.csv")
        row_cfg = ent_cfg[sk]
        exp_geom, strat = row_cfg["expected_multi_geom"], self.resolve_strategy_code(row_cfg["h3_index_strategy"])
        eff_tol = self.simplify_tolerance_m if self._explicit_tol else float(row_cfg["simplify_tol_m"])
        eff_area = self.building_min_area_m2 if self._explicit_area else float(row_cfg["min_polygon_area_m2"])
        csv_step = float(row_cfg["segmentize_step_m"])
        eff_step = self.segmentize_step_m if (self._explicit_step or csv_step <= 0.0) else csv_step

        cols = self.get_relation_columns(src)
        hn_e = "COALESCE(has_name, FALSE)::BOOLEAN" if "has_name" in cols else "FALSE::BOOLEAN"
        act_res = int(self.config["global.active_h3_resolution"])
        t_res = act_res if act_res in self.h3_resolutions else self.h3_resolutions[0]
        x0, y0, x1, y1 = self.toi_bbox
        bwkt = self.clip_poly_wkt if (self.clip_poly_wkt and not self.clip_poly_is_rect) else f"POLYGON(({x0} {y0}, {x0} {y1}, {x1} {y1}, {x1} {y0}, {x0} {y0}))"
        crs = self.metric_crs
        g_map = {"MULTIPOLYGON": "AND ST_GeometryType(clipped_wgs84) IN ('POLYGON', 'MULTIPOLYGON')", "MULTILINESTRING": "AND ST_GeometryType(clipped_wgs84) IN ('LINESTRING', 'MULTILINESTRING')", "MULTIPOINT": "AND ST_GeometryType(clipped_wgs84) IN ('POINT', 'MULTIPOINT')"}
        simp_e = f"CASE WHEN ST_GeometryType(r3812) IN ('POINT', 'MULTIPOINT') THEN ST_Multi(r3812)::GEOMETRY('{crs}') ELSE ST_Multi(ST_SimplifyPreserveTopology(r3812, {eff_tol}))::GEOMETRY('{crs}') END" if (strat != "point" and eff_tol > 0.0) else f"ST_Multi(r3812)::GEOMETRY('{crs}')"
        a_flt = f"AND ST_Area(g3812) >= {eff_area}" if (strat == "polygon" and eff_area > 0.0) else ""
        ext_p = ", ST_Y(c_wgs84) AS pt_lat, ST_X(c_wgs84) AS pt_lon" if strat == "point" else ("" if strat == "line" else ", ST_AsWKB(clipped_wgs84) AS clipped_wkb")
        poly_where = "" if self.clip_poly_is_rect else f" AND ST_Intersects(geometry, ST_GeomFromText('{bwkt}'))"
        clip_e = (
            f"CASE WHEN ST_Intersects(ST_Multi(geometry), ST_GeomFromText('{bwkt}')) "
            f"THEN ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bwkt}')) ELSE ST_Multi(geometry) END"
            if sk == "transit_route"
            else (
                f"ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bwkt}'))"
                if not self.clip_poly_is_rect
                else (
                    f"CASE WHEN ST_NGeometries(ST_Multi(geometry)) <= 1 "
                    f"AND ST_XMin(geometry)>={x0} AND ST_XMax(geometry)<={x1} AND ST_YMin(geometry)>={y0} AND ST_YMax(geometry)<={y1} "
                    f"THEN ST_Multi(geometry) ELSE ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bwkt}')) END"
                    if strat == "point"
                    else (
                        f"CASE WHEN ST_XMin(geometry)>={x0} AND ST_XMax(geometry)<={x1} AND ST_YMin(geometry)>={y0} AND ST_YMax(geometry)<={y1} "
                        f"THEN ST_Multi(geometry) ELSE ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bwkt}')) END"
                        if strat in ("line", "polygon")
                        else f"ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bwkt}'))"
                    )
                )
            )
        )
        self.conn.execute(
            f"CREATE TEMP TABLE tmp_rep_{sk} AS "
            f"WITH int_g AS (SELECT id, theme, type, version, {hn_e} AS has_name, misc, {clip_e} AS clipped_wgs84 FROM {src} "
            f"WHERE ST_XMax(geometry)>={x0} AND ST_XMin(geometry)<={x1} AND ST_YMax(geometry)>={y0} AND ST_YMin(geometry)<={y1}{poly_where}), "
            f"proj_g AS (SELECT id, theme, type, version, has_name, misc, clipped_wgs84, ST_Centroid(clipped_wgs84) AS c_wgs84, "
            f"ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', '{crs}', true) AS r3812 FROM int_g "
            f"WHERE ST_IsEmpty(clipped_wgs84)=FALSE {g_map.get(exp_geom, '')}), "
            f"simp_g AS (SELECT id, theme, type, version, has_name, misc, clipped_wgs84, c_wgs84, {simp_e} AS g3812 FROM proj_g) "
            f"SELECT id, COALESCE(h3_latlng_to_cell_udf(ST_Y(c_wgs84), ST_X(c_wgs84), {t_res}), 0)::BIGINT AS h3_cell, "
            f"g3812 AS geometry, theme, type, version, has_name, misc {ext_p} FROM simp_g WHERE ST_IsEmpty(g3812)=FALSE {a_flt}"
        )
        res_r = self.conn.execute(f"SELECT COUNT(*) FROM tmp_rep_{sk}").fetchone()
        tot = int(res_r[0]) if res_r else 0
        if tot == 0:
            self.conn.execute(f"DROP TABLE IF EXISTS tmp_rep_{sk}")
            self._create_empty_output(src, out_tbl, stream_view)
            return
        if strat == "point":
            h3_c = ", ".join([
                (f"[h3_cell::BIGINT]::BIGINT[] AS h3_res{r}" if r == t_res else f"[h3_latlng_to_cell_udf(pt_lat, pt_lon, {r})]::BIGINT[] AS h3_res{r}")
                for r in self.h3_resolutions
            ])
            rel_kw = "VIEW" if stream_view else "TABLE"
            self.conn.execute(
                f"CREATE OR REPLACE {rel_kw} {out_tbl} AS SELECT id::VARCHAR AS id, "
                f"COALESCE(h3_cell, 0)::BIGINT AS h3_cell, geometry::GEOMETRY('{crs}') AS geometry, "
                f"theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, "
                f"has_name::BOOLEAN AS has_name, misc, {h3_c} FROM tmp_rep_{sk}"
            )
            if not stream_view:
                self.conn.execute(f"DROP TABLE IF EXISTS tmp_rep_{sk}")
            log_perf("Vectorized H3 Indexing", t0, sk, conn=self.conn)
            enforce_strict_multipart_geometry(self.conn, out_tbl, "geometry", exp_geom)
            return
        prep_pq, chunks_dir, prep_expr, batches, nb = self.prepare_batch_spill_parquet(
            f"tmp_rep_{sk}", f"idx_chunks_{sk}", f"prepped_{sk}.parquet", tot,
            int(self.config["build_entity_store.lpt_waves_per_worker"]),
            order_by_expr="ST_NPoints(geometry) DESC, id ASC",
        )
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_rep_{sk}")
        try:
            if nb == 1:
                self._process_chunk(batches[0], 0, dict(self.config), prep_expr, chunks_dir, strat, self.h3_resolutions, eff_step, sk)
            else:
                pool_workers = min(nb, max(1, int(self.config["global.cpu_max_workers"])))
                logger.info(f"       -> Partitioning [{sk}]: {tot} rows ({nb} batches, {pool_workers} workers)")
                self.run_spawn_process_pool(self._process_chunk, batches, dict(self.config), prep_expr, chunks_dir, strat, self.h3_resolutions, eff_step, sk, max_workers=pool_workers)
        finally:
            prep_pq.unlink(missing_ok=True)
        h3_sel = ", ".join([f"h3_res{r}::BIGINT[] AS h3_res{r}" for r in self.h3_resolutions])
        vname = out_tbl if stream_view else f"tmp_view_{out_tbl}"
        self.create_chunks_view(vname, chunks_dir, select_clause=f"id::VARCHAR AS id, COALESCE(NULLIF(h3_cell, 0), h3_res{t_res}[1], 0)::BIGINT AS h3_cell, geometry::GEOMETRY('{crs}') AS geometry, theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, has_name::BOOLEAN AS has_name, misc, {h3_sel}")
        if not stream_view:
            try:
                self.conn.execute(f"CREATE TABLE {out_tbl} AS SELECT * FROM {vname}")
                self.conn.execute(f"DROP VIEW IF EXISTS {vname}")
            finally:
                self.cleanup()
        log_perf("Vectorized H3 Indexing", t0, sk, conn=self.conn)
        enforce_strict_multipart_geometry(self.conn, out_tbl, "geometry", exp_geom)
