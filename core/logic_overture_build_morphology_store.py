# core/logic_overture_build_morphology_store.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, Optional, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.base_processor import BaseProcessor
from core.logic_overture_build_road_network import OvertureRoadNetworkProcessor
from core.mixins.overture_build_morphology_store import OvertureMorphologyAuditMixin
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_MORPH_SQL_DIR = Path("core/sql/overture_build_morphology_store")
_STAGE_ID = "overture_build_morphology_store"
_PHASE1_TABLES: Dict[str, str] = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw"}
_PHASE2_TABLES: Dict[str, str] = {"ov_building_3d_bosa_res12": "ov_b3d", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis", "ov_road_canopy_res9": "ov_rcanopy"}


class OvertureMorphologyStoreProcessor(OvertureMorphologyAuditMixin, BaseProcessor):
    """
    [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-52]
    OVERTURE Stage 50: Dataset-scoped Overture-only 1-M facade snapping, BOSA 3D cascade & 7-layer
    local nuisances on a fresh DuckDB connection consuming Stage 48 road network outputs (0 GTFS).
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        morphology_memory_limit_gb: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        raw_mem = (
            int(morphology_memory_limit_gb)
            if morphology_memory_limit_gb is not None
            else int(self.config[f"{_STAGE_ID}.morphology_memory_limit_gb"])
        )
        self.morphology_memory_limit_gb: int = max(1, raw_mem)
        self.conn.execute(f"SET memory_limit = '{self.morphology_memory_limit_gb}GB'")

    def _describe_raw(self, raw_expr: str) -> Tuple[Dict[str, str], str, str, str]:
        desc = {str(r[0]): str(r[1]) for r in self.conn.execute(f"DESCRIBE FROM {raw_expr}").fetchall()}
        geom_wgs = "ST_GeomFromWKB(geometry)" if desc["geometry"].upper() == "BLOB" else "geometry"
        geom_m = f"ST_Transform({geom_wgs}, 'OGC:CRS84', '{self.metric_crs}', true)"
        h3_r9 = f"COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid({geom_wgs})), ST_X(ST_Centroid({geom_wgs})), 9), 0)::BIGINT"
        return desc, geom_wgs, geom_m, h3_r9

    def _reconstruct_road_magnets_from_phase1(self, topo_expr: str, mag_expr: str) -> int:
        mag_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {mag_expr}").fetchone() or (0,))[0])
        if mag_cnt == 0:
            self.conn.execute("DROP TABLE IF EXISTS tmp_road_magnets;")
            return 0
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS "
            f"WITH cm AS ("
            f"SELECT h3_res12, "
            f"list_distinct(list(street_norm_fr) FILTER (WHERE street_norm_fr IS NOT NULL AND street_norm_fr != '')) AS t_norms_fr, "
            f"list_distinct(list(street_norm_nl) FILTER (WHERE street_norm_nl IS NOT NULL AND street_norm_nl != '')) AS t_norms_nl "
            f"FROM {topo_expr} GROUP BY 1"
            f") "
            f"SELECT m.* EXCLUDE (geometry), "
            f"CASE WHEN len(COALESCE(cm.t_norms_fr, [])) > 0 THEN cm.t_norms_fr WHEN COALESCE(m.street_norm_fr, '') != '' THEN [m.street_norm_fr] ELSE []::VARCHAR[] END AS all_norms_fr, "
            f"CASE WHEN len(COALESCE(cm.t_norms_nl, [])) > 0 THEN cm.t_norms_nl WHEN COALESCE(m.street_norm_nl, '') != '' THEN [m.street_norm_nl] ELSE []::VARCHAR[] END AS all_norms_nl, "
            f"ST_Centroid(m.geometry)::GEOMETRY('{self.metric_crs}') AS pt_0d_3812, "
            f"ST_X(ST_Centroid(m.geometry))::DOUBLE AS x_3812, "
            f"ST_Y(ST_Centroid(m.geometry))::DOUBLE AS y_3812 "
            f"FROM {mag_expr} m LEFT JOIN cm ON m.h3_res12 = cm.h3_res12"
        )
        return mag_cnt

    def _normalize_raw_inputs(self, raw_exprs: Dict[str, str], cfg: Dict[str, Any]) -> None:
        flt_cfg = cfg["flt_cfg"]
        rd_desc, _, rd_gm, rd_h9 = self._describe_raw(raw_exprs["transportation_segment"])
        r_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in rd_desc else "'unclassified'"
        r_allow = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["allowed_dim1_pipe"], lowercase=True)
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_nuis_roads AS "
            f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, road_class, geometry FROM ("
            f"SELECT {rd_h9} AS h3_cell, {r_cls} AS road_class, ST_Multi({rd_gm})::GEOMETRY('{self.metric_crs}') AS geometry "
            f"FROM {raw_exprs['transportation_segment']} "
            f"WHERE geometry IS NOT NULL AND {r_cls} IN ({r_allow}) AND {r_cls} IN ({cfg['road_in_sql']})) "
            f"WHERE h3_cell > 0"
        )

        lu_desc, lu_gw, lu_gm, lu_h9 = self._describe_raw(raw_exprs["base_land_use"])
        l_np, l_nf, l_nn, l_hn = OvertureRoadNetworkProcessor._name_exprs(lu_desc)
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
        b_np, b_nf, b_nn, b_hn = OvertureRoadNetworkProcessor._name_exprs(bl_desc)
        b_sub = "LOWER(TRIM(CAST(subtype AS VARCHAR)))" if "subtype" in bl_desc else "NULL::VARCHAR"
        b_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in bl_desc else "NULL::VARCHAR"
        b_ht = "TRY_CAST(height AS DOUBLE)" if "height" in bl_desc else "NULL::DOUBLE"
        b_fl = "TRY_CAST(num_floors AS INTEGER)" if "num_floors" in bl_desc else "NULL::INTEGER"
        b_allow = self.parse_pipe_to_sql_in_list(flt_cfg["buildings_building"]["allowed_dim1_pipe"], lowercase=True)
        b_where = f"({b_sub} IS NULL OR {b_sub} = '' OR {b_sub} IN ({b_allow}))" if flt_cfg["buildings_building"]["allow_null_dim1"].strip().lower() == "true" else f"({b_sub} IN ({b_allow}))"
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_bld AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {bl_h9} AS h3_cell, {b_hn}::BOOLEAN AS has_name, "
            f"ST_Multi({bl_gm})::GEOMETRY('{self.metric_crs}') AS geometry, "
            f"{{ 'name': {b_np}, 'name_fr': {b_nf}, 'name_nl': {b_nn}, 'subtype': {b_sub}, 'class': {b_cls}, 'height': {b_ht}, 'num_floors': {b_fl} }} AS misc "
            f"FROM {raw_exprs['buildings_building']} WHERE geometry IS NOT NULL AND {b_where}"
        )

        ad_desc, _, ad_gm, ad_h9 = self._describe_raw(raw_exprs["addresses_address"])
        a_st = "CAST(street AS VARCHAR)" if "street" in ad_desc else "NULL::VARCHAR"
        a_ct = "UPPER(TRIM(CAST(country AS VARCHAR)))" if "country" in ad_desc else "''::VARCHAR"
        a_reg = "NULLIF(TRIM(CAST(address_levels[1].value AS VARCHAR)), '')" if "address_levels" in ad_desc else "NULL::VARCHAR"
        a_bi = f"({a_ct} = 'BE' AND UPPER(COALESCE({a_reg}, '')) IN ('BRU', 'BE-BRU', '') AND regexp_matches(COALESCE({a_st}, ''), '[[:space:]]+-[[:space:]]+'))"
        a_sfr = f"CASE WHEN {a_bi} THEN NULLIF(TRIM(regexp_split_to_array({a_st}, '[[:space:]]+-[[:space:]]+')[1]), '') ELSE NULLIF(TRIM({a_st}), '') END"
        a_snl = f"CASE WHEN {a_bi} THEN NULLIF(TRIM(regexp_split_to_array({a_st}, '[[:space:]]+-[[:space:]]+')[2]), '') ELSE NULLIF(TRIM({a_st}), '') END"
        a_num, a_uni, a_pc = ("CAST(number AS VARCHAR)" if "number" in ad_desc else "NULL::VARCHAR"), ("CAST(unit AS VARCHAR)" if "unit" in ad_desc else "NULL::VARCHAR"), ("CAST(postcode AS VARCHAR)" if "postcode" in ad_desc else "NULL::VARCHAR")
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_addr AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {ad_h9} AS h3_cell, "
            f"(NULLIF(TRIM({a_st}), '') IS NOT NULL)::BOOLEAN AS has_name, ST_Multi({ad_gm})::GEOMETRY('{self.metric_crs}') AS geometry, "
            f"{{ 'street': {a_st}, 'street_fr': {a_sfr}, 'street_nl': {a_snl}, 'number': {a_num}, 'unit': {a_uni}, 'postcode': {a_pc}, 'region': {a_reg}, 'country': {a_ct} }} AS misc "
            f"FROM {raw_exprs['addresses_address']} WHERE geometry IS NOT NULL"
        )

        pl_desc, _, pl_gm, pl_h9 = self._describe_raw(raw_exprs["places_place"])
        p_np, p_nf, p_nn, p_hn = OvertureRoadNetworkProcessor._name_exprs(pl_desc)
        p_bc = "LOWER(TRIM(CAST(basic_category AS VARCHAR)))" if "basic_category" in pl_desc else "NULL::VARCHAR"
        p_cat = "LOWER(TRIM(CAST(taxonomy.primary AS VARCHAR)))" if "taxonomy" in pl_desc else p_bc
        p_br = "NULLIF(TRIM(CAST(brand.names.primary AS VARCHAR)), '')" if ("brand" in pl_desc and "names" in pl_desc["brand"].lower()) else "NULL::VARCHAR"
        p_wd = "NULLIF(TRIM(CAST(brand.wikidata AS VARCHAR)), '')" if ("brand" in pl_desc and "wikidata" in pl_desc["brand"].lower()) else "NULL::VARCHAR"
        p_ff = "CAST(addresses[1].freeform AS VARCHAR)" if ("addresses" in pl_desc and "freeform" in pl_desc["addresses"].lower()) else "NULL::VARCHAR"
        p_pc = "CAST(addresses[1].postcode AS VARCHAR)" if ("addresses" in pl_desc and "postcode" in pl_desc["addresses"].lower()) else "NULL::VARCHAR"
        p_sfr = f"CASE WHEN strpos(COALESCE({p_ff}, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part({p_ff}, ' - ', 1)), '') ELSE NULLIF(TRIM({p_ff}), '') END"
        p_snl = f"CASE WHEN strpos(COALESCE({p_ff}, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part({p_ff}, ' - ', 2)), '') ELSE NULLIF(TRIM({p_ff}), '') END"
        p_allow = self.parse_pipe_to_sql_in_list(flt_cfg["places_place"]["allowed_dim1_pipe"], lowercase=True)
        p_low_cats = self.parse_pipe_to_sql_in_list(flt_cfg["places_place"]["low_conf_categories_pipe"], lowercase=True)
        p_min_c, p_low_c = float(flt_cfg["places_place"]["min_confidence"]), float(flt_cfg["places_place"]["low_min_confidence"])
        p_conf_sql = f"(confidence IS NULL OR confidence >= {p_min_c} OR ({p_bc} IN ({p_low_cats}) AND confidence >= {p_low_c}))" if "confidence" in pl_desc else "TRUE"
        p_op_sql = "(operating_status IS NULL OR LOWER(TRIM(CAST(operating_status AS VARCHAR))) = 'open')" if "operating_status" in pl_desc else "TRUE"
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_ov_flt_poi AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {pl_h9} AS h3_cell, {p_hn}::BOOLEAN AS has_name, "
            f"ST_Multi({pl_gm})::GEOMETRY('{self.metric_crs}') AS geometry, "
            f"{{ 'name': {p_np}, 'name_fr': {p_nf}, 'name_nl': {p_nn}, 'brand': {p_br}, 'brand_wikidata': {p_wd}, 'basic_category': {p_bc}, 'category': {p_cat}, 'street': {p_ff}, 'street_fr': {p_sfr}, 'street_nl': {p_snl}, 'postcode': {p_pc} }} AS misc "
            f"FROM {raw_exprs['places_place']} WHERE geometry IS NOT NULL AND {p_bc} IN ({p_allow}) AND {p_conf_sql} AND {p_op_sql}"
        )

        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_nuis_polys AS "
            f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, 'buildings_building'::VARCHAR AS src_kind, LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) AS sub_cls, LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) AS cls_val, geometry FROM tmp_ov_flt_bld WHERE h3_cell > 0 AND geometry IS NOT NULL AND (LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) IN ({cfg['poly_in_sql']}) OR LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['poly_in_sql']})) "
            f"UNION ALL SELECT r8, 'base_land_use'::VARCHAR AS src_kind, sub_cls, cls_val, "
            f"CASE WHEN n_r8 <= 1 THEN geom_s ELSE ST_Intersection(ST_MakeValid(geom_s), ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(r8)), 'OGC:CRS84', '{self.metric_crs}', true)) END AS geometry "
            f"FROM (SELECT unnest(r8s)::BIGINT AS r8, len(r8s) AS n_r8, sub_cls, cls_val, geom_s FROM ("
            f"SELECT list_distinct(list_transform(h3_res9, lambda x: h3_to_parent_macro(x, 8))) AS r8s, LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) AS sub_cls, LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) AS cls_val, ST_SimplifyPreserveTopology(geometry, 2.0) AS geom_s "
            f"FROM tmp_ov_flt_lu WHERE h3_cell > 0 AND geometry IS NOT NULL AND (LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), '')) IN ({cfg['poly_in_sql']}) OR LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({cfg['poly_in_sql']}))))"
        )
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_nuis_pois AS SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, "
            "LOWER(COALESCE(CAST(misc.category AS VARCHAR), '')) AS cat_1, LOWER(COALESCE(CAST(misc.basic_category AS VARCHAR), '')) AS cat_2, "
            "ST_Centroid(geometry) AS pt_3812 FROM tmp_ov_flt_poi WHERE h3_cell > 0 AND geometry IS NOT NULL"
        )

    def _build_road_canopy_res9(
        self, raw_exprs: Dict[str, str], div_bridge_expr: Optional[str], cfg: Dict[str, Any], out_tbl: str
    ) -> None:
        b_cols = self.get_relation_columns(div_bridge_expr) if div_bridge_expr else []
        if b_cols and "country_iso2" in b_cols:
            div_tb = ", division_id ASC" if "division_id" in b_cols else ""
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ov_div_h3_res9_50 AS SELECT h3_cell::BIGINT AS h3_res9, UPPER(TRIM(country_iso2))::VARCHAR AS country_iso2 FROM {div_bridge_expr} WHERE h3_cell > 0 AND country_iso2 IS NOT NULL QUALIFY row_number() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 3 THEN 2 WHEN 2 THEN 3 ELSE 4 END ASC{div_tb}) = 1")
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ov_div_h3_res9_50 AS SELECT 0::BIGINT AS h3_res9, ''::VARCHAR AS country_iso2 WHERE 1=0")
        rd_desc, rd_gw, _, _ = self._describe_raw(raw_exprs["transportation_segment"])
        rd_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in rd_desc else "'unclassified'"
        rd_sub = "LOWER(COALESCE(TRIM(CAST(subclass AS VARCHAR)), ''))" if "subclass" in rd_desc else "''::VARCHAR"
        has_spd_u = "speed_limits" in rd_desc and "unit" in rd_desc["speed_limits"].lower()
        spd_e = ('CASE WHEN LOWER(TRIM(COALESCE(CAST(speed_limits[1].max_speed.unit AS VARCHAR), \'\'))) = \'mph\' THEN CAST(ROUND(TRY_CAST(speed_limits[1].max_speed."value" AS DOUBLE) * 1.60934) AS INTEGER) ELSE CAST(ROUND(TRY_CAST(speed_limits[1].max_speed."value" AS DOUBLE)) AS INTEGER) END' if has_spd_u else ('CAST(ROUND(TRY_CAST(speed_limits[1].max_speed."value" AS DOUBLE)) AS INTEGER)' if "speed_limits" in rd_desc else "NULL::INTEGER"))
        cob_e = f'COALESCE(LOWER(CAST(road_surface[1]."value" AS VARCHAR)) IN ({cfg["cobble_in"]}), FALSE)' if "road_surface" in rd_desc else "FALSE"
        h_srf = "(road_surface IS NOT NULL AND len(road_surface) > 0)" if "road_surface" in rd_desc else "FALSE"
        h_spd = "(speed_limits IS NOT NULL AND len(speed_limits) > 0)" if "speed_limits" in rd_desc else "FALSE"
        has_conn = "connectors" in rd_desc and "at" in rd_desc["connectors"].lower()
        dead_cte = (f'SELECT h3_res9, ROUND(COALESCE(COUNT(*) FILTER (WHERE deg = 1)::DOUBLE / NULLIF(COUNT(*), 0), 0.0), 4)::DOUBLE AS dead_end_node_ratio FROM (SELECT MIN(h3_res9) AS h3_res9, c.connector_id, COUNT(DISTINCT seg_id) AS deg FROM (SELECT seg_id, h3_res9, unnest(connectors) AS c FROM raw_r WHERE connectors IS NOT NULL) WHERE c."at" <= {cfg["dead_lo"]} OR c."at" >= {cfg["dead_hi"]} GROUP BY c.connector_id) GROUP BY h3_res9' if has_conn else "SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS dead_end_node_ratio WHERE 1=0")
        min_gr = float(self.config[f"{_STAGE_ID}.min_unnamed_green_area_m2"])
        if "base_land_use" in raw_exprs:
            lu_desc, lu_gw, _, lu_h9 = self._describe_raw(raw_exprs["base_land_use"])
            lu_sub = "LOWER(COALESCE(CAST(subtype AS VARCHAR), ''))" if "subtype" in lu_desc else "''::VARCHAR"
            lu_cls = 'LOWER(COALESCE(CAST("class" AS VARCHAR), \'\'))' if "class" in lu_desc else "''::VARCHAR"
            lu_hn = "(NULLIF(TRIM(CAST(names.primary AS VARCHAR)), '') IS NOT NULL)" if ("names" in lu_desc and "primary" in lu_desc["names"].lower()) else "FALSE"
            can_cte = (f"SELECT h3_res9, LEAST(1.0, ROUND(SUM(LEAST(area_m2, {cfg['h3_res9_avg_area_m2']})) / {cfg['h3_res9_avg_area_m2']}, 4))::DOUBLE AS true_canopy_ratio FROM (SELECT unnest(c9)::BIGINT AS h3_res9, (tot_a / GREATEST(len(c9), 1))::DOUBLE AS area_m2 FROM (SELECT tot_a, _has_nm, CASE WHEN len(_c9) > 0 THEN _c9 ELSE [fb_r9] END AS c9 FROM (SELECT ST_Area(ST_Transform({lu_gw}, 'OGC:CRS84', '{self.metric_crs}', true))::DOUBLE AS tot_a, {lu_hn} AS _has_nm, h3_polygon_wkb_to_cells_udf(ST_AsWKB({lu_gw}), 9) AS _c9, {lu_h9} AS fb_r9 FROM {raw_exprs['base_land_use']} WHERE geometry IS NOT NULL AND ({lu_sub} IN ({cfg['canopy_in']}) OR {lu_cls} IN ({cfg['canopy_in']})))) WHERE _has_nm OR tot_a >= {min_gr}) WHERE h3_res9 > 0 GROUP BY 1")
        else:
            can_cte = "SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS true_canopy_ratio WHERE 1=0"
        def_c = str(self.config["global.default_country_iso2"]).strip().upper().replace("'", "''")
        sql_03 = (_OV_MORPH_SQL_DIR / "03_ov_road_canopy_res9.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            sql_03, out_road_canopy_table=out_tbl, rd_geom_wgs=rd_gw, rd_class_expr=rd_cls, rd_subclass_expr=rd_sub, speed_expr=spd_e, cobble_expr=cob_e,
            has_surf_expr=h_srf, has_spd_expr=h_spd, rd_connectors_expr=("connectors" if has_conn else "NULL::VARCHAR"), raw_roads_expr=raw_exprs["transportation_segment"],
            conf_road_w_surf=cfg["conf_road_w_surf"], conf_road_w_spd=cfg["conf_road_w_spd"], axis_in=cfg["axis_in"], default_country_iso2=def_c,
            exclude_road_subclasses_in=cfg["exclude_road_subclasses_in"], calm_max_speed_kmh=cfg["calm_max_speed_kmh"],
            fb_calm=cfg["fb_calm"], fb_stress=cfg["fb_stress"], fb_conf_road=cfg["fb_conf_road"], dead_end_cte_sql=dead_cte, canopy_cte_sql=can_cte,
        ))
        self.conn.execute("DROP TABLE IF EXISTS tmp_ov_div_h3_res9_50; DROP TABLE IF EXISTS tmp_road_country_speeds_50; DROP TABLE IF EXISTS tmp_cfg_road_magnets_50; DROP TABLE IF EXISTS tmp_cfg_daas_variables_50;")

    def process_overture_morphology(
        self,
        raw_exprs: Dict[str, str],
        div_bridge_expr: Optional[str] = None,
        div_contour_exprs: Optional[Dict[int, str]] = None,
        addr_profile_expr: Optional[str] = None,
        out_tables: Optional[Dict[str, str]] = None,
        road_network_exprs: Optional[Dict[str, str]] = None,
    ) -> Dict[str, int]:
        """[REG-DL-03] [REG-SUPER-01] Builds Phase 2 morphology tables (or delegates Phase 1 in-memory when road_network_exprs is None)."""
        t0 = time.time()
        eff_out = dict(out_tables) if out_tables is not None else dict(_PHASE2_TABLES)
        phase2_out = {k: v for k, v in eff_out.items() if k not in _PHASE1_TABLES}
        if road_network_exprs is None:
            p1_out = {k: (eff_out[k] if k in eff_out else v) for k, v in _PHASE1_TABLES.items()}
            OvertureRoadNetworkProcessor(
                self.conn, road_network_memory_limit_gb=self.morphology_memory_limit_gb, config=self.config,
            ).process_overture_road_network(
                raw_roads_expr=raw_exprs["transportation_segment"],
                div_bridge_expr=div_bridge_expr or "",
                div_contour_exprs=div_contour_exprs or {},
                out_tables=p1_out,
            )
            road_network_exprs = {
                "ov_road_topology_res12": p1_out["ov_road_topology_res12"],
                "ov_road_magnets_res12": p1_out["ov_road_magnets_res12"],
            }

        cfg = self.load_overture_morphology_cfgs(addr_profile_expr=addr_profile_expr)
        mag_cnt = self._reconstruct_road_magnets_from_phase1(
            road_network_exprs["ov_road_topology_res12"], road_network_exprs["ov_road_magnets_res12"],
        )
        if mag_cnt == 0:
            self.materialize_zero_row_outputs(phase2_out)
            return {cid: 0 for cid in eff_out}

        self._normalize_raw_inputs(raw_exprs, cfg)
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
            poi_name_nl_expr="COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))", poi_brand_expr="NULLIF(TRIM(CAST(misc.brand AS VARCHAR)), '')", poi_brand_wd_expr="NULLIF(TRIM(CAST(misc.brand_wikidata AS VARCHAR)), '')",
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
        enforce_strict_multipart_geometry(self.conn, phase2_out["ov_building_3d_bosa_res12"], "geometry", "MULTIPOINT")
        if "ov_road_canopy_res9" in phase2_out:
            self.conn.execute("DROP TABLE IF EXISTS tmp_ov_flt_lu; DROP TABLE IF EXISTS tmp_ov_flt_bld; DROP TABLE IF EXISTS tmp_ov_flt_addr; DROP TABLE IF EXISTS tmp_ov_flt_poi; DROP TABLE IF EXISTS tmp_nuis_roads; DROP TABLE IF EXISTS tmp_nuis_polys; DROP TABLE IF EXISTS tmp_nuis_pois;")
            self._build_road_canopy_res9(raw_exprs, div_bridge_expr, cfg, phase2_out["ov_road_canopy_res9"])
        log_perf("50.1 Overture Facade Snapping (0 GTFS), BOSA 3D, 7 Nuisances & Res 9 Road Canopy", t0, _STAGE_ID, conn=self.conn)
        return {cid: int((self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone() or (0,))[0]) for cid, tbl in eff_out.items()}
