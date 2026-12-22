# executors/exec_infra_build_transit_probes.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logic_infra_build_transit_probes import InfraBuildTransitProbesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.dag.overture_v3_guard import compute_overture_v3_hashes
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_OV_PROBE_KEYS = (
    "ov_origins_res11",
    "targets_0d_overture_res11",
    "ov_targets_1d_line_res11",
    "ov_targets_2d_single_street",
    "ov_targets_2d_multi_street",
    "ov_elected_nms_poles_res11",
)


class InfraBuildTransitProbesExecutor(BaseExecutor):
    """[REG-VAL-06], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    INFRA Stage 55 executor: intrinsic iso_transit(60m) transit probes & atomic infra_manifest publish."""

    def execute(self) -> None:
        self.require_config_keys(
            "valhalla_api_urls", "valhalla_io_workers", "valhalla_timeout_sec", "h3_res6_wave_size",
            "probes_memory_limit_gb", "force_rebuild_transit_probes", "prune_obsolete_cache",
            "export_ascii_reports", "persistent_fallback_dir",
            "load_infra_build_transit_isochrones_current_run", "load_infra_build_routing_pillars_current_run",
            "global.active_toi", "global.valhalla_cache_dir", "global.metric_crs",
            "global.overture_base_dir", "global.gtfs_route_types_cfg_csv",
            "global.infra_manifest_path", "global.infra_maps_dir", "global.overture_source_dataset",
        )
        upstream_tr_iso = self.inputs_dict["infra_build_transit_isochrones"]
        upstream_pillars = self.inputs_dict["infra_build_routing_pillars"]
        logger.info(
            f"[REG-VAL-11] Stage 55 upstreams: transit_isochrones={upstream_tr_iso.as_posix()}, "
            f"routing_pillars={upstream_pillars.as_posix()}"
        )

        ov_release = resolve_active_overture_release(self.config)
        ov_dataset = str(self.config["global.overture_source_dataset"]).strip().strip('"').strip("'")
        active_toi = str(self.config["global.active_toi"]).strip().strip('"').strip("'")
        ds_entry: Optional[Dict[str, Any]] = None if "global.overture_manifest_path" in self.config else {}
        ov_routing_dir: Optional[Path] = None
        ov_man_p: Optional[Path] = None
        for cand_ds in dict.fromkeys(c for c in (ov_dataset, active_toi) if c):
            try:
                derived_root = resolve_overture_derived_root(
                    self.config, release=ov_release, dataset=cand_ds, ds_entry=ds_entry
                )
            except FileNotFoundError:
                continue
            cand_dir = derived_root / "routing"
            cand_man = cand_dir / "routing_manifest.json"
            if cand_man.is_file():
                if cand_ds != ov_dataset:
                    logger.info(f"[REG-VAL-11] Stage 55 Overture dataset fallback '{ov_dataset}' -> active_toi='{cand_ds}'.")
                    ov_dataset = cand_ds
                ov_routing_dir, ov_man_p = cand_dir, cand_man
                break
        if ov_routing_dir is None or ov_man_p is None:
            tagged_msg = f"[REG-VAL-11] Missing OVERTURE v3 routing_manifest.json for '{ov_release}/{ov_dataset}' (fallback active_toi='{active_toi}')."
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)
        ov_man = json.loads(ov_man_p.read_text(encoding="utf-8"))
        ov_hashes = compute_overture_v3_hashes(ov_release, ov_dataset, ov_man["artifacts"], config=self.config)

        ov_exprs: Dict[str, str] = {}
        for k in _OV_PROBE_KEYS:
            ap = ov_routing_dir / f"{k}.parquet"
            if not ap.is_file():
                logger.error(f"[REG-VAL-11] Missing OVERTURE v3 routing artifact: {ap.as_posix()}.")
                raise FileNotFoundError(f"[REG-VAL-11] Missing OVERTURE v3 routing artifact: {ap.as_posix()}.")
            ov_exprs[k] = f"read_parquet('{ap.as_posix()}')"

        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        p_t0d = Path(v3_paths["targets_0d_transit_path"])
        p_nms = Path(v3_paths["elected_nms_poles_infra_path"])
        for req_p in (p_t0d, p_nms):
            if not req_p.is_file():
                logger.error(f"[REG-VAL-11] Missing Stage 50 infra target artifact: {req_p.as_posix()}.")
                raise FileNotFoundError(f"[REG-VAL-11] Missing Stage 50 infra target artifact: {req_p.as_posix()}.")

        c_pr = ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract()
        audit_files: List[Path] = []
        with self.managed_processor(InfraBuildTransitProbesProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            res = proc.process_build_transit_probes(
                ov_routing_exprs=ov_exprs,
                targets_0d_transit_expr=f"read_parquet('{p_t0d.as_posix()}')",
                elected_nms_poles_infra_expr=f"read_parquet('{p_nms.as_posix()}')",
                lineage_hashes=ov_hashes,
                reports_out_dir=self.out_dir,
            )
            validated_parts: List[Path] = list(res["validated_partitions"])
            for part_p in validated_parts:
                ParquetContractValidator.validate_file(conn, part_p, c_pr, require_misc=False, rule_tag="[REG-VAL-11]")
            pub_res = proc.publish_stage50_infra_manifest(
                v3_paths=res["v3_paths"],
                lineage_hashes=res["lineage_hashes"],
                run_id=self.run_dir.name,
                overture_release=ov_release,
                overture_dataset=ov_dataset,
                stage_id="infra_build_transit_probes",
            )
            audit_files = validated_parts[:32]
            logger.info(
                f"[REG-VAL-11] [GLOBAL-ARC-52] INFRA Stage 55 complete: "
                f"transit_probes_res9={res['probes']['complete_tiles']}/{res['probes']['required_tiles']}, "
                f"http_reqs={res['probes']['http_reqs']:,}, "
                f"infra_manifest={pub_res['infra_manifest_path']}."
            )
        self.finalize_audits(files=audit_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraBuildTransitProbesExecutor(config, run_dir, dag_id, inputs_dict).execute()
