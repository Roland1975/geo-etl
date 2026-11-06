# core/mixins/build_super_magnet_store/mixin_daas_variables.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin

_MAG_SQL_DIR = Path("core/sql/build_super_magnet_store")


class MagnetDaasVariablesMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01] & [GLOBAL-ARC-25] Micro-Brique 18.3: Computes h3_res8 localized nuisance distances,
    24 DaaS urban/socio-economic variables, 4 confidence scores, division_lookup, and final tables.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _build_daas_morpho_and_road_canopy(
        self: Any,
        road_src_expr: str,
        out_div_lookup_table: str,
        flt_tables: Optional[Dict[str, str]] = None,
    ) -> None:
        """
        1. Executes the BOSA 3D floor cascade and aggregates H3 Res 9 urban morphology.
        2. Computes road stress, dead-end ratio, canopy, h3_res8 nuisance distances, and division_lookup.
        """
        r9_area = float(self.config["build_super_magnet_store.h3_res9_avg_area_m2"])
        fl_h = float(self.config["build_super_magnet_store.default_floor_height_m"])
        u_area = float(self.config["build_super_magnet_store.gross_area_per_unit_m2"])
        speeds = self.config["build_super_magnet_store.legal_speed_defaults_kmh"]
        default_speed_sql = "CASE " + " ".join(f"WHEN road_class = '{k}' THEN {int(v)}" for k, v in speeds.items()) + " ELSE 30 END"

        r_cols = self.get_relation_columns(road_src_expr)
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
        speed_e = 'TRY_CAST(misc.speed_limits[1].max_speed."value" AS INTEGER)' if "speed_limits" in m_keys else "NULL::INTEGER"
        cobble_e = 'COALESCE(LOWER(CAST(misc.road_surface[1]."value" AS VARCHAR)) IN (\'cobblestone\', \'sett\', \'unhewn_cobblestone\', \'paving_stones\'), FALSE)' if "road_surface" in m_keys else "FALSE"
        has_surf_e = "(misc.road_surface IS NOT NULL AND len(misc.road_surface) > 0)" if "road_surface" in m_keys else "FALSE"
        has_spd_e = "(misc.speed_limits IS NOT NULL AND len(misc.speed_limits) > 0)" if "speed_limits" in m_keys else "FALSE"

        if "connectors" in m_keys:
            dead_cte = (
                f"SELECT h3_cell AS h3_res9, ROUND(COALESCE(COUNT(*) FILTER (WHERE deg = 1)::DOUBLE / NULLIF(COUNT(*), 0), 0.0), 4) AS dead_end_node_ratio "
                f"FROM (SELECT FIRST(h3_cell) AS h3_cell, c.connector_id, COUNT(DISTINCT id) AS deg "
                f"FROM (SELECT id, h3_cell, unnest(misc.connectors) AS c FROM {road_src_expr} WHERE misc.connectors IS NOT NULL) "
                f'WHERE c."at" <= 0.001 OR c."at" >= 0.999 GROUP BY c.connector_id) GROUP BY h3_cell'
            )
        else:
            dead_cte = "SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS dead_end_node_ratio WHERE 1=0"

        empty_road = "(SELECT ''::VARCHAR AS id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('EPSG:3812') AS geometry, {'class': NULL, 'route_type': NULL} AS misc WHERE 1=0)"
        rt_expr = (flt_tables["transit_route"] if (flt_tables and "transit_route" in flt_tables) else empty_road)
        fb = self.config["build_super_magnet_store.default_nuisance_fallbacks_m"]

        s5 = (_MAG_SQL_DIR / "05_daas_morpho_road_nuisance.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s5,
                default_floor_height_m=fl_h,
                gross_area_per_unit_m2=u_area,
                h3_res9_avg_area_m2=r9_area,
                speed_expr=speed_e,
                default_speed_case_sql=default_speed_sql,
                cobble_expr=cobble_e,
                has_surf_expr=has_surf_e,
                has_spd_expr=has_spd_e,
                road_src_expr=road_src_expr,
                dead_end_cte_sql=dead_cte,
                hw_road_expr=road_src_expr,
                flt_route_expr=rt_expr,
                fb_mw=float(fb["motorway"]),
                fb_pr=float(fb["primary"]),
                fb_rl=float(fb["rail"]),
                fb_tr=float(fb["tram"]),
                fb_bu=float(fb["bus"]),
                fb_in=float(fb["industrial"]),
                fb_nl=float(fb["nightlife"]),
                out_div_lookup_table=out_div_lookup_table,
            )
        )

    def _build_daas_socio_and_final_tables(
        self: Any, out_magnet_index_table: str, out_magnet_features_table: str
    ) -> None:
        """
        1. Computes Ring-1 smoothed POI Shannon entropy, brand affluence score, and Ring-3 gradient.
        2. Materializes super_magnet_index and super_magnet_features.
        """
        prem_list = [str(x).lower().replace("'", "''") for x in self.config["build_super_magnet_store.premium_chains"]]
        disc_list = [str(x).lower().replace("'", "''") for x in self.config["build_super_magnet_store.discount_chains"]]
        prem_cond = " OR ".join(f"strpos(c.clean_label, '{w}') > 0" for w in prem_list) if prem_list else "FALSE"
        disc_cond = " OR ".join(f"strpos(c.clean_label, '{w}') > 0" for w in disc_list) if disc_list else "FALSE"
        scores = self.config["build_super_magnet_store.affluence_scores"]

        s6 = (_MAG_SQL_DIR / "06_socio_and_final_tables.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s6,
                min_chain_occurrences=int(self.config["build_super_magnet_store.min_chain_occurrences"]),
                premium_cond_sql=f"({prem_cond})",
                discount_cond_sql=f"({disc_cond})",
                score_premium=float(scores["premium"]),
                score_discount=float(scores["discount"]),
                score_neutral=float(scores["neutral"]),
                out_magnet_index_table=out_magnet_index_table,
                out_magnet_features_table=out_magnet_features_table,
            )
        )
