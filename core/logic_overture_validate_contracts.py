# core/logic_overture_validate_contracts.py

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config.settings import OVERTURE_SCHEMAS
from core.base_processor import BaseProcessor
from core.mixins.overture_validate_contracts import OvertureContractProbeMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import overture_swap_lock

logger = logging.getLogger(__name__)


class OvertureValidateContractsLogic(OvertureContractProbeMixin, BaseProcessor):
    """[REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11] & [GLOBAL-ARC-52] Strict Stage 00 contract dry-probe logic."""

    def __init__(self, conn: Any, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _load_active_overture_contracts(self) -> Tuple[List[str], List[str], Dict[str, Dict[str, Any]]]:
        csv_key = "global.ingest_overture_transit_cfg_csv" if "global.ingest_overture_transit_cfg_csv" in self.config else "ingest_overture_transit.ingest_overture_transit_cfg_csv"
        cfg_rows = self.load_cfg_csv_to_temp_table(
            csv_key,
            "tmp_cfg_ov_val_schemas",
        )
        active_schemas = [
            str(r["schema_key"]).strip()
            for r in cfg_rows.values()
            if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW"
            and str(r["enabled"]).strip().lower() == "true"
        ]
        active_set = set(active_schemas)
        passive_schemas = [
            s for s in OVERTURE_SCHEMAS if not s.startswith("transit_") and s not in active_set
        ]

        yaml_data = ParquetContractValidator._load_yaml()
        raw_contracts = yaml_data["contracts"] if "contracts" in yaml_data else []
        by_key: Dict[str, Dict[str, Any]] = {}
        for ctr in raw_contracts:
            if str(ctr["executor"]) == "exec_ingest_overture_transit" and "theme" in ctr and "type" in ctr:
                by_key[f"{ctr['theme']}_{ctr['type']}"] = ctr

        active_contracts: Dict[str, Dict[str, Any]] = {}
        for schema in active_schemas:
            if schema not in by_key:
                logger.error(
                    f"[REG-DL-03] [GLOBAL-ARC-30] Missing Stage 00 contract YAML for active schema '{schema}'."
                )
                raise ValueError(
                    f"[REG-DL-03] [GLOBAL-ARC-30] Missing Stage 00 contract YAML for active schema '{schema}'."
                )
            active_contracts[schema] = by_key[schema]
        return active_schemas, passive_schemas, active_contracts

    def process_validate_contracts(
        self,
        run_dir: Optional[Path] = None,
        out_dir: Optional[Path] = None,
        upstream_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        release = str(self.config["overture_fetch_raw.candidate_release"]).strip().strip('"').strip("'")
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip().strip('"').strip("'")
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        toi_key = f"global.toi_{dataset}"
        if toi_key not in self.config:
            logger.error(
                f"[GLOBAL-CFG-2] [REG-DL-03] Unknown dataset '{dataset}': missing INI key '{toi_key}'."
            )
            raise KeyError(
                f"[GLOBAL-CFG-2] [REG-DL-03] Unknown dataset '{dataset}': missing INI key '{toi_key}'."
            )
        expected_bbox = [float(v) for v in self.config[toi_key]]
        fail_on_break = bool(self.config["overture_validate_contracts.fail_on_contract_break"])
        tol_deg = float(self.config["overture_validate_contracts.bbox_tolerance_deg"])
        export_reports = bool(self.config["overture_validate_contracts.export_ascii_reports"])

        active_schemas, passive_schemas, active_contracts = self._load_active_overture_contracts()
        target_dir = base_dir / release / dataset

        schema_hashes: Dict[str, str] = {}
        bbox_actual: Dict[str, List[float]] = {}
        findings: List[Dict[str, Any]] = []
        schema_rows: List[Tuple[str, ...]] = []
        active_schemas_ok = True
        contract_compatible = True

        for role, schemas in (("ACTIVE", active_schemas), ("PASSIVE", passive_schemas)):
            is_active = role == "ACTIVE"
            for schema in schemas:
                pq_path = target_dir / f"raw_{schema}_{dataset}.parquet"
                if not pq_path.is_file():
                    sev = "BREAKING" if is_active else "INFO"
                    msg = (
                        f"Missing required active Parquet {pq_path.name}"
                        if is_active
                        else f"Passive schema absent ({pq_path.name})"
                    )
                    findings.append({"severity": sev, "schema": schema, "target": "file", "detail": msg})
                    if is_active:
                        active_schemas_ok = False
                        contract_compatible = False
                    schema_rows.append((schema, role, sev, "0", "-", "-", "-"))
                    continue

                try:
                    phys = self.inspect_parquet_physical_o1(pq_path)
                except ValueError as exc:
                    findings.append({"severity": "BREAKING", "schema": schema, "target": "physical", "detail": str(exc)})
                    if is_active:
                        active_schemas_ok = False
                    contract_compatible = False
                    schema_rows.append((schema, role, "BREAKING", "0", "ERR", "-", "-"))
                    continue

                schema_hashes[schema] = str(phys["schema_hash"])
                rows_cnt = int(phys["rows"])
                codec = str(phys["codec"])
                hash12 = str(phys["schema_hash"])[:12]

                if rows_cnt == 0:
                    sev = "BREAKING" if is_active else "INFO"
                    msg = "Active schema has 0 rows" if is_active else "Passive schema has 0 rows (tolerated)"
                    findings.append({"severity": sev, "schema": schema, "target": "rows", "detail": msg})
                    if is_active:
                        active_schemas_ok = False
                        contract_compatible = False
                    schema_rows.append((schema, role, sev, "0", codec, "INFO", hash12))
                    continue

                status = "OK"
                bbox_status = "SKIP"
                if is_active:
                    act_bbox, bbox_status, bbox_msg = self.probe_parquet_bbox(
                        self.conn, pq_path, expected_bbox, tol_deg, list(phys["column_names"])
                    )
                    if act_bbox is not None:
                        bbox_actual[schema] = act_bbox
                    if bbox_status != "OK":
                        findings.append({"severity": bbox_status, "schema": schema, "target": "bbox", "detail": bbox_msg})
                        if bbox_status == "BREAKING":
                            active_schemas_ok = False
                            contract_compatible = False
                            status = "BREAKING"
                        elif bbox_status == "WARN" and status == "OK":
                            status = "WARN"

                    expr_findings = self.dry_probe_contract_expressions(
                        self.conn, pq_path, active_contracts[schema]
                    )
                    for ef in expr_findings:
                        sev_e = str(ef["severity"])
                        findings.append(
                            {
                                "severity": sev_e,
                                "schema": schema,
                                "target": f"{ef['section']}.{ef['column']}",
                                "detail": str(ef["detail"]),
                            }
                        )
                        if sev_e == "BREAKING":
                            active_schemas_ok = False
                            contract_compatible = False
                            status = "BREAKING"
                        elif sev_e == "WARN" and status == "OK":
                            status = "WARN"

                schema_rows.append((schema, role, status, str(rows_cnt), codec, bbox_status, hash12))

        breaking_cnt = sum(1 for f in findings if f["severity"] == "BREAKING")
        warn_cnt = sum(1 for f in findings if f["severity"] == "WARN")
        info_cnt = sum(1 for f in findings if f["severity"] == "INFO")
        validated_at = datetime.now(timezone.utc).isoformat()
        validation_update: Dict[str, Any] = {
            "release": release,
            "dataset": dataset,
            "bbox": expected_bbox,
            "contract_compatible": contract_compatible,
            "active_schemas_ok": active_schemas_ok,
            "schema_hashes": schema_hashes,
            "validation_findings": findings,
            "bbox_actual": bbox_actual,
            "validated_at_utc": validated_at,
        }
        summary_rows: List[Tuple[str, ...]] = [
            ("release", release),
            ("dataset", dataset),
            ("target_dir", target_dir.as_posix()),
            ("upstream_dir", upstream_dir.as_posix() if upstream_dir is not None else "persistent_fallback"),
            ("contract_compatible", str(contract_compatible)),
            ("active_schemas_ok", str(active_schemas_ok)),
            ("schemas_hashed", str(len(schema_hashes))),
            ("findings_breaking", str(breaking_cnt)),
            ("findings_warn", str(warn_cnt)),
            ("findings_info", str(info_cnt)),
            ("validated_at_utc", validated_at),
        ]
        finding_rows: List[Tuple[str, ...]] = [
            (str(f["severity"]), str(f["schema"]), str(f["target"]), str(f["detail"]))
            for f in findings
        ]

        with overture_swap_lock(self.config, exclusive=True):
            manifest_path, report_path = self.persist_validation_manifest_and_report(
                out_dir=out_dir,
                target_dir=target_dir,
                validation_update=validation_update,
                summary_rows=summary_rows,
                schema_rows=schema_rows,
                finding_rows=finding_rows,
                export_ascii_reports=export_reports,
            )

        if fail_on_break and not contract_compatible:
            logger.error(
                f"[REG-DL-03] [GLOBAL-ARC-27] Overture contract validation failed for {release}/{dataset}: "
                f"{breaking_cnt} BREAKING finding(s)."
            )
            raise RuntimeError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Overture contract validation failed for {release}/{dataset}: "
                f"{breaking_cnt} BREAKING finding(s)."
            )

        return {
            "release": release,
            "dataset": dataset,
            "contract_compatible": contract_compatible,
            "active_schemas_ok": active_schemas_ok,
            "breaking_count": breaking_cnt,
            "warn_count": warn_cnt,
            "info_count": info_cnt,
            "schema_hashes": schema_hashes,
            "validation_findings": findings,
            "bbox_actual": bbox_actual,
            "manifest_path": manifest_path.as_posix(),
            "report_path": report_path.as_posix() if report_path is not None else None,
        }
