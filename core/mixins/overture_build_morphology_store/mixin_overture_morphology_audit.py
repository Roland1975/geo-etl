# core/mixins/overture_build_morphology_store/mixin_overture_morphology_audit.py

from datetime import datetime, timezone
import hashlib, json, os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_stats import format_ascii_table

_STAGE_ID = "overture_build_morphology_store"
_QGIS_WKB_CONTRACTS = frozenset({"ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12"})
_NUISANCE_COL_MAP: Tuple[Tuple[str, str, str], ...] = (
    ("dist_motorway_track_m", "mw_vals", "fb_mw"), ("dist_primary_track_m", "pr_vals", "fb_pr"),
    ("dist_industrial_m", "in_vals", "fb_in"), ("dist_nightlife_m", "nl_vals", "fb_nl"),
    ("dist_park_perim_m", "pk_vals", "fb_pk"), ("dist_campus_perim_m", "cp_vals", "fb_cp"),
    ("dist_aerodrome_perim_m", "ae_vals", "fb_ae"),
)


class OvertureMorphologyAuditMixin:
    """
    [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50] & [TOOL-AUDIT-00]
    Overture-only Stage 50 CSV loader (0 GTFS), zero-row typed table materializer, SHA-256 morphology_manifest.json writer
    and Parquet-First + ASCII audit reporter.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str

    def load_overture_morphology_cfgs(self: Any, addr_profile_expr: Optional[str] = None) -> Dict[str, Any]:
        """[REG-DL-03] [REG-SUPER-01] [GLOBAL-ARC-25] Loads all 6 Stage 50 Overture-only CSVs (0 GTFS) and compiles SQL parameters."""
        sq = "'"
        flt_cfg = {r["schema_key"].strip(): r for r in self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.filter_entity_store_cfg_csv", "tmp_cfg_filter_entity_store_50").values()}
        lex_meta = self.register_street_lexical_macro(self.conn, self.config, _STAGE_ID)

        snap_raw = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.facade_snapping_cfg_csv", "tmp_cfg_facade_snapping_50")
        snap_by_role: Dict[str, Dict[str, str]] = {}
        bld_country_rows: List[Tuple[str, int, int]] = []
        for _, r_sn in sorted(snap_raw.items(), key=lambda kv: (kv[1]["country_iso2"] != "*", kv[1]["rule_id"])):
            role = r_sn["entity_role"].strip()
            if not r_sn["source_schema"].strip():
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing source_schema for role '{role}' in facade_snapping_cfg.csv.")
            if role in ("TRANSIT_ROUTE", "TRANSIT_STOP"):
                continue
            if role not in snap_by_role:
                snap_by_role[role] = r_sn
            if role == "BUILDING" and r_sn["enabled"].strip().lower() == "true":
                bld_country_rows.append((r_sn["country_iso2"].strip().upper(), int(r_sn["min_bosa_units_lock_res"].strip()), int(r_sn["min_bosa_addrs_lock_res"].strip())))
        for req_r in ("LAND_USE", "BUILDING", "ADDRESS", "POI"):
            if req_r not in snap_by_role:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing Overture role '{req_r}' in facade_snapping_cfg.csv.")
        lu_cfg, bld_cfg, addr_cfg, poi_cfg = snap_by_role["LAND_USE"], snap_by_role["BUILDING"], snap_by_role["ADDRESS"], snap_by_role["POI"]
        lu_exc_vals = [] if lu_cfg["exclude_subtypes_pipe"].strip().upper() == "NONE" else [v.strip().lower().replace(sq, sq * 2) for v in lu_cfg["exclude_subtypes_pipe"].split("|") if v.strip()]
        lu_grn_vals = [] if lu_cfg["unnamed_green_subtypes_pipe"].strip().upper() == "NONE" else [v.strip().lower().replace(sq, sq * 2) for v in lu_cfg["unnamed_green_subtypes_pipe"].split("|") if v.strip()]
        addr_slug = addr_cfg["address_tuple_slug"].strip()
        if not addr_slug or addr_slug.upper() == "NONE":
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty or NONE address_tuple_slug in facade_snapping_cfg.csv.")

        poi_bld_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.poi_to_building_cat_cfg_csv", "tmp_cfg_poi_to_bld_19")
        def_poi_rows = [(int(r_p["priority"].strip()), r_p["rule_id"].strip(), r_p["building_primary_cat"].strip()) for r_p in poi_bld_cfg.values() if r_p["enabled"].strip().lower() == "true" and r_p["match_mode"].strip().upper() == "DEFAULT"]
        if not def_poi_rows:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Missing enabled DEFAULT rule in poi_to_building_cat_cfg.csv.")
        poi_default_bld_cat = sorted(def_poi_rows)[0][2].replace(sq, sq * 2)

        b3d_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.building_3d_rules_cfg_csv", "tmp_cfg_bld_3d_rules_50")
        excl_by_c: Dict[str, List[str]] = {}
        hund_by_c: Dict[str, List[str]] = {}
        pfx_by_c: Dict[str, List[str]] = {}
        b3d_map: Dict[Tuple[str, str], Tuple[str, float, float]] = {}
        for _, r_3d in sorted(b3d_cfg.items(), key=lambda kv: kv[1]["rule_id"].strip()):
            if r_3d["enabled"].strip().lower() != "true":
                continue
            fam, rkey, pat = r_3d["rule_family"].strip(), r_3d["rule_key"].strip(), r_3d["regex_or_cats_pipe"].strip()
            v1, v2, c_k = float(r_3d["num_val_1"].strip()), float(r_3d["num_val_2"].strip()), r_3d["country_iso2"].strip().upper()
            if fam == "UNIT_EXCLUDE_RE":
                excl_by_c[c_k] = (excl_by_c[c_k] if c_k in excl_by_c else []) + [pat]
            elif fam == "UNIT_HUNDRED_RE":
                hund_by_c[c_k] = (hund_by_c[c_k] if c_k in hund_by_c else []) + [pat]
            elif fam == "UNIT_PREFIX_RE":
                pfx_by_c[c_k] = (pfx_by_c[c_k] if c_k in pfx_by_c else []) + [pat]
            else:
                b3d_map[(fam, rkey)] = (pat, v1, v2)

        unit_sig_by_c: Dict[str, bool] = {}
        if addr_profile_expr is not None:
            for c_r in self.conn.execute(f"SELECT UPPER(TRIM(country_iso2)), BOOL_OR(has_unit_3d_signal) FROM {addr_profile_expr} WHERE country_iso2 IS NOT NULL GROUP BY 1").fetchall():
                unit_sig_by_c[str(c_r[0])] = bool(c_r[1])
        def_c = str(self.config["global.default_country_iso2"]).strip().upper().replace(sq, sq * 2)
        star_u, star_a = int(bld_cfg["min_bosa_units_lock_res"]), int(bld_cfg["min_bosa_addrs_lock_res"])
        u_whens: List[str] = []
        a_whens: List[str] = []
        seen_c: List[str] = []
        for c_iso, u_v, a_v in sorted(bld_country_rows):
            if c_iso == "*":
                continue
            c_esc = c_iso.replace(sq, sq * 2)
            seen_c.append(c_iso)
            eff_u = 999999 if (c_iso in unit_sig_by_c and not unit_sig_by_c[c_iso]) else u_v
            u_whens.append(f"WHEN '{c_esc}' THEN {eff_u}")
            a_whens.append(f"WHEN '{c_esc}' THEN {a_v}")
        for c_sig, has_sig in sorted(unit_sig_by_c.items()):
            if not has_sig and c_sig not in seen_c:
                u_whens.append(f"WHEN '{c_sig.replace(sq, sq * 2)}' THEN 999999")
        min_u_sql = f"CASE COALESCE(NULLIF(ba.country_iso2, ''), '{def_c}') {' '.join(u_whens)} ELSE {star_u} END" if u_whens else str(star_u)
        min_a_sql = f"CASE COALESCE(NULLIF(ba.country_iso2, ''), '{def_c}') {' '.join(a_whens)} ELSE {star_a} END" if a_whens else str(star_a)

        c_expr, u_up = f"COALESCE(NULLIF(country_iso2, ''), '{def_c}')", "UPPER(TRIM(COALESCE(unit, '')))"
        star_ex = excl_by_c["*"] if "*" in excl_by_c else []
        ex_w = [f"WHEN '{ck}' THEN regexp_matches({u_up}, '{'|'.join(f'(?:{p})' for p in (excl_by_c[ck] + star_ex)).replace(sq, sq * 2)}')" for ck in sorted(excl_by_c) if ck != "*"]
        ex_else = f"regexp_matches({u_up}, '{'|'.join(f'(?:{p})' for p in star_ex).replace(sq, sq * 2)}')" if star_ex else "FALSE"
        unit_exclude_sql = f"AND NOT (CASE {c_expr} {' '.join(ex_w)} ELSE {ex_else} END)" if (ex_w or star_ex) else ""
        star_h, h_w = (hund_by_c["*"] if "*" in hund_by_c else []), []
        for ck in sorted({k for k in hund_by_c if k != "*"} | {"BE"}):
            if ck in unit_sig_by_c and not unit_sig_by_c[ck]:
                h_w.append(f"WHEN '{ck}' THEN NULL::INTEGER")
            else:
                hp = [f"TRY_CAST(regexp_extract({u_up}, '{p.replace(sq, sq * 2)}', 1) AS INTEGER)" for p in ((hund_by_c[ck] if ck in hund_by_c else []) + star_h)]
                if ck == "BE":
                    hp.append("TRY_CAST(regexp_replace(TRIM(COALESCE(unit, '')), '^0+', '') AS INTEGER)")
                h_w.append(f"WHEN '{ck}' THEN {hp[0] if len(hp) == 1 else f'COALESCE({chr(44).join(hp)})'}")
        unit_hundred_expr_sql = f"CASE {c_expr} {' '.join(h_w)} ELSE NULL::INTEGER END"
        star_p, p_w = (pfx_by_c["*"] if "*" in pfx_by_c else []), []
        for ck in sorted(k for k in pfx_by_c if k != "*"):
            if ck in unit_sig_by_c and not unit_sig_by_c[ck]:
                p_w.append(f"WHEN '{ck}' THEN NULL::INTEGER")
            else:
                pp = [f"TRY_CAST(regexp_extract({u_up}, '{p.replace(sq, sq * 2)}', 1) AS INTEGER)" for p in (pfx_by_c[ck] + star_p)]
                p_w.append(f"WHEN '{ck}' THEN {pp[0] if len(pp) == 1 else f'COALESCE({chr(44).join(pp)})'}")
        unit_pfx_expr_sql = f"CASE {c_expr} {' '.join(p_w)} ELSE NULL::INTEGER END" if p_w else "NULL::INTEGER"
        nonres_cats = [c.strip() for c in b3d_map[("DEFAULT_FLOORS_BY_CAT", "non_residential_default")][0].split("|") if c.strip() and c.strip().upper() != "NONE"]

        nuis_raw = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.local_nuisances_cfg_csv", "tmp_cfg_local_nuisances_50")
        ini_halo_k = int(self.config[f"{_STAGE_ID}.h3_res8_halo_ring_k"])
        ov_nuis: Dict[str, Dict[str, str]] = {}
        for col_name, r_n in nuis_raw.items():
            if r_n["filter_sql_rule_enum"].strip() == "ROUTE_TYPE_IN" or r_n["source_table_or_schema"].strip() == "transit_route":
                continue
            if int(r_n["h3_res8_halo_ring_k"].strip()) != ini_halo_k:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Mismatch h3_res8_halo_ring_k for '{col_name}'.")
            if r_n["enabled"].strip().lower() == "true":
                ov_nuis[col_name] = r_n
        nuis_params: Dict[str, Any] = {"halo_ring_k": ini_halo_k}
        for col_name, val_k, fb_k in _NUISANCE_COL_MAP:
            if col_name not in ov_nuis:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing Overture nuisance '{col_name}' in local_nuisances_cfg.csv.")
            nuis_params[val_k] = self.parse_pipe_to_sql_in_list(ov_nuis[col_name]["filter_values_pipe"], lowercase=True)
            nuis_params[fb_k] = float(ov_nuis[col_name]["fallback_max_dist_m"])
        road_in_sql = self.parse_pipe_to_sql_in_list("|".join(r["filter_values_pipe"] for r in ov_nuis.values() if r["filter_sql_rule_enum"].strip() == "ROAD_CLASS_IN"), lowercase=True)
        poly_in_sql = self.parse_pipe_to_sql_in_list("|".join(r["filter_values_pipe"] for r in ov_nuis.values() if r["filter_sql_rule_enum"].strip() == "SUBTYPE_OR_CLASS_IN"), lowercase=True)

        rm_cfg = self.load_cfg_csv_to_temp_table("overture_build_road_network.road_magnets_cfg_csv", "tmp_cfg_road_magnets_50")
        spd_vals: List[str] = []
        axis_cls: List[str] = []
        for rc_key, r_rm in rm_cfg.items():
            if r_rm["enabled"].strip().lower() == "true" and r_rm["highway_entry_rule_enum"].strip() == "AXIS_SAMPLE_RES11":
                axis_cls.append(rc_key.strip().lower().replace(sq, sq * 2))
            raw_pipe = str(r_rm["country_default_speeds_pipe"]).strip()
            if not raw_pipe or raw_pipe.upper() == "NONE":
                continue
            for tok in raw_pipe.split("|"):
                parts = tok.strip().split(":")
                if len(parts) != 2 or len(parts[0].strip()) != 2 or not parts[1].strip().isdigit() or int(parts[1].strip()) <= 0:
                    raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid country_default_speeds_pipe '{tok}' for '{rc_key}'.")
                spd_vals.append(f"('{rc_key.strip().lower()}', '{parts[0].strip().upper()}', {int(parts[1].strip())}::INTEGER)")
        spd_sql = f"SELECT * FROM (VALUES {', '.join(spd_vals)}) AS t(road_class, country_iso2, speed_kmh)" if spd_vals else "SELECT ''::VARCHAR AS road_class, ''::VARCHAR AS country_iso2, 0::INTEGER AS speed_kmh WHERE 1=0"
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds_50 AS {spd_sql}")
        daas_cfg = self.load_cfg_csv_to_temp_table("overture_build_road_network.daas_variables_cfg_csv", "tmp_cfg_daas_variables_50")
        cobble_in = ", ".join(f"'{v.strip().replace(sq, sq * 2)}'" for v in daas_cfg["cobblestone_ratio"]["param_1"].split("|") if v.strip())
        canopy_in = ", ".join(f"'{v.strip().replace(sq, sq * 2)}'" for v in daas_cfg["true_canopy_ratio"]["param_2"].split("|") if v.strip())
        excl_sub_in = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["exclude_dim2_pipe"])

        return {
            "flt_cfg": flt_cfg,
            "lu_enabled_sql": "TRUE" if lu_cfg["enabled"].strip().lower() == "true" else "FALSE", "bld_enabled_sql": "TRUE" if bld_cfg["enabled"].strip().lower() == "true" else "FALSE",
            "addr_enabled_sql": "TRUE" if addr_cfg["enabled"].strip().lower() == "true" else "FALSE", "poi_enabled_sql": "TRUE" if poi_cfg["enabled"].strip().lower() == "true" else "FALSE",
            "lu_exclude_in": ", ".join(f"'{v}'" for v in lu_exc_vals) if lu_exc_vals else "'__NONE__'", "lu_green_in": ", ".join(f"'{v}'" for v in lu_grn_vals) if lu_grn_vals else "'__NONE__'",
            "lu_boundary_simplify_tol_m": float(lu_cfg["boundary_simplify_tol_m"]), "lu_bbox_pad_m": float(lu_cfg["bbox_pad_m"]), "lu_snap_max_dist_m": float(lu_cfg["snap_max_dist_m"]), "lu_active_facade_max_dist_m": float(lu_cfg["active_facade_max_dist_m"]),
            "bld_boundary_simplify_tol_m": float(bld_cfg["boundary_simplify_tol_m"]), "bld_bbox_pad_m": float(bld_cfg["bbox_pad_m"]), "bld_snap_max_dist_m": float(bld_cfg["snap_max_dist_m"]), "bld_active_facade_max_dist_m": float(bld_cfg["active_facade_max_dist_m"]),
            "addr_to_bld_max_dist_m": float(addr_cfg["to_building_max_dist_m"]), "addr_via_bld_max_dist_m": float(addr_cfg["active_facade_max_dist_m"]), "addr_snap_max_dist_m": float(addr_cfg["snap_max_dist_m"]),
            "poi_to_bld_max_dist_m": float(poi_cfg["to_building_max_dist_m"]), "poi_snap_max_dist_m": float(poi_cfg["snap_max_dist_m"]),
            "postcode_clean_re": lex_meta["postcode_clean_re"], "house_num_strip_re": lex_meta["house_num_strip_re"], "house_num_extract_re": lex_meta["house_num_extract_re"],
            "min_bosa_units_lock_res": min_u_sql, "min_bosa_addrs_lock_res": min_a_sql, "poi_default_bld_cat": poi_default_bld_cat, "unit_exclude_sql": unit_exclude_sql, "unit_hundred_expr_sql": unit_hundred_expr_sql, "unit_pfx_expr_sql": unit_pfx_expr_sql,
            "hundred_u_min": int(b3d_map[("FLOOR_BOUNDS", "hundred_unit_range")][1]), "hundred_u_max": int(b3d_map[("FLOOR_BOUNDS", "hundred_unit_range")][2]), "hundred_mod_min": int(b3d_map[("FLOOR_BOUNDS", "hundred_mod_range")][1]), "hundred_mod_max": int(b3d_map[("FLOOR_BOUNDS", "hundred_mod_range")][2]),
            "pfx_floor_min": int(b3d_map[("FLOOR_BOUNDS", "pfx_floor_range")][1]), "pfx_floor_max": int(b3d_map[("FLOOR_BOUNDS", "pfx_floor_range")][2]), "min_hundred_units": int(b3d_map[("FLOOR_BOUNDS", "unit_decoded_floors")][1]), "max_unit_decoded_floors": b3d_map[("FLOOR_BOUNDS", "unit_decoded_floors")][2],
            "density_units_min_fl": b3d_map[("FLOOR_BOUNDS", "density_units_floors")][1], "density_units_max_fl": b3d_map[("FLOOR_BOUNDS", "density_units_floors")][2], "density_addrs_min_fl": b3d_map[("FLOOR_BOUNDS", "density_addrs_floors")][1], "density_addrs_max_fl": b3d_map[("FLOOR_BOUNDS", "density_addrs_floors")][2],
            "density_min_units": int(b3d_map[("FLOOR_BOUNDS", "density_trigger_counts")][1]), "density_min_addrs": int(b3d_map[("FLOOR_BOUNDS", "density_trigger_counts")][2]),
            "nonres_default_cats_in": ", ".join(f"'{c.replace(sq, sq * 2)}'" for c in nonres_cats) if nonres_cats else "'__NONE__'", "nonres_default_floors": b3d_map[("DEFAULT_FLOORS_BY_CAT", "non_residential_default")][1], "default_floors_residential": b3d_map[("DEFAULT_FLOORS_BY_CAT", "default_floors_residential")][1],
            "conf_raw_measured": b3d_map[("CONFIDENCE_SCORE", "conf_raw_measured")][1], "conf_unit_decoded": b3d_map[("CONFIDENCE_SCORE", "conf_unit_decoded")][1], "conf_density_est": b3d_map[("CONFIDENCE_SCORE", "conf_density_est")][1], "conf_fallback": b3d_map[("CONFIDENCE_SCORE", "conf_fallback")][1],
            "default_floor_height_m": b3d_map[("MORPHOLOGY_PARAM", "default_floor_height_m")][1], "min_units_per_floor": b3d_map[("MORPHOLOGY_PARAM", "min_units_per_floor")][1],
            "addr_agg_by_hn_sql": "TRUE" if addr_cfg["export_rows_mode"].strip().upper() == "AGGREGATE_BY_HOUSE_NUMBER" else "FALSE", "address_tuple_slug": addr_slug.replace(sq, sq * 2), "road_in_sql": road_in_sql, "poly_in_sql": poly_in_sql,
            "axis_in": ", ".join(f"'{v}'" for v in axis_cls) if axis_cls else "'__NONE__'", "cobble_in": cobble_in, "canopy_in": canopy_in, "exclude_road_subclasses_in": excl_sub_in,
            "h3_res9_avg_area_m2": float(daas_cfg["true_canopy_ratio"]["param_1"]), "calm_max_speed_kmh": int(float(daas_cfg["calm_street_ratio"]["param_1"])),
            "dead_lo": float(daas_cfg["dead_end_node_ratio"]["param_1"]), "dead_hi": float(daas_cfg["dead_end_node_ratio"]["param_2"]),
            "conf_road_w_surf": float(daas_cfg["conf_road_attrs"]["param_1"]), "conf_road_w_spd": float(daas_cfg["conf_road_attrs"]["param_2"]),
            "fb_calm": float(daas_cfg["calm_street_ratio"]["fallback_default"]), "fb_stress": float(daas_cfg["traffic_stress_index"]["fallback_default"]), "fb_conf_road": float(daas_cfg["conf_road_attrs"]["fallback_default"]),
            **nuis_params,
        }

    def materialize_zero_row_outputs(self: Any, out_tables: Dict[str, str]) -> None:
        """[REG-DL-03] [GLOBAL-ARC-36] Materializes all 9 SSOT-typed 0-row tables when source roads are empty."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        for cid, tbl_name in out_tables.items():
            self.create_empty_contract_relation(tbl_name, validator.get_contract(cid), is_view=False)

    @staticmethod
    def write_morphology_manifest_atomic(
        derived_dir: Path, release: str, dataset: str, files_meta: List[Tuple[str, Path, int]]
    ) -> Path:
        """[REG-DL-03] Computes SHA-256 digests via hashlib.file_digest and atomically writes morphology_manifest.json."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        entries: Dict[str, Dict[str, Any]] = {}
        for key, fpath, row_count in files_meta:
            sha256, size_bytes = "", 0
            if fpath.is_file():
                with fpath.open("rb") as fh:
                    sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
                size_bytes = fpath.stat().st_size
            entries[key] = {"filename": fpath.name, "row_count": int(row_count), "size_bytes": int(size_bytes), "sha256": sha256}
        payload = {"manifest_schema": "overture_morphology_v1", "release": release, "dataset": dataset, "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "artifacts": entries}
        manifest_path, tmp_path = derived_dir / "morphology_manifest.json", derived_dir / ".morphology_manifest.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path

    def generate_morphology_audit_report(
        self: Any, out_dir: Path, derived_dir: Path, out_tables: Dict[str, str]
    ) -> Tuple[Path, Path]:
        """[REG-DL-03] [TOOL-AUDIT-00] Emits audit_overture_morphology_store.parquet and ASCII Stage 50 report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, report_txt = reports_dir / "audit_overture_morphology_store.parquet", reports_dir / "01_report_overture_morphology_store.txt"

        union_parts: List[str] = []
        for cid, tbl_name in out_tables.items():
            wkb_cls, cols = ("QGIS_WKB_REQUIRED" if cid in _QGIS_WKB_CONTRACTS else "SCALAR_WKB_FORBIDDEN"), self.get_relation_columns(tbl_name)
            has_geom = "geometry" in cols
            null_g_expr = "COUNT(*) FILTER (WHERE geometry IS NULL)::BIGINT" if has_geom else "0::BIGINT"
            union_parts.append(f"SELECT '{cid}'::VARCHAR AS contract_id, '{wkb_cls}'::VARCHAR AS wkb_class, {len(cols)}::INTEGER AS col_count, COUNT(*)::BIGINT AS row_count, {str(has_geom).upper()}::BOOLEAN AS has_geometry_col, {null_g_expr} AS null_geom_count FROM {tbl_name}")
        audit_rows = self.export_audit_parquet(" UNION ALL ".join(union_parts) + " ORDER BY contract_id ASC", audit_pq)
        t1_rows: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), str(int(r[2])), f"{int(r[3]):,}", "YES" if bool(r[4]) else "NO", f"{int(r[5]):,}") for r in audit_rows]
        t_feat, t_bosa, t_nuis, t_bld = out_tables["ov_super_magnet_features"], out_tables["ov_magnet_bosa_stats_res12"], out_tables["ov_magnet_nuisances_res12"], out_tables["ov_building_3d_bosa_res12"]
        tr_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {t_feat} WHERE entity_role = 'TRANSIT_STOP'").fetchone() or (0,))[0])
        bosa_cols, nuis_cols = len(self.get_relation_columns(t_bosa)), len(self.get_relation_columns(t_nuis))
        lock_row = self.conn.execute(f"SELECT COUNT(*) FILTER (WHERE is_residential_locked), COUNT(*) FILTER (WHERE primary_cat = 'residential' AND secondary_cat = 'apartments') FROM {t_bld}").fetchone() or (0, 0)
        wkb_nulls = sum(int(r[5]) for r in audit_rows if str(r[1]) == "QGIS_WKB_REQUIRED")
        scalar_geoms = sum(1 for r in audit_rows if str(r[1]) == "SCALAR_WKB_FORBIDDEN" and bool(r[4]))
        man_p = derived_dir / "morphology_manifest.json"
        man_doc = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
        man_cnt = len(man_doc["artifacts"]) if isinstance(man_doc, dict) and "artifacts" in man_doc else 0

        t2_rows: List[Tuple[str, ...]] = [
            ("PROBE_ZERO_GTFS_PURITY", f"transit_stop_rows={tr_cnt} | bosa_cols={bosa_cols}/22 | nuisance_cols={nuis_cols}/11", "OK" if (tr_cnt == 0 and bosa_cols == 22 and nuis_cols == 11) else "FAIL"),
            ("PROBE_QGIS_WKB_DOUBLE_GUARD", f"qgis_wkb_nulls={wkb_nulls} | scalar_geom_leaks={scalar_geoms}", "OK" if (wkb_nulls == 0 and scalar_geoms == 0) else "FAIL"),
            ("PROBE_RESIDENTIAL_LOCK_SAVED", f"residential_locked={int(lock_row[0]):,} | apartments_total={int(lock_row[1]):,}", "OK"),
            ("PROBE_MORPHOLOGY_MANIFEST", f"manifest={man_p.name} | artifacts={man_cnt}/9", "OK" if man_cnt == 9 else "WARN"),
        ]
        t1_s = format_ascii_table(("Contract_ID", "WKB_Class", "Cols", "Row_Count", "Has_Geom", "Null_Geoms"), t1_rows or [("-",) * 6])
        t2_s = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text("\n".join([
            "=" * 115, "REPORT 01 — OVERTURE STAGE 50 MORPHOLOGY & FACADE SNAPPING STORE (OVERTURE-ONLY, 0 GTFS, WKB QGIS)", "=" * 115, "",
            "--- TABLE 1: 9 MORPHOLOGY CONTRACTS VOLUMES & WKB DOUBLE-GUARD ---", t1_s, "",
            "--- TABLE 2: STAGE 50 MORPHOLOGY BLINDSPOT PROBES ---", t2_s, "",
        ]), encoding="utf-8")
        return audit_pq, report_txt
