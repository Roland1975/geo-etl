# core/mixins/overture_build_routing_targets/mixin_overture_targets_audit.py

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_stats import format_ascii_table

_STAGE_ID = "overture_build_routing_targets"
_OPT_WKB_CONTRACTS = frozenset({"ov_targets_2d_single_street", "ov_targets_2d_multi_street"})
_HABITABLE_7 = frozenset({"primary", "secondary", "tertiary", "residential", "living_street", "pedestrian", "unclassified"})
_FORBIDDEN_NMS_STRATA = frozenset({"nms_n1_transit_hub_surface", "nms_n3_urban_core_hub"})


class OvertureTargetsAuditMixin:
    """
    [REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-25], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45],
    [GLOBAL-ARC-50] & [TOOL-AUDIT-00]
    Overture-only Stage 60 CSV loader (0 GTFS), zero-row typed table materializer, SHA-256 routing_manifest.json writer
    and Parquet-First + ASCII audit reporter.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str

    def load_overture_routing_cfgs(self: Any) -> Dict[str, Any]:
        """[REG-DL-03] [REG-VAL-08] [GLOBAL-ARC-25] Loads all 6 Overture routing CSVs and compiles SQL parameters."""
        self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.road_magnets_cfg_csv", "tmp_cfg_road_magnets_30")
        self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples")
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_cfg_routing_tuples_1d AS SELECT * FROM tmp_cfg_routing_tuples")
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_cfg_routing_tuples_25 AS SELECT * FROM tmp_cfg_routing_tuples")
        self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene")
        pyramid_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.pyramid_strata_nms_cfg_csv", "tmp_cfg_pyramid_strata_25")
        self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.brands_affluence_cfg_csv", "tmp_cfg_brands_affluence_25")
        flt_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.filter_entity_store_cfg_csv", "tmp_cfg_filter_entity_store_60")

        ov_strata = [
            r for r in pyramid_cfg.values()
            if r["enabled"].strip().lower() == "true"
            and r["input_quota_groups_pipe"].strip() != "*"
            and r["pole_stratum_slug"].strip() != "nms_n1_transit_hub_surface"
        ]
        if not ov_strata:
            raise ValueError("[REG-VAL-08] [GLOBAL-ARC-25] No enabled pure Overture strata in pyramid_strata_nms_cfg.csv.")
        ring_k = max(int(r["ring_k"].strip()) for r in ov_strata)
        nms_k = max(int(r["nms_k"].strip()) for r in ov_strata)
        if ring_k <= 0 or nms_k <= 0:
            raise ValueError(f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid ring_k={ring_k} or nms_k={nms_k} in pyramid_strata_nms_cfg.csv.")

        n_row = self.conn.execute(
            "SELECT CAST(TRIM(affluence_score) AS DOUBLE) FROM tmp_cfg_brands_affluence_25 WHERE TRIM(brand_pattern) = '*' LIMIT 1"
        ).fetchone()
        if not n_row or n_row[0] is None:
            raise ValueError("[REG-DL-03] [GLOBAL-ARC-25] Missing '*' neutral row in brands_affluence_cfg.csv.")

        return {
            "flt_cfg": flt_cfg,
            "ring_k": ring_k,
            "nms_k": nms_k,
            "score_neutral": float(n_row[0]),
            "enable_hygiene_sql": "TRUE" if bool(self.config[f"{_STAGE_ID}.enable_sovereign_hygiene_filter"]) else "FALSE",
            "onramp_junction_max_dist_m": float(self.config[f"{_STAGE_ID}.onramp_junction_max_dist_m"]),
            "facade_max_dist_m": float(self.config[f"{_STAGE_ID}.facade_max_dist_m"]),
            "courtyard_fallback_max_dist_m": float(self.config[f"{_STAGE_ID}.courtyard_fallback_max_dist_m"]),
            "bosa_door_max_dist_m": float(self.config[f"{_STAGE_ID}.bosa_door_max_dist_m"]),
            "path_crossing_max_dist_m": float(self.config[f"{_STAGE_ID}.path_crossing_max_dist_m"]),
        }

    def materialize_zero_row_outputs(self: Any, out_tables: Dict[str, str]) -> None:
        """[REG-DL-03] [GLOBAL-ARC-36] Materializes all 8 SSOT-typed 0-row tables when habitable origins are empty."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        for cid, tbl_name in out_tables.items():
            self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
            self.create_empty_contract_relation(tbl_name, validator.get_contract(cid), is_view=False)

    def write_routing_manifest_atomic(
        self: Any, derived_dir: Path, release: str, dataset: str, files_meta: List[Tuple[str, Path, int]]
    ) -> Path:
        """[REG-DL-03] Computes SHA-256 digests (8 Parquets + 2 SSOT CSVs) and atomically writes routing_manifest.json."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        entries: Dict[str, Dict[str, Any]] = {}
        for key, fpath, row_count in files_meta:
            sha256, size_bytes = "", 0
            if fpath.is_file():
                with fpath.open("rb") as fh:
                    sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
                size_bytes = fpath.stat().st_size
            entries[key] = {"filename": fpath.name, "row_count": int(row_count), "size_bytes": int(size_bytes), "sha256": sha256}

        csv_digests: Dict[str, str] = {}
        for cfg_key, out_field in (
            (f"{_STAGE_ID}.road_magnets_cfg_csv", "road_magnets_cfg_sha256"),
            (f"{_STAGE_ID}.brands_affluence_cfg_csv", "brands_affluence_cfg_sha256"),
        ):
            csv_p = Path(str(self.config[cfg_key]).strip())
            if not csv_p.is_file():
                csv_p = Path("config/csv") / csv_p.name
            with csv_p.open("rb") as cfh:
                csv_digests[out_field] = hashlib.file_digest(cfh, "sha256").hexdigest()

        payload = {
            "manifest_schema": "overture_routing_v1",
            "release": release,
            "dataset": dataset,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "road_magnets_cfg_sha256": csv_digests["road_magnets_cfg_sha256"],
            "brands_affluence_cfg_sha256": csv_digests["brands_affluence_cfg_sha256"],
            "artifacts": entries,
        }
        manifest_path, tmp_path = derived_dir / "routing_manifest.json", derived_dir / ".routing_manifest.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path

    def generate_routing_targets_audit_report(
        self: Any, out_dir: Path, derived_dir: Path, out_tables: Dict[str, str]
    ) -> Tuple[Path, Path]:
        """[REG-DL-03] [TOOL-AUDIT-00] Emits audit_overture_routing_targets.parquet and ASCII Stage 60 report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_overture_routing_targets.parquet"
        report_txt = reports_dir / "01_report_overture_routing_targets.txt"

        union_parts: List[str] = []
        for cid, tbl_name in out_tables.items():
            wkb_cls = "OPT_WKB" if cid in _OPT_WKB_CONTRACTS else "SCALAR_WKB_FORBIDDEN"
            cols = self.get_relation_columns(tbl_name)
            has_geom = "geometry" in cols
            null_g_expr = "COUNT(*) FILTER (WHERE geometry IS NULL)::BIGINT" if has_geom else "0::BIGINT"
            union_parts.append(
                f"SELECT '{cid}'::VARCHAR AS contract_id, '{wkb_cls}'::VARCHAR AS wkb_class, {len(cols)}::INTEGER AS col_count, "
                f"COUNT(*)::BIGINT AS row_count, {str(has_geom).upper()}::BOOLEAN AS has_geometry_col, {null_g_expr} AS null_geom_count FROM {tbl_name}"
            )
        audit_rows = self.export_audit_parquet(" UNION ALL ".join(union_parts) + " ORDER BY contract_id ASC", audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(int(r[2])), f"{int(r[3]):,}", "YES" if bool(r[4]) else "NO", f"{int(r[5]):,}")
            for r in audit_rows
        ]

        t_orig, t_0d = out_tables["ov_origins_res11"], out_tables["targets_0d_overture_res11"]
        t_nms, t_n3 = out_tables["ov_elected_nms_poles_res11"], out_tables["overture_n3_cell_masses_res9"]
        orig_classes = {str(r[0]).lower() for r in self.conn.execute(f"SELECT DISTINCT road_class FROM {t_orig}").fetchall()}
        bad_classes = sorted(orig_classes - _HABITABLE_7)
        null_h3_cnt = int((self.conn.execute(
            f"SELECT COUNT(*) FROM {t_orig} WHERE h3_res10 IS NULL OR h3_res10 = 0 OR h3_res7 IS NULL OR h3_res7 = 0 OR h3_res6 IS NULL OR h3_res6 = 0"
        ).fetchone() or (0,))[0])
        tr_0d_cnt = int((self.conn.execute(
            f"SELECT COUNT(*) FROM {t_0d} WHERE entity_role IN ('TRANSIT_STOP', 'NMS_POLE')"
        ).fetchone() or (0,))[0])
        nms_strata = {str(r[0]) for r in self.conn.execute(f"SELECT DISTINCT pole_stratum_slug FROM {t_nms}").fetchall()}
        bad_nms = sorted(nms_strata & _FORBIDDEN_NMS_STRATA)
        n3_row = self.conn.execute(f"SELECT COUNT(*), COALESCE(SUM(entity_cnt), 0) FROM {t_n3}").fetchone() or (0, 0)
        wkb_nulls = sum(int(r[5]) for r in audit_rows if str(r[1]) == "OPT_WKB")
        scalar_geoms = sum(1 for r in audit_rows if str(r[1]) == "SCALAR_WKB_FORBIDDEN" and bool(r[4]))
        man_p = derived_dir / "routing_manifest.json"
        man_doc = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
        man_cnt = len(man_doc["artifacts"]) if isinstance(man_doc, dict) and "artifacts" in man_doc else 0

        t2_rows: List[Tuple[str, ...]] = [
            ("PROBE_HABITABLE_7_CLASS_MASK", f"classes={len(orig_classes)} | non_habitable={len(bad_classes)} | null_h3_proj={null_h3_cnt}", "OK" if (not bad_classes and null_h3_cnt == 0) else "FAIL"),
            ("PROBE_ZERO_GTFS_PURITY", f"targets_0d_forbidden_roles={tr_0d_cnt} | forbidden_nms_strata={len(bad_nms)}", "OK" if (tr_0d_cnt == 0 and not bad_nms) else "FAIL"),
            ("PROBE_QGIS_WKB_DOUBLE_GUARD", f"opt_wkb_nulls={wkb_nulls} | scalar_geom_leaks={scalar_geoms}", "OK" if (wkb_nulls == 0 and scalar_geoms == 0) else "FAIL"),
            ("PROBE_NMS_4_OVERTURE_STRATA_AND_N3_MASSES", f"nms_strata_present={len(nms_strata)}/4 | n3_cells={int(n3_row[0]):,} | n3_entities={int(n3_row[1]):,}", "OK" if not bad_nms else "FAIL"),
            ("PROBE_ROUTING_MANIFEST", f"manifest={man_p.name} | artifacts={man_cnt}/8", "OK" if man_cnt == 8 else "WARN"),
        ]
        t1_s = format_ascii_table(("Contract_ID", "WKB_Class", "Cols", "Row_Count", "Has_Geom", "Null_Geoms"), t1_rows or [("-",) * 6])
        t2_s = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text("\n".join([
            "=" * 115,
            "REPORT 01 — OVERTURE STAGE 60 HABITABLE ORIGINS, 0D/1D/2D TARGETS (WKB QGIS), 4 NMS STRATA & N3 MASSES",
            "=" * 115, "",
            "--- TABLE 1: 8 ROUTING TARGETS CONTRACTS VOLUMES & WKB DOUBLE-GUARD ---", t1_s, "",
            "--- TABLE 2: STAGE 60 ROUTING TARGETS BLINDSPOT PROBES ---", t2_s, "",
        ]), encoding="utf-8")
        return audit_pq, report_txt
