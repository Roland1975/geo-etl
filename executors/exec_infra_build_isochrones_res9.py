# executors/exec_infra_build_isochrones_res9.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_overture_locks import resolve_active_overture_release, resolve_overture_manifest_path
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraBuildIsochronesRes9Executor(BaseExecutor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-36], [GLOBAL-ARC-52] & [TOOL-AUDIT-00] INFRA stage 40 executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "force_rebuild_isochrones",
            "prune_obsolete_cache",
            "export_ascii_reports",
            "load_infra_swap_and_healthcheck_current_run",
            "global.active_toi",
            "global.valhalla_cache_dir",
            "global.infra_manifest_path",
            "global.valhalla_isochrone_min_transit_vs_ped_ratio",
        )
        upstream_swap = self.inputs_dict["infra_swap_and_healthcheck"]
        upstream_tb = self.inputs_dict["infra_build_transit_baseline"]
        logger.info(
            f"[REG-VAL-12] Upstreams resolved: swap={upstream_swap.as_posix()}, "
            f"transit_baseline={upstream_tb.as_posix()}"
        )
        skip_hc = bool(self.config["infra_build_isochrones_res9.load_infra_swap_and_healthcheck_current_run"])
        stage50_enabled = bool(self.config["infra_build_routing_pillars.enabled"])
        publish_manifest = not stage50_enabled
        ov_orig_p: Optional[Path] = None
        if stage50_enabled:
            ov_base = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
            rel_k = "global.overture_release" if "global.overture_release" in self.config else "ingest_overture_transit.overture_release"
            ov_rel_raw = str(self.config[rel_k]).strip().strip('"').strip("'")
            can_resolve = ov_rel_raw.lower() != "active" or resolve_overture_manifest_path(self.config).is_file() or (ov_base / "active").is_symlink()
            ov_rel = resolve_active_overture_release(self.config) if can_resolve else ""
            if ov_rel:
                ds_k = "global.overture_source_dataset" if "global.overture_source_dataset" in self.config else "ingest_overture_transit.overture_source_dataset"
                ov_ds = str(self.config[ds_k]).strip().strip('"').strip("'")
                act_toi = str(self.config["global.active_toi"]).strip().strip('"').strip("'")
                for cand_ds in (ov_ds, act_toi):
                    cand_p = ov_base / ov_rel / cand_ds / "derived" / "routing" / "ov_origins_res11.parquet"
                    if cand_p.is_file():
                        ov_orig_p = cand_p
                        break
        with self.managed_processor(
            InfraBuildIsochronesRes9Processor, context_id="infra_build_isochrones_res9"
        ) as (conn, proc):
            res = proc.process_build_isochrones_res9(
                self.run_dir, self.out_dir, skip_health_check=skip_hc, publish_manifest=publish_manifest
            )
            validated_partitions: List[Path] = list(res["validated_partitions"])
            if not validated_partitions:
                tagged_msg = (
                    "[REG-VAL-12] [GLOBAL-ARC-36] InfraBuildIsochronesRes9 produced zero validated H3 Res 6 partitions."
                )
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg)
            contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
            for part_path in validated_partitions:
                ParquetContractValidator.validate_file(
                    conn, part_path, contract, require_misc=False, rule_tag="[REG-VAL-12]"
                )
            if ov_orig_p is not None:
                res_v3 = proc.process_build_isochrones_res9(
                    self.run_dir, self.out_dir, skip_health_check=skip_hc,
                    cache_layout="h3_res6_v3", habitable_origins_parquet=ov_orig_p, publish_manifest=False,
                )
                pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
                for part_path in list(res_v3["validated_partitions"]):
                    ParquetContractValidator.validate_file(
                        conn, part_path, pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]"
                    )
            computed_partitions: List[Path] = list(res["computed_partitions"])
            audit_files = (computed_partitions or validated_partitions[:1])[:32]
        self.finalize_audits(files=audit_files)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraBuildIsochronesRes9Executor(config, run_dir, dag_id, inputs_dict).execute()
