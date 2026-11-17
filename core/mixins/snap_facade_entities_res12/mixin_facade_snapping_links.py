# core/mixins/snap_facade_entities_res12/mixin_facade_snapping_links.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.udfs.udfs_h3_indexing import _h3_grid_disk_udf

_SNAP_SQL_DIR = Path("core/sql/snap_facade_entities_res12")


class FacadeSnappingLinksMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-48] Worker-scoped 1-M facade snapping
    (ST_Boundary) and BOSA door reconciliation per h3_res8 block driven by facade_snapping_cfg.csv.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def _register_facade_lexical_macro_on(
        target_conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]
    ) -> None:
        """1. Compiles FR/NL street prefixes and suffixes into DuckDB norm_lex(s) macro on target_conn."""
        pfx_key = (
            "snap_facade_entities_res12.street_prefixes_fr_nl"
            if "snap_facade_entities_res12.street_prefixes_fr_nl" in config
            else "build_road_magnets_res12.street_prefixes_fr_nl"
        )
        sfx_key = (
            "snap_facade_entities_res12.street_suffixes_nl"
            if "snap_facade_entities_res12.street_suffixes_nl" in config
            else "build_road_magnets_res12.street_suffixes_nl"
        )
        prefixes = [str(p).strip().lower() for p in config[pfx_key] if str(p).strip()]
        suffixes = [str(s).strip().lower() for s in config[sfx_key] if str(s).strip()]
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

    def _get_lpt_sorted_r8_cells(self: Any, flt_tables: Dict[str, str]) -> List[int]:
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
            f"WITH m_r8 AS (SELECT h3_res8 AS r8, COUNT(*) AS n_mag FROM tmp_road_magnets WHERE h3_res8 > 0 GROUP BY 1), "
            f"c_r8 AS (SELECT r8, SUM(cost) AS geom_cost FROM ({cost_union}) WHERE r8 > 0 GROUP BY 1), "
            f"u_r8 AS (SELECT r8 FROM m_r8 UNION SELECT r8 FROM c_r8) "
            f"SELECT u.r8 FROM u_r8 u LEFT JOIN m_r8 m ON u.r8 = m.r8 LEFT JOIN c_r8 c ON u.r8 = c.r8 "
            f"ORDER BY COALESCE(c.geom_cost, 0) DESC, COALESCE(m.n_mag, 0) DESC, u.r8 ASC"
        )
        return [int(r[0]) for r in self.conn.execute(q_lpt).fetchall()]

    def _build_transit_and_land_use_links(
        self: Any,
        flt_tables: Dict[str, str],
        magnets_src_expr: str = "tmp_road_magnets",
        batch_r8: Optional[List[int]] = None,
    ) -> None:
        """1. Snaps surface transit routes, transit stops, and land_use boundaries per h3_res8 block."""
        cfg = self.get_facade_snapping_cfg()
        rt_cfg, st_cfg, lu_cfg = cfg["TRANSIT_ROUTE"], cfg["TRANSIT_STOP"], cfg["LAND_USE"]
        if batch_r8:
            r8_in = ", ".join(str(x) for x in batch_r8)
            halo_set = sorted({c for r8 in batch_r8 for c in _h3_grid_disk_udf(r8, 1)})
            halo_in = ", ".join(str(x) for x in (halo_set or batch_r8))
            mag_owner_flt, mag_halo_flt = f"m.h3_res8 IN ({r8_in})", f"h3_res8 IN ({halo_in})"
            owner_flt = f"h3_to_parent_macro(h3_cell, 8) IN ({r8_in})"
            halo_flt = f"h3_to_parent_macro(h3_cell, 8) IN ({halo_in})"
            owner_lu_flt = f"h3_to_parent_macro(h3_r9, 8) IN ({r8_in})"
        else:
            mag_owner_flt = mag_halo_flt = owner_flt = halo_flt = owner_lu_flt = "1=1"

        empty_flt = "(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, FALSE AS has_name, NULL::GEOMETRY('EPSG:3812') AS geometry, {'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'operator': NULL, 'route_type': NULL, 'subtype': NULL, 'class': NULL} AS misc, []::BIGINT[] AS h3_res9 WHERE 1=0)"
        rt_expr = flt_tables["transit_route"] if "transit_route" in flt_tables else empty_flt
        st_expr = flt_tables["transit_stop"] if "transit_stop" in flt_tables else empty_flt
        lu_expr = flt_tables["base_land_use"] if "base_land_use" in flt_tables else empty_flt

        rt_id = self.resolve_entity_id_expr(rt_expr) if "transit_route" in flt_tables else "id"
        st_id = self.resolve_entity_id_expr(st_expr) if "transit_stop" in flt_tables else "id"
        lu_id = self.resolve_entity_id_expr(lu_expr) if "base_land_use" in flt_tables else "id"

        lu_cols = self.get_relation_columns(lu_expr)
        res_lm = self.conn.execute(f"DESCRIBE SELECT misc FROM {lu_expr}").fetchone() if "misc" in lu_cols else None
        lm_keys: Set[str] = set(get_top_level_struct_keys(str(res_lm[1]))) if res_lm else set()
        lu_fr = "COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_fr" in lm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in lm_keys else "NULL::VARCHAR")
        lu_nl = "COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_nl" in lm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in lm_keys else "NULL::VARCHAR")
        green_key = "snap_facade_entities_res12.min_unnamed_green_area_m2" if "snap_facade_entities_res12.min_unnamed_green_area_m2" in self.config else "build_super_magnet_store.min_unnamed_green_area_m2"

        s1 = (_SNAP_SQL_DIR / "01_transit_and_land_use_links.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                magnets_src_expr=magnets_src_expr,
                mag_halo_r8_filter=mag_halo_flt,
                mag_owner_r8_filter=mag_owner_flt,
                owner_r8_filter=owner_flt,
                halo_r8_filter=halo_flt,
                owner_lu_r8_filter=owner_lu_flt,
                route_id_expr=rt_id,
                flt_route_expr=rt_expr,
                route_enabled_sql="TRUE" if rt_cfg["enabled"].lower() == "true" else "FALSE",
                route_bbox_pad_m=float(rt_cfg["bbox_pad_m"]),
                route_snap_max_dist_m=float(rt_cfg["snap_max_dist_m"]),
                stop_id_expr=st_id,
                flt_stop_expr=st_expr,
                stop_enabled_sql="TRUE" if st_cfg["enabled"].lower() == "true" else "FALSE",
                stop_snap_max_dist_m=float(st_cfg["snap_max_dist_m"]),
                lu_id_expr=lu_id,
                flt_lu_expr=lu_expr,
                lu_enabled_sql="TRUE" if lu_cfg["enabled"].lower() == "true" else "FALSE",
                lu_name_fr_expr=lu_fr,
                lu_name_nl_expr=lu_nl,
                min_unnamed_green_area_m2=float(self.config[green_key]),
                lu_boundary_simplify_tol_m=float(lu_cfg["boundary_simplify_tol_m"]),
                lu_bbox_pad_m=float(lu_cfg["bbox_pad_m"]),
                lu_snap_max_dist_m=float(lu_cfg["snap_max_dist_m"]),
                lu_active_facade_max_dist_m=float(lu_cfg["active_facade_max_dist_m"]),
            )
        )

    def _build_buildings_addresses_and_pois_links(
        self: Any,
        flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str],
        batch_r8: Optional[List[int]] = None,
    ) -> None:
        """1. Extracts halo master buildings, reconciles BOSA doors, snaps POIs, and unites 3-source building links."""
        cfg = self.get_facade_snapping_cfg()
        bld_cfg, addr_cfg, poi_cfg = cfg["BUILDING"], cfg["ADDRESS"], cfg["POI"]
        if batch_r8:
            r8_in = ", ".join(str(x) for x in batch_r8)
            halo_set = sorted({c for r8 in batch_r8 for c in _h3_grid_disk_udf(r8, 1)})
            halo_in = ", ".join(str(x) for x in (halo_set or batch_r8))
            owner_flt = f"h3_to_parent_macro(h3_cell, 8) IN ({r8_in})"
            halo_flt = f"h3_to_parent_macro(h3_cell, 8) IN ({halo_in})"
            bld_owner_flt = f"h3_to_parent_macro(b.h3_cell, 8) IN ({r8_in})"
            bld_halo_flt = f"h3_to_parent_macro(b.h3_cell, 8) IN ({halo_in})"
        else:
            owner_flt = halo_flt = bld_owner_flt = bld_halo_flt = "TRUE"

        empty_bld = "(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, FALSE AS has_name, NULL::GEOMETRY('EPSG:3812') AS geometry, {'subtype': NULL, 'class': NULL, 'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'height': NULL, 'num_floors': NULL} AS misc WHERE 1=0)"
        flt_bld = flt_tables["buildings_building"] if "buildings_building" in flt_tables else empty_bld
        master_bld = ent_bld_expr if (ent_bld_expr and self.get_relation_columns(ent_bld_expr)) else flt_bld
        flt_bld_id = self.resolve_entity_id_expr(flt_bld) if "buildings_building" in flt_tables else "id"
        b_cols = self.get_relation_columns(master_bld)
        ent_bld_id = self.resolve_entity_id_expr(master_bld, cols=b_cols) if b_cols else "b.id"
        res_bm = self.conn.execute(f"DESCRIBE SELECT misc FROM {master_bld}").fetchone() if "misc" in b_cols else None
        bm_keys: Set[str] = set(get_top_level_struct_keys(str(res_bm[1]))) if res_bm else set()
        b_fr = "COALESCE(CAST(b.misc.name_fr AS VARCHAR), CAST(b.misc.name AS VARCHAR))" if "name_fr" in bm_keys else ("CAST(b.misc.name AS VARCHAR)" if "name" in bm_keys else "NULL::VARCHAR")
        b_nl = "COALESCE(CAST(b.misc.name_nl AS VARCHAR), CAST(b.misc.name AS VARCHAR))" if "name_nl" in bm_keys else ("CAST(b.misc.name AS VARCHAR)" if "name" in bm_keys else "NULL::VARCHAR")
        b_ht = "TRY_CAST(b.misc.height AS DOUBLE)" if "height" in bm_keys else "NULL::DOUBLE"
        b_fl = "TRY_CAST(b.misc.num_floors AS INTEGER)" if "num_floors" in bm_keys else "NULL::INTEGER"

        empty_addr = "(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('EPSG:3812') AS geometry, {'street': NULL, 'street_fr': NULL, 'street_nl': NULL, 'number': NULL, 'unit': NULL, 'postcode': NULL} AS misc WHERE 1=0)"
        flt_addr = flt_tables["addresses_address"] if "addresses_address" in flt_tables else empty_addr
        addr_id = self.resolve_entity_id_expr(flt_addr) if "addresses_address" in flt_tables else "id"
        a_cols = self.get_relation_columns(flt_addr)
        res_am = self.conn.execute(f"DESCRIBE SELECT misc FROM {flt_addr}").fetchone() if "misc" in a_cols else None
        am_keys: Set[str] = set(get_top_level_struct_keys(str(res_am[1]))) if res_am else set()
        a_fr = "COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_fr" in am_keys else ("CAST(misc.street AS VARCHAR)" if "street" in am_keys else "NULL::VARCHAR")
        a_nl = "COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_nl" in am_keys else ("CAST(misc.street AS VARCHAR)" if "street" in am_keys else "NULL::VARCHAR")

        empty_poi = "(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, TRUE AS has_name, NULL::GEOMETRY('EPSG:3812') AS geometry, {'basic_category': NULL, 'category': NULL, 'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'brand': NULL, 'street': NULL, 'street_fr': NULL, 'street_nl': NULL, 'postcode': NULL} AS misc WHERE 1=0)"
        flt_poi = flt_tables["places_place"] if "places_place" in flt_tables else empty_poi
        poi_id = self.resolve_entity_id_expr(flt_poi) if "places_place" in flt_tables else "id"
        p_cols = self.get_relation_columns(flt_poi)
        res_pm = self.conn.execute(f"DESCRIBE SELECT misc FROM {flt_poi}").fetchone() if "misc" in p_cols else None
        pm_keys: Set[str] = set(get_top_level_struct_keys(str(res_pm[1]))) if res_pm else set()
        p_fr = "COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_fr" in pm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in pm_keys else "NULL::VARCHAR")
        p_nl = "COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_nl" in pm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in pm_keys else "NULL::VARCHAR")
        ps_fr = "COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_fr" in pm_keys else ("CAST(misc.street AS VARCHAR)" if "street" in pm_keys else "NULL::VARCHAR")
        ps_nl = "COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_nl" in pm_keys else ("CAST(misc.street AS VARCHAR)" if "street" in pm_keys else "NULL::VARCHAR")
        brand_e = "NULLIF(TRIM(CAST(misc.brand AS VARCHAR)), '')" if "brand" in pm_keys else "NULL::VARCHAR"

        s2 = (_SNAP_SQL_DIR / "02_buildings_addresses_pois_links.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                owner_r8_filter=owner_flt,
                halo_r8_filter=halo_flt,
                bld_owner_r8_filter=bld_owner_flt,
                bld_halo_r8_filter=bld_halo_flt,
                flt_bld_id_expr=flt_bld_id,
                flt_bld_expr=flt_bld,
                bld_enabled_sql="TRUE" if bld_cfg["enabled"].lower() == "true" else "FALSE",
                ent_bld_expr=master_bld,
                ent_bld_id_expr=ent_bld_id,
                bld_name_fr_expr=b_fr,
                bld_name_nl_expr=b_nl,
                bld_height_expr=b_ht,
                bld_floors_expr=b_fl,
                bld_boundary_simplify_tol_m=float(bld_cfg["boundary_simplify_tol_m"]),
                bld_bbox_pad_m=float(bld_cfg["bbox_pad_m"]),
                bld_active_facade_max_dist_m=float(bld_cfg["active_facade_max_dist_m"]),
                bld_snap_max_dist_m=float(bld_cfg["snap_max_dist_m"]),
                addr_id_expr=addr_id,
                flt_addr_expr=flt_addr,
                addr_enabled_sql="TRUE" if addr_cfg["enabled"].lower() == "true" else "FALSE",
                addr_street_fr_expr=a_fr,
                addr_street_nl_expr=a_nl,
                addr_to_bld_max_dist_m=float(addr_cfg["to_building_max_dist_m"]),
                addr_via_bld_max_dist_m=float(addr_cfg["active_facade_max_dist_m"]),
                addr_snap_max_dist_m=float(addr_cfg["snap_max_dist_m"]),
                poi_id_expr=poi_id,
                flt_poi_expr=flt_poi,
                poi_enabled_sql="TRUE" if poi_cfg["enabled"].lower() == "true" else "FALSE",
                poi_brand_expr=brand_e,
                poi_name_fr_expr=p_fr,
                poi_name_nl_expr=p_nl,
                poi_street_fr_expr=ps_fr,
                poi_street_nl_expr=ps_nl,
                poi_to_bld_max_dist_m=float(poi_cfg["to_building_max_dist_m"]),
                poi_snap_max_dist_m=float(poi_cfg["snap_max_dist_m"]),
            )
        )
