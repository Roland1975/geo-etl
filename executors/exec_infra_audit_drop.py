# executors/exec_infra_audit_drop.py

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_infra_audit_drop import InfraAuditDropProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraAuditDropExecutor(BaseExecutor):
    """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-ARC-11] [GLOBAL-ARC-25] [GLOBAL-ARC-36] [GLOBAL-ARC-43] [TOOL-AUDIT-00] Read-only INFRA drop pre-flight audit executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "audit_profile_override",
            "fail_on_audit_error",
            "export_ascii_reports",
            "global.infra_raw_drops_dir",
            "global.infra_prepared_dir",
            "global.active_infra_drop",
            "global.overture_datalake_bbox",
            "global.perimeters_toi_cfg_csv",
            "global.gtfs_profiles_cfg_csv",
            "global.gtfs_sources_cfg_csv",
            "global.osm_sources_cfg_csv",
            "global.parquet_row_group_size",
            "global.export_parquet",
            "global.metric_crs",
        )
        with self.managed_processor(InfraAuditDropProcessor, context_id="infra_audit_drop") as (conn, proc):
            res = proc.process_audit_drop(self.run_dir, self.out_dir, table_name="tmp_infra_audit_drop_report")
            self.export_and_validate(
                conn,
                "tmp_infra_audit_drop_report",
                self.out_dir / "infra_audit_drop_report.parquet",
                ParquetContractValidator.get_infra_audit_drop_report_contract(),
                rule_tag="[GLOBAL-ARC-36]",
                strict_row_group=True,
            )
        self.finalize_audits()
        if res["fail_count"] > 0 and bool(self.config["infra_audit_drop.fail_on_audit_error"]):
            logger.error(
                f"[GLOBAL-ARC-52] [GLOBAL-ARC-32] infra_audit_drop detected "
                f"{res['fail_count']} blocking error(s) for drop '{res['drop_id']}'."
            )
            raise RuntimeError(
                f"[GLOBAL-ARC-52] [GLOBAL-ARC-32] infra_audit_drop detected "
                f"{res['fail_count']} blocking error(s) for drop '{res['drop_id']}'."
            )


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraAuditDropExecutor(config, run_dir, dag_id, inputs_dict).execute()
