# core/mixins/overture_build_habitable_origins/mixin_overture_origins_audit.py

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_stats import format_ascii_table

_STAGE_ID = "overture_build_habitable_origins"
_HABITABLE_7 = frozenset({"primary", "secondary", "tertiary", "residential", "living_street", "pedestrian", "unclassified"})


class OvertureOriginsAuditMixin:
    """
    [REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-25], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45],
    [GLOBAL-ARC-50] & [TOOL-AUDIT-00]
    Overture-only Stage 58 CSV loader, zero-row typed table materializer, SHA-256 origins_manifest.json writer
    and Parquet-First + ASCII audit reporter.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str

    def load_habitable_origins_cfgs(self: Any) -> None:
        """[REG-DL-03] [REG-VAL-08] [GLOBAL-ARC-25] Loads road_magnets_cfg.csv and verifies habitable classes."""
        rm_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.road_magnets_cfg_csv", "tmp_cfg_road_magnets_30")
        hab_classes = [
            r for r in rm_cfg.values()
            if r["enabled"].strip().lower() == "true" and r["is_habitable_magnet"].strip().lower() == "true"
        ]
        if not hab_classes:
            raise ValueError(
                "[REG-DL-03] [GLOBAL-ARC-25] No enabled habitable road classes in road_magnets_cfg.csv."
            )

    def materialize_zero_row_outputs(self: Any, out_tables: Dict[str, str]) -> None:
        """[REG-DL-03] [GLOBAL-ARC-36] Materializes both SSOT-typed 0-row origin tables when inputs are empty."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        for cid, tbl_name in out_tables.items():
            self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
            self.create_empty_contract_relation(tbl_name, validator.get_contract(cid), is_view=False)

    def write_origins_manifest_atomic(
        self: Any, derived_dir: Path, release: str, dataset: str, files_meta: List[Tuple[str, Path, int]]
    ) -> Path:
        """[REG-DL-03] Computes SHA-256 digests (2 Parquets + road_magnets_cfg.csv) and atomically writes origins_manifest.json."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        entries: Dict[str, Dict[str, Any]] = {}
        for key, fpath, row_count in files_meta:
            sha256, size_bytes = "", 0
            if fpath.is_file():
                with fpath.open("rb") as fh:
                    sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
                size_bytes = fpath.stat().st_size
            entries[key] = {
                "filename": fpath.name,
                "row_count": int(row_count),
                "size_bytes": int(size_bytes),
                "sha256": sha256,
            }
        csv_p = Path(str(self.config[f"{_STAGE_ID}.road_magnets_cfg_csv"]).strip())
        if not csv_p.is_file():
            csv_p = Path("config/csv") / csv_p.name
        with csv_p.open("rb") as cfh:
            rm_sha256 = hashlib.file_digest(cfh, "sha256").hexdigest()

        payload = {
            "manifest_schema": "overture_origins_v1",
            "release": release,
            "dataset": dataset,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "road_magnets_cfg_sha256": rm_sha256,
            "artifacts": entries,
        }
        manifest_path, tmp_path = derived_dir / "origins_manifest.json", derived_dir / ".origins_manifest.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path

    def generate_habitable_origins_audit_report(
        self: Any, out_dir: Path, derived_dir: Path, out_tables: Dict[str, str]
    ) -> Tuple[Path, Path]:
        """[REG-DL-03] [TOOL-AUDIT-00] Emits audit_overture_habitable_origins.parquet and ASCII Stage 58 report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_overture_habitable_origins.parquet"
        report_txt = reports_dir / "01_report_overture_habitable_origins.txt"

        union_parts: List[str] = []
        for cid, tbl_name in out_tables.items():
            cols = self.get_relation_columns(tbl_name)
            has_geom = "geometry" in cols
            null_g_expr = "COUNT(*) FILTER (WHERE geometry IS NULL)::BIGINT" if has_geom else "0::BIGINT"
            union_parts.append(
                f"SELECT '{cid}'::VARCHAR AS contract_id, 'SCALAR_WKB_FORBIDDEN'::VARCHAR AS wkb_class, "
                f"{len(cols)}::INTEGER AS col_count, COUNT(*)::BIGINT AS row_count, "
                f"{str(has_geom).upper()}::BOOLEAN AS has_geometry_col, {null_g_expr} AS null_geom_count FROM {tbl_name}"
            )
        audit_rows = self.export_audit_parquet(" UNION ALL ".join(union_parts) + " ORDER BY contract_id ASC", audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(int(r[2])), f"{int(r[3]):,}", "YES" if bool(r[4]) else "NO", f"{int(r[5]):,}")
            for r in audit_rows
        ]

        t_orig = out_tables["ov_origins_res11"]
        orig_classes = {str(r[0]).lower() for r in self.conn.execute(f"SELECT DISTINCT road_class FROM {t_orig}").fetchall()}
        bad_classes = sorted(orig_classes - _HABITABLE_7)
        null_h3_cnt = int((self.conn.execute(
            f"SELECT COUNT(*) FROM {t_orig} WHERE h3_res10 IS NULL OR h3_res10 = 0 OR h3_res7 IS NULL OR h3_res7 = 0 OR h3_res6 IS NULL OR h3_res6 = 0"
        ).fetchone() or (0,))[0])
        scalar_geoms = sum(1 for r in audit_rows if bool(r[4]))
        man_p = derived_dir / "origins_manifest.json"
        man_doc = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
        man_cnt = len(man_doc["artifacts"]) if isinstance(man_doc, dict) and "artifacts" in man_doc else 0

        t2_rows: List[Tuple[str, ...]] = [
            ("PROBE_HABITABLE_7_CLASS_MASK", f"classes={len(orig_classes)} | non_habitable={len(bad_classes)} | null_h3_proj={null_h3_cnt}", "OK" if (not bad_classes and null_h3_cnt == 0) else "FAIL"),
            ("PROBE_QGIS_WKB_DOUBLE_GUARD", f"scalar_geom_leaks={scalar_geoms}", "OK" if scalar_geoms == 0 else "FAIL"),
            ("PROBE_ORIGINS_MANIFEST", f"manifest={man_p.name} | artifacts={man_cnt}/2", "OK" if man_cnt == 2 else "WARN"),
        ]
        t1_s = format_ascii_table(("Contract_ID", "WKB_Class", "Cols", "Row_Count", "Has_Geom", "Null_Geoms"), t1_rows or [("-",) * 6])
        t2_s = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text("\n".join([
            "=" * 115,
            "REPORT 01 — OVERTURE STAGE 58 HABITABLE ORIGINS (7 CLASSES + H3 RES 10..6) & RES 12->11 OFFSET MAP",
            "=" * 115, "",
            "--- TABLE 1: 2 HABITABLE ORIGINS CONTRACTS VOLUMES & WKB DOUBLE-GUARD ---", t1_s, "",
            "--- TABLE 2: STAGE 58 HABITABLE ORIGINS BLINDSPOT PROBES ---", t2_s, "",
        ]), encoding="utf-8")
        return audit_pq, report_txt
