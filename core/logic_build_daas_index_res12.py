# core/logic_build_daas_index_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.build_daas_index_res12 import (
    DaasIndexReportsMixin,
    DaasIndexVariablesMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)

__all__ = ["BuildDaasIndexRes12Processor"]


class BuildDaasIndexRes12Processor(
    DaasIndexReportsMixin,
    DaasIndexVariablesMixin,
    BaseProcessor,
):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Data-Driven 3D BOSA Urban Morphology, Road Stress/Canopy, 194 Multi-Country Commercial Brands,
    Ring-1/Ring-3 Socio-POI & 63-Column Super Magnet Index Engine.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_magnet_index_table: str) -> None:
        """1. Generates a 0-row SSOT-typed super_magnet_index table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.create_empty_contract_relation(
            out_magnet_index_table, ParquetContractValidator.get_super_magnet_index_contract(metric_crs=self.metric_crs), is_view=False
        )

    def _prepare_daas_inputs(
        self,
        road_magnets_expr: Optional[str],
        magnet_bosa_stats_expr: Optional[str],
        magnet_features_expr: Optional[str],
        building_3d_expr: Optional[str],
        magnet_nuisances_expr: Optional[str],
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
    ) -> int:
        """1. Prepares tmp_road_magnets, tmp_magnet_bosa_stats, tmp_bld_3d_enriched, tmp_daas_pois, and tmp_magnet_nuisances."""
        if not road_magnets_expr or not self.get_relation_columns(road_magnets_expr):
            return 0
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS "
            f"SELECT *, ST_Centroid(geometry)::GEOMETRY('{self.metric_crs}') AS pt_0d_3812 FROM {road_magnets_expr}"
        )
        res_mags = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        n_mags = int(res_mags[0]) if res_mags else 0
        if n_mags == 0:
            return 0

        v = ParquetContractValidator(metric_crs=self.metric_crs)
        if magnet_bosa_stats_expr and self.get_relation_columns(magnet_bosa_stats_expr):
            self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_magnet_bosa_stats AS SELECT * FROM {magnet_bosa_stats_expr}")
        else:
            bosa_ctr = {**v.get_contract("ov_magnet_bosa_stats_res12"), "n_stops": "SMALLINT", "n_routes": "SMALLINT", "has_tram": "BOOLEAN", "has_bus": "BOOLEAN"}
            self.create_empty_contract_relation("tmp_magnet_bosa_stats", bosa_ctr, is_view=True)

        if building_3d_expr and self.get_relation_columns(building_3d_expr):
            self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_bld_3d_enriched AS SELECT * FROM {building_3d_expr}")
        else:
            bld_src = (
                ent_bld_expr
                if (ent_bld_expr and self.get_relation_columns(ent_bld_expr))
                else (flt_tables["buildings_building"] if "buildings_building" in flt_tables else "")
            )
            b_cols = self.get_relation_columns(bld_src) if bld_src else []
            if b_cols and "geometry" in b_cols:
                b3d_cfg = self.load_cfg_csv_to_temp_table(
                    "build_daas_index_res12.building_3d_rules_cfg_csv", "tmp_cfg_bld_3d_rules_21"
                )
                b3d_fb: Dict[str, float] = {}
                for _, r in b3d_cfg.items():
                    if r["enabled"].strip().lower() == "true":
                        fam, rkey = r["rule_family"].strip(), r["rule_key"].strip()
                        if fam == "DEFAULT_FLOORS_BY_CAT" and rkey == "default_floors_residential":
                            b3d_fb["default_floors_residential"] = float(r["num_val_1"].strip())
                        elif fam == "CONFIDENCE_SCORE" and rkey == "conf_fallback":
                            b3d_fb["conf_fallback"] = float(r["num_val_1"].strip())
                if "default_floors_residential" not in b3d_fb or "conf_fallback" not in b3d_fb:
                    raise ValueError("[REG-SUPER-02] [GLOBAL-ARC-25] Missing default_floors_residential or conf_fallback in building_3d_rules_cfg.csv.")
                res_b = self.conn.execute(f"DESCRIBE SELECT misc FROM {bld_src}").fetchone() if "misc" in b_cols else None
                b_keys = set(get_top_level_struct_keys(str(res_b[1]))) if res_b else set()
                sub_e = "COALESCE(NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), ''), 'unclassified')" if "subtype" in b_keys else "'unclassified'::VARCHAR"
                cls_e = "COALESCE(NULLIF(TRIM(CAST(misc.class AS VARCHAR)), ''), 'unclassified')" if "class" in b_keys else "'unclassified'::VARCHAR"
                id_e = self.resolve_entity_id_expr(bld_src, cols=b_cols)
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_bld_3d_enriched AS "
                    f"SELECT {id_e}::VARCHAR AS entity_id, {sub_e} AS primary_cat, {cls_e} AS secondary_cat, "
                    f"FALSE::BOOLEAN AS is_residential_locked, 0::INTEGER AS n_addrs, 0::INTEGER AS n_units, "
                    f"ST_Area(geometry)::DOUBLE AS area_2d_m2, {b3d_fb['default_floors_residential']}::DOUBLE AS est_floors, {b3d_fb['conf_fallback']}::DOUBLE AS bld_3d_conf, "
                    f"NULL::VARCHAR AS magnet_id, []::VARCHAR[] AS magnet_ids, h3_cell::BIGINT AS h3_res9 "
                    f"FROM {bld_src} WHERE h3_cell > 0 AND geometry IS NOT NULL"
                )
            else:
                self.create_empty_contract_relation(
                    "tmp_bld_3d_enriched", v.get_contract("ov_building_3d_bosa_res12"), is_view=True
                )

        mf_cols = self.get_relation_columns(magnet_features_expr) if magnet_features_expr else []
        poi_src = flt_tables["places_place"] if "places_place" in flt_tables else ""
        p_cols = self.get_relation_columns(poi_src) if poi_src else []
        p_keys: set[str] = set()
        br_e, nm_e, r10_e = "NULL::VARCHAR", "NULL::VARCHAR", "0::BIGINT"
        if p_cols:
            res_p = self.conn.execute(f"DESCRIBE SELECT misc FROM {poi_src}").fetchone() if "misc" in p_cols else None
            p_keys = set(get_top_level_struct_keys(str(res_p[1]))) if res_p else set()
            p_id_e = self.resolve_entity_id_expr(poi_src, cols=p_cols)
            if "misc" in p_cols:
                br_e = "NULLIF(TRIM(CAST(misc.brand AS VARCHAR)), '')" if "brand" in p_keys else "NULL::VARCHAR"
                nm_e = "NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in p_keys else "NULL::VARCHAR"
                r10_e = (
                    "COALESCE(h3_res10[1], 0)::BIGINT" if "h3_res10" in p_cols
                    else (
                        f"COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid(ST_Transform(geometry, '{self.metric_crs}', 'OGC:CRS84', true))), "
                        f"ST_X(ST_Centroid(ST_Transform(geometry, '{self.metric_crs}', 'OGC:CRS84', true))), 10), 0)::BIGINT"
                        if "geometry" in p_cols else "0::BIGINT"
                    )
                )
            else:
                g_row = self.conn.execute(f"DESCRIBE SELECT geometry FROM {poi_src}").fetchone() if "geometry" in p_cols else None
                b_row = self.conn.execute(f"DESCRIBE SELECT brand FROM {poi_src}").fetchone() if "brand" in p_cols else None
                g_wgs = "ST_GeomFromWKB(geometry)" if (g_row is not None and str(g_row[1]).upper() == "BLOB") else "geometry"
                br_e = "NULLIF(TRIM(CAST(brand.names.primary AS VARCHAR)), '')" if (b_row is not None and "names" in str(b_row[1]).lower()) else "NULL::VARCHAR"
                nm_e = "NULLIF(TRIM(CAST(names.primary AS VARCHAR)), '')" if "names" in p_cols else "NULL::VARCHAR"
                r10_e = f"COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid({g_wgs})), ST_X(ST_Centroid({g_wgs})), 10), 0)::BIGINT" if "geometry" in p_cols else "0::BIGINT"
            if mf_cols:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_raw_poi_brands AS "
                    f"SELECT {p_id_e}::VARCHAR AS entity_id, FIRST({br_e}) AS raw_brand, FIRST({nm_e}) AS raw_name, "
                    f"FIRST({r10_e}) AS raw_h3_res10 FROM {poi_src} GROUP BY 1"
                )

        if mf_cols:
            mf_br_e = "NULLIF(TRIM(CAST(f.brand_name AS VARCHAR)), '')" if "brand_name" in mf_cols else "NULL::VARCHAR"
            if not p_cols:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_daas_pois AS "
                    f"SELECT f.entity_id::VARCHAR AS entity_id, f.h3_res9::BIGINT AS h3_res9, "
                    f"CASE WHEN f.h3_res12 > 0 THEN h3_to_parent_macro(f.h3_res12, 10)::BIGINT "
                    f"     WHEN f.h3_res11 > 0 THEN h3_to_parent_macro(f.h3_res11, 10)::BIGINT ELSE 0::BIGINT END AS h3_res10, "
                    f"COALESCE(f.primary_cat, 'unclassified')::VARCHAR AS primary_cat, COALESCE(f.secondary_cat, 'unclassified')::VARCHAR AS secondary_cat, "
                    f"COALESCE({mf_br_e}, NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), '')::VARCHAR AS brand_label, "
                    f"LOWER(COALESCE({mf_br_e}, NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), ''))::VARCHAR AS clean_label, "
                    f"(COALESCE(f.has_explicit_brand, FALSE) OR {mf_br_e} IS NOT NULL)::BOOLEAN AS has_explicit_brand "
                    f"FROM {magnet_features_expr} f WHERE f.entity_role = 'POI' AND f.h3_res9 > 0"
                )
            else:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_daas_pois AS "
                    f"SELECT f.entity_id::VARCHAR AS entity_id, f.h3_res9::BIGINT AS h3_res9, "
                    f"CASE WHEN f.h3_res12 > 0 THEN h3_to_parent_macro(f.h3_res12, 10)::BIGINT "
                    f"     WHEN f.h3_res11 > 0 THEN h3_to_parent_macro(f.h3_res11, 10)::BIGINT "
                    f"     ELSE COALESCE(rb.raw_h3_res10, 0)::BIGINT END AS h3_res10, "
                    f"COALESCE(f.primary_cat, 'unclassified')::VARCHAR AS primary_cat, COALESCE(f.secondary_cat, 'unclassified')::VARCHAR AS secondary_cat, "
                    f"COALESCE({mf_br_e}, rb.raw_brand, NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), rb.raw_name, '')::VARCHAR AS brand_label, "
                    f"LOWER(COALESCE({mf_br_e}, rb.raw_brand, NULLIF(TRIM(f.name_fr), ''), NULLIF(TRIM(f.name_nl), ''), rb.raw_name, ''))::VARCHAR AS clean_label, "
                    f"(COALESCE(f.has_explicit_brand, FALSE) OR {mf_br_e} IS NOT NULL OR rb.raw_brand IS NOT NULL)::BOOLEAN AS has_explicit_brand "
                    f"FROM {magnet_features_expr} f LEFT JOIN tmp_raw_poi_brands rb ON f.entity_id = rb.entity_id "
                    f"WHERE f.entity_role = 'POI' AND f.h3_res9 > 0"
                )
        elif p_cols:
            p_id_e = self.resolve_entity_id_expr(poi_src, cols=p_cols)
            c1_e = "COALESCE(NULLIF(TRIM(CAST(misc.basic_category AS VARCHAR)), ''), 'unclassified')" if "basic_category" in p_keys else ("COALESCE(NULLIF(TRIM(CAST(basic_category AS VARCHAR)), ''), 'unclassified')" if "basic_category" in p_cols else "'unclassified'::VARCHAR")
            c2_e = "COALESCE(NULLIF(TRIM(CAST(misc.category AS VARCHAR)), ''), 'unclassified')" if "category" in p_keys else ("COALESCE(NULLIF(TRIM(CAST(taxonomy.primary AS VARCHAR)), ''), 'unclassified')" if "taxonomy" in p_cols else "'unclassified'::VARCHAR")
            h9_e = "h3_cell::BIGINT" if "h3_cell" in p_cols else f"h3_to_parent_macro({r10_e}, 9)::BIGINT"
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_daas_pois AS "
                f"SELECT {p_id_e}::VARCHAR AS entity_id, {h9_e} AS h3_res9, {r10_e} AS h3_res10, {c1_e} AS primary_cat, {c2_e} AS secondary_cat, "
                f"COALESCE({br_e}, {nm_e}, '')::VARCHAR AS brand_label, LOWER(COALESCE({br_e}, {nm_e}, ''))::VARCHAR AS clean_label, "
                f"({br_e} IS NOT NULL)::BOOLEAN AS has_explicit_brand FROM {poi_src} WHERE {h9_e} > 0"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_daas_pois AS "
                "SELECT ''::VARCHAR AS entity_id, 0::BIGINT AS h3_res9, 0::BIGINT AS h3_res10, ''::VARCHAR AS primary_cat, ''::VARCHAR AS secondary_cat, "
                "''::VARCHAR AS brand_label, ''::VARCHAR AS clean_label, FALSE::BOOLEAN AS has_explicit_brand WHERE 1=0"
            )

        if magnet_nuisances_expr and self.get_relation_columns(magnet_nuisances_expr):
            self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_magnet_nuisances AS SELECT * FROM {magnet_nuisances_expr}")
        else:
            nuis_ctr = {**v.get_contract("ov_magnet_nuisances_res12"), "dist_rail_track_m": "DOUBLE", "dist_tram_track_m": "DOUBLE", "dist_bus_route_m": "DOUBLE"}
            self.create_empty_contract_relation("tmp_magnet_nuisances", nuis_ctr, is_view=True)
        return n_mags

    def process_daas_index_res12(
        self,
        road_magnets_expr: Optional[str],
        magnet_bosa_stats_expr: Optional[str],
        magnet_features_expr: Optional[str],
        building_3d_expr: Optional[str],
        magnet_nuisances_expr: Optional[str],
        clip_road_expr: Optional[str],
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        out_magnet_index_table: str,
        reports_out_dir: Optional[Path] = None,
        road_canopy_expr: Optional[str] = None,
    ) -> List[Path]:
        """1. Executes H3 Res 9 3D morphology, road canopy, brand scoring, and 63-column super_magnet_index assembly."""
        t0 = time.time()
        with heartbeat_monitor("21.1 3D BOSA Morphology, Road Canopy & Brand Scoring", "build_daas_index_res12"):
            if self._prepare_daas_inputs(
                road_magnets_expr,
                magnet_bosa_stats_expr,
                magnet_features_expr,
                building_3d_expr,
                magnet_nuisances_expr,
                ent_bld_expr,
                flt_tables,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in build_daas_index_res12.")
                self._create_all_empty_outputs(out_magnet_index_table)
                return []

            road_src = (
                ""
                if road_canopy_expr
                else (
                    clip_road_expr
                    if (clip_road_expr and self.get_relation_columns(clip_road_expr))
                    else (flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else "")
                )
            )
            self._build_morpho_and_road_canopy(road_src, flt_tables, magnet_features_expr, road_canopy_expr=road_canopy_expr)
            self._build_socio_and_super_magnet_index(out_magnet_index_table)
        log_perf(
            "21.1 3D BOSA Morphology, Commercial Brands & 63-Column Super Magnet Index",
            t0,
            "build_daas_index_res12",
            conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["build_daas_index_res12.export_ascii_reports"]):
            return self.generate_daas_index_audit_reports(reports_out_dir, out_magnet_index_table)
        return []
