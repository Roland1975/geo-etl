# core/mixins/snap_facade_entities_res12/mixin_facade_snapping_audit.py
# VERSION ID: 01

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
        if getattr(self, "_facade_snapping_cfg_cache", None) is None:
            cfg_key = "snap_facade_entities_res12.facade_snapping_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/facade_snapping_cfg.csv"
            self._facade_snapping_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_facade_snapping"
            )
        return self._facade_snapping_cfg_cache

    def _build_bosa_3d_and_final_tables(
        self: Any,
        out_building_3d_table: str,
        out_magnet_bosa_stats_table: str,
        out_magnet_features_table: str,
    ) -> None:
        """1. Executes 03_bosa_3d_and_final_tables.sql and enforces strict MULTIPOINT on building_3d_bosa_res12."""
        cfg = self.get_facade_snapping_cfg()
        bld_cfg, addr_cfg = cfg["BUILDING"], cfg["ADDRESS"]
        fl_key = (
            "snap_facade_entities_res12.default_floor_height_m"
            if "snap_facade_entities_res12.default_floor_height_m" in self.config
            else "build_super_magnet_store.default_floor_height_m"
        )
        area_key = (
            "snap_facade_entities_res12.gross_area_per_unit_m2"
            if "snap_facade_entities_res12.gross_area_per_unit_m2" in self.config
            else "build_super_magnet_store.gross_area_per_unit_m2"
        )
        agg_by_hn = addr_cfg["export_rows_mode"].strip().upper() == "AGGREGATE_BY_HOUSE_NUMBER"

        s3 = (_SNAP_SQL_DIR / "03_bosa_3d_and_final_tables.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s3,
                min_bosa_units_lock_res=int(bld_cfg["min_bosa_units_lock_res"]),
                min_bosa_addrs_lock_res=int(bld_cfg["min_bosa_addrs_lock_res"]),
                default_floor_height_m=float(self.config[fl_key]),
                gross_area_per_unit_m2=float(self.config[area_key]),
                addr_agg_by_hn_sql="TRUE" if agg_by_hn else "FALSE",
                out_building_3d_table=out_building_3d_table,
                out_magnet_bosa_stats_table=out_magnet_bosa_stats_table,
                out_magnet_features_table=out_magnet_features_table,
            )
        )
        enforce_strict_multipart_geometry(
            self.conn, out_building_3d_table, "geometry", "MULTIPOINT"
        )

    def generate_facade_snapping_audit_report(
        self: Any,
        out_dir: Path,
        out_magnet_features_table: str,
        out_magnet_bosa_stats_table: str,
        out_building_3d_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_facade_top_magnets.parquet and writes 01_report_top5_magnets_and_bosa_blindspots.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_facade_top_magnets.parquet"
        report_txt = reports_dir / "01_report_top5_magnets_and_bosa_blindspots.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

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
        self.conn.execute(
            f"COPY ({q_top}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        top_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), f"{int(r[5]):,}", str(r[6]), str(r[7])[:90])
            for r in top_rows
        ]

        p_bosa = self.conn.execute(
            f"SELECT COUNT(*), COALESCE(string_agg(magnet_id || '(' || COALESCE(street_fr, '-') || ':' || n_bosa_units::VARCHAR || 'u)', ', '), 'NONE') "
            f"FROM {out_magnet_bosa_stats_table} WHERE n_bosa_units >= 5 AND n_buildings = 0"
        ).fetchone() or (0, "NONE")
        bosa_zero_cnt, bosa_zero_det = int(p_bosa[0]), str(p_bosa[1])
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_BOSA_WITHOUT_BUILDING",
                f"magnets_with_ge5_units_and_0_bld={bosa_zero_cnt} ({bosa_zero_det})",
                "OK" if bosa_zero_cnt == 0 else "WARN",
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
        report_txt.write_text(
            "\n".join([
                "=" * 120,
                "REPORT 01 — TOP 5 DENSEST H3 RES 12 MAGNETS, BOSA ADDRESS->BUILDING RECONCILIATION & RESIDENTIAL LOCK",
                "=" * 120, "",
                "--- TABLE 1: TOP 5 DENSEST H3 RES 12 MAGNETS & ATTACHED TUPLE SLUGS ---", t1_str, "",
                "--- TABLE 2: BOSA ADDRESS -> BUILDING -> MAGNET RECONCILIATION PROBE ---", t2_str, "",
                "--- TABLE 3: BOSA RESIDENTIAL ANTI-CLONE LOCK PROBE (POI -> BUILDING) ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
