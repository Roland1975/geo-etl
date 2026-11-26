# core/mixins/snap_facade_entities_res12/mixin_facade_snapping_audit.py

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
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
        """1. Loads facade_snapping_cfg.csv into tmp_cfg_facade_snapping and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "snap_facade_entities_res12.facade_snapping_cfg_csv", "tmp_cfg_facade_snapping"
        )

    def _build_bosa_3d_and_final_tables(
        self: Any,
        out_building_3d_table: str,
        out_magnet_bosa_stats_table: str,
        out_magnet_features_table: str,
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
        excl_res: List[str] = []
        hund_res: List[str] = []
        pfx_res: List[str] = []
        b3d_map: Dict[Tuple[str, str], Tuple[str, float, float]] = {}
        for _, r in sorted(b3d_cfg.items(), key=lambda kv: kv[1]["rule_id"].strip()):
            fam, rkey, en = r["rule_family"].strip(), r["rule_key"].strip(), r["enabled"].strip().lower()
            if fam not in valid_fams or en not in {"true", "false"}:
                raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Invalid building_3d_rules_cfg row '{r['rule_id']}': fam={fam}, enabled={en}.")
            if en != "true":
                continue
            pat, v1, v2 = r["regex_or_cats_pipe"].strip(), float(r["num_val_1"].strip()), float(r["num_val_2"].strip())
            if fam == "UNIT_EXCLUDE_RE": excl_res.append(pat)
            elif fam == "UNIT_HUNDRED_RE": hund_res.append(pat)
            elif fam == "UNIT_PREFIX_RE": pfx_res.append(pat)
            else: b3d_map[(fam, rkey)] = (pat, v1, v2)

        req_keys = (("FLOOR_BOUNDS", "hundred_unit_range"), ("FLOOR_BOUNDS", "hundred_mod_range"), ("FLOOR_BOUNDS", "pfx_floor_range"), ("FLOOR_BOUNDS", "unit_decoded_floors"), ("FLOOR_BOUNDS", "density_units_floors"), ("FLOOR_BOUNDS", "density_addrs_floors"), ("FLOOR_BOUNDS", "density_trigger_counts"), ("DEFAULT_FLOORS_BY_CAT", "non_residential_default"), ("DEFAULT_FLOORS_BY_CAT", "default_floors_residential"), ("CONFIDENCE_SCORE", "conf_raw_measured"), ("CONFIDENCE_SCORE", "conf_unit_decoded"), ("CONFIDENCE_SCORE", "conf_density_est"), ("CONFIDENCE_SCORE", "conf_fallback"), ("MORPHOLOGY_PARAM", "default_floor_height_m"), ("MORPHOLOGY_PARAM", "min_units_per_floor"))
        for rk in req_keys:
            if rk not in b3d_map:
                raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Missing enabled rule {rk} in building_3d_rules_cfg.csv.")

        sq = "'"
        unit_exclude_sql = f"AND NOT regexp_matches(UPPER(TRIM(COALESCE(unit, ''))), '{'|'.join(f'(?:{p})' for p in excl_res).replace(sq, sq * 2)}')" if excl_res else ""
        h_parts = [f"TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '{p.replace(sq, sq * 2)}', 1) AS INTEGER)" for p in hund_res] + ["TRY_CAST(regexp_replace(TRIM(COALESCE(unit, '')), '^0+', '') AS INTEGER)"]
        unit_hundred_expr_sql = h_parts[0] if len(h_parts) == 1 else f"COALESCE({', '.join(h_parts)})"
        p_parts = [f"TRY_CAST(regexp_extract(UPPER(TRIM(COALESCE(unit, ''))), '{p.replace(sq, sq * 2)}', 1) AS INTEGER)" for p in pfx_res]
        unit_pfx_expr_sql = (p_parts[0] if len(p_parts) == 1 else f"COALESCE({', '.join(p_parts)})") if p_parts else "NULL::INTEGER"
        nonres_cats = [c.strip() for c in b3d_map[("DEFAULT_FLOORS_BY_CAT", "non_residential_default")][0].split("|") if c.strip() and c.strip().upper() != "NONE"]
        nonres_in = ", ".join(f"'{c.replace(sq, sq * 2)}'" for c in nonres_cats) if nonres_cats else "'__NONE__'"

        s3 = (_SNAP_SQL_DIR / "03_bosa_3d_and_final_tables.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s3, min_bosa_units_lock_res=int(bld_cfg["min_bosa_units_lock_res"]), min_bosa_addrs_lock_res=int(bld_cfg["min_bosa_addrs_lock_res"]),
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
            address_tuple_slug=addr_slug.replace("'", "''"), out_building_3d_table=out_building_3d_table,
            out_magnet_bosa_stats_table=out_magnet_bosa_stats_table, out_magnet_features_table=out_magnet_features_table,
        ))
        enforce_strict_multipart_geometry(self.conn, out_building_3d_table, "geometry", "MULTIPOINT")

    def _build_stage19_tuples_inventory(
        self: Any,
        reports_dir: Path,
        out_magnet_features_table: str,
        out_building_3d_table: str,
    ) -> List[str]:
        """1. Materializes audit_tuples_inventory_stage19.parquet and formats uniqueness probes + exhaustive tuple tables."""
        self.load_cfg_csv_to_temp_table(
            "prep_targets_0d_point.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_19"
        )

        inv_pq = reports_dir / "audit_tuples_inventory_stage19.parquet"
        q_inv = (
            f"WITH f_agg AS (SELECT tuple_slug, COUNT(DISTINCT entity_id)::BIGINT AS entity_count, "
            f"COUNT(DISTINCT h3_res11) FILTER (WHERE h3_res11 > 0)::BIGINT AS distinct_res11, "
            f"COUNT(DISTINCT CASE WHEN h3_res11 > 0 THEN h3_to_parent_macro(h3_res11, 10) WHEN h3_res12 > 0 THEN h3_to_parent_macro(h3_res12, 10) ELSE NULL END)::BIGINT AS distinct_res10, "
            f"COUNT(DISTINCT h3_res9) FILTER (WHERE h3_res12 > 0 AND h3_res9 > 0)::BIGINT AS distinct_res9 "
            f"FROM {out_magnet_features_table} GROUP BY 1), "
            f"r11_d AS (SELECT tuple_slug, h3_res11, COUNT(DISTINCT entity_id)::DOUBLE AS c11 "
            f"FROM {out_magnet_features_table} WHERE h3_res11 > 0 GROUP BY 1, 2), "
            f"r11_s AS (SELECT tuple_slug, ROUND(COALESCE(AVG(c11), 0.0), 2)::DOUBLE AS mean_per_res11, "
            f"ROUND(COALESCE(QUANTILE_CONT(c11, 0.90), 0.0), 2)::DOUBLE AS p90_per_res11 FROM r11_d GROUP BY 1) "
            f"SELECT TRIM(c.tuple_slug)::VARCHAR AS tuple_slug, TRIM(c.entity_role)::VARCHAR AS entity_role, "
            f"TRIM(c.routing_stratum)::VARCHAR AS routing_stratum, TRIM(c.geom_family)::VARCHAR AS geom_family, "
            f"(LOWER(TRIM(c.enabled)) = 'true')::BOOLEAN AS enabled, CAST(TRIM(c.knn_quota) AS INTEGER)::INTEGER AS knn_quota, "
            f"COALESCE(f.entity_count, 0)::BIGINT AS entity_count, COALESCE(f.distinct_res11, 0)::BIGINT AS distinct_res11, "
            f"COALESCE(f.distinct_res10, 0)::BIGINT AS distinct_res10, COALESCE(f.distinct_res9, 0)::BIGINT AS distinct_res9, "
            f"COALESCE(s.mean_per_res11, 0.0)::DOUBLE AS mean_per_res11, COALESCE(s.p90_per_res11, 0.0)::DOUBLE AS p90_per_res11 "
            f"FROM tmp_cfg_routing_tuples_19 c LEFT JOIN f_agg f ON TRIM(c.tuple_slug) = f.tuple_slug "
            f"LEFT JOIN r11_s s ON TRIM(c.tuple_slug) = s.tuple_slug "
            f"ORDER BY COALESCE(f.entity_count, 0) DESC, TRIM(c.tuple_slug) ASC"
        )
        self.export_audit_parquet(q_inv, inv_pq, fetch_rows=False)

        dup_row = self.conn.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT entity_id) FROM {out_magnet_features_table} WHERE entity_role = 'LAND_USE'"
        ).fetchone() or (0,)
        chim_row = self.conn.execute(
            f"SELECT COUNT(*) FROM {out_building_3d_table} "
            f"WHERE raw_subtype IS NOT NULL AND raw_subtype NOT IN ('residential', 'unclassified', '<NULL>', '') "
            f"AND secondary_cat IN ('house', 'apartments')"
        ).fetchone() or (0,)
        dup_lu, chim_cnt = int(dup_row[0]), int(chim_row[0])
        unsnap_rows = self.conn.execute(
            f"SELECT entity_role, COUNT(*) FILTER (WHERE h3_res12 = 0), COUNT(*) "
            f"FROM {out_magnet_features_table} GROUP BY 1 ORDER BY 1 ASC"
        ).fetchall()
        unsnap_str = ", ".join(
            f"{r[0]}={int(r[1]):,}/{int(r[2]):,}({(int(r[1]) * 100.0 / int(r[2])) if int(r[2]) else 0.0:.2f}%)"
            for r in unsnap_rows
        ) or "NONE"
        h3_viol_row = self.conn.execute(
            f"SELECT COUNT(*) FROM read_parquet('{inv_pq.as_posix()}') "
            f"WHERE distinct_res9 > distinct_res10 OR distinct_res10 > distinct_res11"
        ).fetchone() or (0,)
        h3_viol = int(h3_viol_row[0])
        t_purity = format_ascii_table(
            ("Diagnostic Probe", "Metric / Breakdown", "Status"),
            [
                ("PROBE_ENTITY_ID_UNIQUENESS_AND_BOSA_PURITY", f"dup_land_use_cnt={dup_lu}, chimeric_non_res_house_apt_cnt={chim_cnt}", "OK" if (dup_lu == 0 and chim_cnt == 0) else "FAIL"),
                ("PROBE_UNSNAPPED_ENTITIES_BY_ROLE", f"h3_hierarchy_violations={h3_viol} | unsnapped(h3_res12=0): {unsnap_str}", "OK" if h3_viol == 0 else "FAIL"),
            ],
        )

        macro_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", f"{int(r[6]):,}")
            for r in self.conn.execute(
                f"SELECT entity_role, routing_stratum, geom_family, COUNT(*), "
                f"COUNT(*) FILTER (WHERE entity_count > 0), COUNT(*) FILTER (WHERE entity_count = 0), "
                f"COALESCE(SUM(entity_count), 0) FROM read_parquet('{inv_pq.as_posix()}') "
                f"GROUP BY 1, 2, 3 ORDER BY 7 DESC, 1 ASC, 2 ASC, 3 ASC"
            ).fetchall()
        ]
        t_macro = format_ascii_table(
            ("Entity_Role", "Routing_Stratum", "Geom_Family", "nb_tuples_csv", "active_tuples", "empty_tuples", "sum_entity_count"),
            macro_rows or [("-", "-", "-", "0", "0", "0", "0")],
        )

        full_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), str(r[3]), "true" if bool(r[4]) else "false",
                str(int(r[5])), f"{int(r[6]):,}", f"{int(r[7]):,}", f"{int(r[8]):,}", f"{int(r[9]):,}",
                f"{float(r[10]):.2f}", f"{float(r[11]):.2f}",
            )
            for r in self.conn.execute(f"SELECT * FROM read_parquet('{inv_pq.as_posix()}')").fetchall()
        ]
        t_full = format_ascii_table(
            ("tuple_slug", "entity_role", "routing_stratum", "geom_family", "enabled", "knn_quota", "entity_count", "distinct_res11", "distinct_res10", "distinct_res9", "mean_per_res11", "p90_per_res11"),
            full_rows or [("-", "-", "-", "-", "false", "0", "0", "0", "0", "0", "0.00", "0.00")],
        )
        return [
            "--- TABLE 4: ENTITY_ID UNIQUENESS (LAND_USE) & BOSA NON-RESIDENTIAL PURITY PROBE ---", t_purity, "",
            "--- TABLE 5: STAGE 19 TUPLES MACRO SUMMARY (ENTITY_ROLE x ROUTING_STRATUM x GEOM_FAMILY) ---", t_macro, "",
            "--- TABLE 6: EXHAUSTIVE STAGE 19 ROUTING_TUPLES_CFG.CSV INVENTORY ---", t_full, "",
        ]

    def generate_facade_snapping_audit_report(
        self: Any,
        out_dir: Path,
        out_magnet_features_table: str,
        out_magnet_bosa_stats_table: str,
        out_building_3d_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_facade_top_magnets.parquet + audit_tuples_inventory_stage19.parquet and writes Report 01."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_facade_top_magnets.parquet"
        report_txt = reports_dir / "01_report_top5_magnets_and_bosa_blindspots.txt"

        q_top = (
            f"WITH top5 AS (SELECT row_number() OVER (ORDER BY (n_bosa_units + n_buildings * 5 + n_pois * 3 + n_land_uses * 2 + n_stops * 2 + n_routes * 2) DESC, n_bosa_units DESC, n_buildings DESC, h3_res12 ASC)::INTEGER AS rank_idx, "
            f"magnet_id, h3_res12, h3_res11, COALESCE(street_fr, street_nl, '<UNNAMED>') AS street_fr, road_class, n_bosa_units, n_addresses, n_buildings, n_pois, n_land_uses, n_stops, n_routes "
            f"FROM {out_magnet_bosa_stats_table} LIMIT 5), "
            f"slugs AS (SELECT t.rank_idx, f.tuple_slug, COUNT(*) AS cnt FROM top5 t JOIN {out_magnet_features_table} f "
            f"ON (f.h3_res12 = t.h3_res12 OR list_contains(f.magnet_ids, t.magnet_id)) GROUP BY 1, 2), "
            f"slug_agg AS (SELECT rank_idx, string_agg(tuple_slug || ':' || cnt::VARCHAR, ', ' ORDER BY cnt DESC, tuple_slug ASC) AS attached_tuples FROM slugs GROUP BY 1) "
            f"SELECT t.rank_idx, t.h3_res12, t.h3_res11, t.street_fr, t.road_class, t.n_bosa_units, "
            f"('ADDR=' || t.n_addresses || ' BLD=' || t.n_buildings || ' POI=' || t.n_pois || ' LU=' || t.n_land_uses || ' STOP=' || t.n_stops || ' RT=' || t.n_routes)::VARCHAR AS role_breakdown, "
            f"COALESCE(s.attached_tuples, '<NONE>')::VARCHAR AS attached_tuples "
            f"FROM top5 t LEFT JOIN slug_agg s ON t.rank_idx = s.rank_idx ORDER BY t.rank_idx ASC"
        )
        top_rows = self.export_audit_parquet(q_top, audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), f"{int(r[5]):,}", str(r[6]), str(r[7])[:90])
            for r in top_rows
        ]

        p_bosa = self.conn.execute(
            f"WITH tot AS (SELECT COUNT(*)::BIGINT AS total_mags, "
            f"COUNT(*) FILTER (WHERE n_bosa_units >= 5 AND n_buildings = 0)::BIGINT AS z_cnt "
            f"FROM {out_magnet_bosa_stats_table}), "
            f"top10 AS (SELECT magnet_id || '(' || COALESCE(street_fr, '-') || ':' || n_bosa_units::VARCHAR || 'u)' AS lbl "
            f"FROM {out_magnet_bosa_stats_table} WHERE n_bosa_units >= 5 AND n_buildings = 0 "
            f"ORDER BY n_bosa_units DESC, magnet_id ASC LIMIT 10) "
            f"SELECT (SELECT total_mags FROM tot), (SELECT z_cnt FROM tot), "
            f"COALESCE((SELECT string_agg(lbl, ', ') FROM top10), 'NONE')"
        ).fetchone() or (0, 0, "NONE")
        tot_mags, bosa_zero_cnt, bosa_zero_det = int(p_bosa[0]), int(p_bosa[1]), str(p_bosa[2])
        bosa_zero_ratio = (bosa_zero_cnt / tot_mags) if tot_mags > 0 else 0.0
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_BOSA_WITHOUT_BUILDING",
                f"magnets_with_ge5_units_and_0_bld={bosa_zero_cnt}/{tot_mags:,} ({bosa_zero_ratio * 100.0:.3f}%, top10={bosa_zero_det})",
                "OK" if bosa_zero_ratio < 0.005 else "WARN",
            )
        ]

        p_lock = self.conn.execute(
            f"SELECT COUNT(*) FILTER (WHERE is_residential_locked), "
            f"COUNT(*) FILTER (WHERE primary_cat = 'residential' AND secondary_cat = 'apartments') "
            f"FROM {out_building_3d_table}"
        ).fetchone() or (0, 0)
        locked_cnt, apt_cnt = int(p_lock[0]), int(p_lock[1])
        t3_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_RESIDENTIAL_LOCK_SAVED",
                f"residential_locked_buildings={locked_cnt} (apartments_total={apt_cnt})",
                "OK",
            )
        ]

        t1_str = format_ascii_table(
            ("Rank", "h3_res12", "h3_res11", "street_fr", "road_class", "n_bosa_units", "Role_Breakdown (ADDR/BLD/POI/LU/STOP/RT)", "Attached_Tuple_Slugs"),
            t1_rows or [("0", "0", "0", "-", "-", "0", "ADDR=0 BLD=0 POI=0 LU=0 STOP=0 RT=0", "<NONE>")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        inv_lines = self._build_stage19_tuples_inventory(
            reports_dir, out_magnet_features_table, out_building_3d_table
        )
        report_txt.write_text(
            "\n".join([
                "=" * 120,
                "REPORT 01 — TOP 5 DENSEST H3 RES 12 MAGNETS, BOSA ADDRESS->BUILDING RECONCILIATION & RESIDENTIAL LOCK",
                "=" * 120, "",
                "--- TABLE 1: TOP 5 DENSEST H3 RES 12 MAGNETS & ATTACHED TUPLE SLUGS ---", t1_str, "",
                "--- TABLE 2: BOSA ADDRESS -> BUILDING -> MAGNET RECONCILIATION PROBE ---", t2_str, "",
                "--- TABLE 3: BOSA RESIDENTIAL ANTI-CLONE LOCK PROBE (POI -> BUILDING) ---", t3_str, "",
                *inv_lines,
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
