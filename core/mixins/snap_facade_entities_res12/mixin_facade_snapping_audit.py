# core/mixins/snap_facade_entities_res12/mixin_facade_snapping_audit.py

from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.utils.execution.exec_overture_locks import resolve_active_overture_release, resolve_overture_manifest_path
from core.utils.utils_stats import format_ascii_table

_SNAP_SQL_DIR = Path("core/sql/snap_facade_entities_res12")


class FacadeSnappingAuditMixin:
    """
    [REG-SUPER-01] & [GLOBAL-ARC-43] Loads facade_snapping_cfg.csv, materializes the 3 GeoParquet
    tables (with BOSA residential lock & house-number deflation), and emits the Parquet-First + ASCII audit report.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_facade_snapping_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads facade_snapping_cfg.csv into tmp_cfg_facade_snapping and returns rows indexed by entity_role."""
        raw = self.load_cfg_csv_to_temp_table("snap_facade_entities_res12.facade_snapping_cfg_csv", "tmp_cfg_facade_snapping")
        by_role: Dict[str, Dict[str, str]] = {}
        for _, r in sorted(raw.items(), key=lambda kv: (kv[1]["country_iso2"] != "*", kv[1]["rule_id"])):
            role = r["entity_role"].strip()
            if role not in by_role:
                by_role[role] = r
        return by_role

    def _build_bosa_3d_and_final_tables(
        self: Any, out_building_3d_table: str, out_magnet_bosa_stats_table: str, out_magnet_features_table: str
    ) -> None:
        """1. Executes 03_bosa_3d_and_final_tables.sql using CSV SSOT rules and enforces strict MULTIPOINT."""
        cfg = self.get_facade_snapping_cfg()
        bld_cfg, addr_cfg = cfg["BUILDING"], cfg["ADDRESS"]
        agg_by_hn = addr_cfg["export_rows_mode"].strip().upper() == "AGGREGATE_BY_HOUSE_NUMBER"
        addr_slug = addr_cfg["address_tuple_slug"].strip()
        if not addr_slug or addr_slug.upper() == "NONE":
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty or NONE address_tuple_slug for ADDRESS.")

        poi_cfg = self.load_cfg_csv_to_temp_table("snap_facade_entities_res12.poi_to_building_cat_cfg_csv", "tmp_cfg_poi_to_bld_19")
        b3d_cfg = self.load_cfg_csv_to_temp_table("snap_facade_entities_res12.building_3d_rules_cfg_csv", "tmp_cfg_bld_3d_rules_19")
        def_poi_rows: List[Tuple[int, str, str]] = []
        for _, r in poi_cfg.items():
            mm, en, prio = r["match_mode"].strip().upper(), r["enabled"].strip().lower(), int(r["priority"].strip())
            if mm not in {"EXACT", "SUFFIX", "DEFAULT"} or en not in {"true", "false"} or (mm == "DEFAULT" and r["poi_primary_cat_pattern"].strip() != "*"):
                raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Invalid poi_to_building_cat_cfg row '{r['rule_id']}': mode={mm}, pat={r['poi_primary_cat_pattern']}, enabled={en}.")
            if en == "true" and mm == "DEFAULT":
                def_poi_rows.append((prio, r["rule_id"].strip(), r["building_primary_cat"].strip()))
        if not def_poi_rows:
            raise ValueError("[REG-SUPER-02] [GLOBAL-ARC-25] Missing enabled DEFAULT rule in poi_to_building_cat_cfg.csv.")
        poi_default_bld_cat = sorted(def_poi_rows)[0][2].replace("'", "''")

        valid_fams = {"UNIT_EXCLUDE_RE", "UNIT_HUNDRED_RE", "UNIT_PREFIX_RE", "FLOOR_BOUNDS", "DEFAULT_FLOORS_BY_CAT", "CONFIDENCE_SCORE", "MORPHOLOGY_PARAM"}
        excl_by_c: Dict[str, List[str]] = {}
        hund_by_c: Dict[str, List[str]] = {}
        pfx_by_c: Dict[str, List[str]] = {}
        b3d_map: Dict[Tuple[str, str], Tuple[str, float, float]] = {}
        for _, r in sorted(b3d_cfg.items(), key=lambda kv: kv[1]["rule_id"].strip()):
            fam, rkey, en = r["rule_family"].strip(), r["rule_key"].strip(), r["enabled"].strip().lower()
            if fam not in valid_fams or en not in {"true", "false"}:
                raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Invalid building_3d_rules_cfg row '{r['rule_id']}': fam={fam}, enabled={en}.")
            if en != "true":
                continue
            pat, v1, v2, c_k = r["regex_or_cats_pipe"].strip(), float(r["num_val_1"].strip()), float(r["num_val_2"].strip()), r["country_iso2"].strip().upper()
            if fam == "UNIT_EXCLUDE_RE":
                if c_k not in excl_by_c: excl_by_c[c_k] = []
                excl_by_c[c_k].append(pat)
            elif fam == "UNIT_HUNDRED_RE":
                if c_k not in hund_by_c: hund_by_c[c_k] = []
                hund_by_c[c_k].append(pat)
            elif fam == "UNIT_PREFIX_RE":
                if c_k not in pfx_by_c: pfx_by_c[c_k] = []
                pfx_by_c[c_k].append(pat)
            else:
                b3d_map[(fam, rkey)] = (pat, v1, v2)

        req_keys = (("FLOOR_BOUNDS", "hundred_unit_range"), ("FLOOR_BOUNDS", "hundred_mod_range"), ("FLOOR_BOUNDS", "pfx_floor_range"), ("FLOOR_BOUNDS", "unit_decoded_floors"), ("FLOOR_BOUNDS", "density_units_floors"), ("FLOOR_BOUNDS", "density_addrs_floors"), ("FLOOR_BOUNDS", "density_trigger_counts"), ("DEFAULT_FLOORS_BY_CAT", "non_residential_default"), ("DEFAULT_FLOORS_BY_CAT", "default_floors_residential"), ("CONFIDENCE_SCORE", "conf_raw_measured"), ("CONFIDENCE_SCORE", "conf_unit_decoded"), ("CONFIDENCE_SCORE", "conf_density_est"), ("CONFIDENCE_SCORE", "conf_fallback"), ("MORPHOLOGY_PARAM", "default_floor_height_m"), ("MORPHOLOGY_PARAM", "min_units_per_floor"))
        for rk in req_keys:
            if rk not in b3d_map:
                raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Missing enabled rule {rk} in building_3d_rules_cfg.csv.")

        sq = "'"
        def_c = str(self.config["global.default_country_iso2"]).strip().upper().replace(sq, sq * 2)
        unit_sig_by_c: Dict[str, bool] = {}
        ov_base = Path(str(self.config["global.overture_base_dir"]).strip())
        ov_rel_raw = str(self.config["ingest_overture_transit.overture_release"]).strip()
        if ov_rel_raw.lower() != "active" or resolve_overture_manifest_path(self.config).is_file() or (ov_base / "active").is_symlink():
            ov_prof_pq = ov_base / resolve_active_overture_release(self.config) / str(self.config["ingest_overture_transit.overture_source_dataset"]).strip() / "derived" / "profiles" / "address_profile_by_cell.parquet"
            if ov_prof_pq.is_file():
                for c_r in self.conn.execute(f"SELECT UPPER(TRIM(country_iso2)), BOOL_OR(has_unit_3d_signal) FROM read_parquet('{ov_prof_pq.as_posix()}') WHERE country_iso2 IS NOT NULL GROUP BY 1").fetchall():
                    unit_sig_by_c[str(c_r[0])] = bool(c_r[1])

        bld_rows = self.conn.execute("SELECT UPPER(TRIM(country_iso2)), CAST(TRIM(min_bosa_units_lock_res) AS INTEGER), CAST(TRIM(min_bosa_addrs_lock_res) AS INTEGER) FROM tmp_cfg_facade_snapping WHERE TRIM(entity_role) = 'BUILDING' AND LOWER(TRIM(enabled)) = 'true' ORDER BY 1 ASC").fetchall()
        star_u, star_a = int(bld_cfg["min_bosa_units_lock_res"]), int(bld_cfg["min_bosa_addrs_lock_res"])
        u_whens: List[str] = []
        a_whens: List[str] = []
        seen_bld_c: List[str] = []
        for c_iso_raw, u_v, a_v in bld_rows:
            c_iso = str(c_iso_raw).replace(sq, sq * 2)
            if c_iso == "*": continue
            seen_bld_c.append(c_iso)
            eff_u = 999999 if (c_iso in unit_sig_by_c and not unit_sig_by_c[c_iso]) else int(u_v)
            u_whens.append(f"WHEN '{c_iso}' THEN {eff_u}")
            a_whens.append(f"WHEN '{c_iso}' THEN {int(a_v)}")
        for c_sig, has_sig in sorted(unit_sig_by_c.items()):
            if not has_sig and c_sig not in seen_bld_c:
                u_whens.append(f"WHEN '{c_sig.replace(sq, sq * 2)}' THEN 999999")
        min_u_sql = f"CASE COALESCE(NULLIF(ba.country_iso2, ''), '{def_c}') {' '.join(u_whens)} ELSE {star_u} END" if u_whens else str(star_u)
        min_a_sql = f"CASE COALESCE(NULLIF(ba.country_iso2, ''), '{def_c}') {' '.join(a_whens)} ELSE {star_a} END" if a_whens else str(star_a)

        c_expr, u_up = f"COALESCE(NULLIF(country_iso2, ''), '{def_c}')", "UPPER(TRIM(COALESCE(unit, '')))"
        star_ex = excl_by_c["*"] if "*" in excl_by_c else []
        ex_w = [f"WHEN '{ck}' THEN regexp_matches({u_up}, '{'|'.join(f'(?:{p})' for p in (excl_by_c[ck] + star_ex)).replace(sq, sq * 2)}')" for ck in sorted(excl_by_c) if ck != "*"]
        ex_else = f"regexp_matches({u_up}, '{'|'.join(f'(?:{p})' for p in star_ex).replace(sq, sq * 2)}')" if star_ex else "FALSE"
        unit_exclude_sql = f"AND NOT (CASE {c_expr} {' '.join(ex_w)} ELSE {ex_else} END)" if (ex_w or star_ex) else ""

        star_h = hund_by_c["*"] if "*" in hund_by_c else []
        h_w: List[str] = []
        for ck in sorted({k for k in hund_by_c if k != "*"} | {"BE"}):
            if ck in unit_sig_by_c and not unit_sig_by_c[ck]:
                h_w.append(f"WHEN '{ck}' THEN NULL::INTEGER")
            else:
                hp = [f"TRY_CAST(regexp_extract({u_up}, '{p.replace(sq, sq * 2)}', 1) AS INTEGER)" for p in ((hund_by_c[ck] if ck in hund_by_c else []) + star_h)]
                if ck == "BE": hp.append("TRY_CAST(regexp_replace(TRIM(COALESCE(unit, '')), '^0+', '') AS INTEGER)")
                h_w.append(f"WHEN '{ck}' THEN {hp[0] if len(hp) == 1 else f'COALESCE({chr(44).join(hp)})'}")
        unit_hundred_expr_sql = f"CASE {c_expr} {' '.join(h_w)} ELSE NULL::INTEGER END"

        star_p = pfx_by_c["*"] if "*" in pfx_by_c else []
        p_w: List[str] = []
        for ck in sorted(k for k in pfx_by_c if k != "*"):
            if ck in unit_sig_by_c and not unit_sig_by_c[ck]:
                p_w.append(f"WHEN '{ck}' THEN NULL::INTEGER")
            else:
                pp = [f"TRY_CAST(regexp_extract({u_up}, '{p.replace(sq, sq * 2)}', 1) AS INTEGER)" for p in (pfx_by_c[ck] + star_p)]
                p_w.append(f"WHEN '{ck}' THEN {pp[0] if len(pp) == 1 else f'COALESCE({chr(44).join(pp)})'}")
        unit_pfx_expr_sql = f"CASE {c_expr} {' '.join(p_w)} ELSE NULL::INTEGER END" if p_w else "NULL::INTEGER"

        nonres_cats = [c.strip() for c in b3d_map[("DEFAULT_FLOORS_BY_CAT", "non_residential_default")][0].split("|") if c.strip() and c.strip().upper() != "NONE"]
        nonres_in = ", ".join(f"'{c.replace(sq, sq * 2)}'" for c in nonres_cats) if nonres_cats else "'__NONE__'"

        s3 = (_SNAP_SQL_DIR / "03_bosa_3d_and_final_tables.sql").read_text(encoding="utf-8")
        rendered_s3 = self.render_sql(
            s3, min_bosa_units_lock_res=min_u_sql, min_bosa_addrs_lock_res=min_a_sql,
            default_floor_height_m=b3d_map[("MORPHOLOGY_PARAM", "default_floor_height_m")][1], min_units_per_floor=b3d_map[("MORPHOLOGY_PARAM", "min_units_per_floor")][1],
            gross_area_per_unit_m2=float(self.config["snap_facade_entities_res12.gross_area_per_unit_m2"]), poi_default_bld_cat=poi_default_bld_cat,
            unit_exclude_sql=unit_exclude_sql, unit_hundred_expr_sql=unit_hundred_expr_sql, unit_pfx_expr_sql=unit_pfx_expr_sql,
            hundred_u_min=int(b3d_map[("FLOOR_BOUNDS", "hundred_unit_range")][1]), hundred_u_max=int(b3d_map[("FLOOR_BOUNDS", "hundred_unit_range")][2]),
            hundred_mod_min=int(b3d_map[("FLOOR_BOUNDS", "hundred_mod_range")][1]), hundred_mod_max=int(b3d_map[("FLOOR_BOUNDS", "hundred_mod_range")][2]),
            pfx_floor_min=int(b3d_map[("FLOOR_BOUNDS", "pfx_floor_range")][1]), pfx_floor_max=int(b3d_map[("FLOOR_BOUNDS", "pfx_floor_range")][2]),
            min_hundred_units=int(b3d_map[("FLOOR_BOUNDS", "unit_decoded_floors")][1]), max_unit_decoded_floors=b3d_map[("FLOOR_BOUNDS", "unit_decoded_floors")][2],
            density_units_min_fl=b3d_map[("FLOOR_BOUNDS", "density_units_floors")][1], density_units_max_fl=b3d_map[("FLOOR_BOUNDS", "density_units_floors")][2],
            density_addrs_min_fl=b3d_map[("FLOOR_BOUNDS", "density_addrs_floors")][1], density_addrs_max_fl=b3d_map[("FLOOR_BOUNDS", "density_addrs_floors")][2],
            density_min_units=int(b3d_map[("FLOOR_BOUNDS", "density_trigger_counts")][1]), density_min_addrs=int(b3d_map[("FLOOR_BOUNDS", "density_trigger_counts")][2]),
            nonres_default_cats_in=nonres_in, nonres_default_floors=b3d_map[("DEFAULT_FLOORS_BY_CAT", "non_residential_default")][1],
            default_floors_residential=b3d_map[("DEFAULT_FLOORS_BY_CAT", "default_floors_residential")][1], conf_raw_measured=b3d_map[("CONFIDENCE_SCORE", "conf_raw_measured")][1],
            conf_unit_decoded=b3d_map[("CONFIDENCE_SCORE", "conf_unit_decoded")][1], conf_density_est=b3d_map[("CONFIDENCE_SCORE", "conf_density_est")][1],
            conf_fallback=b3d_map[("CONFIDENCE_SCORE", "conf_fallback")][1], addr_agg_by_hn_sql="TRUE" if agg_by_hn else "FALSE",
            address_tuple_slug=addr_slug.replace(sq, sq * 2), out_building_3d_table=out_building_3d_table,
            out_magnet_bosa_stats_table=out_magnet_bosa_stats_table, out_magnet_features_table=out_magnet_features_table,
        )
        if str(self.config["engine.mode"]).lower() == "disk":
            spill_root, _ = self.create_temp_workspace("snap_final_spill")
            rg = int(self.config["global.parquet_row_group_size"])
            orig_threads = max(1, int(self.config["global.cpu_max_workers"]))
            self._presorted_export_dirs = {}
            self.conn.execute(f"PRAGMA threads={min(orig_threads, 4)}")
            try:
                for m in re.finditer(r"CREATE\s+OR\s+REPLACE\s+(TEMP\s+)?TABLE\s+(\S+)\s+AS\s+(.*?);", rendered_s3, flags=re.S | re.I):
                    is_temp, tbl_name, sel_sql = bool(m.group(1)), m.group(2).strip(), m.group(3).strip()
                    tbl_dir = spill_root / tbl_name
                    tbl_dir.mkdir(parents=True, exist_ok=True)
                    if tbl_name == out_magnet_features_table and "\nunified AS (" in sel_sql and "\n)\nSELECT u." in sel_sql:
                        cte_pfx, rest_u = sel_sql.split("\nunified AS (", 1)
                        cte_pfx = cte_pfx.rstrip().rstrip(",")
                        u_body, outer_raw = rest_u.split("\n)\nSELECT u.", 1)
                        outer_sel = "SELECT u." + re.sub(r"\s+ORDER\s+BY\s+.*$", "", outer_raw, flags=re.S | re.I)
                        u_dir = spill_root / "_u_branches"
                        u_dir.mkdir(parents=True, exist_ok=True)
                        u_cols = "entity_id, entity_role, theme, type, has_name, has_bosa_address, has_explicit_brand, primary_cat, secondary_cat, tuple_slug, name_fr, name_nl, street_fr, street_nl, house_number, unit, postcode, segment_id, magnet_id, magnet_ids, h3_res12, h3_res11, h3_res9, dist_centroid_m, dist_facade_m"
                        for b_idx, br_sql in enumerate(u_body.split("UNION ALL")):
                            u_pq = u_dir / f"u_{b_idx}.parquet"
                            self.conn.execute(f"COPY ({cte_pfx},\nunified({u_cols}) AS ({br_sql.strip()})\n{outer_sel}) TO '{u_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg})")
                        u_glob = (u_dir / "u_*.parquet").as_posix()
                        q_row = self.conn.execute(f"SELECT QUANTILE_DISC(h3_res12, [0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875]) FROM read_parquet('{u_glob}') WHERE h3_res12 > 0").fetchone()
                        qs = sorted({int(x) for x in (q_row[0] if q_row and q_row[0] else []) if x is not None and int(x) > 0})
                        preds = ["h3_res12 = 0"] + ([f"h3_res12 > {lo} AND h3_res12 <= {hi}" for lo, hi in zip([0] + qs[:-1], qs)] + [f"h3_res12 > {qs[-1]}"] if qs else ["h3_res12 > 0"])
                        for p_idx, pred in enumerate(preds):
                            pq_part = tbl_dir / f"part_{p_idx:02d}.parquet"
                            self.conn.execute(f"COPY (SELECT * FROM read_parquet('{u_glob}') WHERE {pred} ORDER BY h3_res12 ASC, entity_role ASC, entity_id ASC) TO '{pq_part.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg})")
                        shutil.rmtree(u_dir, ignore_errors=True)
                        pq_glob = (tbl_dir / "part_*.parquet").as_posix()
                    else:
                        pq_file = tbl_dir / "part_0.parquet"
                        self.conn.execute(f"COPY ({sel_sql}) TO '{pq_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg})")
                        pq_glob = pq_file.as_posix()
                    self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
                    self.conn.execute(f"CREATE OR REPLACE {'TEMP ' if is_temp else ''}VIEW {tbl_name} AS SELECT * FROM read_parquet('{pq_glob}')")
                    if not is_temp:
                        self._presorted_export_dirs[tbl_name] = tbl_dir
                self.conn.execute("DROP VIEW IF EXISTS tmp_bld_3d_enriched; DROP VIEW IF EXISTS tmp_road_magnets; DROP TABLE IF EXISTS tmp_road_magnets;")
            finally:
                self.conn.execute(f"PRAGMA threads={orig_threads}")
        else:
            self.conn.execute(rendered_s3)
        enforce_strict_multipart_geometry(self.conn, out_building_3d_table, "geometry", "MULTIPOINT")

    def _build_stage19_tuples_inventory(
        self: Any, reports_dir: Path, out_magnet_features_table: str, out_building_3d_table: str
    ) -> List[str]:
        """1. Materializes audit_tuples_inventory_stage19.parquet and formats uniqueness probes + exhaustive tuple tables."""
        self.load_cfg_csv_to_temp_table("prep_targets_0d_point.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_19")
        inv_pq = reports_dir / "audit_tuples_inventory_stage19.parquet"
        q_inv = (
            f"WITH f_agg AS (SELECT tuple_slug, COUNT(DISTINCT entity_id)::BIGINT AS entity_count, "
            f"COUNT(DISTINCT h3_res11) FILTER (WHERE h3_res11 > 0)::BIGINT AS distinct_res11, "
            f"COUNT(DISTINCT CASE WHEN h3_res11 > 0 THEN h3_to_parent_macro(h3_res11, 10) WHEN h3_res12 > 0 THEN h3_to_parent_macro(h3_res12, 10) ELSE NULL END)::BIGINT AS distinct_res10, "
            f"COUNT(DISTINCT h3_res9) FILTER (WHERE h3_res12 > 0 AND h3_res9 > 0)::BIGINT AS distinct_res9 FROM {out_magnet_features_table} GROUP BY 1), "
            f"r11_d AS (SELECT tuple_slug, h3_res11, COUNT(DISTINCT entity_id)::DOUBLE AS c11 FROM {out_magnet_features_table} WHERE h3_res11 > 0 GROUP BY 1, 2), "
            f"r11_s AS (SELECT tuple_slug, ROUND(COALESCE(AVG(c11), 0.0), 2)::DOUBLE AS mean_per_res11, ROUND(COALESCE(QUANTILE_CONT(c11, 0.90), 0.0), 2)::DOUBLE AS p90_per_res11 FROM r11_d GROUP BY 1) "
            f"SELECT TRIM(c.tuple_slug)::VARCHAR AS tuple_slug, TRIM(c.entity_role)::VARCHAR AS entity_role, TRIM(c.routing_stratum)::VARCHAR AS routing_stratum, "
            f"TRIM(c.geom_family)::VARCHAR AS geom_family, (LOWER(TRIM(c.enabled)) = 'true')::BOOLEAN AS enabled, CAST(TRIM(c.knn_quota) AS INTEGER)::INTEGER AS knn_quota, "
            f"COALESCE(f.entity_count, 0)::BIGINT AS entity_count, COALESCE(f.distinct_res11, 0)::BIGINT AS distinct_res11, COALESCE(f.distinct_res10, 0)::BIGINT AS distinct_res10, "
            f"COALESCE(f.distinct_res9, 0)::BIGINT AS distinct_res9, COALESCE(s.mean_per_res11, 0.0)::DOUBLE AS mean_per_res11, COALESCE(s.p90_per_res11, 0.0)::DOUBLE AS p90_per_res11 "
            f"FROM tmp_cfg_routing_tuples_19 c LEFT JOIN f_agg f ON TRIM(c.tuple_slug) = f.tuple_slug LEFT JOIN r11_s s ON TRIM(c.tuple_slug) = s.tuple_slug "
            f"ORDER BY COALESCE(f.entity_count, 0) DESC, TRIM(c.tuple_slug) ASC"
        )
        self.export_audit_parquet(q_inv, inv_pq, fetch_rows=False)

        dup_row = self.conn.execute(f"SELECT COUNT(*) - COUNT(DISTINCT entity_id) FROM {out_magnet_features_table} WHERE entity_role = 'LAND_USE'").fetchone() or (0,)
        chim_row = self.conn.execute(f"SELECT COUNT(*) FROM {out_building_3d_table} WHERE raw_subtype IS NOT NULL AND raw_subtype NOT IN ('residential', 'unclassified', '<NULL>', '') AND secondary_cat IN ('house', 'apartments')").fetchone() or (0,)
        dup_lu, chim_cnt = int(dup_row[0]), int(chim_row[0])
        unsnap_rows = self.conn.execute(f"SELECT entity_role, COUNT(*) FILTER (WHERE h3_res12 = 0), COUNT(*) FROM {out_magnet_features_table} GROUP BY 1 ORDER BY 1 ASC").fetchall()
        unsnap_str = ", ".join(f"{r[0]}={int(r[1]):,}/{int(r[2]):,}({(int(r[1]) * 100.0 / int(r[2])) if int(r[2]) else 0.0:.2f}%)" for r in unsnap_rows) or "NONE"
        h3_viol = int((self.conn.execute(f"SELECT COUNT(*) FROM read_parquet('{inv_pq.as_posix()}') WHERE distinct_res9 > distinct_res10 OR distinct_res10 > distinct_res11").fetchone() or (0,))[0])
        t_purity = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), [
            ("PROBE_ENTITY_ID_UNIQUENESS_AND_BOSA_PURITY", f"dup_land_use_cnt={dup_lu}, chimeric_non_res_house_apt_cnt={chim_cnt}", "OK" if (dup_lu == 0 and chim_cnt == 0) else "FAIL"),
            ("PROBE_UNSNAPPED_ENTITIES_BY_ROLE", f"h3_hierarchy_violations={h3_viol} | unsnapped(h3_res12=0): {unsnap_str}", "OK" if h3_viol == 0 else "FAIL"),
        ])
        macro_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", f"{int(r[6]):,}")
            for r in self.conn.execute(f"SELECT entity_role, routing_stratum, geom_family, COUNT(*), COUNT(*) FILTER (WHERE entity_count > 0), COUNT(*) FILTER (WHERE entity_count = 0), COALESCE(SUM(entity_count), 0) FROM read_parquet('{inv_pq.as_posix()}') GROUP BY 1, 2, 3 ORDER BY 7 DESC, 1 ASC, 2 ASC, 3 ASC").fetchall()
        ]
        t_macro = format_ascii_table(("Entity_Role", "Routing_Stratum", "Geom_Family", "nb_tuples_csv", "active_tuples", "empty_tuples", "sum_entity_count"), macro_rows or [("-", "-", "-", "0", "0", "0", "0")])
        full_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), str(r[3]), "true" if bool(r[4]) else "false", str(int(r[5])), f"{int(r[6]):,}", f"{int(r[7]):,}", f"{int(r[8]):,}", f"{int(r[9]):,}", f"{float(r[10]):.2f}", f"{float(r[11]):.2f}")
            for r in self.conn.execute(f"SELECT * FROM read_parquet('{inv_pq.as_posix()}')").fetchall()
        ]
        t_full = format_ascii_table(("tuple_slug", "entity_role", "routing_stratum", "geom_family", "enabled", "knn_quota", "entity_count", "distinct_res11", "distinct_res10", "distinct_res9", "mean_per_res11", "p90_per_res11"), full_rows or [("-", "-", "-", "-", "false", "0", "0", "0", "0", "0", "0.00", "0.00")])
        return [
            "--- TABLE 4: ENTITY_ID UNIQUENESS (LAND_USE) & BOSA NON-RESIDENTIAL PURITY PROBE ---", t_purity, "",
            "--- TABLE 5: STAGE 19 TUPLES MACRO SUMMARY (ENTITY_ROLE x ROUTING_STRATUM x GEOM_FAMILY) ---", t_macro, "",
            "--- TABLE 6: EXHAUSTIVE STAGE 19 ROUTING_TUPLES_CFG.CSV INVENTORY ---", t_full, "",
        ]

    def generate_facade_snapping_audit_report(
        self: Any, out_dir: Path, out_magnet_features_table: str, out_magnet_bosa_stats_table: str, out_building_3d_table: str
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_facade_top_magnets.parquet + audit_tuples_inventory_stage19.parquet and writes Report 01."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, report_txt = reports_dir / "audit_facade_top_magnets.parquet", reports_dir / "01_report_top5_magnets_and_bosa_blindspots.txt"
        q_top = (
            f"WITH top5 AS (SELECT row_number() OVER (ORDER BY (n_bosa_units + n_buildings * 5 + n_pois * 3 + n_land_uses * 2 + n_stops * 2 + n_routes * 2) DESC, n_bosa_units DESC, n_buildings DESC, h3_res12 ASC)::INTEGER AS rank_idx, "
            f"magnet_id, h3_res12, h3_res11, COALESCE(street_fr, street_nl, '<UNNAMED>') AS street_fr, road_class, n_bosa_units, n_addresses, n_buildings, n_pois, n_land_uses, n_stops, n_routes FROM {out_magnet_bosa_stats_table} LIMIT 5), "
            f"slugs AS (SELECT t.rank_idx, f.tuple_slug, COUNT(*) AS cnt FROM top5 t JOIN {out_magnet_features_table} f ON (f.h3_res12 = t.h3_res12 OR list_contains(f.magnet_ids, t.magnet_id)) GROUP BY 1, 2), "
            f"slug_agg AS (SELECT rank_idx, string_agg(tuple_slug || ':' || cnt::VARCHAR, ', ' ORDER BY cnt DESC, tuple_slug ASC) AS attached_tuples FROM slugs GROUP BY 1) "
            f"SELECT t.rank_idx, t.h3_res12, t.h3_res11, t.street_fr, t.road_class, t.n_bosa_units, "
            f"('ADDR=' || t.n_addresses || ' BLD=' || t.n_buildings || ' POI=' || t.n_pois || ' LU=' || t.n_land_uses || ' STOP=' || t.n_stops || ' RT=' || t.n_routes)::VARCHAR AS role_breakdown, "
            f"COALESCE(s.attached_tuples, '<NONE>')::VARCHAR AS attached_tuples FROM top5 t LEFT JOIN slug_agg s ON t.rank_idx = s.rank_idx ORDER BY t.rank_idx ASC"
        )
        t1_rows: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), f"{int(r[5]):,}", str(r[6]), str(r[7])[:90]) for r in self.export_audit_parquet(q_top, audit_pq)]
        p_bosa = self.conn.execute(
            f"WITH tot AS (SELECT COUNT(*)::BIGINT AS total_mags, COUNT(*) FILTER (WHERE n_bosa_units >= 5 AND n_buildings = 0)::BIGINT AS z_cnt FROM {out_magnet_bosa_stats_table}), "
            f"top10 AS (SELECT magnet_id || '(' || COALESCE(street_fr, '-') || ':' || n_bosa_units::VARCHAR || 'u)' AS lbl FROM {out_magnet_bosa_stats_table} WHERE n_bosa_units >= 5 AND n_buildings = 0 ORDER BY n_bosa_units DESC, magnet_id ASC LIMIT 10) "
            f"SELECT (SELECT total_mags FROM tot), (SELECT z_cnt FROM tot), COALESCE((SELECT string_agg(lbl, ', ') FROM top10), 'NONE')"
        ).fetchone() or (0, 0, "NONE")
        tot_mags, bosa_zero_cnt, bosa_zero_det = int(p_bosa[0]), int(p_bosa[1]), str(p_bosa[2])
        bosa_zero_ratio = (bosa_zero_cnt / tot_mags) if tot_mags > 0 else 0.0
        t2_rows: List[Tuple[str, ...]] = [("PROBE_BOSA_WITHOUT_BUILDING", f"magnets_with_ge5_units_and_0_bld={bosa_zero_cnt}/{tot_mags:,} ({bosa_zero_ratio * 100.0:.3f}%, top10={bosa_zero_det})", "OK" if bosa_zero_ratio < 0.005 else "WARN")]
        p_lock = self.conn.execute(f"SELECT COUNT(*) FILTER (WHERE is_residential_locked), COUNT(*) FILTER (WHERE primary_cat = 'residential' AND secondary_cat = 'apartments') FROM {out_building_3d_table}").fetchone() or (0, 0)
        t3_rows: List[Tuple[str, ...]] = [("PROBE_RESIDENTIAL_LOCK_SAVED", f"residential_locked_buildings={int(p_lock[0])} (apartments_total={int(p_lock[1])})", "OK")]
        t1_str = format_ascii_table(("Rank", "h3_res12", "h3_res11", "street_fr", "road_class", "n_bosa_units", "Role_Breakdown (ADDR/BLD/POI/LU/STOP/RT)", "Attached_Tuple_Slugs"), t1_rows or [("0", "0", "0", "-", "-", "0", "ADDR=0 BLD=0 POI=0 LU=0 STOP=0 RT=0", "<NONE>")])
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        inv_lines = self._build_stage19_tuples_inventory(reports_dir, out_magnet_features_table, out_building_3d_table)
        report_txt.write_text("\n".join([
            "=" * 120, "REPORT 01 — TOP 5 DENSEST H3 RES 12 MAGNETS, BOSA ADDRESS->BUILDING RECONCILIATION & RESIDENTIAL LOCK", "=" * 120, "",
            "--- TABLE 1: TOP 5 DENSEST H3 RES 12 MAGNETS & ATTACHED TUPLE SLUGS ---", t1_str, "",
            "--- TABLE 2: BOSA ADDRESS -> BUILDING -> MAGNET RECONCILIATION PROBE ---", t2_str, "",
            "--- TABLE 3: BOSA RESIDENTIAL ANTI-CLONE LOCK PROBE (POI -> BUILDING) ---", t3_str, "", *inv_lines,
        ]), encoding="utf-8")
        return audit_pq, report_txt
