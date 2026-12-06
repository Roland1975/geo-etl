# core/logic_overture_build_morphology_store.py

import logging
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.base_processor import BaseProcessor
from core.mixins.overture_build_morphology_store import OvertureMorphologyAuditMixin
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_MORPH_SQL_DIR = Path("core/sql/overture_build_morphology_store")
_STAGE_ID = "overture_build_morphology_store"


class OvertureMorphologyStoreProcessor(OvertureMorphologyAuditMixin, BaseProcessor):
    """
    [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-52]
    OVERTURE Stage 50: Dataset-scoped Overture-only morphology, 0D divisions, 1-M facade snapping, BOSA 3D
    cascade & 7-layer local nuisances (0 GTFS, QGIS WKB preserved on 3 geometric layers).
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, morphology_memory_limit_gb: Optional[int] = None, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        raw_mem = int(morphology_memory_limit_gb) if morphology_memory_limit_gb is not None else int(self.config[f"{_STAGE_ID}.morphology_memory_limit_gb"])
        self.morphology_memory_limit_gb: int = max(1, raw_mem)
        self.conn.execute(f"SET memory_limit = '{self.morphology_memory_limit_gb}GB'")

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

    def _normalize_raw_inputs(
        self, raw_exprs: Dict[str, str], div_bridge_expr: str, div_contour_exprs: Dict[int, str], cfg: Dict[str, Any], phase: int = 1
    ) -> Optional[Dict[str, str]]:
        flt_cfg = cfg["flt_cfg"]
        if phase == 1:
            rd_desc, _, rd_gm, rd_h9 = self._describe_raw(raw_exprs["transportation_segment"])
            r_np, r_nf, r_nn, r_hn = self._name_exprs(rd_desc)
            r_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in rd_desc else "'unclassified'"
            r_sub = "LOWER(TRIM(CAST(subclass AS VARCHAR)))" if "subclass" in rd_desc else "NULL::VARCHAR"
            r_allow = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["allowed_dim1_pipe"], lowercase=True)
            r_misc = [f"'name': {r_np}", f"'name_fr': {r_nf}", f"'name_nl': {r_nn}", f"'class': {r_cls}", f"'subclass': {r_sub}"] + [f"'{k}': {k}" for k in ("connectors", "road_surface", "access_restrictions", "speed_limits") if k in rd_desc]
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ov_raw_roads AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {rd_h9} AS h3_cell, {r_hn}::BOOLEAN AS has_name, ST_Multi({rd_gm})::GEOMETRY('{self.metric_crs}') AS geometry, {{ {', '.join(r_misc)} }} AS misc FROM {raw_exprs['transportation_segment']} WHERE geometry IS NOT NULL AND {r_cls} IN ({r_allow})")
            if int((self.conn.execute("SELECT COUNT(*) FROM tmp_ov_raw_roads").fetchone() or (0,))[0]) == 0:
                return None

            b_cols = self.get_relation_columns(div_bridge_expr)
            if b_cols and "country_iso2" in b_cols:
                div_tb = ", division_id ASC" if "division_id" in b_cols else ""
                self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_road_cell_country AS SELECT h3_cell::BIGINT AS cell_r9, UPPER(TRIM(country_iso2))::VARCHAR AS country_iso2 FROM {div_bridge_expr} WHERE h3_cell > 0 AND country_iso2 IS NOT NULL QUALIFY row_number() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 3 THEN 2 WHEN 2 THEN 3 ELSE 4 END ASC{div_tb}) = 1")
                b_sel = ", ".join(c if c in b_cols else f"NULL::VARCHAR AS {c}" for c in ("country_iso2", "region_scope", "language_zone"))
                b_nm = ", ".join(c if c in b_cols else f"NULL::VARCHAR AS {c}" for c in ("name_de", "name_lb", "name_local"))
                self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_toi_div_bridge AS SELECT h3_cell, hierarchy_level, division_id, {b_sel}, name, name_fr, name_nl, {b_nm} FROM {div_bridge_expr}")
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
            c_sql = " UNION ALL ".join(c_unions) if c_unions else f"SELECT 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, NULL::VARCHAR AS country_iso2, NULL::VARCHAR AS region_scope, NULL::VARCHAR AS language_zone, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::VARCHAR AS name_de, NULL::VARCHAR AS name_lb, NULL::VARCHAR AS name_local, NULL::GEOMETRY('{self.metric_crs}') AS geometry WHERE 1=0"
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_div_contours_all AS {c_sql}")

            def_c = str(self.config["global.default_country_iso2"]).strip().upper().replace("'", "''")
            has_spd_unit = "speed_limits" in rd_desc and "unit" in rd_desc["speed_limits"].lower()
            raw_spd = ('CASE WHEN LOWER(TRIM(COALESCE(CAST(misc.speed_limits[1].max_speed.unit AS VARCHAR), \'\'))) = \'mph\' THEN CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE) * 1.60934) AS SMALLINT) ELSE CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS SMALLINT) END' if has_spd_unit else ('CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS SMALLINT)' if "speed_limits" in rd_desc else "NULL::SMALLINT"))
            eff_rc = f"(CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['axis_in']}) AND LOWER(COALESCE(CAST(misc.subclass AS VARCHAR), '')) = 'link' THEN LOWER(CAST(misc.class AS VARCHAR)) || '_link' ELSE LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) END)"
            speed_e = f"COALESCE({raw_spd}, (SELECT cs.speed_kmh FROM tmp_road_country_speeds cs WHERE cs.road_class = {eff_rc} AND cs.country_iso2 = COALESCE((SELECT cc.country_iso2 FROM tmp_road_cell_country cc WHERE cc.cell_r9 = h3_cell::BIGINT LIMIT 1), '{def_c}') LIMIT 1))"
            cobble_e = f"COALESCE(LOWER(CAST(misc.road_surface[1].\"value\" AS VARCHAR)) IN ({cfg['cobble_in']}), FALSE)" if "road_surface" in rd_desc else "FALSE"
            flow_e = (
                "CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) = 'pedestrian' THEN 'PEDESTRIAN_ONLY' "
                "WHEN len(list_filter(COALESCE(misc.access_restrictions, []), lambda x: LOWER(COALESCE(x.access_type, '')) = 'denied' AND LOWER(COALESCE(x.\"when\".heading, '')) = 'forward')) > 0 THEN 'ONEWAY_REV' "
                "WHEN len(list_filter(COALESCE(misc.access_restrictions, []), lambda x: LOWER(COALESCE(x.access_type, '')) = 'denied' AND LOWER(COALESCE(x.\"when\".heading, '')) = 'backward')) > 0 THEN 'ONEWAY_FWD' ELSE 'TWOWAY' END"
                if "access_restrictions" in rd_desc else "CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) = 'pedestrian' THEN 'PEDESTRIAN_ONLY' ELSE 'TWOWAY' END"
            )
            conn_e = "list_transform(COALESCE(misc.connectors, []), lambda x: CAST(x.connector_id AS VARCHAR))" if "connectors" in rd_desc else "[]::VARCHAR[]"
            return {"flow_dir_expr": flow_e, "conn_ids_expr": conn_e, "speed_expr": speed_e, "cobble_expr": cobble_e}

        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_nuis_roads AS SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) AS road_class, geometry FROM tmp_ov_raw_roads WHERE h3_cell > 0 AND geometry IS NOT NULL AND LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['road_in_sql']})")
        self.conn.execute("DROP TABLE IF EXISTS tmp_ov_raw_roads; DROP TABLE IF EXISTS tmp_div_contours_all; DROP TABLE IF EXISTS tmp_toi_div_bridge; DROP TABLE IF EXISTS tmp_road_cell_country;")

        lu_desc, lu_gw, lu_gm, lu_h9 = self._describe_raw(raw_exprs["base_land_use"])
        l_np, l_nf, l_nn, l_hn = self._name_exprs(lu_desc)
        l_sub = "LOWER(TRIM(CAST(subtype AS VARCHAR)))" if "subtype" in lu_desc else "NULL::VARCHAR"
        l_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in lu_desc else "NULL::VARCHAR"
        l_allow = self.parse_pipe_to_sql_in_list(flt_cfg["base_land_use"]["allowed_dim1_pipe"], lowercase=True)
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_lu AS SELECT * EXCLUDE (_c9), CASE WHEN len(_c9) > 0 THEN _c9 ELSE [h3_cell] END AS h3_res9 FROM ("
            f"SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {lu_h9} AS h3_cell, h3_polygon_wkb_to_cells_udf(ST_AsWKB({lu_gw}), 9) AS _c9, "
            f"{l_hn}::BOOLEAN AS has_name, ST_Multi({lu_gm})::GEOMETRY('{self.metric_crs}') AS geometry, "
            f"{{ 'name': {l_np}, 'name_fr': {l_nf}, 'name_nl': {l_nn}, 'subtype': {l_sub}, 'class': {l_cls} }} AS misc "
            f"FROM {raw_exprs['base_land_use']} WHERE geometry IS NOT NULL AND {l_sub} IN ({l_allow}))"
        )

        bl_desc, _, bl_gm, bl_h9 = self._describe_raw(raw_exprs["buildings_building"])
        b_np, b_nf, b_nn, b_hn = self._name_exprs(bl_desc)
        b_sub = "LOWER(TRIM(CAST(subtype AS VARCHAR)))" if "subtype" in bl_desc else "NULL::VARCHAR"
        b_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in bl_desc else "NULL::VARCHAR"
        b_ht = "TRY_CAST(height AS DOUBLE)" if "height" in bl_desc else "NULL::DOUBLE"
        b_fl = "TRY_CAST(num_floors AS INTEGER)" if "num_floors" in bl_desc else "NULL::INTEGER"
        b_allow = self.parse_pipe_to_sql_in_list(flt_cfg["buildings_building"]["allowed_dim1_pipe"], lowercase=True)
        b_where = f"({b_sub} IS NULL OR {b_sub} = '' OR {b_sub} IN ({b_allow}))" if flt_cfg["buildings_building"]["allow_null_dim1"].strip().lower() == "true" else f"({b_sub} IN ({b_allow}))"
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_bld AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {bl_h9} AS h3_cell, {b_hn}::BOOLEAN AS has_name, ST_Multi({bl_gm})::GEOMETRY('{self.metric_crs}') AS geometry, {{ 'name': {b_np}, 'name_fr': {b_nf}, 'name_nl': {b_nn}, 'subtype': {b_sub}, 'class': {b_cls}, 'height': {b_ht}, 'num_floors': {b_fl} }} AS misc FROM {raw_exprs['buildings_building']} WHERE geometry IS NOT NULL AND {b_where}")

        ad_desc, _, ad_gm, ad_h9 = self._describe_raw(raw_exprs["addresses_address"])
        a_st = "CAST(street AS VARCHAR)" if "street" in ad_desc else "NULL::VARCHAR"
        a_ct = "UPPER(TRIM(CAST(country AS VARCHAR)))" if "country" in ad_desc else "''::VARCHAR"
        a_reg = "NULLIF(TRIM(CAST(address_levels[1].value AS VARCHAR)), '')" if "address_levels" in ad_desc else "NULL::VARCHAR"
        a_bi = f"({a_ct} = 'BE' AND UPPER(COALESCE({a_reg}, '')) IN ('BRU', 'BE-BRU', '') AND regexp_matches(COALESCE({a_st}, ''), '[[:space:]]+-[[:space:]]+'))"
        a_sfr = f"CASE WHEN {a_bi} THEN NULLIF(TRIM(regexp_split_to_array({a_st}, '[[:space:]]+-[[:space:]]+')[1]), '') ELSE NULLIF(TRIM({a_st}), '') END"
        a_snl = f"CASE WHEN {a_bi} THEN NULLIF(TRIM(regexp_split_to_array({a_st}, '[[:space:]]+-[[:space:]]+')[2]), '') ELSE NULLIF(TRIM({a_st}), '') END"
        a_num, a_uni, a_pc = ("CAST(number AS VARCHAR)" if "number" in ad_desc else "NULL::VARCHAR"), ("CAST(unit AS VARCHAR)" if "unit" in ad_desc else "NULL::VARCHAR"), ("CAST(postcode AS VARCHAR)" if "postcode" in ad_desc else "NULL::VARCHAR")
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_addr AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {ad_h9} AS h3_cell, (NULLIF(TRIM({a_st}), '') IS NOT NULL)::BOOLEAN AS has_name, ST_Multi({ad_gm})::GEOMETRY('{self.metric_crs}') AS geometry, {{ 'street': {a_st}, 'street_fr': {a_sfr}, 'street_nl': {a_snl}, 'number': {a_num}, 'unit': {a_uni}, 'postcode': {a_pc}, 'region': {a_reg}, 'country': {a_ct} }} AS misc FROM {raw_exprs['addresses_address']} WHERE geometry IS NOT NULL")

        pl_desc, _, pl_gm, pl_h9 = self._describe_raw(raw_exprs["places_place"])
        p_np, p_nf, p_nn, p_hn = self._name_exprs(pl_desc)
        p_bc = "LOWER(TRIM(CAST(basic_category AS VARCHAR)))" if "basic_category" in pl_desc else "NULL::VARCHAR"
        p_cat = "LOWER(TRIM(CAST(taxonomy.primary AS VARCHAR)))" if "taxonomy" in pl_desc else p_bc
        p_br = "NULLIF(TRIM(CAST(brand.names.primary AS VARCHAR)), '')" if ("brand" in pl_desc and "names" in pl_desc["brand"].lower()) else "NULL::VARCHAR"
        p_ff = "CAST(addresses[1].freeform AS VARCHAR)" if ("addresses" in pl_desc and "freeform" in pl_desc["addresses"].lower()) else "NULL::VARCHAR"
        p_pc = "CAST(addresses[1].postcode AS VARCHAR)" if ("addresses" in pl_desc and "postcode" in pl_desc["addresses"].lower()) else "NULL::VARCHAR"
        p_sfr = f"CASE WHEN strpos(COALESCE({p_ff}, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part({p_ff}, ' - ', 1)), '') ELSE NULLIF(TRIM({p_ff}), '') END"
        p_snl = f"CASE WHEN strpos(COALESCE({p_ff}, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part({p_ff}, ' - ', 2)), '') ELSE NULLIF(TRIM({p_ff}), '') END"
        p_allow = self.parse_pipe_to_sql_in_list(flt_cfg["places_place"]["allowed_dim1_pipe"], lowercase=True)
        p_low_cats = self.parse_pipe_to_sql_in_list(flt_cfg["places_place"]["low_conf_categories_pipe"], lowercase=True)
        p_min_c, p_low_c = float(flt_cfg["places_place"]["min_confidence"]), float(flt_cfg["places_place"]["low_min_confidence"])
        p_conf_sql = f"(confidence IS NULL OR confidence >= {p_min_c} OR ({p_bc} IN ({p_low_cats}) AND confidence >= {p_low_c}))" if "confidence" in pl_desc else "TRUE"
        p_op_sql = "(operating_status IS NULL OR LOWER(TRIM(CAST(operating_status AS VARCHAR))) = 'open')" if "operating_status" in pl_desc else "TRUE"
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_poi AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {pl_h9} AS h3_cell, {p_hn}::BOOLEAN AS has_name, ST_Multi({pl_gm})::GEOMETRY('{self.metric_crs}') AS geometry, {{ 'name': {p_np}, 'name_fr': {p_nf}, 'name_nl': {p_nn}, 'brand': {p_br}, 'basic_category': {p_bc}, 'category': {p_cat}, 'street': {p_ff}, 'street_fr': {p_sfr}, 'street_nl': {p_snl}, 'postcode': {p_pc} }} AS misc FROM {raw_exprs['places_place']} WHERE geometry IS NOT NULL AND {p_bc} IN ({p_allow}) AND {p_conf_sql} AND {p_op_sql}")

        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_nuis_polys AS "
            f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, 'buildings_building'::VARCHAR AS src_kind, LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) AS sub_cls, LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) AS cls_val, geometry FROM tmp_ov_flt_bld WHERE h3_cell > 0 AND geometry IS NOT NULL AND (LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) IN ({cfg['poly_in_sql']}) OR LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['poly_in_sql']})) "
            f"UNION ALL SELECT r8, 'base_land_use'::VARCHAR AS src_kind, sub_cls, cls_val, "
            f"CASE WHEN n_r8 <= 1 THEN geom_s ELSE ST_Intersection(ST_MakeValid(geom_s), ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(r8)), 'OGC:CRS84', '{self.metric_crs}', true)) END AS geometry "
            f"FROM (SELECT unnest(r8s)::BIGINT AS r8, len(r8s) AS n_r8, sub_cls, cls_val, geom_s FROM ("
            f"SELECT list_distinct(list_transform(h3_res9, lambda x: h3_to_parent_macro(x, 8))) AS r8s, LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) AS sub_cls, LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) AS cls_val, ST_SimplifyPreserveTopology(geometry, 2.0) AS geom_s "
            f"FROM tmp_ov_flt_lu WHERE h3_cell > 0 AND geometry IS NOT NULL AND (LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) IN ({cfg['poly_in_sql']}) OR LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['poly_in_sql']}))))"
        )
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_nuis_pois AS SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, LOWER(COALESCE(CAST(misc.category AS VARCHAR), '')) AS cat_1, LOWER(COALESCE(CAST(misc.basic_category AS VARCHAR), '')) AS cat_2, ST_Centroid(geometry) AS pt_3812 FROM tmp_ov_flt_poi WHERE h3_cell > 0 AND geometry IS NOT NULL")
        return None

    def process_overture_morphology(
        self, raw_exprs: Dict[str, str], div_bridge_expr: str, div_contour_exprs: Dict[int, str],
        addr_profile_expr: Optional[str], out_tables: Dict[str, str],
        on_phase1_complete: Optional[Callable[[], None]] = None,
    ) -> Dict[str, int]:
        """[REG-DL-03] [REG-SUPER-01] Builds the 8 Overture-only morphology GeoParquet tables (0 GTFS, 3 QGIS WKB)."""
        t0 = time.time()
        cfg = self.load_overture_morphology_cfgs(addr_profile_expr=addr_profile_expr)
        road_meta = self._normalize_raw_inputs(raw_exprs, div_bridge_expr, div_contour_exprs, cfg)
        if road_meta is None:
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}

        sql_01 = (_OV_MORPH_SQL_DIR / "01_ov_roads_and_magnets.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            sql_01, road_id_expr="entity_id", flow_dir_expr=road_meta["flow_dir_expr"], conn_ids_expr=road_meta["conn_ids_expr"],
            st_fr_expr="NULLIF(TRIM(COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))), '')",
            st_nl_expr="NULLIF(TRIM(COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))), '')",
            speed_expr=road_meta["speed_expr"], cobble_expr=road_meta["cobble_expr"], road_src_expr="tmp_ov_raw_roads",
            exclude_road_subclasses_in=cfg["exclude_road_subclasses_in"], road_densify_step_m=float(self.config[f"{_STAGE_ID}.road_densify_step_m"]),
            true_intersection_max_dist_m=float(self.config[f"{_STAGE_ID}.true_intersection_max_dist_m"]),
            hw_id_expr="entity_id", hw_road_expr="tmp_ov_raw_roads",
            div_bridge_expr="tmp_toi_div_bridge",
        ))
        if int((self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone() or (0,))[0]) == 0:
            self.conn.execute("DROP TABLE IF EXISTS tmp_road_magnets;")
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}
        for qgis_cid in ("ov_road_topology_res12", "ov_road_magnets_res12"):
            enforce_strict_multipart_geometry(self.conn, out_tables[qgis_cid], "geometry", "MULTIPOINT")
        log_perf("50.1 Overture Roads, 1:1 Magnets, 0D Divisions & Highway Targets", t0, _STAGE_ID, conn=self.conn)
        if on_phase1_complete is not None:
            on_phase1_complete()

        t1 = time.time()
        self._normalize_raw_inputs(raw_exprs, div_bridge_expr, div_contour_exprs, cfg, phase=2)
        sql_02 = (_OV_MORPH_SQL_DIR / "02_ov_snapping_3d_and_nuisances.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            sql_02, lu_id_expr="entity_id", lu_name_fr_expr="COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))",
            lu_name_nl_expr="COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))", flt_lu_expr="tmp_ov_flt_lu",
            lu_enabled_sql=cfg["lu_enabled_sql"], lu_exclude_in=cfg["lu_exclude_in"], lu_green_in=cfg["lu_green_in"],
            lu_boundary_simplify_tol_m=cfg["lu_boundary_simplify_tol_m"], min_unnamed_green_area_m2=float(self.config[f"{_STAGE_ID}.min_unnamed_green_area_m2"]),
            lu_bbox_pad_m=cfg["lu_bbox_pad_m"], lu_snap_max_dist_m=cfg["lu_snap_max_dist_m"], lu_active_facade_max_dist_m=cfg["lu_active_facade_max_dist_m"],
            flt_bld_id_expr="entity_id", flt_bld_expr="tmp_ov_flt_bld", bld_enabled_sql=cfg["bld_enabled_sql"], ent_bld_id_expr="b.entity_id",
            ent_bld_expr="tmp_ov_flt_bld", bld_name_fr_expr="COALESCE(CAST(b.misc.name_fr AS VARCHAR), CAST(b.misc.name AS VARCHAR))",
            bld_name_nl_expr="COALESCE(CAST(b.misc.name_nl AS VARCHAR), CAST(b.misc.name AS VARCHAR))", bld_height_expr="TRY_CAST(b.misc.height AS DOUBLE)",
            bld_floors_expr="TRY_CAST(b.misc.num_floors AS INTEGER)", bld_boundary_simplify_tol_m=cfg["bld_boundary_simplify_tol_m"],
            bld_bbox_pad_m=cfg["bld_bbox_pad_m"], bld_snap_max_dist_m=cfg["bld_snap_max_dist_m"], bld_active_facade_max_dist_m=cfg["bld_active_facade_max_dist_m"],
            addr_id_expr="entity_id", addr_country_expr="COALESCE(NULLIF(UPPER(TRIM(CAST(misc.country AS VARCHAR))), ''), '')",
            addr_region_expr="COALESCE(UPPER(TRIM(CAST(misc.region AS VARCHAR))), '')", addr_street_fr_expr="COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))",
            addr_street_nl_expr="COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))", postcode_clean_re=cfg["postcode_clean_re"],
            flt_addr_expr="tmp_ov_flt_addr", addr_enabled_sql=cfg["addr_enabled_sql"], addr_via_bld_max_dist_m=cfg["addr_via_bld_max_dist_m"],
            addr_to_bld_max_dist_m=cfg["addr_to_bld_max_dist_m"], addr_snap_max_dist_m=cfg["addr_snap_max_dist_m"],
            poi_id_expr="entity_id", poi_name_fr_expr="COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))",
            poi_name_nl_expr="COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))", poi_brand_expr="NULLIF(TRIM(CAST(misc.brand AS VARCHAR)), '')",
            poi_street_fr_expr="COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))", poi_street_nl_expr="COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))",
            house_num_strip_re=cfg["house_num_strip_re"], house_num_extract_re=cfg["house_num_extract_re"], flt_poi_expr="tmp_ov_flt_poi",
            poi_enabled_sql=cfg["poi_enabled_sql"], poi_to_bld_max_dist_m=cfg["poi_to_bld_max_dist_m"], poi_snap_max_dist_m=cfg["poi_snap_max_dist_m"],
            unit_exclude_sql=cfg["unit_exclude_sql"], unit_hundred_expr_sql=cfg["unit_hundred_expr_sql"], unit_pfx_expr_sql=cfg["unit_pfx_expr_sql"],
            hundred_u_min=cfg["hundred_u_min"], hundred_u_max=cfg["hundred_u_max"], hundred_mod_min=cfg["hundred_mod_min"], hundred_mod_max=cfg["hundred_mod_max"],
            pfx_floor_min=cfg["pfx_floor_min"], pfx_floor_max=cfg["pfx_floor_max"], poi_default_bld_cat=cfg["poi_default_bld_cat"],
            min_bosa_units_lock_res=cfg["min_bosa_units_lock_res"], min_bosa_addrs_lock_res=cfg["min_bosa_addrs_lock_res"],
            min_hundred_units=cfg["min_hundred_units"], max_unit_decoded_floors=cfg["max_unit_decoded_floors"],
            density_units_max_fl=cfg["density_units_max_fl"], density_units_min_fl=cfg["density_units_min_fl"], min_units_per_floor=cfg["min_units_per_floor"],
            gross_area_per_unit_m2=float(self.config[f"{_STAGE_ID}.gross_area_per_unit_m2"]), default_floor_height_m=cfg["default_floor_height_m"],
            density_min_units=cfg["density_min_units"], density_min_addrs=cfg["density_min_addrs"], density_addrs_max_fl=cfg["density_addrs_max_fl"],
            density_addrs_min_fl=cfg["density_addrs_min_fl"], nonres_default_cats_in=cfg["nonres_default_cats_in"], nonres_default_floors=cfg["nonres_default_floors"],
            default_floors_residential=cfg["default_floors_residential"], conf_raw_measured=cfg["conf_raw_measured"], conf_unit_decoded=cfg["conf_unit_decoded"],
            conf_density_est=cfg["conf_density_est"], conf_fallback=cfg["conf_fallback"], addr_agg_by_hn_sql=cfg["addr_agg_by_hn_sql"],
            address_tuple_slug=cfg["address_tuple_slug"], halo_ring_k=cfg["halo_ring_k"],
            fb_mw=cfg["fb_mw"], mw_vals=cfg["mw_vals"], fb_pr=cfg["fb_pr"], pr_vals=cfg["pr_vals"], fb_in=cfg["fb_in"], in_vals=cfg["in_vals"],
            fb_nl=cfg["fb_nl"], nl_vals=cfg["nl_vals"], fb_pk=cfg["fb_pk"], pk_vals=cfg["pk_vals"], fb_cp=cfg["fb_cp"], cp_vals=cfg["cp_vals"],
            fb_ae=cfg["fb_ae"], ae_vals=cfg["ae_vals"],
        ))
        enforce_strict_multipart_geometry(self.conn, out_tables["ov_building_3d_bosa_res12"], "geometry", "MULTIPOINT")
        log_perf("50.2 Overture Facade Snapping (0 GTFS), BOSA 3D & 7 Nuisances", t1, _STAGE_ID, conn=self.conn)
        if on_phase1_complete is not None:
            return {cid: int((self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone() or (0,))[0]) for cid, tbl in out_tables.items() if cid not in ("ov_road_topology_res12", "ov_road_magnets_res12", "ov_division_lookup", "ov_highway_access_targets")}
        return {cid: int((self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone() or (0,))[0]) for cid, tbl in out_tables.items()}
