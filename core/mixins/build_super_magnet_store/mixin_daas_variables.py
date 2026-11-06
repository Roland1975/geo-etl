# core/mixins/build_super_magnet_store/mixin_daas_variables.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin

_MAG_SQL_DIR = Path("core/sql/super_magnet")


class MagnetDaasVariablesMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01] & [GLOBAL-ARC-25] Computes the 24 DaaS urban/socio-economic variables
    and 4 confidence scores across H3 Res 9 and H3 Res 12 road magnets.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _build_daas_morpho_and_road_canopy(
        self, flt_tables: Dict[str, str], road_src_expr: str
    ) -> None:
        """
        1. Executes the 4-tier 3D height/floor cascade and aggregates H3 Res 9 urban morphology.
        2. Computes calm_street_ratio, traffic_stress_index, dead_end_node_ratio, cobblestone_ratio & true_canopy_ratio.
        """
        r9_area = float(self.config["build_super_magnet_store.h3_res9_avg_area_m2"])
        fl_h = float(self.config["build_super_magnet_store.default_floor_height_m"])
        u_area = float(self.config["build_super_magnet_store.gross_area_per_unit_m2"])

        s10 = (_MAG_SQL_DIR / "10_daas_morpho_3d.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s10.format(
                default_floor_height_m=fl_h,
                gross_area_per_unit_m2=u_area,
                h3_res9_avg_area_m2=r9_area,
            )
        )

        r_cols = self.get_relation_columns(road_src_expr)
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
        if "connectors" in m_keys:
            dead_cte = (
                f"SELECT h3_cell AS h3_res9, ROUND(COALESCE(COUNT(*) FILTER (WHERE deg = 1)::DOUBLE / NULLIF(COUNT(*), 0), 0.0), 4) AS dead_end_node_ratio "
                f"FROM (SELECT FIRST(h3_cell) AS h3_cell, c.connector_id, COUNT(DISTINCT id) AS deg "
                f"FROM (SELECT id, h3_cell, unnest(misc.connectors) AS c FROM {road_src_expr} WHERE misc.connectors IS NOT NULL) "
                f'WHERE c."at" IN (0.0, 1.0) GROUP BY c.connector_id) GROUP BY h3_cell'
            )
        else:
            dead_cte = "SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS dead_end_node_ratio WHERE 1=0"

        empty_poly = "(SELECT 0::BIGINT AS h3_cell, NULL::GEOMETRY('EPSG:3812') AS geometry, {'subtype': NULL, 'class': NULL} AS misc WHERE 1=0)"
        lu_expr = flt_tables["base_land_use"] if "base_land_use" in flt_tables else empty_poly
        wt_expr = flt_tables["base_water"] if "base_water" in flt_tables else empty_poly

        s11 = (_MAG_SQL_DIR / "11_daas_road_canopy.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s11.format(
                dead_end_cte_sql=dead_cte,
                flt_lu_expr=lu_expr,
                flt_water_expr=wt_expr,
                h3_res9_avg_area_m2=r9_area,
            )
        )

    def _build_daas_nuisance_and_socio_poi(
        self,
        flt_tables: Dict[str, str],
        clip_road_expr: Optional[str],
        out_highway_targets_table: str,
    ) -> float:
        """
        1. Materializes highway_access_targets and computes the 5 Euclidean nuisance distances.
        2. Computes POI Shannon entropy, independent ratio, brand affluence score, and Ring-3 gradient.
        """
        empty_road = "(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, NULL::GEOMETRY('EPSG:3812') AS geometry, {'class': NULL, 'route_type': NULL} AS misc WHERE 1=0)"
        hw_expr = clip_road_expr if (clip_road_expr and self.get_relation_columns(clip_road_expr)) else (flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else empty_road)
        hw_id = self.resolve_entity_id_expr(hw_expr) if self.get_relation_columns(hw_expr) else "id"
        rt_expr = flt_tables["transit_route"] if "transit_route" in flt_tables else empty_road
        fb = self.config["build_super_magnet_store.default_nuisance_fallbacks_m"]

        s12 = (_MAG_SQL_DIR / "12_daas_nuisance_targets.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s12.format(
                out_highway_targets_table=out_highway_targets_table,
                hw_id_expr=hw_id, hw_road_expr=hw_expr, flt_route_expr=rt_expr,
                fb_mw=float(fb["motorway"]), fb_pr=float(fb["primary"]),
                fb_rl=float(fb["rail"]), fb_in=float(fb["industrial"]), fb_nl=float(fb["nightlife"]),
            )
        )

        prem_list = [str(x).lower().replace("'", "''") for x in self.config["build_super_magnet_store.premium_chains"]]
        disc_list = [str(x).lower().replace("'", "''") for x in self.config["build_super_magnet_store.discount_chains"]]
        prem_cond = " OR ".join(f"strpos(c.clean_label, '{w}') > 0" for w in prem_list) if prem_list else "FALSE"
        disc_cond = " OR ".join(f"strpos(c.clean_label, '{w}') > 0" for w in disc_list) if disc_list else "FALSE"
        scores = self.config["build_super_magnet_store.affluence_scores"]
        sc_neutral = float(scores["neutral"])

        s13 = (_MAG_SQL_DIR / "13_daas_socio_poi.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s13.format(
                min_chain_occurrences=int(self.config["build_super_magnet_store.min_chain_occurrences"]),
                premium_cond_sql=f"({prem_cond})",
                discount_cond_sql=f"({disc_cond})",
                score_premium=float(scores["premium"]),
                score_discount=float(scores["discount"]),
                score_neutral=sc_neutral,
            )
        )
        return sc_neutral
