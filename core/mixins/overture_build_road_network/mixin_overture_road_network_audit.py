# core/mixins/overture_build_road_network/mixin_overture_road_network_audit.py

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_stats import format_ascii_table

_STAGE_ID = "overture_build_road_network"
_QGIS_WKB_CONTRACTS = frozenset({"ov_road_topology_res12", "ov_road_magnets_res12"})


class OvertureRoadNetworkAuditMixin:
    """
    [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50] & [TOOL-AUDIT-00]
    OVERTURE Stage 48 CSV loader, zero-row typed table materializer, SHA-256 road_network_manifest.json writer
    and Parquet-First + ASCII audit reporter.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str

    def load_road_network_cfgs(self: Any) -> Dict[str, Any]:
        """[REG-DL-03] [REG-SUPER-01] [GLOBAL-ARC-25] Loads the 4 Stage 48 CSVs and registers lexical macros."""
        sq = "'"
        rm_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.road_magnets_cfg_csv", "tmp_cfg_road_magnets")
        spd_vals: List[str] = []
        axis_cls: List[str] = []
        for rc_key, r_row in rm_cfg.items():
            if r_row["enabled"].strip().lower() == "true" and r_row["highway_entry_rule_enum"].strip() == "AXIS_SAMPLE_RES11":
                axis_cls.append(rc_key.strip().lower().replace(sq, sq * 2))
            raw_pipe = str(r_row["country_default_speeds_pipe"]).strip()
            if not raw_pipe or raw_pipe.upper() == "NONE":
                continue
            for tok in raw_pipe.split("|"):
                parts = tok.strip().split(":")
                if len(parts) != 2 or len(parts[0].strip()) != 2 or not parts[1].strip().isdigit() or int(parts[1].strip()) <= 0:
                    raise ValueError(
                        f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid country_default_speeds_pipe '{tok}' for '{rc_key}'."
                    )
                spd_vals.append(f"('{rc_key.strip().lower()}', '{parts[0].strip().upper()}', {int(parts[1].strip())}::SMALLINT)")
        spd_sql = (
            f"SELECT * FROM (VALUES {', '.join(spd_vals)}) AS t(road_class, country_iso2, speed_kmh)"
            if spd_vals
            else "SELECT ''::VARCHAR AS road_class, ''::VARCHAR AS country_iso2, 0::SMALLINT AS speed_kmh WHERE 1=0"
        )
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds AS {spd_sql}")

        daas_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.daas_variables_cfg_csv", "tmp_cfg_daas_variables_48")
        cobble_vals = [v.strip().replace(sq, sq * 2) for v in daas_cfg["cobblestone_ratio"]["param_1"].split("|") if v.strip()]
        if not cobble_vals:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty cobblestone_ratio param_1 in daas_variables_cfg.csv.")

        flt_cfg = {
            r["schema_key"].strip(): r
            for r in self.load_cfg_csv_to_temp_table(
                f"{_STAGE_ID}.filter_entity_store_cfg_csv", "tmp_cfg_filter_entity_store_48"
            ).values()
        }
        excl_sub_in = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["exclude_dim2_pipe"])
        self.register_street_lexical_macro(self.conn, self.config, _STAGE_ID)
        return {
            "flt_cfg": flt_cfg,
            "axis_in": ", ".join(f"'{v}'" for v in axis_cls) if axis_cls else "'__NONE__'",
            "cobble_in": ", ".join(f"'{v}'" for v in cobble_vals),
            "exclude_road_subclasses_in": excl_sub_in,
        }

    def materialize_zero_row_outputs(self: Any, out_tables: Dict[str, str]) -> None:
        """[REG-DL-03] [GLOBAL-ARC-36] Materializes all 4 SSOT-typed 0-row tables when source roads are empty."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        for cid, tbl_name in out_tables.items():
            self.create_empty_contract_relation(tbl_name, validator.get_contract(cid), is_view=False)

    @staticmethod
    def write_road_network_manifest_atomic(
        derived_dir: Path, release: str, dataset: str, files_meta: List[Tuple[str, Path, int]]
    ) -> Path:
        """[REG-DL-03] Computes SHA-256 digests via hashlib.file_digest and atomically writes road_network_manifest.json."""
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
        payload = {
            "manifest_schema": "overture_road_network_v1",
            "release": release,
            "dataset": dataset,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "artifacts": entries,
        }
        manifest_path = derived_dir / "road_network_manifest.json"
        tmp_path = derived_dir / ".road_network_manifest.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path

    def generate_road_network_audit_report(
        self: Any, out_dir: Path, derived_dir: Path, out_tables: Dict[str, str]
    ) -> Tuple[Path, Path]:
        """[REG-DL-03] [TOOL-AUDIT-00] Emits audit_overture_road_network.parquet and ASCII Stage 48 report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_overture_road_network.parquet"
        report_txt = reports_dir / "01_report_overture_road_network.txt"

        union_parts: List[str] = []
        for cid, tbl_name in out_tables.items():
            wkb_cls = "QGIS_WKB_REQUIRED" if cid in _QGIS_WKB_CONTRACTS else "SCALAR_WKB_FORBIDDEN"
            cols = self.get_relation_columns(tbl_name)
            has_geom = "geometry" in cols
            null_g_expr = "COUNT(*) FILTER (WHERE geometry IS NULL)::BIGINT" if has_geom else "0::BIGINT"
            union_parts.append(
                f"SELECT '{cid}'::VARCHAR AS contract_id, '{wkb_cls}'::VARCHAR AS wkb_class, "
                f"{len(cols)}::INTEGER AS col_count, COUNT(*)::BIGINT AS row_count, "
                f"{str(has_geom).upper()}::BOOLEAN AS has_geometry_col, {null_g_expr} AS null_geom_count FROM {tbl_name}"
            )
        audit_rows = self.export_audit_parquet(" UNION ALL ".join(union_parts) + " ORDER BY contract_id ASC", audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(int(r[2])), f"{int(r[3]):,}", "YES" if bool(r[4]) else "NO", f"{int(r[5]):,}")
            for r in audit_rows
        ]
        wkb_nulls = sum(int(r[5]) for r in audit_rows if str(r[1]) == "QGIS_WKB_REQUIRED")
        scalar_geoms = sum(1 for r in audit_rows if str(r[1]) == "SCALAR_WKB_FORBIDDEN" and bool(r[4]))
        man_p = derived_dir / "road_network_manifest.json"
        man_doc = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
        man_cnt = len(man_doc["artifacts"]) if isinstance(man_doc, dict) and "artifacts" in man_doc else 0

        t2_rows: List[Tuple[str, ...]] = [
            ("PROBE_QGIS_WKB_DOUBLE_GUARD", f"qgis_wkb_nulls={wkb_nulls} | scalar_geom_leaks={scalar_geoms}", "OK" if (wkb_nulls == 0 and scalar_geoms == 0) else "FAIL"),
            ("PROBE_ROAD_NETWORK_MANIFEST", f"manifest={man_p.name} | artifacts={man_cnt}/4", "OK" if man_cnt == 4 else "WARN"),
        ]
        t1_s = format_ascii_table(("Contract_ID", "WKB_Class", "Cols", "Row_Count", "Has_Geom", "Null_Geoms"), t1_rows or [("-",) * 6])
        t2_s = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text("\n".join([
            "=" * 115,
            "REPORT 01 — OVERTURE STAGE 48 ROAD NETWORK, 1:1 MAGNETS, 0D DIVISIONS & HIGHWAY TARGETS (WKB QGIS)",
            "=" * 115, "",
            "--- TABLE 1: 4 ROAD NETWORK CONTRACTS VOLUMES & WKB DOUBLE-GUARD ---", t1_s, "",
            "--- TABLE 2: STAGE 48 ROAD NETWORK BLINDSPOT PROBES ---", t2_s, "",
        ]), encoding="utf-8")
        return audit_pq, report_txt
