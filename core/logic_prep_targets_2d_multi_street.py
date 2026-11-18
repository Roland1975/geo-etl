# core/logic_prep_targets_2d_multi_street.py
# VERSION ID: 04

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.prep_targets_2d_multi_street import PrepTargets2dMultiAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_MULTI_2D_SQL_DIR = Path("core/sql/prep_targets_2d_multi_street")

__all__ = ["PrepTargets2dMultiStreetProcessor"]


class PrepTargets2dMultiStreetProcessor(PrepTargets2dMultiAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    1NF 2D Multi-Street Polygon Routing Targets (3 Entry Strategies & sn_perim_tiers R1/R2@Res11, R3@Res10, zero h3_res12).
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._routing_tuples_2d_sn_cfg_cache: Optional[Dict[str, Dict[str, str]]] = None

    def _create_all_empty_outputs(self, out_targets_2d_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_targets_2d_table}")
        self.create_empty_contract_relation(
            out_targets_2d_table, ParquetContractValidator.get_targets_2d_multi_street_contract(), is_view=False
        )

    def _prepare_2d_multi_sources(
        self,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        magnet_features_expr: Optional[str],
    ) -> int:
        """1. Prepares tmp_2d_master_polys, tmp_2d_addresses, tmp_2d_segments, and tmp_2d_terminal_r11 in EPSG:3812."""
        bld_src = (
            ent_bld_expr
            if (ent_bld_expr and self.get_relation_columns(ent_bld_expr))
            else (flt_tables["buildings_building"] if "buildings_building" in flt_tables else "")
        )
        lu_src = flt_tables["base_land_use"] if "base_land_use" in flt_tables else ""
        addr_src = flt_tables["addresses_address"] if "addresses_address" in flt_tables else ""
        seg_src = flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else ""

        geom_unions: List[str] = []
        for role_lbl, pfx, src_expr in (("BUILDING", "bld_", bld_src), ("LAND_USE", "lu_", lu_src)):
            cols = self.get_relation_columns(src_expr) if src_expr else []
            if not cols or "geometry" not in cols:
                continue
            id_e = self.resolve_entity_id_expr(src_expr, cols=cols)
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {src_expr}").fetchone() if "misc" in cols else None
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            sub_e = "COALESCE(NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), ''), 'unclassified')" if "subtype" in m_keys else "'unclassified'::VARCHAR"
            cls_e = "COALESCE(NULLIF(TRIM(CAST(misc.class AS VARCHAR)), ''), 'unclassified')" if "class" in m_keys else "'unclassified'::VARCHAR"
            nm_e = "COALESCE(NULLIF(TRIM(CAST(misc.name_fr AS VARCHAR)), ''), NULLIF(TRIM(CAST(misc.name AS VARCHAR)), ''))" if "name_fr" in m_keys else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
            geom_unions.append(
                f"SELECT {id_e}::VARCHAR AS entity_id, '{role_lbl}'::VARCHAR AS entity_role, "
                f"FIRST({sub_e}) AS raw_pcat, FIRST({cls_e}) AS raw_scat, "
                f"LOWER(REGEXP_REPLACE('{pfx}' || FIRST({sub_e}) || '__' || FIRST({cls_e}), '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS raw_slug, "
                f"FIRST({nm_e}) AS raw_label, ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('EPSG:3812') AS poly_geom "
                f"FROM {src_expr} WHERE geometry IS NOT NULL GROUP BY 1"
            )
        if not geom_unions:
            return 0
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_2d_raw_geoms AS " + " UNION ALL ".join(geom_unions))

        has_feat = bool(magnet_features_expr and self.get_relation_columns(magnet_features_expr))
        feat_cte = (
            f"SELECT entity_id, FIRST(entity_role) AS entity_role, FIRST(primary_cat) AS primary_cat, "
            f"FIRST(secondary_cat) AS secondary_cat, FIRST(tuple_slug) AS tuple_slug, "
            f"FIRST(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''))) AS feat_label "
            f"FROM {magnet_features_expr} WHERE entity_role IN ('BUILDING', 'LAND_USE') GROUP BY 1"
            if has_feat
            else "SELECT ''::VARCHAR AS entity_id, ''::VARCHAR AS entity_role, ''::VARCHAR AS primary_cat, ''::VARCHAR AS secondary_cat, ''::VARCHAR AS tuple_slug, NULL::VARCHAR AS feat_label WHERE 1=0"
        )
        q_polys = (
            f"CREATE OR REPLACE TEMP TABLE tmp_2d_master_polys AS WITH feat_meta AS ({feat_cte}), merged AS ("
            f"SELECT g.entity_id, COALESCE(NULLIF(f.entity_role, ''), g.entity_role) AS entity_role, "
            f"COALESCE(NULLIF(f.primary_cat, ''), g.raw_pcat) AS primary_cat, COALESCE(NULLIF(f.secondary_cat, ''), g.raw_scat) AS secondary_cat, "
            f"COALESCE(NULLIF(f.tuple_slug, ''), g.raw_slug) AS tuple_slug, "
            f"COALESCE(f.feat_label, g.raw_label, COALESCE(NULLIF(f.tuple_slug, ''), g.raw_slug))::VARCHAR AS label, g.poly_geom "
            f"FROM tmp_2d_raw_geoms g LEFT JOIN feat_meta f ON g.entity_id = f.entity_id) "
            f"SELECT m.entity_id, m.entity_role, m.primary_cat, m.secondary_cat, m.tuple_slug, m.label, "
            f"TRIM(cfg.entry_strategy)::VARCHAR AS entry_strategy, COALESCE(TRY_CAST(cfg.area_overflow_m2 AS DOUBLE), 10000.0)::DOUBLE AS area_overflow_m2, "
            f"COALESCE(TRY_CAST(cfg.overflow_target_res AS SMALLINT), 10)::SMALLINT AS overflow_target_res, "
            f"TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m, TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m, "
            f"m.poly_geom, ST_Boundary(ST_SimplifyPreserveTopology(m.poly_geom, 0.5)) AS bnd_geom, ROUND(ST_Area(m.poly_geom), 2)::DOUBLE AS area_m2, "
            f"ST_XMin(m.poly_geom) AS xmin, ST_XMax(m.poly_geom) AS xmax, ST_YMin(m.poly_geom) AS ymin, ST_YMax(m.poly_geom) AS ymax "
            f"FROM merged m JOIN tmp_cfg_routing_tuples_2d_sn cfg ON m.tuple_slug = TRIM(cfg.tuple_slug) "
            f"WHERE UPPER(TRIM(cfg.geom_family)) = '2D_POLY' AND LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) = 'STRATUM_0_DISCRETE_POLE' AND m.poly_geom IS NOT NULL AND ST_IsEmpty(m.poly_geom) = FALSE"
        )
        self.conn.execute(q_polys)

        if has_feat:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_2d_terminal_r11 AS "
                f"SELECT DISTINCT h3_res11::BIGINT AS h3_res11, TRUE AS has_terminal_node "
                f"FROM {magnet_features_expr} "
                f"WHERE h3_res11 > 0 AND LOWER(COALESCE(secondary_cat, '')) IN ('train_station', 'stop_rail', 'aerodrome', 'airport')"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_2d_terminal_r11 AS SELECT 0::BIGINT AS h3_res11, FALSE AS has_terminal_node WHERE 1=0")

        a_cols = self.get_relation_columns(addr_src) if addr_src else []
        if a_cols and "geometry" in a_cols:
            a_id_e = self.resolve_entity_id_expr(addr_src, cols=a_cols)
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_2d_addresses AS "
                f"SELECT {a_id_e}::VARCHAR AS addr_id, ST_Centroid(geometry) AS pt_3812, "
                f"ST_X(ST_Centroid(geometry)) AS ax, ST_Y(ST_Centroid(geometry)) AS ay "
                f"FROM {addr_src} WHERE geometry IS NOT NULL"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_2d_addresses AS "
                "SELECT ''::VARCHAR AS addr_id, NULL::GEOMETRY('EPSG:3812') AS pt_3812, 0.0::DOUBLE AS ax, 0.0::DOUBLE AS ay WHERE 1=0"
            )

        s_cols = self.get_relation_columns(seg_src) if seg_src else []
        if s_cols and "geometry" in s_cols:
            s_id_e = self.resolve_entity_id_expr(seg_src, cols=s_cols)
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_2d_segments AS "
                f"SELECT {s_id_e}::VARCHAR AS seg_id, geometry, "
                f"ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax "
                f"FROM {seg_src} WHERE geometry IS NOT NULL"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_2d_segments AS "
                "SELECT ''::VARCHAR AS seg_id, NULL::GEOMETRY('EPSG:3812') AS geometry, 0.0::DOUBLE AS xmin, 0.0::DOUBLE AS xmax, 0.0::DOUBLE AS ymin, 0.0::DOUBLE AS ymax WHERE 1=0"
            )
        res_p = self.conn.execute("SELECT COUNT(*) FROM tmp_2d_master_polys").fetchone()
        return int(res_p[0]) if res_p else 0

    def _build_multi_street_targets(
        self,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        road_topo_expr: Optional[str],
        magnet_features_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_targets_2d_table: str,
    ) -> int:
        """1. Executes 01_poly_perimeter_candidates.sql and 02_multi_street_tiers.sql."""
        self.get_routing_tuples_2d_multi_cfg()
        t_cols = self.get_relation_columns(road_topo_expr) if road_topo_expr else []
        o_cols = self.get_relation_columns(origins_res11_expr) if origins_res11_expr else []
        if not t_cols and not o_cols:
            return 0
        if self._prepare_2d_multi_sources(ent_bld_expr, flt_tables, magnet_features_expr) == 0:
            return 0

        if t_cols and "geometry" in t_cols:
            topo_src = str(road_topo_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_2d_sn_topo", ParquetContractValidator.get_road_topology_res12_contract(), is_view=True
            )
            topo_src = "tmp_empty_2d_sn_topo"

        if o_cols and "origin_res11" in o_cols:
            orig_src = str(origins_res11_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_2d_sn_orig", ParquetContractValidator.get_origins_res11_contract(), is_view=True
            )
            orig_src = "tmp_empty_2d_sn_orig"

        s1 = (_MULTI_2D_SQL_DIR / "01_poly_perimeter_candidates.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                road_topo_expr=topo_src,
                origins_res11_expr=orig_src,
                facade_max_dist_m=float(self.config["prep_targets_2d_multi_street.facade_max_dist_m"]),
                courtyard_fallback_max_dist_m=float(self.config["prep_targets_2d_multi_street.courtyard_fallback_max_dist_m"]),
                bosa_door_max_dist_m=float(self.config["prep_targets_2d_multi_street.bosa_door_max_dist_m"]),
                path_crossing_max_dist_m=float(self.config["prep_targets_2d_multi_street.path_crossing_max_dist_m"]),
            )
        )
        s2 = (_MULTI_2D_SQL_DIR / "02_multi_street_tiers.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(s2, out_targets_2d_table=out_targets_2d_table))
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_targets_2d_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_targets_2d_multi_street(
        self,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        road_topo_expr: Optional[str],
        magnet_features_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_targets_2d_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes multi-street 2D polygon target qualification (3 entry strategies & sn_perim_tiers)."""
        t0 = time.time()
        with heartbeat_monitor("34.1 2D Multi-Street Polygon Targets (sn_perim_tiers)", "prep_targets_2d_multi_street"):
            if self._build_multi_street_targets(
                ent_bld_expr, flt_tables, road_topo_expr, magnet_features_expr, origins_res11_expr, out_targets_2d_table
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in prep_targets_2d_multi_street.")
                self._create_all_empty_outputs(out_targets_2d_table)
                return []
        log_perf(
            "34.1 2D Multi-Street Polygon Targets (sn_perim_tiers)",
            t0,
            "prep_targets_2d_multi_street",
            conn=self.conn,
        )

        export_key = (
            "prep_targets_2d_multi_street.export_ascii_reports"
            if "prep_targets_2d_multi_street.export_ascii_reports" in self.config
            else "global.export_parquet"
        )
        if bool(self.config[export_key]) and reports_out_dir is not None:
            _, rep_txt = self.generate_prep_targets_2d_multi_audit_report(reports_out_dir, out_targets_2d_table)
            return [rep_txt]
        return []
