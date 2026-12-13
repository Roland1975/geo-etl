# core/mixins/exp_build_rollups_and_gis/mixin_exp_rollups_audit.py

import csv
import gzip
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)

_REQUIRED_KV_KEYS = ("attribution", "license", "schema_version", "catalog_version")
_BANNED_CRS_TOKEN = "EPSG" + ":4326"


class ExpRollupsAuditMixin:
    """[REG-EXP-02] [GLOBAL-ARC-10] [GLOBAL-ARC-36] [GLOBAL-ARC-43] [TOOL-AUDIT-00] Fail-Fast GeoParquet 1.1/GPKG/CSV parity auditor & report generator."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _verify_geoparquet_and_gis_parity(
        self: Any,
        territory: str,
        res_tag: str,
        pq_path: Path,
        gp_path: Path,
        gpkg_path: Path,
        csv_gz_path: Path,
        catalog_version: str,
    ) -> Dict[str, Any]:
        """1. Enforces Fail-Fast [REG-EXP-02] schema, CRS84, GeoParquet 1.1.0, GPKG, CSV.gz parity and domain bounds."""
        pq_sch = pq.read_schema(pq_path.as_posix())
        pq_meta = {k.decode("utf-8", errors="replace"): v.decode("utf-8", errors="replace") for k, v in (pq_sch.metadata or {}).items()}
        if "geo" in pq_meta:
            raise ValueError(f"[REG-EXP-02] [GLOBAL-ARC-36] Forbidden GeoParquet 'geo' metadata on scalar rollup {pq_path.name}.")
        for field in pq_sch:
            ft = field.type
            if pa.types.is_unsigned_integer(ft) or pa.types.is_int8(ft) or pa.types.is_int16(ft):
                raise TypeError(f"[REG-EXP-02] Forbidden narrow/unsigned integer column '{field.name}' ({ft}) in {pq_path.name}.")
            if field.name.lower() in ("geometry", "geom", "bbox") or field.name.lower().startswith("wkb"):
                raise ValueError(f"[REG-EXP-02] Forbidden geometry/bbox column '{field.name}' in scalar rollup {pq_path.name}.")
            if any(pat.search(field.name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                raise ValueError(f"[REG-EXP-02] Forbidden internal column '{field.name}' in scalar rollup {pq_path.name}.")
        for rk in _REQUIRED_KV_KEYS:
            if rk not in pq_meta or not pq_meta[rk].strip():
                raise ValueError(f"[REG-EXP-02] Missing KV_METADATA key '{rk}' in {pq_path.name}.")
        if pq_meta["catalog_version"] != catalog_version:
            raise ValueError(f"[REG-EXP-02] catalog_version mismatch in {pq_path.name}: {pq_meta['catalog_version']!r} != {catalog_version!r}.")
        pq_rows = int(pq.read_metadata(pq_path.as_posix()).num_rows)

        gp_sch = pq.read_schema(gp_path.as_posix())
        gp_meta = {k.decode("utf-8", errors="replace"): v.decode("utf-8", errors="replace") for k, v in (gp_sch.metadata or {}).items()}
        if "geo" not in gp_meta:
            raise ValueError(f"[REG-EXP-02] [GLOBAL-ARC-10] Missing GeoParquet 'geo' metadata in {gp_path.name}.")
        raw_geo = gp_meta["geo"]
        if _BANNED_CRS_TOKEN in raw_geo.upper():
            raise ValueError(f"[REG-EXP-02] [GLOBAL-ARC-10] Banned legacy CRS token found in GeoParquet footer of {gp_path.name}.")
        geo_doc = json.loads(raw_geo)
        g_col = geo_doc.get("columns", {}).get("geometry", {})
        crs_id = (g_col.get("crs") or {}).get("id") or {}
        cov_bbox = (g_col.get("covering") or {}).get("bbox") or {}
        if (
            geo_doc.get("version") != "1.1.0"
            or geo_doc.get("primary_column") != "geometry"
            or crs_id != {"authority": "OGC", "code": "CRS84"}
            or not isinstance(g_col.get("bbox"), list)
            or len(g_col.get("bbox", [])) != 4
            or set(cov_bbox.keys()) != {"xmin", "ymin", "xmax", "ymax"}
        ):
            raise ValueError(f"[REG-EXP-02] [GLOBAL-ARC-10] Invalid GeoParquet 1.1.0 OGC:CRS84 covering metadata in {gp_path.name}.")
        for field in gp_sch:
            ft = field.type
            if pa.types.is_unsigned_integer(ft) or pa.types.is_int8(ft) or pa.types.is_int16(ft):
                raise TypeError(f"[REG-EXP-02] Forbidden narrow/unsigned integer column '{field.name}' ({ft}) in {gp_path.name}.")
            if field.name not in ("geometry", "bbox") and any(pat.search(field.name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                raise ValueError(f"[REG-EXP-02] Forbidden internal column '{field.name}' in GeoParquet {gp_path.name}.")
        for rk in _REQUIRED_KV_KEYS:
            if rk not in gp_meta or not gp_meta[rk].strip():
                raise ValueError(f"[REG-EXP-02] Missing KV_METADATA key '{rk}' in {gp_path.name}.")
        gp_rows = int(pq.read_metadata(gp_path.as_posix()).num_rows)
        if gp_rows != pq_rows:
            raise ValueError(f"[REG-EXP-02] Row parity mismatch Parquet({pq_rows}) != GeoParquet({gp_rows}) for {territory}/{res_tag}.")

        gp_esc = gp_path.as_posix().replace("'", "''")
        inv_row = self.conn.execute(
            f"SELECT COUNT(*) FILTER (WHERE geometry IS NULL OR NOT ST_IsValid(geometry)) FROM read_parquet('{gp_esc}')"
        ).fetchone()
        if inv_row and int(inv_row[0]) > 0:
            raise ValueError(f"[REG-EXP-02] [GLOBAL-ARC-10] Found {int(inv_row[0])} NULL or invalid geometries in {gp_path.name}.")

        gpkg_esc = gpkg_path.as_posix().replace("'", "''")
        meta_row = self.conn.execute(
            f"SELECT layers[1].geometry_fields[1].crs.auth_name, layers[1].geometry_fields[1].crs.auth_code FROM ST_Read_Meta('{gpkg_esc}')"
        ).fetchone()
        if not meta_row or str(meta_row[0]) != "OGC" or str(meta_row[1]) != "CRS84":
            raise ValueError(f"[REG-EXP-02] [GLOBAL-ARC-10] Invalid GPKG CRS {meta_row!r} (expected OGC:CRS84) in {gpkg_path.name}.")
        gpkg_cnt_row = self.conn.execute(f"SELECT COUNT(*) FROM ST_Read('{gpkg_esc}')").fetchone()
        gpkg_rows = int(gpkg_cnt_row[0]) if gpkg_cnt_row and gpkg_cnt_row[0] is not None else 0
        if gpkg_rows != pq_rows:
            raise ValueError(f"[REG-EXP-02] Row parity mismatch Parquet({pq_rows}) != GPKG({gpkg_rows}) for {territory}/{res_tag}.")

        with gzip.open(csv_gz_path, mode="rt", encoding="utf-8", newline="") as gz_f:
            reader = csv.reader(gz_f)
            header = next(reader, None)
            csv_rows = sum(1 for _ in reader)
        if header != list(pq_sch.names):
            raise ValueError(f"[REG-EXP-02] CSV.gz header mismatch for {territory}/{res_tag}: {header!r} != {list(pq_sch.names)!r}.")
        if csv_rows != pq_rows:
            raise ValueError(f"[REG-EXP-02] Row parity mismatch Parquet({pq_rows}) != CSV.gz({csv_rows}) for {territory}/{res_tag}.")

        border_cnt, partial_cnt = 0, 0
        if pq_rows > 0:
            pq_esc = pq_path.as_posix().replace("'", "''")
            b_row = self.conn.execute(
                f"SELECT MIN(cell_coverage_ratio)::DOUBLE, MAX(cell_coverage_ratio)::DOUBLE, "
                f"MIN(active_cells_res12_cnt)::BIGINT, MIN(xborder_local_share_pct)::DOUBLE, MAX(xborder_local_share_pct)::DOUBLE, "
                f"COUNT(*) FILTER (WHERE country_iso2_dominant = 'UNKNOWN')::BIGINT, "
                f"COUNT(*) FILTER (WHERE is_border_hex)::BIGINT, COUNT(*) FILTER (WHERE is_partial_border_hex)::BIGINT "
                f"FROM read_parquet('{pq_esc}')"
            ).fetchone()
            if b_row is None:
                raise RuntimeError(f"[REG-EXP-02] Empty bounds check on {pq_path.name}.")
            min_cov, max_cov, min_act, min_xb, max_xb, unk_cnt, b_cnt, p_cnt = (
                float(b_row[0]), float(b_row[1]), int(b_row[2]), float(b_row[3]), float(b_row[4]), int(b_row[5]), int(b_row[6]), int(b_row[7])
            )
            if min_cov <= 0.0 or max_cov > 1.0 + 1e-6 or min_act < 1 or min_xb < 0.0 or max_xb > 100.0 + 1e-4 or unk_cnt > 0:
                raise ValueError(
                    f"[REG-EXP-02] Rollup bounds violation on {territory}/{res_tag}: "
                    f"cov=[{min_cov:.4f},{max_cov:.4f}], min_active={min_act}, xb=[{min_xb:.2f},{max_xb:.2f}], unk={unk_cnt}."
                )
            border_cnt, partial_cnt = b_cnt, p_cnt

        return {
            "territory": territory, "res_tag": res_tag, "rows": pq_rows,
            "border_hexes": border_cnt, "partial_border_hexes": partial_cnt,
        }

    def assert_rollups_and_gis_invariants(
        self: Any,
        exported_records: Sequence[Mapping[str, Any]],
        catalog_version: str,
    ) -> Dict[str, Any]:
        """2. Runs Fail-Fast parity and bounds invariants across all exported (territory, resolution) bundles."""
        total_res9, total_res8, total_border, total_partial = 0, 0, 0, 0
        total_pq_mb, total_gp_mb, total_gpkg_mb, total_csv_mb = 0.0, 0.0, 0.0, 0.0
        for rec in exported_records:
            chk = self._verify_geoparquet_and_gis_parity(
                territory=str(rec["territory"]),
                res_tag=str(rec["res_tag"]),
                pq_path=Path(rec["parquet_path"]),
                gp_path=Path(rec["geoparquet_path"]),
                gpkg_path=Path(rec["gpkg_path"]),
                csv_gz_path=Path(rec["csv_gz_path"]),
                catalog_version=catalog_version,
            )
            if chk["res_tag"] == "res9":
                total_res9 += int(chk["rows"])
            else:
                total_res8 += int(chk["rows"])
            total_border += int(chk["border_hexes"])
            total_partial += int(chk["partial_border_hexes"])
            total_pq_mb += float(rec["parquet_size_mb"])
            total_gp_mb += float(rec["geoparquet_size_mb"])
            total_gpkg_mb += float(rec["gpkg_size_mb"])
            total_csv_mb += float(rec["csv_gz_size_mb"])

        return {
            "bundles_verified": len(exported_records),
            "files_exported": len(exported_records) * 4,
            "total_res9_rows": total_res9,
            "total_res8_rows": total_res8,
            "total_border_hexes": total_border,
            "total_partial_border_hexes": total_partial,
            "total_parquet_mb": round(total_pq_mb, 4),
            "total_geoparquet_mb": round(total_gp_mb, 4),
            "total_gpkg_mb": round(total_gpkg_mb, 4),
            "total_csv_gz_mb": round(total_csv_mb, 4),
            "total_size_mb": round(total_pq_mb + total_gp_mb + total_gpkg_mb + total_csv_mb, 4),
        }

    def generate_rollups_audit_report(
        self: Any,
        reports_dir: Path,
        rollup_stats: Mapping[str, Any],
        exported_records: Sequence[Mapping[str, Any]],
    ) -> List[Path]:
        """3. Persists Parquet-First audit_exp_rollups_and_gis.parquet and pure-ASCII 01_report_exp_rollups_and_gis.txt."""
        rep_dir = Path(reports_dir)
        rep_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = rep_dir / "audit_exp_rollups_and_gis.parquet"
        report_txt = rep_dir / "01_report_exp_rollups_and_gis.txt"

        metric_rows = [("ROLLUPS_SUMMARY", k, float(v), "OK") for k, v in rollup_stats.items()]
        table_rows: List[tuple[str, ...]] = []
        for rec in sorted(exported_records, key=lambda r: (str(r["territory"]), str(r["res_tag"]))):
            t_slug, r_tag, nrows = str(rec["territory"]), str(rec["res_tag"]), int(rec["rows"])
            pq_mb, gp_mb = float(rec["parquet_size_mb"]), float(rec["geoparquet_size_mb"])
            gpkg_mb, csv_mb = float(rec["gpkg_size_mb"]), float(rec["csv_gz_size_mb"])
            metric_rows.append((
                "TERRITORY_RES",
                f"{t_slug}:{r_tag}",
                float(nrows),
                f"pq={pq_mb:.2f}MB, gp={gp_mb:.2f}MB, gpkg={gpkg_mb:.2f}MB, csv={csv_mb:.2f}MB",
            ))
            table_rows.append((t_slug, r_tag, str(nrows), f"{pq_mb:.2f}", f"{gp_mb:.2f}", f"{gpkg_mb:.2f}", f"{csv_mb:.2f}"))

        self.conn.register(
            "v_exp_stage20_audit",
            pa.table({
                "section": [r[0] for r in metric_rows],
                "metric_key": [r[1] for r in metric_rows],
                "metric_value": [r[2] for r in metric_rows],
                "detail": [r[3] for r in metric_rows],
            }),
        )
        try:
            self.export_audit_parquet("SELECT * FROM v_exp_stage20_audit", audit_pq, fetch_rows=False)
        finally:
            self.conn.unregister("v_exp_stage20_audit")

        sum_tbl = format_ascii_table(("Metric", "Value"), [(k, str(v)) for k, v in rollup_stats.items()])
        det_tbl = format_ascii_table(
            ("Territory", "Res", "Rows", "Parquet_MB", "GeoParquet_MB", "GPKG_MB", "CSV_GZ_MB"),
            table_rows,
        )
        txt = (
            "=== EXPORTS STAGE 20: H3 RES9/RES8 ROLLUPS & GIS EXPORTS AUDIT ===\n\n"
            "[1] GLOBAL SUMMARY (4 FORMATS: PARQUET / GEOPARQUET 1.1.0 / GPKG / CSV.GZ)\n"
            f"{sum_tbl}\n\n"
            "[2] TERRITORY x RESOLUTION BREAKDOWN\n"
            f"{det_tbl}\n"
        )
        report_txt.write_text(txt, encoding="ascii", errors="replace")
        return [audit_pq, report_txt]
