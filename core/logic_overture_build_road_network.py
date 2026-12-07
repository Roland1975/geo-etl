# core/logic_overture_build_road_network.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.base_processor import BaseProcessor
from core.mixins.overture_build_road_network import OvertureRoadNetworkAuditMixin
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_ROAD_SQL_DIR = Path("core/sql/overture_build_road_network")
_STAGE_ID = "overture_build_road_network"


class OvertureRoadNetworkProcessor(OvertureRoadNetworkAuditMixin, BaseProcessor):
    """
    [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-52]
    OVERTURE Stage 48: Dataset-scoped Overture-only 1:N road topology, 1:1 H3 Res 12 road magnets
    (QGIS WKB preserved), 0D L1..L5 divisions lookup and Res 11 highway access targets.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        road_network_memory_limit_gb: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        raw_mem = (
            int(road_network_memory_limit_gb)
            if road_network_memory_limit_gb is not None
            else int(self.config[f"{_STAGE_ID}.road_network_memory_limit_gb"])
        )
        self.road_network_memory_limit_gb: int = max(1, raw_mem)
        self.conn.execute(f"SET memory_limit = '{self.road_network_memory_limit_gb}GB'")

    @staticmethod
    def _name_exprs(desc: Dict[str, str]) -> Tuple[str, str, str, str]:
        if "names" not in desc:
            return "NULL::VARCHAR", "NULL::VARCHAR", "NULL::VARCHAR", "FALSE"
        if "common" in desc["names"].lower():
            n_fr = "COALESCE(NULLIF(TRIM(element_at(names.common, 'fr')[1]), ''), CASE WHEN strpos(COALESCE(names.primary, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(names.primary, ' - ', 1)), '') ELSE NULLIF(TRIM(names.primary), '') END)"
            n_nl = "COALESCE(NULLIF(TRIM(element_at(names.common, 'nl')[1]), ''), CASE WHEN strpos(COALESCE(names.primary, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(names.primary, ' - ', 2)), '') ELSE NULLIF(TRIM(names.primary), '') END)"
            return "names.primary", n_fr, n_nl, "(COALESCE(NULLIF(TRIM(names.primary), ''), NULLIF(TRIM(element_at(names.common, 'fr')[1]), ''), NULLIF(TRIM(element_at(names.common, 'nl')[1]), '')) IS NOT NULL)"
        n_fr = "CASE WHEN strpos(COALESCE(names.primary, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(names.primary, ' - ', 1)), '') ELSE NULLIF(TRIM(names.primary), '') END"
        n_nl = "CASE WHEN strpos(COALESCE(names.primary, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(names.primary, ' - ', 2)), '') ELSE NULLIF(TRIM(names.primary), '') END"
        return "names.primary", n_fr, n_nl, "(NULLIF(TRIM(names.primary), '') IS NOT NULL)"

    def _describe_raw(self, raw_expr: str) -> Tuple[Dict[str, str], str, str, str]:
        desc = {str(r[0]): str(r[1]) for r in self.conn.execute(f"DESCRIBE FROM {raw_expr}").fetchall()}
        geom_wgs = "ST_GeomFromWKB(geometry)" if desc["geometry"].upper() == "BLOB" else "geometry"
        geom_m = f"ST_Transform({geom_wgs}, 'OGC:CRS84', '{self.metric_crs}', true)"
        h3_r9 = f"COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid({geom_wgs})), ST_X(ST_Centroid({geom_wgs})), 9), 0)::BIGINT"
        return desc, geom_wgs, geom_m, h3_r9

    def _normalize_road_inputs(
        self,
        raw_roads_expr: str,
        div_bridge_expr: str,
        div_contour_exprs: Dict[int, str],
        cfg: Dict[str, Any],
    ) -> Optional[Dict[str, str]]:
        flt_cfg = cfg["flt_cfg"]
        rd_desc, _, rd_gm, rd_h9 = self._describe_raw(raw_roads_expr)
        r_np, r_nf, r_nn, r_hn = self._name_exprs(rd_desc)
        r_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in rd_desc else "'unclassified'"
        r_sub = "LOWER(TRIM(CAST(subclass AS VARCHAR)))" if "subclass" in rd_desc else "NULL::VARCHAR"
        r_allow = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["allowed_dim1_pipe"], lowercase=True)
        r_misc = [f"'name': {r_np}", f"'name_fr': {r_nf}", f"'name_nl': {r_nn}", f"'class': {r_cls}", f"'subclass': {r_sub}"] + [
            f"'{k}': {k}" for k in ("connectors", "road_surface", "access_restrictions", "speed_limits") if k in rd_desc
        ]
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_ov_raw_roads AS "
            f"SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {rd_h9} AS h3_cell, {r_hn}::BOOLEAN AS has_name, "
            f"ST_Multi({rd_gm})::GEOMETRY('{self.metric_crs}') AS geometry, {{ {', '.join(r_misc)} }} AS misc "
            f"FROM {raw_roads_expr} WHERE geometry IS NOT NULL AND {r_cls} IN ({r_allow})"
        )
        if int((self.conn.execute("SELECT COUNT(*) FROM tmp_ov_raw_roads").fetchone() or (0,))[0]) == 0:
            return None

        b_cols = self.get_relation_columns(div_bridge_expr) if div_bridge_expr else []
        if b_cols and "country_iso2" in b_cols:
            div_tb = ", division_id ASC" if "division_id" in b_cols else ""
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_road_cell_country AS "
                f"SELECT h3_cell::BIGINT AS cell_r9, UPPER(TRIM(country_iso2))::VARCHAR AS country_iso2 "
                f"FROM {div_bridge_expr} WHERE h3_cell > 0 AND country_iso2 IS NOT NULL "
                f"QUALIFY row_number() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 3 THEN 2 WHEN 2 THEN 3 ELSE 4 END ASC{div_tb}) = 1"
            )
            b_sel = ", ".join(c if c in b_cols else f"NULL::VARCHAR AS {c}" for c in ("country_iso2", "region_scope", "language_zone"))
            b_nm = ", ".join(c if c in b_cols else f"NULL::VARCHAR AS {c}" for c in ("name_de", "name_lb", "name_local"))
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_toi_div_bridge AS "
                f"SELECT h3_cell, hierarchy_level, division_id, {b_sel}, name, name_fr, name_nl, {b_nm} FROM {div_bridge_expr}"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_road_cell_country AS SELECT 0::BIGINT AS cell_r9, ''::VARCHAR AS country_iso2 WHERE 1=0")
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_toi_div_bridge AS SELECT 0::BIGINT AS h3_cell, 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, NULL::VARCHAR AS country_iso2, NULL::VARCHAR AS region_scope, NULL::VARCHAR AS language_zone, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::VARCHAR AS name_de, NULL::VARCHAR AS name_lb, NULL::VARCHAR AS name_local WHERE 1=0")

        c_unions: List[str] = []
        for lvl, c_expr in div_contour_exprs.items():
            c_cols = self.get_relation_columns(c_expr)
            if not c_cols or "geometry" not in c_cols:
                continue
            g_row = self.conn.execute(f"DESCRIBE SELECT geometry FROM {c_expr}").fetchone()
            if not g_row or not str(g_row[1]).startswith("GEOMETRY"):
                continue
            c_iso = "country AS country_iso2" if "country" in c_cols else ("country_iso2" if "country_iso2" in c_cols else "NULL::VARCHAR AS country_iso2")
            c_reg = "region AS region_scope" if "region" in c_cols else ("region_scope" if "region_scope" in c_cols else "NULL::VARCHAR AS region_scope")
            c_lz = "language_zone" if "language_zone" in c_cols else "NULL::VARCHAR AS language_zone"
            c_opt = ", ".join(c if c in c_cols else f"NULL::VARCHAR AS {c}" for c in ("name_de", "name_lb", "name_local"))
            c_unions.append(f"SELECT {lvl}::INTEGER AS hierarchy_level, division_id, {c_iso}, {c_reg}, {c_lz}, name, name_fr, name_nl, {c_opt}, geometry FROM {c_expr} WHERE geometry IS NOT NULL")
        c_sql = (
            " UNION ALL ".join(c_unions)
            if c_unions
            else f"SELECT 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, NULL::VARCHAR AS country_iso2, NULL::VARCHAR AS region_scope, NULL::VARCHAR AS language_zone, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::VARCHAR AS name_de, NULL::VARCHAR AS name_lb, NULL::VARCHAR AS name_local, NULL::GEOMETRY('{self.metric_crs}') AS geometry WHERE 1=0"
        )
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_div_contours_all AS {c_sql}")

        def_c = str(self.config["global.default_country_iso2"]).strip().upper().replace("'", "''")
        has_spd_unit = "speed_limits" in rd_desc and "unit" in rd_desc["speed_limits"].lower()
        raw_spd = (
            'CASE WHEN LOWER(TRIM(COALESCE(CAST(misc.speed_limits[1].max_speed.unit AS VARCHAR), \'\'))) = \'mph\' '
            'THEN CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE) * 1.60934) AS SMALLINT) '
            'ELSE CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS SMALLINT) END'
            if has_spd_unit
            else ('CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS SMALLINT)' if "speed_limits" in rd_desc else "NULL::SMALLINT")
        )
        eff_rc = f"(CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['axis_in']}) AND LOWER(COALESCE(CAST(misc.subclass AS VARCHAR), '')) = 'link' THEN LOWER(CAST(misc.class AS VARCHAR)) || '_link' ELSE LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) END)"
        speed_e = f"COALESCE({raw_spd}, (SELECT cs.speed_kmh FROM tmp_road_country_speeds cs WHERE cs.road_class = {eff_rc} AND cs.country_iso2 = COALESCE((SELECT cc.country_iso2 FROM tmp_road_cell_country cc WHERE cc.cell_r9 = h3_cell::BIGINT LIMIT 1), '{def_c}') LIMIT 1))"
        cobble_e = f"COALESCE(LOWER(CAST(misc.road_surface[1].\"value\" AS VARCHAR)) IN ({cfg['cobble_in']}), FALSE)" if "road_surface" in rd_desc else "FALSE"
        flow_e = (
            "CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) = 'pedestrian' THEN 'PEDESTRIAN_ONLY' "
            "WHEN len(list_filter(COALESCE(misc.access_restrictions, []), lambda x: LOWER(COALESCE(x.access_type, '')) = 'denied' AND LOWER(COALESCE(x.\"when\".heading, '')) = 'forward')) > 0 THEN 'ONEWAY_REV' "
            "WHEN len(list_filter(COALESCE(misc.access_restrictions, []), lambda x: LOWER(COALESCE(x.access_type, '')) = 'denied' AND LOWER(COALESCE(x.\"when\".heading, '')) = 'backward')) > 0 THEN 'ONEWAY_FWD' ELSE 'TWOWAY' END"
            if "access_restrictions" in rd_desc
            else "CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) = 'pedestrian' THEN 'PEDESTRIAN_ONLY' ELSE 'TWOWAY' END"
        )
        conn_e = "list_transform(COALESCE(misc.connectors, []), lambda x: CAST(x.connector_id AS VARCHAR))" if "connectors" in rd_desc else "[]::VARCHAR[]"
        return {"flow_dir_expr": flow_e, "conn_ids_expr": conn_e, "speed_expr": speed_e, "cobble_expr": cobble_e}

    def process_overture_road_network(
        self,
        raw_roads_expr: str,
        div_bridge_expr: str,
        div_contour_exprs: Dict[int, str],
        out_tables: Dict[str, str],
    ) -> Dict[str, int]:
        """[REG-DL-03] [REG-SUPER-01] Builds the 4 Phase 1 road network GeoParquet tables (2 QGIS WKB, 2 scalar)."""
        t0 = time.time()
        cfg = self.load_road_network_cfgs()
        road_meta = self._normalize_road_inputs(raw_roads_expr, div_bridge_expr, div_contour_exprs, cfg)
        if road_meta is None:
            self.conn.execute("DROP TABLE IF EXISTS tmp_ov_raw_roads;")
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}

        sql_01 = (_OV_ROAD_SQL_DIR / "01_ov_roads_and_magnets.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            sql_01,
            road_id_expr="entity_id",
            flow_dir_expr=road_meta["flow_dir_expr"],
            conn_ids_expr=road_meta["conn_ids_expr"],
            st_fr_expr="NULLIF(TRIM(COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))), '')",
            st_nl_expr="NULLIF(TRIM(COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))), '')",
            speed_expr=road_meta["speed_expr"],
            cobble_expr=road_meta["cobble_expr"],
            road_src_expr="tmp_ov_raw_roads",
            exclude_road_subclasses_in=cfg["exclude_road_subclasses_in"],
            road_densify_step_m=float(self.config[f"{_STAGE_ID}.road_densify_step_m"]),
            true_intersection_max_dist_m=float(self.config[f"{_STAGE_ID}.true_intersection_max_dist_m"]),
            hw_id_expr="entity_id",
            hw_road_expr="tmp_ov_raw_roads",
            div_bridge_expr="tmp_toi_div_bridge",
        ))
        self.conn.execute(
            "DROP TABLE IF EXISTS tmp_ov_raw_roads; DROP TABLE IF EXISTS tmp_div_contours_all; "
            "DROP TABLE IF EXISTS tmp_toi_div_bridge; DROP TABLE IF EXISTS tmp_road_cell_country;"
        )
        if int((self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone() or (0,))[0]) == 0:
            self.conn.execute("DROP TABLE IF EXISTS tmp_road_magnets;")
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}
        for qgis_cid in ("ov_road_topology_res12", "ov_road_magnets_res12"):
            enforce_strict_multipart_geometry(self.conn, out_tables[qgis_cid], "geometry", "MULTIPOINT")
        self.conn.execute("DROP TABLE IF EXISTS tmp_road_magnets;")
        log_perf("48.1 Overture Roads, 1:1 Magnets, 0D Divisions & Highway Targets", t0, _STAGE_ID, conn=self.conn)
        return {
            cid: int((self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone() or (0,))[0])
            for cid, tbl in out_tables.items()
        }
