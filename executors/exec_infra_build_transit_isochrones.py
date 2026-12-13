# executors/exec_infra_build_transit_isochrones.py

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_infra_build_transit_isochrones import InfraBuildTransitIsochronesProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class InfraBuildTransitIsochronesExecutor(BaseExecutor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00] INFRA stage 45 executor."""

    def execute(self) -> None:
        self.require_config_keys(
            "force_rebuild_transit_isochrones",
            "prune_obsolete_cache",
            "export_ascii_reports",
            "load_infra_swap_and_healthcheck_current_run",
            "load_infra_build_transit_baseline_current_run",
            "load_infra_build_isochrones_res9_current_run",
            "global.active_toi",
            "global.valhalla_cache_dir",
            "global.infra_manifest_path",
            "global.valhalla_isochrone_min_transit_vs_ped_ratio",
        )
        upstream_swap = self.inputs_dict["infra_swap_and_healthcheck"]
        upstream_tb = self.inputs_dict["infra_build_transit_baseline"]
        upstream_sh = self.inputs_dict["infra_build_isochrones_res9"]
        logger.info(
            f"[REG-VAL-12] Stage 45 upstreams resolved: swap={upstream_swap.as_posix()}, "
            f"transit_baseline={upstream_tb.as_posix()}, shared_isochrones={upstream_sh.as_posix()}"
        )
        skip_hc = bool(self.config["infra_build_transit_isochrones.load_infra_swap_and_healthcheck_current_run"])
        stage50_enabled = bool(self.config["infra_build_routing_pillars.enabled"])
        stage55_enabled = bool(self.config["infra_build_transit_probes.enabled"])
        publish_manifest = not (stage50_enabled or stage55_enabled)
        ov_orig_p = self.resolve_optional_overture_v3_routing_path()
        with self.managed_processor(
            InfraBuildTransitIsochronesProcessor, context_id="infra_build_transit_isochrones"
        ) as (conn, proc):
            res = proc.process_build_transit_isochrones(
                self.run_dir, self.out_dir, skip_health_check=skip_hc,
                cache_layout="h3_res6_v3", habitable_origins_parquet=ov_orig_p, publish_manifest=publish_manifest,
            )
            validated_partitions: List[Path] = list(res["validated_partitions"])
            if not validated_partitions:
                tagged_msg = (
                    "[REG-VAL-12] [GLOBAL-ARC-36] InfraBuildTransitIsochrones produced zero validated H3 Res 6 partitions."
                )
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg)
            pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
            for part_path in validated_partitions:
                ParquetContractValidator.validate_file(
                    conn, part_path, pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]"
                )
            computed_partitions: List[Path] = list(res["computed_partitions"])
            audit_files = (computed_partitions or validated_partitions[:1])[:32]
        self.finalize_audits(files=audit_files)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraBuildTransitIsochronesExecutor(config, run_dir, dag_id, inputs_dict).execute()
