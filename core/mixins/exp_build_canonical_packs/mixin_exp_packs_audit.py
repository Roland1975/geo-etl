# core/mixins/exp_build_canonical_packs/mixin_exp_packs_audit.py

import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS
from core.utils.dag.dag_stage_paths import get_stage_run_dir
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)

_ORPHAN_BATCH_SIZE = 50
_REQUIRED_KV_KEYS = ("attribution", "license", "schema_version", "catalog_version")


class ExpPacksAuditMixin:
    """[REG-EXP-01] [GLOBAL-ARC-25] [GLOBAL-ARC-36] [GLOBAL-ARC-43] [TOOL-AUDIT-00] Autonomous SPINE QA helpers, Fail-Fast invariants & audit reports."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _compile_gtfs_reach_sql_exprs(
        self: Any,
        wide_count_expr: str,
        gtfs_rows: Sequence[Mapping[str, Any]],
    ) -> Dict[str, str]:
        """1. Compiles deterministic DuckDB SQL expressions for GTFS reach and cross-border country counts from wide_feature_count_res12."""
        wide_cols = sorted(self.get_relation_columns(wide_count_expr))
        stop_cols = [c for c in wide_cols if c.startswith("stop_")]
        cols_by_op: Dict[str, List[str]] = {}
        for col in stop_cols:
            if "__" in col:
                cols_by_op.setdefault(col.split("__", 1)[0], []).append(col)

        surf_by_country: Dict[str, List[str]] = {}
        tc_by_country: Dict[str, List[str]] = {}
        op_10m_walk: List[List[str]] = []
        for row in gtfs_rows:
            if str(row["enabled"]).strip().lower() != "true":
                continue
            op_slug = "stop_" + re.sub(r"[^a-z0-9]+", "_", str(row["operator_name"]).strip().lower()).strip("_")
            country = str(row["country_iso2"]).strip().upper()
            op_cols = cols_by_op[op_slug] if op_slug in cols_by_op else []
            if not op_cols:
                continue
            walk_10m = [c for c in op_cols if c.endswith("_10m_pedestrian_count")]
            if walk_10m:
                op_10m_walk.append(walk_10m)
            if country and country != "*":
                surf = [c for c in op_cols if c.endswith(("_pedestrian_count", "_bicycle_count", "_local_count"))]
                tc = [c for c in op_cols if c.endswith(("_pedestrian_count", "_transit_count", "_local_count"))]
                if surf:
                    surf_by_country.setdefault(country, []).extend(surf)
                if tc:
                    tc_by_country.setdefault(country, []).extend(tc)

        surf_terms = [
            f"(CASE WHEN ({' OR '.join(f'COALESCE(w.{c}, 0) > 0' for c in sorted(set(cols)))}) THEN 1 ELSE 0 END)"
            for _, cols in sorted(surf_by_country.items())
        ]
        tc_terms = [
            f"(CASE WHEN ({' OR '.join(f'COALESCE(w.{c}, 0) > 0' for c in sorted(set(cols)))}) THEN 1 ELSE 0 END)"
            for _, cols in sorted(tc_by_country.items())
        ]
        op_walk_terms = [
            f"(CASE WHEN ({' OR '.join(f'COALESCE(w.{c}, 0) > 0' for c in sorted(set(cols)))}) THEN 1 ELSE 0 END)"
            for cols in op_10m_walk
        ]
        sum_suffix = lambda sfx: (
            " + ".join(f"COALESCE(w.{c}, 0)" for c in stop_cols if c.endswith(sfx)) or "0"
        )
        return {
            "gtfs_surf_expr": " + ".join(surf_terms) if surf_terms else "0",
            "gtfs_tc_expr": " + ".join(tc_terms) if tc_terms else "0",
            "gtfs_metro_10m_ped_expr": sum_suffix("__stop_metro_10m_pedestrian_count"),
            "gtfs_tram_10m_ped_expr": sum_suffix("__stop_tram_10m_pedestrian_count"),
            "gtfs_rail_15m_ped_expr": sum_suffix("__stop_rail_15m_pedestrian_count"),
            "gtfs_rail_30m_auto_expr": sum_suffix("__stop_rail_30m_auto_count"),
            "gtfs_bus_10m_ped_expr": sum_suffix("__stop_bus_10m_pedestrian_count"),
            "gtfs_distinct_ops_10m_walk_expr": " + ".join(op_walk_terms) if op_walk_terms else "0",
        }

    def _populate_orphan_bool_flags(
        self: Any,
        wide_bool_expr: str,
        wide_count_expr: str,
        magnet_index_expr: str,
    ) -> int:
        """2. Populates tmp_exp_pop_flags(h3_res12, ox, oy, has_t, has_p) in 50-col batches matching WideRes12BlindSpotsMixin."""
        bool_cols = self.get_relation_columns(wide_bool_expr)
        transit_cols = [c for c in bool_cols if c.startswith("is_") and c.endswith("_transit")]
        ped_cols = [c for c in bool_cols if c.startswith("is_") and c.endswith("_pedestrian")]
        init_t = "FALSE" if transit_cols else "TRUE"
        init_p = "FALSE" if ped_cols else "TRUE"
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_exp_pop_flags AS "
            f"SELECT c.h3_res12::BIGINT AS h3_res12, ST_XMin(m.geometry)::DOUBLE AS ox, ST_YMin(m.geometry)::DOUBLE AS oy, "
            f"{init_t}::BOOLEAN AS has_t, {init_p}::BOOLEAN AS has_p "
            f"FROM {wide_count_expr} c JOIN {magnet_index_expr} m ON c.h3_res12 = m.h3_res12 "
            f"WHERE (c.total_local_buildings_count > 0 OR c.total_local_bosa_units_count > 0) AND m.geometry IS NOT NULL"
        )
        pop_row = self.conn.execute("SELECT COUNT(*) FROM tmp_exp_pop_flags").fetchone()
        pop_cnt = int(pop_row[0]) if pop_row and pop_row[0] is not None else 0
        if pop_cnt > 0:
            for flag_col, cols_list in (("has_t", transit_cols), ("has_p", ped_cols)):
                for i in range(0, len(cols_list), _ORPHAN_BATCH_SIZE):
                    cond = " OR ".join(f"COALESCE({c}, FALSE)" for c in cols_list[i : i + _ORPHAN_BATCH_SIZE])
                    self.conn.execute(
                        f"UPDATE tmp_exp_pop_flags SET {flag_col} = TRUE "
                        f"WHERE NOT {flag_col} AND h3_res12 IN (SELECT h3_res12 FROM {wide_bool_expr} WHERE {cond})"
                    )
        return pop_cnt

    def assert_spine_and_packs_invariants(
        self: Any,
        wide_count_expr: str,
        magnet_index_expr: str,
        parent_iso_run_dir: Optional[Path],
        exported_records: Sequence[Mapping[str, Any]],
        catalog_version: str,
    ) -> Dict[str, Any]:
        """3. Enforces Fail-Fast [REG-EXP-01] cardinality, cross-border disjointness, QA parity, schema dtype & KV_METADATA checks."""
        r_sp = self.conn.execute(
            "SELECT COUNT(*)::BIGINT, "
            "COUNT(*) FILTER (WHERE is_xborder_local)::BIGINT, "
            "COUNT(*) FILTER (WHERE is_xborder_rail_hub)::BIGINT, "
            "COUNT(*) FILTER (WHERE is_xborder_local AND is_xborder_rail_hub)::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code = 'QA_ROUTING_ORPHAN_DUAL')::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code = 'QA_ROUTING_ORPHAN_TC')::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code = 'QA_ROUTING_ORPHAN_PED')::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code = 'QA_MISSING_ADMIN')::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code = 'ENCLAVE_BARRIER')::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code = 'OK')::BIGINT, "
            "COUNT(*) FILTER (WHERE qa_status_code LIKE 'QA_ROUTING_ORPHAN_%' AND country_iso2 = 'UNKNOWN')::BIGINT "
            "FROM tmp_exp_spine_qa"
        ).fetchone()
        if r_sp is None:
            raise RuntimeError("[REG-EXP-01] Empty aggregate from tmp_exp_spine_qa.")
        spine_cnt, xb_loc, xb_rail, xb_both, q_dual, q_tc, q_ped, q_miss, q_encl, q_ok, q_miss_orph = (int(v) for v in r_sp)
        wide_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {wide_count_expr}").fetchone() or (0,))[0])
        mag_row = self.conn.execute(
            f"SELECT COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE COALESCE(div_hash_id, 0) = 0)::BIGINT FROM {magnet_index_expr}"
        ).fetchone()
        mag_cnt, raw_div_zero = (int(mag_row[0]), int(mag_row[1])) if mag_row else (0, 0)

        if spine_cnt <= 0 or spine_cnt != wide_cnt or spine_cnt != mag_cnt:
            tagged_msg = f"[REG-EXP-01] Spine cardinality mismatch: spine={spine_cnt}, wide={wide_cnt}, magnet_index={mag_cnt}."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        if xb_both != 0:
            tagged_msg = f"[REG-EXP-01] Disjointness violation: {xb_both} cells have both is_xborder_local and is_xborder_rail_hub."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        if (q_miss + q_miss_orph) != raw_div_zero:
            tagged_msg = f"[REG-EXP-01] QA_MISSING_ADMIN parity mismatch: spine={q_miss}+{q_miss_orph} != super_magnet_index div_hash_id=0 ({raw_div_zero})."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        if parent_iso_run_dir is not None:
            bs_pq = get_stage_run_dir(
                self.config, Path(parent_iso_run_dir), "build_wide_feature_table_res12", dag_name="iso"
            ) / "reports" / "audit_wide_blind_spots.parquet"
            if bs_pq.is_file():
                bs_row = self.conn.execute(
                    f"SELECT metric_value FROM read_parquet('{bs_pq.as_posix()}') WHERE probe_id = 'PROBE_SPATIAL_ORPHANS'"
                ).fetchone()
                if bs_row is not None and bs_row[0] is not None:
                    expected_orph_sum = int(round(float(bs_row[0])))
                    actual_orph_sum = (2 * q_dual) + q_tc + q_ped
                    if actual_orph_sum != expected_orph_sum:
                        tagged_msg = (
                            f"[REG-EXP-01] PROBE_SPATIAL_ORPHANS parity mismatch vs parent ISO audit: "
                            f"2*dual({q_dual})+tc({q_tc})+ped({q_ped})={actual_orph_sum} != {expected_orph_sum}."
                        )
                        logger.error(tagged_msg)
                        raise ValueError(tagged_msg)

        for rec in exported_records:
            pq_path = Path(rec["path"])
            schema = pq.read_schema(pq_path.as_posix())
            meta = {k.decode("utf-8", errors="replace"): v.decode("utf-8", errors="replace") for k, v in (schema.metadata or {}).items()}
            if "geo" in meta:
                tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-36] Forbidden GeoParquet 'geo' metadata on scalar pack {pq_path.as_posix()}."
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            for field in schema:
                ft = field.type
                if pa.types.is_unsigned_integer(ft) or pa.types.is_int8(ft) or pa.types.is_int16(ft):
                    tagged_msg = f"[REG-EXP-01] Forbidden narrow/unsigned integer column '{field.name}' ({ft}) in {pq_path.name}."
                    logger.error(tagged_msg)
                    raise TypeError(tagged_msg)
                if field.name.lower() in ("geometry", "geom") or field.name.lower().startswith("wkb"):
                    tagged_msg = f"[REG-EXP-01] Forbidden geometry/WKB column '{field.name}' in scalar pack {pq_path.name}."
                    logger.error(tagged_msg)
                    raise ValueError(tagged_msg)
                if any(pat.search(field.name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                    tagged_msg = f"[REG-EXP-01] Forbidden internal column '{field.name}' exposed in {pq_path.name}."
                    logger.error(tagged_msg)
                    raise ValueError(tagged_msg)
            for rk in _REQUIRED_KV_KEYS:
                if rk not in meta or not meta[rk].strip():
                    tagged_msg = f"[REG-EXP-01] Missing required Parquet KV_METADATA key '{rk}' in {pq_path.name}."
                    logger.error(tagged_msg)
                    raise ValueError(tagged_msg)
            if meta["catalog_version"] != catalog_version:
                tagged_msg = f"[REG-EXP-01] catalog_version mismatch in {pq_path.name}: {meta['catalog_version']!r} != {catalog_version!r}."
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)

        return {
            "spine_cells": spine_cnt, "is_xborder_local": xb_loc, "is_xborder_rail_hub": xb_rail,
            "qa_orphan_dual": q_dual, "qa_orphan_tc": q_tc, "qa_orphan_ped": q_ped,
            "qa_missing_admin": q_miss, "qa_enclave_barrier": q_encl, "qa_ok": q_ok,
            "exported_files_cnt": len(exported_records),
            "total_size_mb": round(sum(float(r["size_mb"]) for r in exported_records), 4),
        }

    def generate_canonical_packs_audit_report(
        self: Any,
        reports_dir: Path,
        spine_stats: Mapping[str, Any],
        exported_records: Sequence[Mapping[str, Any]],
    ) -> List[Path]:
        """4. Persists Parquet-First audit_exp_canonical_packs.parquet and pure-ASCII 01_report_exp_canonical_packs.txt."""
        rep_dir = Path(reports_dir)
        rep_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = rep_dir / "audit_exp_canonical_packs.parquet"
        report_txt = rep_dir / "01_report_exp_canonical_packs.txt"

        metric_rows = [
            ("SPINE_QA", k, float(v), "OK")
            for k, v in spine_stats.items()
        ]
        terr_rows: Dict[str, List[Any]] = {}
        for rec in exported_records:
            t_slug = str(rec["territory"])
            if t_slug not in terr_rows:
                terr_rows[t_slug] = [0, 0, 0.0]
            if str(rec["pack_id"]) == "pack_spine_res12":
                terr_rows[t_slug][0] += int(rec["rows"])
            terr_rows[t_slug][1] += 1
            terr_rows[t_slug][2] += float(rec["size_mb"])
        for t_slug, vals in sorted(terr_rows.items()):
            metric_rows.append(("TERRITORY", f"{t_slug}:spine_rows", float(vals[0]), f"files={vals[1]}, size_mb={vals[2]:.2f}"))

        self.conn.register(
            "v_exp_stage10_audit",
            pa.table({
                "section": [r[0] for r in metric_rows],
                "metric_key": [r[1] for r in metric_rows],
                "metric_value": [r[2] for r in metric_rows],
                "detail": [r[3] for r in metric_rows],
            }),
        )
        try:
            self.export_audit_parquet("SELECT * FROM v_exp_stage10_audit", audit_pq, fetch_rows=False)
        finally:
            self.conn.unregister("v_exp_stage10_audit")

        spine_tbl = format_ascii_table(
            ("Metric", "Value"),
            [(k, str(v)) for k, v in spine_stats.items()],
        )
        terr_tbl = format_ascii_table(
            ("Territory", "Spine_Rows", "Files", "Size_MB"),
            [(t, str(v[0]), str(v[1]), f"{v[2]:.2f}") for t, v in sorted(terr_rows.items())],
        )
        txt = (
            "=== EXPORTS STAGE 10: CANONICAL PACKS & SPINE QA AUDIT ===\n\n"
            "[1] SPINE QA & CROSS-BORDER SUMMARY\n"
            f"{spine_tbl}\n\n"
            "[2] TERRITORY PARTITION BREAKDOWN\n"
            f"{terr_tbl}\n"
        )
        report_txt.write_text(txt, encoding="ascii", errors="replace")
        return [audit_pq, report_txt]
