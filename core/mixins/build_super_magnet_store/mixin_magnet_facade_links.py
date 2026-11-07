# core/mixins/build_super_magnet_store/mixin_magnet_facade_links.py
# VERSION ID: 07

from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.udfs.udfs_h3_indexing import _h3_grid_disk_udf

_MAG_SQL_DIR = Path("core/sql/build_super_magnet_store")


class MagnetFacadeLinksMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10] & [GLOBAL-ARC-48] Micro-Brique 18.2: Worker-scoped 1-M facade snapping
    (ST_Boundary) and BOSA short-circuit per h3_res8 block.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _build_transit_and_land_use_links(
        self: Any,
        flt_tables: Dict[str, str],
        magnets_src_expr: str = "tmp_road_magnets",
        batch_r8: Optional[List[int]] = None,
    ) -> None:
        """
        1. Snaps surface transit routes (<= 14m) and transit stops (<= 45m) within the h3_res8 block.
        2. Reconstitutes master land_use polygons and links active facade magnets along ST_Boundary.
        """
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

        s2 = (_MAG_SQL_DIR / "02_transit_and_land_use_links.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                magnets_src_expr=magnets_src_expr,
                mag_halo_r8_filter=mag_halo_flt,
                mag_owner_r8_filter=mag_owner_flt,
                owner_r8_filter=owner_flt,
                halo_r8_filter=halo_flt,
                owner_lu_r8_filter=owner_lu_flt,
                route_id_expr=rt_id,
                flt_route_expr=rt_expr,
                route_snap_max_dist_m=float(self.config["build_super_magnet_store.route_snap_max_dist_m"]),
                stop_id_expr=st_id,
                flt_stop_expr=st_expr,
                stop_snap_max_dist_m=float(self.config["build_super_magnet_store.stop_snap_max_dist_m"]),
                lu_id_expr=lu_id,
                flt_lu_expr=lu_expr,
                lu_name_fr_expr=lu_fr,
                lu_name_nl_expr=lu_nl,
                min_unnamed_green_area_m2=float(self.config["build_super_magnet_store.min_unnamed_green_area_m2"]),
                lu_snap_max_dist_m=float(self.config["build_super_magnet_store.lu_snap_max_dist_m"]),
                lu_active_facade_max_dist_m=float(self.config["build_super_magnet_store.lu_active_facade_max_dist_m"]),
                boundary_simplify_tolerance_m=float(self.config["build_super_magnet_store.boundary_simplify_tolerance_m"]),
            )
        )

    def _build_buildings_addresses_and_pois_links(
        self: Any,
        flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str],
        batch_r8: Optional[List[int]] = None,
    ) -> None:
        """
        1. Extracts master buildings in the h3_res8 halo and links BOSA doors with orphan short-circuit.
        2. Snaps POIs and unites 3-source building links (OFFICIAL_BOSA_DOOR, FACADE_FOOTPRINT, POI_HOST).
        """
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

        s3 = (_MAG_SQL_DIR / "03_buildings_addresses_pois_links.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s3,
                owner_r8_filter=owner_flt, halo_r8_filter=halo_flt,
                bld_owner_r8_filter=bld_owner_flt, bld_halo_r8_filter=bld_halo_flt,
                flt_bld_id_expr=flt_bld_id, flt_bld_expr=flt_bld, ent_bld_expr=master_bld, ent_bld_id_expr=ent_bld_id,
                bld_name_fr_expr=b_fr, bld_name_nl_expr=b_nl, bld_height_expr=b_ht, bld_floors_expr=b_fl,
                bld_ring_bbox_pad_m=float(self.config["build_super_magnet_store.bld_ring_bbox_pad_m"]),
                addr_id_expr=addr_id, flt_addr_expr=flt_addr, addr_street_fr_expr=a_fr, addr_street_nl_expr=a_nl,
                addr_to_bld_max_dist_m=float(self.config["build_super_magnet_store.addr_to_bld_max_dist_m"]),
                addr_via_bld_max_dist_m=float(self.config["build_super_magnet_store.addr_via_bld_max_dist_m"]),
                boundary_simplify_tolerance_m=float(self.config["build_super_magnet_store.boundary_simplify_tolerance_m"]),
            )
        )

        empty_poi = "(SELECT ''::VARCHAR AS id, ''::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, TRUE AS has_name, NULL::GEOMETRY('EPSG:3812') AS geometry, {'basic_category': NULL, 'category': NULL, 'name': NULL, 'name_fr': NULL, 'name_nl': NULL, 'brand': NULL, 'street': NULL, 'street_fr': NULL, 'street_nl': NULL, 'postcode': NULL} AS misc WHERE 1=0)"
        flt_poi = flt_tables["places_place"] if "places_place" in flt_tables else empty_poi
        poi_id = self.resolve_entity_id_expr(flt_poi) if "places_place" in flt_tables else "id"
        p_cols = self.get_relation_columns(flt_poi)
        res_pm = self.conn.execute(f"DESCRIBE SELECT misc FROM {flt_poi}").fetchone() if "misc" in p_cols else None
        pm_keys: Set[str] = set(get_top_level_struct_keys(str(res_pm[1]))) if res_pm else set()
        p_fr = "COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_fr" in pm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in pm_keys else "NULL::VARCHAR")
        p_nl = "COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))" if "name_nl" in pm_keys else ("CAST(misc.name AS VARCHAR)" if "name" in pm_keys else "NULL::VARCHAR")
        ps_fr = "COALESCE(CAST(misc.street_fr AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_fr" in pm_keys else ("CAST(misc.street AS VARCHAR)" if "street" in am_keys else "NULL::VARCHAR")
        ps_nl = "COALESCE(CAST(misc.street_nl AS VARCHAR), CAST(misc.street AS VARCHAR))" if "street_nl" in pm_keys else ("CAST(misc.street AS VARCHAR)" if "street" in am_keys else "NULL::VARCHAR")
        brand_e = "NULLIF(TRIM(CAST(misc.brand AS VARCHAR)), '')" if "brand" in pm_keys else "NULL::VARCHAR"

        s4 = (_MAG_SQL_DIR / "04_pois_and_active_bld_links.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s4,
                owner_r8_filter=owner_flt,
                poi_id_expr=poi_id, flt_poi_expr=flt_poi, poi_brand_expr=brand_e,
                poi_name_fr_expr=p_fr, poi_name_nl_expr=p_nl, poi_street_fr_expr=ps_fr, poi_street_nl_expr=ps_nl,
                poi_to_bld_max_dist_m=float(self.config["build_super_magnet_store.poi_to_bld_max_dist_m"]),
                poi_snap_max_dist_m=float(self.config["build_super_magnet_store.poi_snap_max_dist_m"]),
                bld_active_facade_max_dist_m=float(self.config["build_super_magnet_store.bld_active_facade_max_dist_m"]),
                bld_fallback_max_dist_m=float(self.config["build_super_magnet_store.bld_fallback_max_dist_m"]),
            )
        )
