# core/logic_enrich_gtfs_layer_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.enrich_gtfs_layer_res12 import EnrichGtfsAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_GTFS_SQL_DIR = Path("core/sql/enrich_gtfs_layer_res12")

__all__ = ["EnrichGtfsLayerRes12Processor"]


class EnrichGtfsLayerRes12Processor(EnrichGtfsAuditMixin, BaseProcessor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-20], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Lean GTFS Res 12 Enrichment Engine: snaps INFRA GTFS stops/routes onto OVERTURE v3 road magnets
    and computes 3 vectorized h3_res8 halo transit nuisance distances (rail, tram, bus) with zero Overture raw reads.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_features_table: str, out_nuisances_table: str) -> None:
        """1. Generates 0-row SSOT-typed scalar tables when road magnets are empty [GLOBAL-ARC-14]."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        self.create_empty_contract_relation(
            out_features_table, validator.get_contract("gtfs_magnet_features"), is_view=False
        )
        self.create_empty_contract_relation(
            out_nuisances_table, validator.get_contract("gtfs_magnet_nuisances_res12"), is_view=False
        )

    def _prepare_gtfs_inputs(
        self,
        road_magnets_expr: str,
        transit_stop_expr: Optional[str],
        transit_route_expr: Optional[str],
        cfgs: Dict[str, Any],
        toi_res6_ints: Optional[Sequence[int]] = None,
    ) -> int:
        """2. Filters magnets by TOI Res 6, pre-filters GTFS by WGS84 BBOX, reprojects always_xy=true, and densifies/clips routes."""
        if not self.get_relation_columns(road_magnets_expr):
            return 0
        toi_where = ""
        if toi_res6_ints is not None:
            r6_sorted = sorted(set(int(v) for v in toi_res6_ints if int(v) > 0))
            if not r6_sorted:
                return 0
            toi_where = f" WHERE h3_to_parent_macro(h3_res8, 6) IN ({', '.join(str(v) for v in r6_sorted)})"
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS "
            f"SELECT magnet_id::VARCHAR AS magnet_id, h3_res12::BIGINT AS h3_res12, h3_res11::BIGINT AS h3_res11, "
            f"h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8, COALESCE(div_hash_id, 0)::BIGINT AS div_hash_id, "
            f"segment_id::VARCHAR AS segment_id, street_fr::VARCHAR AS street_fr, street_nl::VARCHAR AS street_nl, "
            f"ST_Centroid(geometry) AS pt_0d_3812, ST_X(ST_Centroid(geometry))::DOUBLE AS x_3812, "
            f"ST_Y(ST_Centroid(geometry))::DOUBLE AS y_3812 FROM {road_magnets_expr}{toi_where}"
        )
        res_m = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        n_mags = int(res_m[0]) if res_m else 0
        if n_mags == 0:
            return 0

        env_row = self.conn.execute(
            self.render_sql(
                "SELECT ST_XMin(env), ST_YMin(env), ST_XMax(env), ST_YMax(env) FROM ("
                "SELECT ST_Transform(ST_MakeEnvelope(MIN(x_3812), MIN(y_3812), MAX(x_3812), MAX(y_3812)), "
                "'{metric_crs}', 'OGC:CRS84', true) AS env FROM tmp_road_magnets)"
            )
        ).fetchone()
        halo_k = int(cfgs["halo_ring_k"])
        pad_deg = max(0.05, 0.02 * float(halo_k))
        min_lon = float(env_row[0]) - pad_deg if env_row and env_row[0] is not None else -180.0
        min_lat = float(env_row[1]) - pad_deg if env_row and env_row[1] is not None else -90.0
        max_lon = float(env_row[2]) + pad_deg if env_row and env_row[2] is not None else 180.0
        max_lat = float(env_row[3]) + pad_deg if env_row and env_row[3] is not None else 90.0
        env_wkt = f"ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat})"

        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_gtfs_halo_r8 AS "
            f"SELECT DISTINCT unnest(h3_grid_disk_udf(h3_res8, {halo_k}))::BIGINT AS r8 "
            f"FROM tmp_road_magnets WHERE h3_res8 > 0"
        )

        stop_cols = self.get_relation_columns(transit_stop_expr) if transit_stop_expr else []
        if transit_stop_expr and stop_cols:
            s_bbox = (
                f"(bbox.xmin IS NULL OR (bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} "
                f"AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}))"
                if "bbox" in stop_cols
                else f"ST_Intersects(geometry, {env_wkt})"
            )
            stop_toi_flt = (
                f" WHERE h3_to_parent_macro(h3_cell, 6) IN ({', '.join(str(v) for v in sorted(set(int(x) for x in toi_res6_ints if int(x) > 0)))})"
                if toi_res6_ints is not None
                else ""
            )
            self.conn.execute(
                self.render_sql(
                    "CREATE OR REPLACE TEMP TABLE tmp_gtfs_stops_r9 AS "
                    "SELECT * FROM (SELECT id::VARCHAR AS id, "
                    "COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid(geometry)), ST_X(ST_Centroid(geometry)), 9), 0)::BIGINT AS h3_cell, "
                    "(NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '') IS NOT NULL)::BOOLEAN AS has_name, "
                    "ST_Transform(geometry, 'OGC:CRS84', '{metric_crs}', true) AS geometry, misc "
                    f"FROM {transit_stop_expr} WHERE geometry IS NOT NULL AND {s_bbox}){stop_toi_flt}"
                )
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_gtfs_stops_r9 AS "
                "SELECT ''::VARCHAR AS id, 0::BIGINT AS h3_cell, FALSE::BOOLEAN AS has_name, NULL::GEOMETRY AS geometry, "
                "{'operator': NULL::VARCHAR, 'name': NULL::VARCHAR, 'route_type': NULL::VARCHAR} AS misc WHERE 1=0"
            )

        rt_cols = self.get_relation_columns(transit_route_expr) if transit_route_expr else []
        step_m = float(self.config["enrich_gtfs_layer_res12.route_segmentize_step_m"])
        if step_m <= 0.0:
            logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] route_segmentize_step_m must be > 0, got {step_m}.")
            raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] route_segmentize_step_m must be > 0, got {step_m}.")
        if transit_route_expr and rt_cols:
            r_bbox = (
                f"(bbox.xmin IS NULL OR (bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} "
                f"AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}))"
                if "bbox" in rt_cols
                else f"ST_Intersects(geometry, {env_wkt})"
            )
            self.conn.execute(
                self.render_sql(
                    "CREATE OR REPLACE TEMP TABLE tmp_gtfs_raw_rt AS "
                    "SELECT id::VARCHAR AS id, misc, ST_Transform(geometry, 'OGC:CRS84', '{metric_crs}', true) AS geom_m "
                    f"FROM {transit_route_expr} WHERE geometry IS NOT NULL AND {r_bbox}"
                )
            )
            self.conn.execute(
                self.render_sql(
                    "CREATE OR REPLACE TEMP TABLE tmp_gtfs_rt_r9_pairs AS "
                    "WITH pts AS (SELECT id, unnest(ST_SegmentizeDumpPoints_UDF(ST_AsWKB(geom_m), "
                    f"{step_m})) AS pt_wkb FROM tmp_gtfs_raw_rt WHERE geom_m IS NOT NULL), "
                    "wgs AS (SELECT id, ST_Transform(ST_GeomFromWKB(pt_wkb), '{metric_crs}', 'OGC:CRS84', true) AS p FROM pts), "
                    "cells AS (SELECT DISTINCT id, h3_latlng_to_cell_udf(ST_Y(p), ST_X(p), 9)::BIGINT AS h3_r9 FROM wgs) "
                    "SELECT c.id, c.h3_r9, h3_to_parent_macro(c.h3_r9, 8)::BIGINT AS r8 "
                    "FROM cells c JOIN tmp_gtfs_halo_r8 h ON h3_to_parent_macro(c.h3_r9, 8) = h.r8 WHERE c.h3_r9 > 0"
                )
            )
            self.conn.execute(
                self.render_sql(
                    "CREATE OR REPLACE TEMP TABLE tmp_gtfs_rt_r8_clipped AS "
                    "WITH r8_hex AS (SELECT r8, ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(r8)), 'OGC:CRS84', '{metric_crs}', true) AS hex_m "
                    "FROM (SELECT DISTINCT r8 FROM tmp_gtfs_rt_r9_pairs)), "
                    "clipped AS (SELECT r.id, p.r8, r.misc, ST_Intersection(r.geom_m, h.hex_m) AS geom_r8 "
                    "FROM (SELECT DISTINCT id, r8 FROM tmp_gtfs_rt_r9_pairs) p "
                    "JOIN tmp_gtfs_raw_rt r ON p.id = r.id JOIN r8_hex h ON p.r8 = h.r8) "
                    "SELECT id, r8, misc, geom_r8 FROM clipped WHERE geom_r8 IS NOT NULL AND NOT ST_IsEmpty(geom_r8)"
                )
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_nuis_routes AS "
                f"SELECT r8, LOWER({cfgs['route_type_case_sql']})::VARCHAR AS route_type, geom_r8 AS geometry "
                f"FROM tmp_gtfs_rt_r8_clipped"
            )
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_gtfs_routes_r9 AS "
                "SELECT p.id, p.h3_r9 AS h3_cell, c.geom_r8 AS geometry, c.misc "
                "FROM tmp_gtfs_rt_r9_pairs p JOIN tmp_gtfs_rt_r8_clipped c ON p.id = c.id AND p.r8 = c.r8"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_nuis_routes AS "
                "SELECT 0::BIGINT AS r8, ''::VARCHAR AS route_type, NULL::GEOMETRY AS geometry WHERE 1=0"
            )
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_gtfs_routes_r9 AS "
                "SELECT ''::VARCHAR AS id, 0::BIGINT AS h3_cell, NULL::GEOMETRY AS geometry, "
                "{'operator': NULL::VARCHAR, 'route_type': NULL::VARCHAR} AS misc WHERE 1=0"
            )
        return n_mags

    def process_enrich_gtfs_layer(
        self,
        road_magnets_expr: Optional[str],
        transit_stop_expr: Optional[str],
        transit_route_expr: Optional[str],
        out_features_table: str,
        out_nuisances_table: str,
        toi_res6_ints: Optional[Sequence[int]] = None,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """3. Executes GTFS snapping + 3 transit linear nuisances and optional Parquet-First ASCII audit report."""
        t0 = time.time()
        with heartbeat_monitor("15.1 Lean GTFS Snapping & Transit Nuisances Res 12", "enrich_gtfs_layer_res12"):
            cfgs = self.load_enrich_gtfs_cfgs()
            if not road_magnets_expr or self._prepare_gtfs_inputs(
                road_magnets_expr, transit_stop_expr, transit_route_expr, cfgs, toi_res6_ints=toi_res6_ints
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in enrich_gtfs_layer_res12.")
                self._create_all_empty_outputs(out_features_table, out_nuisances_table)
                return []

            sql_tpl = (_GTFS_SQL_DIR / "01_gtfs_snapping_and_nuisances.sql").read_text(encoding="utf-8")
            self.conn.execute(
                self.render_sql(
                    sql_tpl,
                    out_magnet_features_table=out_features_table,
                    out_nuisances_table=out_nuisances_table,
                    flt_route_expr="tmp_gtfs_routes_r9",
                    flt_stop_expr="tmp_gtfs_stops_r9",
                    route_id_expr="id",
                    stop_id_expr="id",
                    route_enabled_sql=cfgs["route_enabled_sql"],
                    stop_enabled_sql=cfgs["stop_enabled_sql"],
                    route_bbox_pad_m=cfgs["route_bbox_pad_m"],
                    route_snap_max_dist_m=cfgs["route_snap_max_dist_m"],
                    stop_snap_max_dist_m=cfgs["stop_snap_max_dist_m"],
                    route_type_case_sql=cfgs["route_type_case_sql"],
                    stop_default_op=cfgs["stop_default_op"],
                    stop_default_type=cfgs["stop_default_type"],
                    halo_ring_k=cfgs["halo_ring_k"],
                    rl_vals=cfgs["rl_vals"],
                    tr_vals=cfgs["tr_vals"],
                    bu_vals=cfgs["bu_vals"],
                    fb_rl=cfgs["fb_rl"],
                    fb_tr=cfgs["fb_tr"],
                    fb_bu=cfgs["fb_bu"],
                )
            )
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_nuis_routes; DROP TABLE IF EXISTS tmp_gtfs_routes_r9; "
                "DROP TABLE IF EXISTS tmp_gtfs_stops_r9; DROP TABLE IF EXISTS tmp_gtfs_rt_r8_clipped; "
                "DROP TABLE IF EXISTS tmp_gtfs_rt_r9_pairs; DROP TABLE IF EXISTS tmp_gtfs_raw_rt; "
                "DROP TABLE IF EXISTS tmp_gtfs_halo_r8; DROP TABLE IF EXISTS tmp_gtfs_mag_ring9; "
                "DROP TABLE IF EXISTS tmp_gtfs_magnet_routes; DROP TABLE IF EXISTS tmp_gtfs_stop_links;"
            )
        log_perf("15.1 Lean GTFS Snapping & Transit Nuisances Res 12", t0, "enrich_gtfs_layer_res12", conn=self.conn)

        if reports_out_dir is not None and bool(self.config["enrich_gtfs_layer_res12.export_ascii_reports"]):
            _, rep_txt = self.generate_enrich_gtfs_audit_report(reports_out_dir, out_features_table, out_nuisances_table)
            return [rep_txt]
        return []
