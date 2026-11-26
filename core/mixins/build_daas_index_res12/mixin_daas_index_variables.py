# core/mixins/build_daas_index_res12/mixin_daas_index_variables.py

from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.mixins.base_processor import SchemaIntrospectionMixin

_DAAS_SQL_DIR = Path("core/sql/build_daas_index_res12")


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
        """1. Loads brands_affluence_cfg.csv into tmp_cfg_brands_affluence and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "build_daas_index_res12.brands_affluence_cfg_csv", "tmp_cfg_brands_affluence"
        )

    def _build_morpho_and_road_canopy(
        self: Any, road_src_expr: str, flt_tables: Dict[str, str], magnet_features_expr: Optional[str]
    ) -> None:
        """1. Prepares tmp_canopy_lu and executes 01_morpho_and_road_canopy.sql."""
        var_cfg = self.get_daas_variables_cfg()
        self.load_cfg_csv_to_temp_table(
            "build_road_magnets_res12.road_magnets_cfg_csv", "tmp_cfg_road_magnets"
        )
        flt_cfg = self.load_cfg_csv_to_temp_table(
            "build_daas_index_res12.filter_entity_store_cfg_csv", "tmp_cfg_filter_entity_store_21"
        )
        b3d_cfg = self.load_cfg_csv_to_temp_table(
            "build_daas_index_res12.building_3d_rules_cfg_csv", "tmp_cfg_bld_3d_rules_21"
        )
        morpho_p: Dict[str, Any] = {}
        for _, r in b3d_cfg.items():
            if r["enabled"].strip().lower() == "true" and r["rule_family"].strip() == "MORPHOLOGY_PARAM":
                morpho_p[r["rule_key"].strip()] = (float(r["num_val_1"].strip()), float(r["num_val_2"].strip()))
        if "default_floor_height_m" not in morpho_p or "mixed_ground_floor_offset" not in morpho_p:
            raise ValueError("[REG-SUPER-02] [GLOBAL-ARC-25] Missing default_floor_height_m or mixed_ground_floor_offset in building_3d_rules_cfg.csv.")
        excl_sub_in = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["exclude_dim2_pipe"])
        r9_area = float(self.config["build_daas_index_res12.h3_res9_avg_area_m2"])
        fl_h = morpho_p["default_floor_height_m"][0]
        mixed_gf_off, mixed_min_res_fl = morpho_p["mixed_ground_floor_offset"]
        cobble_in = ", ".join(f"'{v.strip()}'" for v in var_cfg["cobblestone_ratio"]["param_1"].split("|") if v.strip())
        canopy_in = ", ".join(f"'{v.strip()}'" for v in var_cfg["true_canopy_ratio"]["param_2"].split("|") if v.strip())
        calm_max_spd = int(float(var_cfg["calm_street_ratio"]["param_1"]))
        dead_lo = float(var_cfg["dead_end_node_ratio"]["param_1"])
        dead_hi = float(var_cfg["dead_end_node_ratio"]["param_2"])
        w_surf = float(var_cfg["conf_road_attrs"]["param_1"])
        w_spd = float(var_cfg["conf_road_attrs"]["param_2"])
        res_cat = var_cfg["residential_purity_3d"]["param_1"].strip()

        r_cols = self.get_relation_columns(road_src_expr) if road_src_expr else []
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
        sub_cls_e = "LOWER(COALESCE(CAST(r.misc.subclass AS VARCHAR), ''))" if "subclass" in m_keys else "''::VARCHAR"
        speed_e = 'TRY_CAST(misc.speed_limits[1].max_speed."value" AS INTEGER)' if "speed_limits" in m_keys else "NULL::INTEGER"
        cobble_e = (
            f'COALESCE(LOWER(CAST(misc.road_surface[1]."value" AS VARCHAR)) IN ({cobble_in}), FALSE)'
            if "road_surface" in m_keys
            else "FALSE"
        )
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
            res_lu = self.conn.execute(f"DESCRIBE SELECT misc FROM {lu_src}").fetchone() if "misc" in lu_cols else None
            lu_keys = set(get_top_level_struct_keys(str(res_lu[1]))) if res_lu else set()
            sub_e = "LOWER(COALESCE(CAST(misc.subtype AS VARCHAR), ''))" if "subtype" in lu_keys else "''::VARCHAR"
            cls_e = "LOWER(COALESCE(CAST(misc.class AS VARCHAR), ''))" if "class" in lu_keys else "''::VARCHAR"
            has_nm_e = "COALESCE(has_name, FALSE)" if "has_name" in lu_cols else "FALSE"
            lu_id_expr = self.resolve_entity_id_expr(lu_src, cols=lu_cols)
            min_gr = float(self.config["build_daas_index_res12.min_unnamed_green_area_m2"])
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_canopy_lu AS "
                f"SELECT h3_res9, area_m2 FROM ("
                f"SELECT h3_cell::BIGINT AS h3_res9, ST_Area(geometry)::DOUBLE AS area_m2, {has_nm_e} AS _has_nm, "
                f"SUM(ST_Area(geometry)::DOUBLE) OVER (PARTITION BY {lu_id_expr}::VARCHAR) AS total_ent_area_m2 "
                f"FROM {lu_src} WHERE h3_cell > 0 AND geometry IS NOT NULL AND ({sub_e} IN ({canopy_in}) OR {cls_e} IN ({canopy_in}))"
                f") WHERE _has_nm OR total_ent_area_m2 >= {min_gr}"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_canopy_lu AS SELECT 0::BIGINT AS h3_res9, 0.0::DOUBLE AS area_m2 WHERE 1=0")

        eff_road = (
            road_src_expr
            if r_cols
            else self.render_sql("(SELECT ''::VARCHAR AS id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('{metric_crs}') AS geometry, {'class': NULL::VARCHAR, 'subclass': NULL::VARCHAR} AS misc WHERE 1=0)")
        )
        s1 = (_DAAS_SQL_DIR / "01_morpho_and_road_canopy.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                h3_res9_avg_area_m2=r9_area,
                default_floor_height_m=fl_h,
                mixed_ground_floor_offset=mixed_gf_off,
                mixed_min_res_floors=mixed_min_res_fl,
                res_primary_cat=res_cat,
                calm_max_speed_kmh=calm_max_spd,
                conf_road_w_surf=w_surf,
                conf_road_w_spd=w_spd,
                fb_conf_morpho=float(var_cfg["conf_3d_morpho"]["fallback_default"]),
                speed_expr=speed_e,
                cobble_expr=cobble_e,
                has_surf_expr=has_surf_e,
                has_spd_expr=has_spd_e,
                road_src_expr=eff_road,
                road_subclass_expr=sub_cls_e,
                exclude_road_subclasses_in=excl_sub_in,
                fb_calm=float(var_cfg["calm_street_ratio"]["fallback_default"]),
                fb_stress=float(var_cfg["traffic_stress_index"]["fallback_default"]),
                fb_conf_road=float(var_cfg["conf_road_attrs"]["fallback_default"]),
                dead_end_cte_sql=dead_cte,
            )
        )

    def _build_socio_and_super_magnet_index(self: Any, out_magnet_index_table: str) -> None:
        """1. Executes 02_socio_and_super_magnet_index.sql and enforces strict MULTIPOINT on super_magnet_index."""
        var_cfg = self.get_daas_variables_cfg()
        brands_cfg = self.get_brands_affluence_cfg()
        neutral_score = float(brands_cfg["*"]["affluence_score"])
        min_occ = int(self.config["build_daas_index_res12.min_chain_occurrences"])
        day_list = [v.strip() for v in var_cfg["day_vs_night_ratio"]["param_1"].split("|") if v.strip()]
        night_list = [v.strip() for v in var_cfg["day_vs_night_ratio"]["param_2"].split("|") if v.strip()]
        med_spec_list = [v.strip() for v in var_cfg["med_specialist_ratio"]["param_1"].split("|") if v.strip()]
        med_gen_list = [v.strip() for v in var_cfg["med_specialist_ratio"]["param_2"].split("|") if v.strip()]
        w_m = float(var_cfg["conf_3d_morpho"]["confidence_weight"])
        w_r = float(var_cfg["conf_road_attrs"]["confidence_weight"])
        w_s = float(var_cfg["conf_socio_poi"]["confidence_weight"])
        w_sum = w_m + w_r + w_s
        if w_sum <= 0.0:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Sum of confidence_weight must be > 0.")

        s2 = (_DAAS_SQL_DIR / "02_socio_and_super_magnet_index.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                min_chain_occurrences=min_occ,
                score_neutral=neutral_score,
                out_magnet_index_table=out_magnet_index_table,
                socio_ring_k=int(float(var_cfg["poi_shannon_entropy"]["param_1"])),
                entropy_eps=float(var_cfg["poi_shannon_entropy"]["param_2"]),
                day_cats_in=", ".join(f"'{v}'" for v in day_list),
                day_night_cats_in=", ".join(f"'{v}'" for v in day_list + night_list),
                med_spec_cats_in=", ".join(f"'{v}'" for v in med_spec_list),
                med_all_cats_in=", ".join(f"'{v}'" for v in med_gen_list + med_spec_list),
                conf_socio_scale=float(var_cfg["conf_socio_poi"]["param_1"]),
                grad_ring_k=int(float(var_cfg["local_gradient_k3"]["param_1"])),
                fb_day_night=float(var_cfg["day_vs_night_ratio"]["fallback_default"]),
                w_conf_morpho=w_m,
                w_conf_road=w_r,
                w_conf_socio=w_s,
                w_conf_sum=w_sum,
                fb_calm=float(var_cfg["calm_street_ratio"]["fallback_default"]),
                fb_stress=float(var_cfg["traffic_stress_index"]["fallback_default"]),
                fb_mw=float(var_cfg["dist_motorway_track_m"]["fallback_default"]),
                fb_pr=float(var_cfg["dist_primary_track_m"]["fallback_default"]),
                fb_rl=float(var_cfg["dist_rail_track_m"]["fallback_default"]),
                fb_tr=float(var_cfg["dist_tram_track_m"]["fallback_default"]),
                fb_bu=float(var_cfg["dist_bus_route_m"]["fallback_default"]),
                fb_in=float(var_cfg["dist_industrial_m"]["fallback_default"]),
                fb_nl=float(var_cfg["dist_nightlife_m"]["fallback_default"]),
                fb_pk=float(var_cfg["dist_park_perim_m"]["fallback_default"]),
                fb_cp=float(var_cfg["dist_campus_perim_m"]["fallback_default"]),
                fb_ae=float(var_cfg["dist_aerodrome_perim_m"]["fallback_default"]),
                fb_conf_morpho=float(var_cfg["conf_3d_morpho"]["fallback_default"]),
                fb_conf_road=float(var_cfg["conf_road_attrs"]["fallback_default"]),
            )
        )
        enforce_strict_multipart_geometry(self.conn, out_magnet_index_table, "geometry", "MULTIPOINT")
