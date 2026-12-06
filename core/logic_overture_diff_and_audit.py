# core/logic_overture_diff_and_audit.py

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config.settings import OVERTURE_SCHEMAS
from core.base_processor import BaseProcessor
from core.mixins.overture_diff_and_audit import OvertureSchemaDiffMixin, OvertureStatsDiffMixin
from core.utils.utils_execution import overture_swap_lock

logger = logging.getLogger(__name__)

_SEVERITY_RANK: Dict[str, int] = {"INFO": 0, "WARN": 1, "BREAKING": 2}
_CRITICAL_NON_NULLABLE_ATTRS = frozenset({"street", "taxonomy.primary", "class", "subtype"})


class OvertureDiffAndAuditLogic(OvertureSchemaDiffMixin, OvertureStatsDiffMixin, BaseProcessor):
    """[REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11] & [GLOBAL-ARC-52] Stage 20 schema/volume/stats diff & severity engine."""

    def __init__(self, conn: Any, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    @staticmethod
    def _evaluate_schema_severity(
        schema_key: str,
        tier: str,
        diff_mode: str,
        schema_diff: Dict[str, Any],
        vol_diff: Dict[str, Any],
        sem_diff: Dict[str, Any],
        thresholds: Dict[str, float],
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """[REG-DL-03] Evaluates per-schema severity (INFO/WARN/BREAKING) strictly from INI thresholds."""
        findings: List[Dict[str, Any]] = []
        is_active = tier == "ACTIVE_STAGE00"
        if schema_diff["error"]:
            sev = "BREAKING" if is_active else "WARN"
            findings.append({"severity": sev, "schema": schema_key, "category": "physical", "detail": str(schema_diff["error"])})
        elif not schema_diff["candidate_exists"]:
            sev = "BREAKING" if is_active else "INFO"
            findings.append({"severity": sev, "schema": schema_key, "category": "presence", "detail": "Candidate Parquet missing"})
        elif int(vol_diff["candidate_rows"]) == 0:
            sev = "BREAKING" if is_active else "INFO"
            findings.append({"severity": sev, "schema": schema_key, "category": "volume", "detail": "Candidate Parquet has 0 rows"})

        if diff_mode == "COMPARE" and schema_diff["baseline_exists"] and schema_diff["candidate_exists"] and not schema_diff["error"]:
            if is_active:
                base_rows = int(vol_diff["baseline_rows"])
                delta_pct = vol_diff["delta_rows_pct"]
                if base_rows >= int(thresholds["min_rows_for_drop_guard"]) and delta_pct is not None:
                    if float(delta_pct) <= -float(thresholds["breaking_row_drop_pct"]):
                        findings.append(
                            {"severity": "BREAKING", "schema": schema_key, "category": "volume_drop", "detail": f"Row drop {delta_pct:.2f}% <= -{thresholds['breaking_row_drop_pct']}%"}
                        )
                    elif float(delta_pct) <= -float(thresholds["warn_row_drop_pct"]):
                        findings.append(
                            {"severity": "WARN", "schema": schema_key, "category": "volume_drop", "detail": f"Row drop {delta_pct:.2f}% <= -{thresholds['warn_row_drop_pct']}%"}
                        )
                for attr, delta_pts in sem_diff["null_rate_deltas"].items():
                    if attr in _CRITICAL_NON_NULLABLE_ATTRS and float(delta_pts) >= float(thresholds["breaking_null_rate_delta_pct"]):
                        findings.append(
                            {"severity": "BREAKING", "schema": schema_key, "category": "null_rate", "detail": f"Critical attr '{attr}' null_rate +{delta_pts:.2f}pp"}
                        )
                    elif float(delta_pts) >= float(thresholds["warn_null_rate_delta_pct"]):
                        findings.append(
                            {"severity": "WARN", "schema": schema_key, "category": "null_rate", "detail": f"Attr '{attr}' null_rate +{delta_pts:.2f}pp"}
                        )
                if float(vol_diff["bbox_shrink_deg"]) > float(thresholds["warn_bbox_shrink_deg"]):
                    findings.append(
                        {"severity": "WARN", "schema": schema_key, "category": "bbox_shrink", "detail": f"BBOX shrink {vol_diff['bbox_shrink_deg']:.4f} deg > {thresholds['warn_bbox_shrink_deg']} deg"}
                    )
                for mod in sem_diff["disappeared_major_modalities"]:
                    findings.append(
                        {"severity": "WARN", "schema": schema_key, "category": "modality_drift", "detail": f"Major modality {mod['column']}='{mod['value']}' ({mod['baseline_share_pct']:.1f}%) disappeared"}
                    )
            if schema_diff["removed_columns"]:
                findings.append(
                    {"severity": "WARN", "schema": schema_key, "category": "schema_removed", "detail": f"Removed columns: {', '.join(schema_diff['removed_columns'][:5])}"}
                )
            if schema_diff["type_changed_columns"]:
                cols_changed = ", ".join(c["column"] for c in schema_diff["type_changed_columns"][:5])
                findings.append(
                    {"severity": "WARN", "schema": schema_key, "category": "schema_type", "detail": f"Type changed: {cols_changed}"}
                )
            if schema_diff["added_columns"]:
                findings.append(
                    {"severity": "INFO", "schema": schema_key, "category": "schema_added", "detail": f"Added columns: {', '.join(schema_diff['added_columns'][:5])}"}
                )

        max_sev = "INFO"
        for f in findings:
            if _SEVERITY_RANK[str(f["severity"])] > _SEVERITY_RANK[max_sev]:
                max_sev = str(f["severity"])
        return max_sev, findings

    def process_diff_and_audit(
        self,
        run_dir: Optional[Path] = None,
        out_dir: Optional[Path] = None,
        upstream_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[REG-DL-03] [GLOBAL-ARC-25] [GLOBAL-ARC-52] Executes Stage 20 diff & severity audit and persists artifacts atomically."""
        candidate_release = str(self.config["overture_fetch_raw.candidate_release"]).strip().strip('"').strip("'")
        candidate_dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip().strip('"').strip("'")
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        export_reports = bool(self.config["overture_diff_and_audit.export_ascii_reports"])
        thresholds: Dict[str, float] = {
            "warn_row_drop_pct": float(self.config["overture_diff_and_audit.warn_row_drop_pct"]),
            "breaking_row_drop_pct": float(self.config["overture_diff_and_audit.breaking_row_drop_pct"]),
            "min_rows_for_drop_guard": float(self.config["overture_diff_and_audit.min_rows_for_drop_guard"]),
            "warn_null_rate_delta_pct": float(self.config["overture_diff_and_audit.warn_null_rate_delta_pct"]),
            "breaking_null_rate_delta_pct": float(self.config["overture_diff_and_audit.breaking_null_rate_delta_pct"]),
            "warn_bbox_shrink_deg": float(self.config["overture_diff_and_audit.warn_bbox_shrink_deg"]),
        }

        csv_key = "global.ingest_overture_transit_cfg_csv" if "global.ingest_overture_transit_cfg_csv" in self.config else "ingest_overture_transit.ingest_overture_transit_cfg_csv"
        cfg_rows = self.load_cfg_csv_to_temp_table(csv_key, "tmp_cfg_ov_diff_schemas")
        active_schemas = [
            str(r["schema_key"]).strip()
            for r in cfg_rows.values()
            if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW"
            and str(r["enabled"]).strip().lower() == "true"
        ]
        active_set = set(active_schemas)
        passive_schemas = [s for s in OVERTURE_SCHEMAS if not s.startswith("transit_") and s not in active_set]

        target_dir = base_dir / candidate_release / candidate_dataset
        baseline_release, diff_mode = self.resolve_baseline_release(self.config, candidate_release, candidate_dataset)
        base_ds_dir = (base_dir / baseline_release / candidate_dataset) if baseline_release is not None else None

        cand_manifest = self.load_dataset_manifest_safe(target_dir)
        all_findings: List[Dict[str, Any]] = []
        overall_severity = "INFO"

        if "contract_compatible" in cand_manifest and cand_manifest["contract_compatible"] is False:
            all_findings.append(
                {"severity": "BREAKING", "schema": "_manifest", "category": "contract", "detail": "Stage 10 contract_compatible=False"}
            )
            overall_severity = "BREAKING"
        if "validation_findings" in cand_manifest and isinstance(cand_manifest["validation_findings"], list):
            for vf in cand_manifest["validation_findings"]:
                vsev = str(vf["severity"]) if isinstance(vf, dict) and "severity" in vf else "INFO"
                if vsev in ("WARN", "BREAKING"):
                    all_findings.append(
                        {
                            "severity": vsev,
                            "schema": str(vf["schema"]) if "schema" in vf else "_manifest",
                            "category": "stage10_validation",
                            "detail": str(vf["detail"]) if "detail" in vf else "Stage 10 finding",
                        }
                    )
                    if _SEVERITY_RANK[vsev] > _SEVERITY_RANK[overall_severity]:
                        overall_severity = vsev

        schemas_payload: Dict[str, Dict[str, Any]] = {}
        for tier, schema_list in (("ACTIVE_STAGE00", active_schemas), ("DATALAKE_PASSIVE", passive_schemas)):
            for schema_key in schema_list:
                fname = f"raw_{schema_key}_{candidate_dataset}.parquet"
                cand_path = target_dir / fname
                base_path = (base_ds_dir / fname) if base_ds_dir is not None else None
                s_diff = self.compare_parquet_schemas(base_path, cand_path, tier)
                v_diff = self.compute_volume_and_bbox_diff(self.conn, base_path, cand_path)
                cand_sem: Optional[Dict[str, Any]] = None
                base_sem: Optional[Dict[str, Any]] = None
                if tier == "ACTIVE_STAGE00" and not s_diff["error"]:
                    if s_diff["candidate_exists"] and int(v_diff["candidate_rows"]) > 0:
                        cand_sem = self.probe_semantic_stats_single(
                            self.conn, cand_path, schema_key, s_diff["candidate_flattened_cols"], int(v_diff["candidate_rows"])
                        )
                    if diff_mode == "COMPARE" and base_path is not None and s_diff["baseline_exists"] and int(v_diff["baseline_rows"]) > 0:
                        base_sem = self.probe_semantic_stats_single(
                            self.conn, base_path, schema_key, s_diff["baseline_flattened_cols"], int(v_diff["baseline_rows"])
                        )
                sem_diff = self.compare_semantic_stats(base_sem, cand_sem)
                s_sev, s_findings = self._evaluate_schema_severity(
                    schema_key, tier, diff_mode, s_diff, v_diff, sem_diff, thresholds
                )
                all_findings.extend(s_findings)
                if _SEVERITY_RANK[s_sev] > _SEVERITY_RANK[overall_severity]:
                    overall_severity = s_sev
                schemas_payload[schema_key] = {
                    "tier": tier,
                    "severity": s_sev,
                    "baseline_exists": s_diff["baseline_exists"],
                    "candidate_exists": s_diff["candidate_exists"],
                    "baseline_schema_hash": s_diff["baseline_schema_hash"],
                    "candidate_schema_hash": s_diff["candidate_schema_hash"],
                    "schema_changed": s_diff["schema_changed"],
                    "added_columns": s_diff["added_columns"],
                    "removed_columns": s_diff["removed_columns"],
                    "type_changed_columns": s_diff["type_changed_columns"],
                    **v_diff,
                    "semantic_diff": sem_diff,
                }

        promotion_eligible = overall_severity == "INFO"
        force_warn_allowed = overall_severity == "WARN"
        audited_at = datetime.now(timezone.utc).isoformat()
        diff_report: Dict[str, Any] = {
            "schema_version": "overture_v1",
            "candidate_release": candidate_release,
            "candidate_dataset": candidate_dataset,
            "baseline_release": baseline_release,
            "diff_mode": diff_mode,
            "diff_severity": overall_severity,
            "promotion_eligible": promotion_eligible,
            "force_warn_allowed": force_warn_allowed,
            "diff_audited_at_utc": audited_at,
            "upstream_dir": upstream_dir.as_posix() if upstream_dir is not None else "persistent_fallback",
            "thresholds": thresholds,
            "schemas": schemas_payload,
            "findings": all_findings,
        }
        manifest_update: Dict[str, Any] = {
            "diff_severity": overall_severity,
            "promotion_eligible": promotion_eligible,
            "force_warn_allowed": force_warn_allowed,
            "baseline_release": baseline_release,
            "diff_mode": diff_mode,
            "diff_audited_at_utc": audited_at,
        }
        with overture_swap_lock(self.config, exclusive=True):
            diff_report_path, manifest_path, report_path = self.persist_diff_artifacts_and_report(
                out_dir=out_dir,
                target_dir=target_dir,
                diff_report=diff_report,
                manifest_update=manifest_update,
                export_ascii_reports=export_reports,
            )

        return {
            "candidate_release": candidate_release,
            "candidate_dataset": candidate_dataset,
            "baseline_release": baseline_release,
            "diff_mode": diff_mode,
            "diff_severity": overall_severity,
            "promotion_eligible": promotion_eligible,
            "force_warn_allowed": force_warn_allowed,
            "findings": all_findings,
            "schemas": schemas_payload,
            "diff_report_path": diff_report_path.as_posix(),
            "manifest_path": manifest_path.as_posix(),
            "report_path": report_path.as_posix() if report_path is not None else None,
        }
