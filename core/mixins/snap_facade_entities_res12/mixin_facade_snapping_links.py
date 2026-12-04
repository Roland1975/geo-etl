# core/mixins/snap_facade_entities_res12/mixin_facade_snapping_links.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.udfs.udfs_h3_indexing import _h3_grid_disk_udf, _h3_to_children_udf

_SNAP_SQL_DIR = Path("core/sql/snap_facade_entities_res12")


class FacadeSnappingLinksMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-48] Worker-scoped 1-M facade snapping
    (ST_Boundary) and BOSA door reconciliation per h3_res8 block driven by facade_snapping_cfg.csv.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _get_lpt_sorted_r8_cells(self: Any, flt_tables: Dict[str, str], magnets_r8_expr: Optional[str] = None) -> List[int]:
        """1. Orders active h3_res8 blocks by descending geometric cost (LAND_USE + BUILDING + POI) [GLOBAL-ARC-48]."""
        cost_selects = [
            f"SELECT h3_to_parent_macro(h3_cell, 8)::BIGINT AS r8, COUNT(*) * {w} AS cost "
            f"FROM {flt_tables[k]} WHERE h3_cell > 0 GROUP BY 1"
            for k, w in (
                ("base_land_use", 5),
                ("buildings_building", 2),
                ("places_place", 1),
                ("addresses_address", 1),
                ("transit_stop", 1),
            )
            if k in flt_tables and self.get_relation_columns(flt_tables[k])
        ]
        cost_union = (
            " UNION ALL ".join(cost_selects)
            if cost_selects
            else "SELECT 0::BIGINT AS r8, 0::BIGINT AS cost WHERE 1=0"
        )
        q_lpt = (
            f"WITH m_r8 AS (SELECT h3_res8 AS r8, COUNT(*) AS n_mag FROM {magnets_r8_expr or 'tmp_road_magnets'} WHERE h3_res8 > 0 GROUP BY 1), "
            f"c_r8 AS (SELECT r8, SUM(cost) AS geom_cost FROM ({cost_union}) WHERE r8 > 0 GROUP BY 1), "
            f"u_r8 AS (SELECT r8 FROM m_r8 UNION SELECT r8 FROM c_r8) "
            f"SELECT u.r8 FROM u_r8 u LEFT JOIN m_r8 m ON u.r8 = m.r8 LEFT JOIN c_r8 c ON u.r8 = c.r8 "
            f"ORDER BY COALESCE(c.geom_cost, 0) DESC, COALESCE(m.n_mag, 0) DESC, u.r8 ASC"
        )
        return [int(r[0]) for r in self.conn.execute(q_lpt).fetchall()]

    def _resolve_snapping_sql_meta(
        self: Any, flt_tables: Dict[str, str], ent_bld_expr: Optional[str]
    ) -> Dict[str, Any]:
        """1. Resolves CSV config, relation expressions, and SQL templates once in master for spawn workers."""
        cfg = self.get_facade_snapping_cfg()
        gtfs_rt_cfg = self.load_cfg_csv_to_temp_table(
            "snap_facade_entities_res12.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_19"
        )
        rt_whens: List[str] = []
        default_route_lbl, stop_default_type = "", ""
        for code_k, r_rt in gtfs_rt_cfg.items():
            en_rt = r_rt["enabled"].strip().lower()
            if en_rt not in {"true", "false"}:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r_rt['enabled']}' in gtfs_route_types_cfg for '{code_k}'.")
            if en_rt != "true":
                continue
            r_lbl, s_lbl = r_rt["route_label"].strip().replace("'", "''"), r_rt["stop_label"].strip().replace("'", "''")
            if not r_lbl or not s_lbl:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty route_label/stop_label in gtfs_route_types_cfg for '{code_k}'.")
            rt_whens.append(f"WHEN '{code_k.strip().replace(chr(39), chr(39) * 2)}' THEN '{r_lbl}'")
            if code_k.strip() == "3" or (not default_route_lbl and r_rt["mode"].strip().lower() == "bus"):
                default_route_lbl, stop_default_type = r_lbl, s_lbl
        if not rt_whens or not default_route_lbl or not stop_default_type:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Missing active bus route_type in gtfs_route_types_cfg.csv.")
        route_type_case_sql = (
            f"CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') {' '.join(rt_whens)} "
            f"ELSE COALESCE(CAST(misc.route_type AS VARCHAR), '{default_route_lbl}') END"
        )
        stop_op_raw = cfg["TRANSIT_STOP"]["default_operator_fallback"].strip()
        if not stop_op_raw or stop_op_raw.upper() == "NONE":
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty or NONE default_operator_fallback for TRANSIT_STOP.")
        stop_default_op = stop_op_raw.replace("'", "''")
        lu_exc_raw, lu_grn_raw = cfg["LAND_USE"]["exclude_subtypes_pipe"].strip(), cfg["LAND_USE"]["unnamed_green_subtypes_pipe"].strip()
        if not lu_exc_raw or not lu_grn_raw:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty exclude_subtypes_pipe/unnamed_green_subtypes_pipe for LAND_USE.")
        lu_exc_vals = [] if lu_exc_raw.upper() == "NONE" else [v.strip().lower().replace("'", "''") for v in lu_exc_raw.split("|") if v.strip()]
        lu_grn_vals = [] if lu_grn_raw.upper() == "NONE" else [v.strip().lower().replace("'", "''") for v in lu_grn_raw.split("|") if v.strip()]
        lu_exclude_in = ", ".join(f"'{v}'" for v in lu_exc_vals) if lu_exc_vals else "'__NONE__'"
        lu_green_in = ", ".join(f"'{v}'" for v in lu_grn_vals) if lu_grn_vals else "'__NONE__'"
        lex_meta = self.register_street_lexical_macro(self.conn, self.config, "snap_facade_entities_res12")
        empty_flt = self.render_sql("(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, FALSE AS has_name, NULL::GEOMETRY('{metric_crs}') AS geometry, {'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'operator': NULL, 'route_type': NULL, 'subtype': NULL, 'class': NULL} AS misc, []::BIGINT[] AS h3_res9 WHERE 1=0)")
        rt_expr = flt_tables["transit_route"] if "transit_route" in flt_tables else empty_flt
        st_expr = flt_tables["transit_stop"] if "transit_stop" in flt_tables else empty_flt
        lu_expr = flt_tables["base_land_use"] if "base_land_use" in flt_tables else empty_flt
        lu_cols = self.get_relation_columns(lu_expr)
        res_lm = self.conn.execute(f"DESCRIBE SELECT misc FROM {lu_expr}").fetchone() if "misc" in lu_cols else None
        lm_keys: Set[str] = set(get_top_level_struct_keys(str(res_lm[1]))) if res_lm else set()
        lu_fr = "COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_fr" in lm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in lm_keys else "NULL::VARCHAR")
        lu_nl = "COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_nl" in lm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in lm_keys else "NULL::VARCHAR")

        empty_bld = self.render_sql("(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, FALSE AS has_name, NULL::GEOMETRY('{metric_crs}') AS geometry, {'subtype': NULL, 'class': NULL, 'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'height': NULL, 'num_floors': NULL} AS misc WHERE 1=0)")
        flt_bld = flt_tables["buildings_building"] if "buildings_building" in flt_tables else empty_bld
        master_bld = ent_bld_expr if (ent_bld_expr and self.get_relation_columns(ent_bld_expr)) else flt_bld
        b_cols = self.get_relation_columns(master_bld)
        res_bm = self.conn.execute(f"DESCRIBE SELECT misc FROM {master_bld}").fetchone() if "misc" in b_cols else None
        bm_keys: Set[str] = set(get_top_level_struct_keys(str(res_bm[1]))) if res_bm else set()
        b_fr = "COALESCE(CAST(b.misc.name_fr AS VARCHAR), CAST(b.misc.name AS VARCHAR))" if "name_fr" in bm_keys else ("CAST(b.misc.name AS VARCHAR)" if "name" in bm_keys else "NULL::VARCHAR")
        b_nl = "COALESCE(CAST(b.misc.name_nl AS VARCHAR), CAST(b.misc.name AS VARCHAR))" if "name_nl" in bm_keys else ("CAST(b.misc.name AS VARCHAR)" if "name" in bm_keys else "NULL::VARCHAR")

        empty_addr = self.render_sql("(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('{metric_crs}') AS geometry, {'street': NULL, 'street_fr': NULL, 'street_nl': NULL, 'number': NULL, 'unit': NULL, 'postcode': NULL} AS misc WHERE 1=0)")
        flt_addr = flt_tables["addresses_address"] if "addresses_address" in flt_tables else empty_addr
        a_cols = self.get_relation_columns(flt_addr)
        res_am = self.conn.execute(f"DESCRIBE SELECT misc FROM {flt_addr}").fetchone() if "misc" in a_cols else None
        am_keys: Set[str] = set(get_top_level_struct_keys(str(res_am[1]))) if res_am else set()
        a_fr = "COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_fr" in am_keys else ("CAST(misc.street AS VARCHAR)" if "street" in am_keys else "NULL::VARCHAR")
        a_nl = "COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_nl" in am_keys else ("CAST(misc.street AS VARCHAR)" if "street" in am_keys else "NULL::VARCHAR")
        a_ctry = "COALESCE(NULLIF(UPPER(TRIM(CAST(misc.country AS VARCHAR))), ''), '')" if "country" in am_keys else "''::VARCHAR"
        a_reg = "COALESCE(UPPER(TRIM(CAST(misc.region AS VARCHAR))), '')" if "region" in am_keys else "''::VARCHAR"

        empty_poi = self.render_sql("(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, TRUE AS has_name, NULL::GEOMETRY('{metric_crs}') AS geometry, {'basic_category': NULL, 'category': NULL, 'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'brand': NULL, 'street': NULL, 'street_fr': NULL, 'street_nl': NULL, 'postcode': NULL} AS misc WHERE 1=0)")
        flt_poi = flt_tables["places_place"] if "places_place" in flt_tables else empty_poi
        p_cols = self.get_relation_columns(flt_poi)
        res_pm = self.conn.execute(f"DESCRIBE SELECT misc FROM {flt_poi}").fetchone() if "misc" in p_cols else None
        pm_keys: Set[str] = set(get_top_level_struct_keys(str(res_pm[1]))) if res_pm else set()
        p_fr = "COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_fr" in pm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in pm_keys else "NULL::VARCHAR")
        p_nl = "COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_nl" in pm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in pm_keys else "NULL::VARCHAR")
        ps_fr = "COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_fr" in pm_keys else ("CAST(misc.street AS VARCHAR)" if "street" in pm_keys else "NULL::VARCHAR")
        ps_nl = "COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_nl" in pm_keys else ("CAST(misc.street AS VARCHAR)" if "street" in pm_keys else "NULL::VARCHAR")
        return {
            "cfg": cfg,
            "s1": (_SNAP_SQL_DIR / "01_transit_and_land_use_links.sql").read_text(encoding="utf-8"),
            "s2": (_SNAP_SQL_DIR / "02_buildings_addresses_pois_links.sql").read_text(encoding="utf-8"),
            "rt_expr": rt_expr, "st_expr": st_expr, "lu_expr": lu_expr,
            "rt_id": self.resolve_entity_id_expr(rt_expr) if "transit_route" in flt_tables else "id",
            "st_id": self.resolve_entity_id_expr(st_expr) if "transit_stop" in flt_tables else "id",
            "lu_id": self.resolve_entity_id_expr(lu_expr) if "base_land_use" in flt_tables else "id",
            "lu_fr": lu_fr, "lu_nl": lu_nl,
            "flt_bld": flt_bld, "master_bld": master_bld,
            "flt_bld_id": self.resolve_entity_id_expr(flt_bld) if "buildings_building" in flt_tables else "id",
            "ent_bld_id": self.resolve_entity_id_expr(master_bld, cols=b_cols) if b_cols else "b.id",
            "b_fr": b_fr, "b_nl": b_nl,
            "b_ht": "TRY_CAST(b.misc.height AS DOUBLE)" if "height" in bm_keys else "NULL::DOUBLE",
            "b_fl": "TRY_CAST(b.misc.num_floors AS INTEGER)" if "num_floors" in bm_keys else "NULL::INTEGER",
            "flt_addr": flt_addr, "addr_id": self.resolve_entity_id_expr(flt_addr) if "addresses_address" in flt_tables else "id",
            "a_fr": a_fr, "a_nl": a_nl, "a_ctry": a_ctry, "a_reg": a_reg,
            "flt_poi": flt_poi, "poi_id": self.resolve_entity_id_expr(flt_poi) if "places_place" in flt_tables else "id",
            "p_fr": p_fr, "p_nl": p_nl, "ps_fr": ps_fr, "ps_nl": ps_nl,
            "brand_e": "NULLIF(TRIM(CAST(misc.brand AS VARCHAR)), '')" if "brand" in pm_keys else "NULL::VARCHAR",
            "postcode_clean_re": lex_meta["postcode_clean_re"],
            "house_num_strip_re": lex_meta["house_num_strip_re"],
            "house_num_extract_re": lex_meta["house_num_extract_re"],
            "route_type_case_sql": route_type_case_sql,
            "stop_default_op": stop_default_op,
            "stop_default_type": stop_default_type,
            "lu_exclude_in": lu_exclude_in,
            "lu_green_in": lu_green_in,
        }

    def _build_transit_and_land_use_links(
        self: Any,
        flt_tables: Dict[str, str],
        magnets_src_expr: str = "tmp_road_magnets",
        batch_r8: Optional[List[int]] = None,
        sql_meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        """1. Snaps surface transit routes, transit stops, and land_use boundaries per h3_res8 block."""
        meta = sql_meta if sql_meta is not None else self._resolve_snapping_sql_meta(flt_tables, None)
        cfg = meta["cfg"]
        rt_cfg, st_cfg, lu_cfg = cfg["TRANSIT_ROUTE"], cfg["TRANSIT_STOP"], cfg["LAND_USE"]
        if batch_r8:
            r8_in = ", ".join(str(x) for x in batch_r8)
            halo_set = sorted({c for r8 in batch_r8 for c in _h3_grid_disk_udf(r8, 1)}) or sorted(batch_r8)
            halo_in = ", ".join(str(x) for x in halo_set)
            o_r9 = [c for r8 in batch_r8 for c in _h3_to_children_udf(r8, 9)]
            h_r9 = [c for r8 in halo_set for c in _h3_to_children_udf(r8, 9)]
            o_rng = f"h3_cell BETWEEN {min(o_r9)} AND {max(o_r9)} AND " if o_r9 else ""
            h_rng = f"h3_cell BETWEEN {min(h_r9)} AND {max(h_r9)} AND " if h_r9 else ""
            mag_owner_flt = f"m.h3_res8 IN ({r8_in})"
            mag_halo_flt = f"h3_res8 BETWEEN {halo_set[0]} AND {halo_set[-1]} AND h3_res8 IN ({halo_in})"
            owner_flt = f"{o_rng}h3_to_parent_macro(h3_cell, 8) IN ({r8_in})"
            halo_flt = f"{h_rng}h3_to_parent_macro(h3_cell, 8) IN ({halo_in})"
            owner_lu_flt = f"h3_to_parent_macro(h3_r9, 8) IN ({r8_in})"
        else:
            mag_owner_flt = mag_halo_flt = owner_flt = halo_flt = owner_lu_flt = "1=1"
        self.conn.execute(
            self.render_sql(
                meta["s1"],
                magnets_src_expr=magnets_src_expr,
                mag_halo_r8_filter=mag_halo_flt,
                mag_owner_r8_filter=mag_owner_flt,
                owner_r8_filter=owner_flt,
                halo_r8_filter=halo_flt,
                owner_lu_r8_filter=owner_lu_flt,
                route_id_expr=meta["rt_id"],
                flt_route_expr=meta["rt_expr"],
                route_enabled_sql="TRUE" if rt_cfg["enabled"].lower() == "true" else "FALSE",
                route_bbox_pad_m=float(rt_cfg["bbox_pad_m"]),
                route_snap_max_dist_m=float(rt_cfg["snap_max_dist_m"]),
                stop_id_expr=meta["st_id"],
                flt_stop_expr=meta["st_expr"],
                stop_enabled_sql="TRUE" if st_cfg["enabled"].lower() == "true" else "FALSE",
                stop_snap_max_dist_m=float(st_cfg["snap_max_dist_m"]),
                lu_id_expr=meta["lu_id"],
                flt_lu_expr=meta["lu_expr"],
                lu_enabled_sql="TRUE" if lu_cfg["enabled"].lower() == "true" else "FALSE",
                lu_name_fr_expr=meta["lu_fr"],
                lu_name_nl_expr=meta["lu_nl"],
                min_unnamed_green_area_m2=float(self.config["snap_facade_entities_res12.min_unnamed_green_area_m2"]),
                lu_boundary_simplify_tol_m=float(lu_cfg["boundary_simplify_tol_m"]),
                lu_bbox_pad_m=float(lu_cfg["bbox_pad_m"]),
                lu_snap_max_dist_m=float(lu_cfg["snap_max_dist_m"]),
                lu_active_facade_max_dist_m=float(lu_cfg["active_facade_max_dist_m"]),
                route_type_case_sql=meta["route_type_case_sql"],
                stop_default_op=meta["stop_default_op"],
                stop_default_type=meta["stop_default_type"],
                lu_exclude_in=meta["lu_exclude_in"],
                lu_green_in=meta["lu_green_in"],
            )
        )

    def _build_buildings_addresses_and_pois_links(
        self: Any,
        flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str],
        batch_r8: Optional[List[int]] = None,
        sql_meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        """1. Extracts halo master buildings, reconciles BOSA doors, snaps POIs, and unites 3-source building links."""
        meta = sql_meta if sql_meta is not None else self._resolve_snapping_sql_meta(flt_tables, ent_bld_expr)
        cfg = meta["cfg"]
        bld_cfg, addr_cfg, poi_cfg = cfg["BUILDING"], cfg["ADDRESS"], cfg["POI"]
        if batch_r8:
            r8_in = ", ".join(str(x) for x in batch_r8)
            halo_set = sorted({c for r8 in batch_r8 for c in _h3_grid_disk_udf(r8, 1)}) or sorted(batch_r8)
            halo_in = ", ".join(str(x) for x in halo_set)
            o_r9 = [c for r8 in batch_r8 for c in _h3_to_children_udf(r8, 9)]
            h_r9 = [c for r8 in halo_set for c in _h3_to_children_udf(r8, 9)]
            o_rng = f"h3_cell BETWEEN {min(o_r9)} AND {max(o_r9)} AND " if o_r9 else ""
            h_rng = f"h3_cell BETWEEN {min(h_r9)} AND {max(h_r9)} AND " if h_r9 else ""
            bo_rng = f"b.h3_cell BETWEEN {min(o_r9)} AND {max(o_r9)} AND " if o_r9 else ""
            bh_rng = f"b.h3_cell BETWEEN {min(h_r9)} AND {max(h_r9)} AND " if h_r9 else ""
            owner_flt = f"{o_rng}h3_to_parent_macro(h3_cell, 8) IN ({r8_in})"
            halo_flt = f"{h_rng}h3_to_parent_macro(h3_cell, 8) IN ({halo_in})"
            bld_owner_flt = f"{bo_rng}h3_to_parent_macro(b.h3_cell, 8) IN ({r8_in})"
            bld_halo_flt = f"{bh_rng}h3_to_parent_macro(b.h3_cell, 8) IN ({halo_in})"
        else:
            owner_flt = halo_flt = bld_owner_flt = bld_halo_flt = "TRUE"
        self.conn.execute(
            self.render_sql(
                meta["s2"],
                owner_r8_filter=owner_flt,
                halo_r8_filter=halo_flt,
                bld_owner_r8_filter=bld_owner_flt,
                bld_halo_r8_filter=bld_halo_flt,
                flt_bld_id_expr=meta["flt_bld_id"],
                flt_bld_expr=meta["flt_bld"],
                bld_enabled_sql="TRUE" if bld_cfg["enabled"].lower() == "true" else "FALSE",
                ent_bld_expr=meta["master_bld"],
                ent_bld_id_expr=meta["ent_bld_id"],
                bld_name_fr_expr=meta["b_fr"],
                bld_name_nl_expr=meta["b_nl"],
                bld_height_expr=meta["b_ht"],
                bld_floors_expr=meta["b_fl"],
                bld_boundary_simplify_tol_m=float(bld_cfg["boundary_simplify_tol_m"]),
                bld_bbox_pad_m=float(bld_cfg["bbox_pad_m"]),
                bld_active_facade_max_dist_m=float(bld_cfg["active_facade_max_dist_m"]),
                bld_snap_max_dist_m=float(bld_cfg["snap_max_dist_m"]),
                addr_id_expr=meta["addr_id"],
                flt_addr_expr=meta["flt_addr"],
                addr_enabled_sql="TRUE" if addr_cfg["enabled"].lower() == "true" else "FALSE",
                addr_street_fr_expr=meta["a_fr"], addr_street_nl_expr=meta["a_nl"],
                addr_country_expr=meta["a_ctry"], addr_region_expr=meta["a_reg"],
                addr_to_bld_max_dist_m=float(addr_cfg["to_building_max_dist_m"]),
                addr_via_bld_max_dist_m=float(addr_cfg["active_facade_max_dist_m"]),
                addr_snap_max_dist_m=float(addr_cfg["snap_max_dist_m"]),
                poi_id_expr=meta["poi_id"], flt_poi_expr=meta["flt_poi"],
                poi_enabled_sql="TRUE" if poi_cfg["enabled"].lower() == "true" else "FALSE",
                poi_brand_expr=meta["brand_e"],
                poi_name_fr_expr=meta["p_fr"], poi_name_nl_expr=meta["p_nl"],
                poi_street_fr_expr=meta["ps_fr"], poi_street_nl_expr=meta["ps_nl"],
                poi_to_bld_max_dist_m=float(poi_cfg["to_building_max_dist_m"]),
                poi_snap_max_dist_m=float(poi_cfg["snap_max_dist_m"]),
                postcode_clean_re=meta["postcode_clean_re"],
                house_num_strip_re=meta["house_num_strip_re"],
                house_num_extract_re=meta["house_num_extract_re"],
            )
        )
