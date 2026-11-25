# core/logic_compute_local_nuisances_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.compute_local_nuisances_res12 import LocalNuisancesAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_NUIS_SQL_DIR = Path("core/sql/compute_local_nuisances_res12")

__all__ = ["ComputeLocalNuisancesRes12Processor"]


class ComputeLocalNuisancesRes12Processor(LocalNuisancesAuditMixin, BaseProcessor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Vectorized H3 Res 8 Halo (k=3) Euclidean Distance Engine for 1D_TRACE, 2D_POLY_BOUNDARY
    (0.0m when ST_Within footprint, ST_Distance to ST_Boundary otherwise) and 0D_POINT_CLUSTER.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_nuisances_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream road magnets are empty [GLOBAL-ARC-14]."""
        self.create_empty_contract_relation(
            out_nuisances_table, ParquetContractValidator.get_magnet_nuisances_res12_contract(), is_view=False
        )

    @staticmethod
    def _pipe_to_sql_in_list(pipe_str: str) -> str:
        vals = [v.strip().lower().replace("'", "''") for v in pipe_str.split("|") if v.strip()]
        return ", ".join(f"'{v}'" for v in vals) if vals else "''"

    def _prepare_nuisance_source_tables(
        self,
        road_magnets_expr: str,
        clip_road_expr: Optional[str],
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        magnet_features_expr: Optional[str],
    ) -> int:
        """1. Prepares normalized temporary tables for magnets, roads, transit routes, polygons, and POIs."""
        if not self.get_relation_columns(road_magnets_expr):
            return 0
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS "
            f"SELECT magnet_id::VARCHAR AS magnet_id, h3_res12::BIGINT AS h3_res12, "
            f"h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8, "
            f"ST_Centroid(geometry)::GEOMETRY('{self.metric_crs}') AS pt_0d_3812, "
            f"ST_X(ST_Centroid(geometry))::DOUBLE AS x_3812, "
            f"ST_Y(ST_Centroid(geometry))::DOUBLE AS y_3812 "
            f"FROM {road_magnets_expr}"
        )
        res_mags = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        n_mags = int(res_mags[0]) if res_mags else 0
        if n_mags == 0:
            return 0
        cfg = self.get_local_nuisances_cfg()
        valid_meas = {"LINE_TRACE_DISTANCE_M", "POLY_BOUNDARY_DISTANCE_M", "POINT_CLUSTER_DISTANCE_M"}
        ini_halo_k = int(self.config["compute_local_nuisances_res12.h3_res8_halo_ring_k"])
        active_cfg = {}
        for col_name, r in cfg.items():
            en_v = r["enabled"].strip().lower()
            if en_v not in {"true", "false"}:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r['enabled']}' for '{col_name}'.")
            if not r["source_stage"].strip() or not r["source_table_or_schema"].strip():
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty source_stage/source_table_or_schema for '{col_name}'.")
            if r["geom_measurement_rule_enum"].strip() not in valid_meas:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid geom_measurement_rule_enum='{r['geom_measurement_rule_enum']}' for '{col_name}'.")
            csv_k = int(r["h3_res8_halo_ring_k"].strip())
            if csv_k != ini_halo_k:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Mismatch h3_res8_halo_ring_k={csv_k} vs INI={ini_halo_k} for '{col_name}'.")
            if not r["extra_poly_classes_pipe"].strip():
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty extra_poly_classes_pipe for '{col_name}'.")
            if en_v == "true":
                active_cfg[col_name] = r
        road_in_sql = self._pipe_to_sql_in_list("|".join(r["filter_values_pipe"] for r in active_cfg.values() if r["filter_sql_rule_enum"] == "ROAD_CLASS_IN"))
        poly_parts = [r["filter_values_pipe"] for r in active_cfg.values() if r["filter_sql_rule_enum"] == "SUBTYPE_OR_CLASS_IN"]
        poly_parts.extend(r["extra_poly_classes_pipe"] for r in active_cfg.values() if r["extra_poly_classes_pipe"].strip().upper() != "NONE")
        poly_in_sql = self._pipe_to_sql_in_list("|".join(poly_parts))

        road_src = (
            clip_road_expr
            if (clip_road_expr and self.get_relation_columns(clip_road_expr))
            else (flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else "")
        )
        if road_src and self.get_relation_columns(road_src):
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_nuis_roads AS "
                f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, "
                f"LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) AS road_class, geometry "
                f"FROM {road_src} WHERE h3_cell > 0 AND geometry IS NOT NULL "
                f"AND LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({road_in_sql})"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_nuis_roads AS "
                f"SELECT 0::BIGINT AS r8, ''::VARCHAR AS road_class, NULL::GEOMETRY('{self.metric_crs}') AS geometry WHERE 1=0"
            )

        rt_src = flt_tables["transit_route"] if "transit_route" in flt_tables else ""
        if rt_src and self.get_relation_columns(rt_src):
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_nuis_routes AS "
                f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, "
                f"LOWER(COALESCE(CAST(misc.route_type AS VARCHAR), '')) AS route_type, geometry "
                f"FROM {rt_src} WHERE h3_cell > 0 AND geometry IS NOT NULL"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_nuis_routes AS "
                f"SELECT 0::BIGINT AS r8, ''::VARCHAR AS route_type, NULL::GEOMETRY('{self.metric_crs}') AS geometry WHERE 1=0"
            )

        poly_unions: List[str] = []
        bld_src = (
            ent_bld_expr
            if (ent_bld_expr and self.get_relation_columns(ent_bld_expr))
            else (flt_tables["buildings_building"] if "buildings_building" in flt_tables else "")
        )
        lu_src = flt_tables["base_land_use"] if "base_land_use" in flt_tables else ""
        for kind_lbl, p_src in (("buildings_building", bld_src), ("base_land_use", lu_src)):
            p_cols = self.get_relation_columns(p_src) if p_src else []
            if not p_cols or "geometry" not in p_cols:
                continue
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {p_src}").fetchone() if "misc" in p_cols else None
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            sub_e = "LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), ''))" if "subtype" in m_keys else "''::VARCHAR"
            cls_e = "LOWER(COALESCE(CAST(misc.class AS VARCHAR), ''))" if "class" in m_keys else "''::VARCHAR"
            r8_e = (
                "unnest(CASE WHEN len(COALESCE(h3_res8, [])) > 0 THEN h3_res8 ELSE [h3_to_parent_macro(h3_cell, 8)] END)::BIGINT"
                if "h3_res8" in p_cols
                else "h3_to_parent_macro(h3_cell, 8)::BIGINT"
            )
            poly_unions.append(
                f"SELECT {r8_e} AS r8, '{kind_lbl}'::VARCHAR AS src_kind, {sub_e} AS sub_cls, {cls_e} AS cls_val, geometry "
                f"FROM {p_src} WHERE h3_cell > 0 AND geometry IS NOT NULL "
                f"AND ({sub_e} IN ({poly_in_sql}) OR {cls_e} IN ({poly_in_sql}))"
            )
        poly_sql = (
            " UNION ALL ".join(poly_unions)
            if poly_unions
            else f"SELECT 0::BIGINT AS r8, ''::VARCHAR AS src_kind, ''::VARCHAR AS sub_cls, ''::VARCHAR AS cls_val, NULL::GEOMETRY('{self.metric_crs}') AS geometry WHERE 1=0"
        )
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_nuis_polys AS {poly_sql}")

        poi_unions: List[str] = []
        if magnet_features_expr and self.get_relation_columns(magnet_features_expr):
            poi_unions.append(
                f"SELECT m.h3_res8 AS r8, LOWER(COALESCE(f.primary_cat, '')) AS cat_1, "
                f"LOWER(COALESCE(f.secondary_cat, '')) AS cat_2, m.pt_0d_3812 AS pt_3812 "
                f"FROM {magnet_features_expr} f JOIN tmp_road_magnets m ON f.h3_res12 = m.h3_res12 "
                f"WHERE f.entity_role = 'POI'"
            )
        poi_src = flt_tables["places_place"] if "places_place" in flt_tables else ""
        if poi_src and self.get_relation_columns(poi_src):
            res_p = self.conn.execute(f"DESCRIBE SELECT misc FROM {poi_src}").fetchone()
            p_keys = set(get_top_level_struct_keys(str(res_p[1]))) if res_p else set()
            c1_e = "LOWER(COALESCE(CAST(misc.category AS VARCHAR), ''))" if "category" in p_keys else "''::VARCHAR"
            c2_e = "LOWER(COALESCE(CAST(misc.basic_category AS VARCHAR), ''))" if "basic_category" in p_keys else "''::VARCHAR"
            poi_unions.append(
                f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, {c1_e} AS cat_1, {c2_e} AS cat_2, ST_Centroid(geometry) AS pt_3812 "
                f"FROM {poi_src} WHERE h3_cell > 0 AND geometry IS NOT NULL"
            )
        poi_sql = (
            " UNION ALL ".join(poi_unions)
            if poi_unions
            else f"SELECT 0::BIGINT AS r8, ''::VARCHAR AS cat_1, ''::VARCHAR AS cat_2, NULL::GEOMETRY('{self.metric_crs}') AS pt_3812 WHERE 1=0"
        )
        self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_nuis_pois AS {poi_sql}")
        return n_mags

    def process_local_nuisances_res12(
        self,
        road_magnets_expr: Optional[str],
        clip_road_expr: Optional[str],
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        magnet_features_expr: Optional[str],
        out_nuisances_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes vectorized h3_res8 halo 1D_TRACE, 2D_POLY_BOUNDARY, and 0D_POINT_CLUSTER distance calculations."""
        t0 = time.time()
        with heartbeat_monitor("20.1 Vectorized h3_res8 Halo Nuisances & Perimeter Distances", "compute_local_nuisances_res12"):
            if not road_magnets_expr or self._prepare_nuisance_source_tables(
                road_magnets_expr, clip_road_expr, ent_bld_expr, flt_tables, magnet_features_expr
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in compute_local_nuisances_res12.")
                self._create_all_empty_outputs(out_nuisances_table)
                return []

            cfg = self.get_local_nuisances_cfg()
            halo_k = int(self.config["compute_local_nuisances_res12.h3_res8_halo_ring_k"])
            rl_extra_raw = cfg["dist_rail_track_m"]["extra_poly_classes_pipe"].strip()
            rl_poly_cls_in = "''" if rl_extra_raw.upper() == "NONE" else self._pipe_to_sql_in_list(rl_extra_raw)
            s1 = (_NUIS_SQL_DIR / "01_local_nuisances_and_perimeters.sql").read_text(encoding="utf-8")
            self.conn.execute(
                self.render_sql(
                    s1,
                    out_nuisances_table=out_nuisances_table,
                    halo_ring_k=halo_k,
                    rl_poly_cls_in=rl_poly_cls_in,
                    mw_vals=self._pipe_to_sql_in_list(cfg["dist_motorway_track_m"]["filter_values_pipe"]),
                    pr_vals=self._pipe_to_sql_in_list(cfg["dist_primary_track_m"]["filter_values_pipe"]),
                    rl_vals=self._pipe_to_sql_in_list(cfg["dist_rail_track_m"]["filter_values_pipe"]),
                    tr_vals=self._pipe_to_sql_in_list(cfg["dist_tram_track_m"]["filter_values_pipe"]),
                    bu_vals=self._pipe_to_sql_in_list(cfg["dist_bus_route_m"]["filter_values_pipe"]),
                    in_vals=self._pipe_to_sql_in_list(cfg["dist_industrial_m"]["filter_values_pipe"]),
                    nl_vals=self._pipe_to_sql_in_list(cfg["dist_nightlife_m"]["filter_values_pipe"]),
                    pk_vals=self._pipe_to_sql_in_list(cfg["dist_park_perim_m"]["filter_values_pipe"]),
                    cp_vals=self._pipe_to_sql_in_list(cfg["dist_campus_perim_m"]["filter_values_pipe"]),
                    ae_vals=self._pipe_to_sql_in_list(cfg["dist_aerodrome_perim_m"]["filter_values_pipe"]),
                    fb_mw=float(cfg["dist_motorway_track_m"]["fallback_max_dist_m"]),
                    fb_pr=float(cfg["dist_primary_track_m"]["fallback_max_dist_m"]),
                    fb_rl=float(cfg["dist_rail_track_m"]["fallback_max_dist_m"]),
                    fb_tr=float(cfg["dist_tram_track_m"]["fallback_max_dist_m"]),
                    fb_bu=float(cfg["dist_bus_route_m"]["fallback_max_dist_m"]),
                    fb_in=float(cfg["dist_industrial_m"]["fallback_max_dist_m"]),
                    fb_nl=float(cfg["dist_nightlife_m"]["fallback_max_dist_m"]),
                    fb_pk=float(cfg["dist_park_perim_m"]["fallback_max_dist_m"]),
                    fb_cp=float(cfg["dist_campus_perim_m"]["fallback_max_dist_m"]),
                    fb_ae=float(cfg["dist_aerodrome_perim_m"]["fallback_max_dist_m"]),
                )
            )
        log_perf(
            "20.1 Vectorized h3_res8 Halo Nuisances & Perimeter Distances",
            t0,
            "compute_local_nuisances_res12",
            conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["compute_local_nuisances_res12.export_ascii_reports"]):
            _, rep_txt = self.generate_local_nuisances_audit_report(reports_out_dir, out_nuisances_table)
            return [rep_txt]
        return []
