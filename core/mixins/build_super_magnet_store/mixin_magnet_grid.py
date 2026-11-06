# core/mixins/build_super_magnet_store/mixin_magnet_grid.py
# VERSION ID: 05

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin

_MAG_SQL_DIR = Path("core/sql/build_super_magnet_store")


class MagnetGridMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-49] Micro-Brique 18.1: Builds 1:1 H3 Res 12 road magnets,
    0D Point-in-Polygon xxh64 division lookups, and deduplicated highway_access_targets.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def _register_magnet_lexical_macro_on(
        target_conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]
    ) -> str:
        """
        1. Compiles FR/NL street prefixes and suffixes into DuckDB norm_lex(s) macro on target_conn.
        2. Returns the SQL CASE expression for legal speed defaults by road class.
        """
        prefixes = [
            str(p).strip().lower()
            for p in config["build_super_magnet_store.street_prefixes_fr_nl"]
            if str(p).strip()
        ]
        suffixes = [
            str(s).strip().lower()
            for s in config["build_super_magnet_store.street_suffixes_nl"]
            if str(s).strip()
        ]
        pref_re = "^(" + "|".join(sorted(prefixes, key=len, reverse=True)) + ")\\b\\s*" if prefixes else "^$"
        suff_re = "\\s*(" + "|".join(sorted(suffixes, key=len, reverse=True)) + ")\\b$" if suffixes else "^$"
        macro_sql = (
            f"CREATE OR REPLACE MACRO norm_lex(s) AS ("
            f"TRIM(regexp_replace(regexp_replace(regexp_replace(regexp_replace("
            f"strip_accents(LOWER(COALESCE(s, ''))), "
            f"'\\b(de|du|des|la|le|les|l|d|van|den|der|het|ter|ten)\\b', ' ', 'g'), "
            f"'[^a-z0-9]+', ' ', 'g'), '{pref_re}', ''), '{suff_re}', '')));"
        )
        target_conn.execute(macro_sql)
        speeds = config["build_super_magnet_store.legal_speed_defaults_kmh"]
        cases = " ".join(f"WHEN road_class = '{k}' THEN {int(v)}" for k, v in speeds.items())
        return f"CASE {cases} ELSE 30 END"

    def _build_magnets_and_divisions(
        self: Any,
        road_src_expr: str,
        div_bridge_expr: Optional[str],
        div_contour_exprs: Dict[int, str],
        out_highway_targets_table: str = "out_hw_targets",
    ) -> int:
        """
        1. Merges habitable road segments and projects 1:1 H3 Res 12 road magnets via ST_ClosestPoint.
        2. Resolves 0D xxh64 divisions and materializes deduplicated highway_access_targets.
        """
        default_speed_sql = self._register_magnet_lexical_macro_on(self.conn, self.config)
        r_cols = self.get_relation_columns(road_src_expr)
        if not r_cols or "geometry" not in r_cols:
            return 0
        road_id_expr = self.resolve_entity_id_expr(road_src_expr, cols=r_cols)
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()

        st_fr = "NULLIF(TRIM(COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))), '')" if "name_fr" in m_keys else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
        st_nl = "NULLIF(TRIM(COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))), '')" if "name_nl" in m_keys else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
        speed_e = 'TRY_CAST(misc.speed_limits[1].max_speed."value" AS SMALLINT)' if "speed_limits" in m_keys else "NULL::SMALLINT"
        cobble_e = 'COALESCE(LOWER(CAST(misc.road_surface[1]."value" AS VARCHAR)) IN (\'cobblestone\', \'sett\', \'unhewn_cobblestone\', \'paving_stones\'), FALSE)' if "road_surface" in m_keys else "FALSE"

        c_unions = [
            f"SELECT {lvl}::INTEGER AS hierarchy_level, division_id, name, name_fr, name_nl, geometry FROM {c_expr}"
            for lvl, c_expr in div_contour_exprs.items() if self.get_relation_columns(c_expr)
        ]
        c_sql = " UNION ALL ".join(c_unions) if c_unions else "SELECT 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::GEOMETRY('EPSG:3812') AS geometry WHERE 1=0"
        self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_div_contours_all AS {c_sql}")
        br_expr = div_bridge_expr if (div_bridge_expr and self.get_relation_columns(div_bridge_expr)) else "(SELECT 0::BIGINT AS h3_cell, 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl WHERE 1=0)"

        hab_classes = [str(c).strip() for c in self.config["build_super_magnet_store.habitable_roads_classes"] if str(c).strip()]
        hab_in = ", ".join(f"'{c}'" for c in hab_classes) if hab_classes else "'primary', 'secondary', 'tertiary', 'residential', 'unclassified', 'living_street', 'pedestrian'"
        s1 = (_MAG_SQL_DIR / "01_magnets_and_divisions.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                road_id_expr=road_id_expr,
                st_fr_expr=st_fr,
                st_nl_expr=st_nl,
                speed_expr=speed_e,
                cobble_expr=cobble_e,
                road_src_expr=road_src_expr,
                habitable_roads_in=hab_in,
                default_speed_case_sql=default_speed_sql,
                road_densify_step_m=float(self.config["build_super_magnet_store.road_densify_step_m"]),
                div_bridge_expr=br_expr,
                out_highway_targets_table=out_highway_targets_table,
                hw_id_expr=road_id_expr,
                hw_road_expr=road_src_expr,
            )
        )
        res_mags = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        return int(res_mags[0]) if res_mags else 0

    def _get_lpt_sorted_r8_cells(self, flt_tables: Dict[str, str]) -> List[int]:
        """1. Orders active h3_res8 blocks by descending geometric cost (BUILDING + LAND_USE + POI) [GLOBAL-ARC-48]."""
        cost_Selects = [
            f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, COUNT(*) * {w} AS cost FROM {flt_tables[k]} WHERE h3_cell > 0 GROUP BY 1"
            for k, w in (("base_land_use", 5), ("buildings_building", 2), ("places_place", 1))
            if k in flt_tables and self.get_relation_columns(flt_tables[k])
        ]
        cost_union = (
            " UNION ALL ".join(cost_Selects)
            if cost_Selects
            else "SELECT 0::BIGINT AS r8, 0::BIGINT AS cost WHERE 1=0"
        )
        q_lpt = (
            f"WITH m_r8 AS (SELECT h3_res8, COUNT(*) AS n_mag FROM tmp_road_magnets WHERE h3_res8 > 0 GROUP BY 1), "
            f"c_r8 AS (SELECT r8, SUM(cost) AS geom_cost FROM ({cost_union}) GROUP BY 1) "
            f"SELECT m.h3_res8 FROM m_r8 m LEFT JOIN c_r8 c ON m.h3_res8 = c.r8 "
            f"ORDER BY COALESCE(c.geom_cost, 0) DESC, m.n_mag DESC, m.h3_res8 ASC"
        )
        return [int(r[0]) for r in self.conn.execute(q_lpt).fetchall()]
