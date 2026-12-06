# core/mixins/build_daas_index_res12/mixin_daas_index_variables.py

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.utils.execution.exec_overture_locks import (
    ELIGIBLE_COMMERCIAL_LOCO_CATS,
    NON_COMMERCIAL_BRAND_KINDS,
    UTILITY_BRAND_EXCL_RX,
    VALID_BRAND_KINDS,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)

_DAAS_SQL_DIR = Path("core/sql/build_daas_index_res12")
__all__ = ["DaasIndexVariablesMixin", "VALID_BRAND_KINDS", "NON_COMMERCIAL_BRAND_KINDS", "ELIGIBLE_COMMERCIAL_LOCO_CATS", "UTILITY_BRAND_EXCL_RX"]


class DaasIndexVariablesMixin(SchemaIntrospectionMixin):
    """
    [REG-SUPER-01], [REG-SUPER-02] & [GLOBAL-ARC-25] Loads daas_variables_cfg.csv and brands_affluence_cfg.csv,
    prepares upstream Stage 18/19/20 relations, and executes 01_morpho_and_road_canopy.sql
    and 02_socio_and_super_magnet_index.sql.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_daas_variables_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads daas_variables_cfg.csv into tmp_cfg_daas_variables and validates required schema fields."""
        rows = self.load_cfg_csv_to_temp_table(
            "build_daas_index_res12.daas_variables_cfg_csv", "tmp_cfg_daas_variables"
        )
        valid_scopes = {"H3_RES9", "H3_RES10_RING3", "H3_RES9_RING3", "H3_RES12_HALO_R8", "H3_RES12"}
        for vn, r in rows.items():
            if r["enabled"].strip().lower() not in {"true", "false"}:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r['enabled']}' for '{vn}'.")
            if r["aggregation_scope"].strip() not in valid_scopes:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid aggregation_scope='{r['aggregation_scope']}' for '{vn}'.")
            if not r["formula_rule_enum"].strip():
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty formula_rule_enum for '{vn}'.")
        return rows

    def get_brands_affluence_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads brands_affluence_cfg.csv into tmp_cfg_brands_affluence and validates brand_kind enum."""
        rows = self.load_cfg_csv_to_temp_table(
            "build_daas_index_res12.brands_affluence_cfg_csv", "tmp_cfg_brands_affluence"
        )
        for pat, r in rows.items():
            bk = str(r["brand_kind"]).strip().upper()
            if not bk or bk not in VALID_BRAND_KINDS:
                raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Invalid brand_kind='{r['brand_kind']}' for '{pat}'.")
        return rows

    def _build_morpho_and_road_canopy(
        self: Any, road_src_expr: str, flt_tables: Dict[str, str], magnet_features_expr: Optional[str]
    ) -> None:
        """1. Prepares tmp_canopy_lu and executes 01_morpho_and_road_canopy.sql."""
        var_cfg = self.get_daas_variables_cfg()
        rm_cfg = self.load_cfg_csv_to_temp_table("build_daas_index_res12.road_magnets_cfg_csv", "tmp_cfg_road_magnets")
        spd_vals: List[str] = []
        for rc_key, r_row in rm_cfg.items():
            raw_pipe = str(r_row["country_default_speeds_pipe"]).strip()
            if not raw_pipe or raw_pipe.upper() == "NONE":
                continue
            for tok in raw_pipe.split("|"):
                parts = tok.strip().split(":")
                if len(parts) != 2 or len(parts[0].strip()) != 2 or not parts[1].strip().isdigit() or int(parts[1].strip()) <= 0:
                    raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid country_default_speeds_pipe token '{tok}' for road_class='{rc_key}'.")
                spd_vals.append(f"('{rc_key.strip().lower()}', '{parts[0].strip().upper()}', {int(parts[1].strip())}::INTEGER)")
        if spd_vals:
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds AS SELECT * FROM (VALUES {', '.join(spd_vals)}) AS t(road_class, country_iso2, speed_kmh)")
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds AS SELECT ''::VARCHAR AS road_class, ''::VARCHAR AS country_iso2, 0::INTEGER AS speed_kmh WHERE 1=0")

        ov_base = Path(str(self.config["global.overture_base_dir"]).strip())
        rel_k = "global.overture_release" if "global.overture_release" in self.config else "ingest_overture_transit.overture_release"
        ds_k = "global.overture_source_dataset" if "global.overture_source_dataset" in self.config else "ingest_overture_transit.overture_source_dataset"
        ov_rel_raw = str(self.config[rel_k]).strip()
        ov_ds_dir: Optional[Path] = None
        if ov_rel_raw.lower() != "active" or resolve_overture_manifest_path(self.config).is_file() or (ov_base / "active").is_symlink():
            ov_ds_dir = ov_base / resolve_active_overture_release(self.config) / str(self.config[ds_k]).strip()
        div_pq = (ov_ds_dir / "derived" / "divisions" / "division_h3_res9_bridge.parquet") if ov_ds_dir is not None else None
        if div_pq is not None and div_pq.is_file():
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_div_h3_res9 AS SELECT h3_cell::BIGINT AS h3_res9, UPPER(TRIM(country_iso2))::VARCHAR AS country_iso2, TRIM(region_scope)::VARCHAR AS region_scope "
                f"FROM read_parquet('{div_pq.as_posix()}') WHERE h3_cell > 0 AND country_iso2 IS NOT NULL "
                f"QUALIFY row_number() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 3 THEN 2 WHEN 2 THEN 3 ELSE 4 END ASC, division_id ASC) = 1"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_ov_div_h3_res9 AS SELECT 0::BIGINT AS h3_res9, ''::VARCHAR AS country_iso2, ''::VARCHAR AS region_scope WHERE 1=0")
        cal_pq = (ov_ds_dir / "derived" / "profiles" / "building_3d_calibration.parquet") if ov_ds_dir is not None else None
        if cal_pq is not None and cal_pq.is_file():
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_bld_3d_cal AS SELECT UPPER(TRIM(country_iso2))::VARCHAR AS country_iso2, TRIM(region_scope)::VARCHAR AS region_scope, "
                f"LOWER(TRIM(subtype))::VARCHAR AS subtype, LOWER(TRIM(\"class\"))::VARCHAR AS bld_class, n_total_entities::BIGINT AS n_total_entities, med_floor_height_m::DOUBLE AS med_floor_height_m "
                f"FROM read_parquet('{cal_pq.as_posix()}') WHERE med_floor_height_m IS NOT NULL AND med_floor_height_m > 0"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_ov_bld_3d_cal AS SELECT ''::VARCHAR AS country_iso2, ''::VARCHAR AS region_scope, ''::VARCHAR AS subtype, ''::VARCHAR AS bld_class, 0::BIGINT AS n_total_entities, 0.0::DOUBLE AS med_floor_height_m WHERE 1=0")
        poi_src = flt_tables["places_place"] if "places_place" in flt_tables else ""
        p_cols = self.get_relation_columns(poi_src) if poi_src else []
        res_p = self.conn.execute(f"DESCRIBE SELECT misc FROM {poi_src}").fetchone() if "misc" in p_cols else None
        p_keys = set(get_top_level_struct_keys(str(res_p[1]))) if res_p else set()
        if p_cols and "brand_wikidata" in p_keys:
            p_id_e = self.resolve_entity_id_expr(poi_src, cols=p_cols)
            self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_poi_wikidata AS SELECT {p_id_e}::VARCHAR AS entity_id, FIRST(NULLIF(TRIM(CAST(misc.brand_wikidata AS VARCHAR)), '') ORDER BY NULLIF(TRIM(CAST(misc.brand_wikidata AS VARCHAR)), '') ASC NULLS LAST)::VARCHAR AS brand_wikidata FROM {poi_src} GROUP BY 1")
        elif p_cols and "brand" in p_cols:
            res_br = self.conn.execute(f"DESCRIBE SELECT brand FROM {poi_src}").fetchone()
            if res_br is not None and "wikidata" in str(res_br[1]).lower():
                p_id_e = self.resolve_entity_id_expr(poi_src, cols=p_cols)
                self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_poi_wikidata AS SELECT {p_id_e}::VARCHAR AS entity_id, FIRST(NULLIF(TRIM(CAST(brand.wikidata AS VARCHAR)), '') ORDER BY NULLIF(TRIM(CAST(brand.wikidata AS VARCHAR)), '') ASC NULLS LAST)::VARCHAR AS brand_wikidata FROM {poi_src} GROUP BY 1")
            else:
                self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_poi_wikidata AS SELECT ''::VARCHAR AS entity_id, NULL::VARCHAR AS brand_wikidata WHERE 1=0")
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_poi_wikidata AS SELECT ''::VARCHAR AS entity_id, NULL::VARCHAR AS brand_wikidata WHERE 1=0")
        flt_cfg = self.load_cfg_csv_to_temp_table("build_daas_index_res12.filter_entity_store_cfg_csv", "tmp_cfg_filter_entity_store_21")
        b3d_cfg = self.load_cfg_csv_to_temp_table("build_daas_index_res12.building_3d_rules_cfg_csv", "tmp_cfg_bld_3d_rules_21")
        morpho_p: Dict[str, Any] = {}
        for _, r in b3d_cfg.items():
            if r["enabled"].strip().lower() == "true" and r["rule_family"].strip() == "MORPHOLOGY_PARAM":
                morpho_p[r["rule_key"].strip()] = (float(r["num_val_1"].strip()), float(r["num_val_2"].strip()))
        if "default_floor_height_m" not in morpho_p or "mixed_ground_floor_offset" not in morpho_p:
            raise ValueError("[REG-SUPER-02] [GLOBAL-ARC-25] Missing default_floor_height_m or mixed_ground_floor_offset in building_3d_rules_cfg.csv.")
        excl_sub_in = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["exclude_dim2_pipe"])
        r9_area, fl_h = float(self.config["build_daas_index_res12.h3_res9_avg_area_m2"]), morpho_p["default_floor_height_m"][0]
        mixed_gf_off, mixed_min_res_fl = morpho_p["mixed_ground_floor_offset"]
        cobble_in = ", ".join(f"'{v.strip()}'" for v in var_cfg["cobblestone_ratio"]["param_1"].split("|") if v.strip())
        canopy_in = ", ".join(f"'{v.strip()}'" for v in var_cfg["true_canopy_ratio"]["param_2"].split("|") if v.strip())
        calm_max_spd = int(float(var_cfg["calm_street_ratio"]["param_1"]))
        dead_lo, dead_hi = float(var_cfg["dead_end_node_ratio"]["param_1"]), float(var_cfg["dead_end_node_ratio"]["param_2"])
        w_surf, w_spd, res_cat = float(var_cfg["conf_road_attrs"]["param_1"]), float(var_cfg["conf_road_attrs"]["param_2"]), var_cfg["residential_purity_3d"]["param_1"].strip()

        r_cols = self.get_relation_columns(road_src_expr) if road_src_expr else []
        if r_cols and "misc" not in r_cols and "geometry" in r_cols:
            rg_row = self.conn.execute(f"DESCRIBE SELECT geometry FROM {road_src_expr}").fetchone()
            rg_wgs = "ST_GeomFromWKB(geometry)" if (rg_row is not None and str(rg_row[1]).upper() == "BLOB") else "geometry"
            rc_e = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in r_cols else "'unclassified'"
            rs_e = "LOWER(TRIM(CAST(subclass AS VARCHAR)))" if "subclass" in r_cols else "NULL::VARCHAR"
            r_misc = [f"'class': {rc_e}", f"'subclass': {rs_e}"] + [f"'{k}': {k}" for k in ("connectors", "road_surface", "speed_limits") if k in r_cols]
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_daas_norm_road AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, "
                f"COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid({rg_wgs})), ST_X(ST_Centroid({rg_wgs})), 9), 0)::BIGINT AS h3_cell, "
                f"ST_Transform({rg_wgs}, 'OGC:CRS84', '{self.metric_crs}', true) AS geometry, {{ {', '.join(r_misc)} }} AS misc "
                f"FROM {road_src_expr} WHERE geometry IS NOT NULL"
            )
            road_src_expr, r_cols = "tmp_daas_norm_road", self.get_relation_columns("tmp_daas_norm_road")
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
        sub_cls_e = "LOWER(COALESCE(CAST(r.misc.subclass AS VARCHAR), ''))" if "subclass" in m_keys else "''::VARCHAR"
        has_spd_unit = "speed_limits" in m_keys and res_m is not None and "unit" in str(res_m[1]).lower()
        speed_e = (
            "CASE WHEN LOWER(TRIM(COALESCE(CAST(misc.speed_limits[1].max_speed.unit AS VARCHAR), ''))) = 'mph' "
            'THEN CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE) * 1.60934) AS INTEGER) '
            'ELSE CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS INTEGER) END'
            if has_spd_unit
            else ('CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS INTEGER)' if "speed_limits" in m_keys else "NULL::INTEGER")
        )
        cobble_e = f'COALESCE(LOWER(CAST(misc.road_surface[1]."value" AS VARCHAR)) IN ({cobble_in}), FALSE)' if "road_surface" in m_keys else "FALSE"
        has_surf_e = "(misc.road_surface IS NOT NULL AND len(misc.road_surface) > 0)" if "road_surface" in m_keys else "FALSE"
        has_spd_e = "(misc.speed_limits IS NOT NULL AND len(misc.speed_limits) > 0)" if "speed_limits" in m_keys else "FALSE"

        if "connectors" in m_keys:
            road_id_expr = self.resolve_entity_id_expr(road_src_expr, cols=r_cols)
            dead_cte = (
                f"SELECT h3_cell AS h3_res9, ROUND(COALESCE(COUNT(*) FILTER (WHERE deg = 1)::DOUBLE / NULLIF(COUNT(*), 0), 0.0), 4) AS dead_end_node_ratio "
                f"FROM (SELECT MIN(h3_cell) AS h3_cell, c.connector_id, COUNT(DISTINCT seg_id) AS deg "
                f"FROM (SELECT {road_id_expr}::VARCHAR AS seg_id, h3_cell, unnest(misc.connectors) AS c FROM {road_src_expr} WHERE misc.connectors IS NOT NULL) "
                f'WHERE c."at" <= {dead_lo} OR c."at" >= {dead_hi} GROUP BY c.connector_id) GROUP BY h3_cell'
            )
        else:
            dead_cte = "SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS dead_end_node_ratio WHERE 1=0"

        lu_src = flt_tables["base_land_use"] if "base_land_use" in flt_tables else ""
        lu_cols = self.get_relation_columns(lu_src) if lu_src else []
        if lu_cols and "geometry" in lu_cols:
            min_gr = float(self.config["build_daas_index_res12.min_unnamed_green_area_m2"])
            if "misc" in lu_cols:
                res_lu = self.conn.execute(f"DESCRIBE SELECT misc FROM {lu_src}").fetchone()
                lu_keys = set(get_top_level_struct_keys(str(res_lu[1]))) if res_lu else set()
                sub_e = "LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), ''))" if "subtype" in lu_keys else "''::VARCHAR"
                cls_e = "LOWER(COALESCE(CAST(misc.class AS VARCHAR), ''))" if "class" in lu_keys else "''::VARCHAR"
                has_nm_e = "COALESCE(has_name, FALSE)" if "has_name" in lu_cols else "FALSE"
                lu_id_expr = self.resolve_entity_id_expr(lu_src, cols=lu_cols)
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_canopy_lu AS SELECT h3_res9, area_m2 FROM ("
                    f"SELECT h3_cell::BIGINT AS h3_res9, ST_Area(geometry)::DOUBLE AS area_m2, {has_nm_e} AS _has_nm, "
                    f"SUM(ST_Area(geometry)::DOUBLE) OVER (PARTITION BY {lu_id_expr}::VARCHAR) AS total_ent_area_m2 "
                    f"FROM {lu_src} WHERE h3_cell > 0 AND geometry IS NOT NULL AND ({sub_e} IN ({canopy_in}) OR {cls_e} IN ({canopy_in}))"
                    f") WHERE _has_nm OR total_ent_area_m2 >= {min_gr}"
                )
            else:
                lg_row = self.conn.execute(f"DESCRIBE SELECT geometry FROM {lu_src}").fetchone()
                lg_wgs = "ST_GeomFromWKB(geometry)" if (lg_row is not None and str(lg_row[1]).upper() == "BLOB") else "geometry"
                sub_e = "LOWER(COALESCE(CAST(subtype AS VARCHAR), ''))" if "subtype" in lu_cols else "''::VARCHAR"
                cls_e = 'LOWER(COALESCE(CAST("class" AS VARCHAR), \'\'))' if "class" in lu_cols else "''::VARCHAR"
                has_nm_e = "(NULLIF(TRIM(CAST(names.primary AS VARCHAR)), '') IS NOT NULL)" if "names" in lu_cols else "FALSE"
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_canopy_lu AS WITH raw_gr AS ("
                    f"SELECT ST_Area(ST_Transform({lg_wgs}, 'OGC:CRS84', '{self.metric_crs}', true))::DOUBLE AS tot_a, {has_nm_e} AS _has_nm, "
                    f"CASE WHEN len(h3_polygon_wkb_to_cells_udf(ST_AsWKB({lg_wgs}), 9)) > 0 THEN h3_polygon_wkb_to_cells_udf(ST_AsWKB({lg_wgs}), 9) "
                    f"ELSE [COALESCE(h3_latlng_to_cell_udf(ST_Y(ST_Centroid({lg_wgs})), ST_X(ST_Centroid({lg_wgs})), 9), 0)::BIGINT] END AS c9 "
                    f"FROM {lu_src} WHERE geometry IS NOT NULL AND ({sub_e} IN ({canopy_in}) OR {cls_e} IN ({canopy_in}))) "
                    f"SELECT unnest(c9)::BIGINT AS h3_res9, (tot_a / GREATEST(len(c9), 1))::DOUBLE AS area_m2 FROM raw_gr WHERE _has_nm OR tot_a >= {min_gr}"
                )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_canopy_lu AS SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS area_m2 WHERE 1=0")

        eff_road = road_src_expr if r_cols else self.render_sql("(SELECT ''::VARCHAR AS id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('{metric_crs}') AS geometry, {'class': NULL::VARCHAR, 'subclass': NULL::VARCHAR} AS misc WHERE 1=0)")
        b_cols = self.get_relation_columns("tmp_bld_3d_enriched")
        bld_sub_e = "LOWER(COALESCE(NULLIF(TRIM(CAST(b.raw_subtype AS VARCHAR)), ''), NULLIF(TRIM(CAST(b.primary_cat AS VARCHAR)), ''), 'unknown'))" if "raw_subtype" in b_cols else "LOWER(COALESCE(NULLIF(TRIM(CAST(b.primary_cat AS VARCHAR)), ''), 'unknown'))"
        bld_cls_e = "LOWER(COALESCE(NULLIF(TRIM(CAST(b.raw_class AS VARCHAR)), ''), NULLIF(TRIM(CAST(b.secondary_cat AS VARCHAR)), ''), 'unknown'))" if "raw_class" in b_cols else "LOWER(COALESCE(NULLIF(TRIM(CAST(b.secondary_cat AS VARCHAR)), ''), 'unknown'))"
        bld_raw_h_e, bld_raw_fl_e = ("b.raw_height_m" if "raw_height_m" in b_cols else "NULL::DOUBLE"), ("b.raw_floors" if "raw_floors" in b_cols else "NULL::INTEGER")
        def_c, def_reg = str(self.config["global.default_country_iso2"]).strip().upper().replace("'", "''"), str(self.config["global.default_region_scope"]).strip().replace("'", "''")
        s1 = (_DAAS_SQL_DIR / "01_morpho_and_road_canopy.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s1, h3_res9_avg_area_m2=r9_area, default_floor_height_m=fl_h, mixed_ground_floor_offset=mixed_gf_off, mixed_min_res_floors=mixed_min_res_fl,
            res_primary_cat=res_cat, bld_sub_expr=bld_sub_e, bld_cls_expr=bld_cls_e, bld_raw_h_expr=bld_raw_h_e, bld_raw_fl_expr=bld_raw_fl_e,
            default_country_iso2=def_c, default_region_scope=def_reg, calm_max_speed_kmh=calm_max_spd, conf_road_w_surf=w_surf, conf_road_w_spd=w_spd,
            fb_conf_morpho=float(var_cfg["conf_3d_morpho"]["fallback_default"]), speed_expr=speed_e, cobble_expr=cobble_e, has_surf_expr=has_surf_e,
            has_spd_expr=has_spd_e, road_src_expr=eff_road, road_subclass_expr=sub_cls_e, exclude_road_subclasses_in=excl_sub_in,
            fb_calm=float(var_cfg["calm_street_ratio"]["fallback_default"]), fb_stress=float(var_cfg["traffic_stress_index"]["fallback_default"]),
            fb_conf_road=float(var_cfg["conf_road_attrs"]["fallback_default"]), dead_end_cte_sql=dead_cte,
        ))

    def _build_socio_and_super_magnet_index(self: Any, out_magnet_index_table: str) -> None:
        """1. Executes 02_socio_and_super_magnet_index.sql and enforces strict MULTIPOINT on super_magnet_index."""
        var_cfg, brands_cfg = self.get_daas_variables_cfg(), self.get_brands_affluence_cfg()
        neutral_score, min_occ = float(brands_cfg["*"]["affluence_score"]), int(self.config["build_daas_index_res12.min_chain_occurrences"])
        day_list = [v.strip() for v in var_cfg["day_vs_night_ratio"]["param_1"].split("|") if v.strip()]
        night_list = [v.strip() for v in var_cfg["day_vs_night_ratio"]["param_2"].split("|") if v.strip()]
        med_spec_list = [v.strip() for v in var_cfg["med_specialist_ratio"]["param_1"].split("|") if v.strip()]
        med_gen_list = [v.strip() for v in var_cfg["med_specialist_ratio"]["param_2"].split("|") if v.strip()]
        w_m, w_r, w_s = float(var_cfg["conf_3d_morpho"]["confidence_weight"]), float(var_cfg["conf_road_attrs"]["confidence_weight"]), float(var_cfg["conf_socio_poi"]["confidence_weight"])
        w_sum = w_m + w_r + w_s
        if w_sum <= 0.0:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Sum of confidence_weight must be > 0.")

        ov_base = Path(str(self.config["global.overture_base_dir"]).strip())
        rel_k = "global.overture_release" if "global.overture_release" in self.config else "ingest_overture_transit.overture_release"
        ds_k = "global.overture_source_dataset" if "global.overture_source_dataset" in self.config else "ingest_overture_transit.overture_source_dataset"
        ov_rel_raw = str(self.config[rel_k]).strip()
        prof_dir: Optional[Path] = None
        if ov_rel_raw.lower() != "active" or resolve_overture_manifest_path(self.config).is_file() or (ov_base / "active").is_symlink():
            prof_dir = ov_base / resolve_active_overture_release(self.config) / str(self.config[ds_k]).strip() / "derived" / "profiles"
        cat_pq = (prof_dir / "poi_brand_catalog_full.parquet") if prof_dir is not None else None
        ch_pq = (prof_dir / "poi_brand_chains.parquet") if prof_dir is not None else None
        has_ov_chains_sql = "FALSE"
        if cat_pq is not None and cat_pq.is_file():
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog AS SELECT brand_key::VARCHAR AS brand_key, "
                f"COALESCE(is_chain, FALSE)::BOOLEAN AS is_chain, COALESCE(occurrence_count, 0)::BIGINT AS occurrence_count, "
                f"COALESCE(n_countries, 0)::INTEGER AS n_countries, COALESCE(norm_name, '')::VARCHAR AS norm_name, "
                f"COALESCE(UPPER(TRIM(inferred_brand_kind)), 'SERVICE_UTILITY')::VARCHAR AS inferred_brand_kind FROM read_parquet('{cat_pq.as_posix()}')"
            )
            cnt_ch = self.conn.execute("SELECT COUNT(*) FROM tmp_ov_poi_brand_catalog").fetchone()
            has_ov_chains_sql = "TRUE" if (cnt_ch and int(cnt_ch[0]) > 0) else "FALSE"
        elif ch_pq is not None and ch_pq.is_file():
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog AS SELECT brand_key::VARCHAR AS brand_key, "
                f"COALESCE(is_chain, FALSE)::BOOLEAN AS is_chain, COALESCE(occurrence_count, 0)::BIGINT AS occurrence_count, "
                f"COALESCE(n_countries, 0)::INTEGER AS n_countries, COALESCE(norm_name, '')::VARCHAR AS norm_name, "
                f"'SERVICE_UTILITY'::VARCHAR AS inferred_brand_kind FROM read_parquet('{ch_pq.as_posix()}')"
            )
            cnt_ch = self.conn.execute("SELECT COUNT(*) FROM tmp_ov_poi_brand_catalog").fetchone()
            has_ov_chains_sql = "TRUE" if (cnt_ch and int(cnt_ch[0]) > 0) else "FALSE"
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog AS SELECT ''::VARCHAR AS brand_key, FALSE::BOOLEAN AS is_chain, 0::BIGINT AS occurrence_count, 0::INTEGER AS n_countries, ''::VARCHAR AS norm_name, 'SERVICE_UTILITY'::VARCHAR AS inferred_brand_kind WHERE 1=0")

        s2 = (_DAAS_SQL_DIR / "02_socio_and_super_magnet_index.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s2, has_ov_chains_sql=has_ov_chains_sql, min_chain_occurrences=min_occ, score_neutral=neutral_score,
            eligible_loco_cats_in=", ".join(f"'{c}'" for c in ELIGIBLE_COMMERCIAL_LOCO_CATS),
            util_excl_rx=UTILITY_BRAND_EXCL_RX.replace("'", "''"),
            out_magnet_index_table=out_magnet_index_table, socio_ring_k=int(float(var_cfg["poi_shannon_entropy"]["param_1"])),
            entropy_eps=float(var_cfg["poi_shannon_entropy"]["param_2"]), day_cats_in=", ".join(f"'{v}'" for v in day_list),
            day_night_cats_in=", ".join(f"'{v}'" for v in day_list + night_list), med_spec_cats_in=", ".join(f"'{v}'" for v in med_spec_list),
            med_all_cats_in=", ".join(f"'{v}'" for v in med_gen_list + med_spec_list), conf_socio_scale=float(var_cfg["conf_socio_poi"]["param_1"]),
            grad_ring_k=int(float(var_cfg["local_gradient_k3"]["param_1"])), fb_day_night=float(var_cfg["day_vs_night_ratio"]["fallback_default"]),
            w_conf_morpho=w_m, w_conf_road=w_r, w_conf_socio=w_s, w_conf_sum=w_sum,
            fb_calm=float(var_cfg["calm_street_ratio"]["fallback_default"]), fb_stress=float(var_cfg["traffic_stress_index"]["fallback_default"]),
            fb_mw=float(var_cfg["dist_motorway_track_m"]["fallback_default"]), fb_pr=float(var_cfg["dist_primary_track_m"]["fallback_default"]),
            fb_rl=float(var_cfg["dist_rail_track_m"]["fallback_default"]), fb_tr=float(var_cfg["dist_tram_track_m"]["fallback_default"]),
            fb_bu=float(var_cfg["dist_bus_route_m"]["fallback_default"]), fb_in=float(var_cfg["dist_industrial_m"]["fallback_default"]),
            fb_nl=float(var_cfg["dist_nightlife_m"]["fallback_default"]), fb_pk=float(var_cfg["dist_park_perim_m"]["fallback_default"]),
            fb_cp=float(var_cfg["dist_campus_perim_m"]["fallback_default"]), fb_ae=float(var_cfg["dist_aerodrome_perim_m"]["fallback_default"]),
            fb_conf_morpho=float(var_cfg["conf_3d_morpho"]["fallback_default"]), fb_conf_road=float(var_cfg["conf_road_attrs"]["fallback_default"]),
        ))
        enforce_strict_multipart_geometry(self.conn, out_magnet_index_table, "geometry", "MULTIPOINT")
