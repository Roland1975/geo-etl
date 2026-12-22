# executors/exec_infra_build_routing_pillars.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.dag.overture_v3_guard import compute_overture_v3_hashes
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_v3_layout import write_valhalla_v3_manifests_atomic
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_OUT_TABLES: Dict[str, str] = {
    "targets_0d_transit_res11": "infra_t0d_transit",
    "elected_nms_poles_infra_res11": "infra_nms_poles",
}
_OV_ROUTING_KEYS = (
    "ov_origins_res11",
    "ov_origin_res12_to_res11_map",
    "targets_0d_overture_res11",
    "ov_targets_1d_line_res11",
    "ov_targets_2d_single_street",
    "ov_targets_2d_multi_street",
    "ov_elected_nms_poles_res11",
    "overture_n3_cell_masses_res9",
)


class InfraBuildRoutingPillarsExecutor(BaseExecutor):
    """
    [REG-VAL-06], [REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    INFRA Stage 50 executor: GTFS snapping, NMS fusion, shared pillars, intrinsic iso_transit(60m) probes & manifest publish.
    """

    def execute(self) -> None:
        self.require_config_keys(
            "routing_tuples_cfg_csv", "pyramid_strata_nms_cfg_csv", "road_magnets_cfg_csv", "facade_snapping_cfg_csv",
            "valhalla_api_urls", "valhalla_io_workers", "valhalla_timeout_sec", "valhalla_matrix_src_chunk",
            "valhalla_matrix_tgt_chunk", "valhalla_max_eff_src_step", "chunk_flush_min_rows",
            "sparse_halo_ring_k", "macro_dense_halo_ring_k", "macro_dense_fallback_ring_k", "macro_rare_radii_m",
            "max_walk_euclid_m", "max_bike_euclid_m", "max_auto_euclid_m", "block_res8_radius_pad_m",
            "valhalla_fetch_margin_cap", "valhalla_iso_covered_margin_cap", "isochrone_prefilter_ring_k",
            "h3_res6_wave_size", "pillars_memory_limit_gb", "force_rebuild_pillars", "export_ascii_reports",
            "persistent_fallback_dir", "global.active_toi", "global.valhalla_cache_dir", "global.metric_crs",
            "global.overture_base_dir", "global.transit_baseline_dir", "global.gtfs_route_types_cfg_csv",
            "global.infra_manifest_path", "global.infra_maps_dir", "infra_build_isochrones_res9.prune_obsolete_cache",
            "global.overture_source_dataset",
        )
        upstream_tb = self.inputs_dict["infra_build_transit_baseline"]
        upstream_swap = self.inputs_dict["infra_swap_and_healthcheck"]
        upstream_iso = self.inputs_dict["infra_build_isochrones_res9"]
        upstream_tr_iso = self.inputs_dict["infra_build_transit_isochrones"]
        logger.info(
            f"[REG-VAL-11] Stage 50 upstreams: transit_baseline={upstream_tb.as_posix()}, "
            f"swap={upstream_swap.as_posix()}, isochrones={upstream_iso.as_posix()}, "
            f"transit_isochrones={upstream_tr_iso.as_posix()}"
        )

        stop_pq = upstream_tb / "transit_stop_baseline.parquet"
        if not stop_pq.is_file():
            gtfs_hash, _ = compute_gtfs_bundle_fingerprint(self.config)
            stop_pq = Path(str(self.config["global.transit_baseline_dir"]).strip()) / gtfs_hash / "transit_stop_baseline.parquet"
        if not stop_pq.is_file():
            logger.error(f"[REG-VAL-11] Missing transit_stop_baseline.parquet at {stop_pq.as_posix()}.")
            raise FileNotFoundError(f"[REG-VAL-11] Missing transit_stop_baseline.parquet at {stop_pq.as_posix()}.")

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
                    logger.info(f"[REG-VAL-11] Stage 50 Overture dataset fallback '{ov_dataset}' -> active_toi='{cand_ds}'.")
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
        for k in _OV_ROUTING_KEYS:
            ap = ov_routing_dir / f"{k}.parquet"
            if not ap.is_file():
                logger.error(f"[REG-VAL-11] Missing OVERTURE v3 routing artifact: {ap.as_posix()}.")
                raise FileNotFoundError(f"[REG-VAL-11] Missing OVERTURE v3 routing artifact: {ap.as_posix()}.")
            ov_exprs[k] = f"read_parquet('{ap.as_posix()}')"

        validator = ParquetContractValidator(metric_crs=str(self.config["global.metric_crs"]))
        out_tables = dict(_OUT_TABLES)
        exported_files: List[Path] = []
        with self.managed_processor(InfraBuildRoutingPillarsProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            res = proc.process_build_routing_pillars(
                ov_routing_exprs=ov_exprs,
                transit_stop_expr=f"read_parquet('{stop_pq.as_posix()}')",
                out_tables=out_tables,
                lineage_hashes=ov_hashes,
                reports_out_dir=self.out_dir,
            )
            v3_paths = res["v3_paths"]
            Path(v3_paths["infra_targets_dir"]).mkdir(parents=True, exist_ok=True)
            p_t0d = Path(v3_paths["targets_0d_transit_path"])
            p_nms = Path(v3_paths["elected_nms_poles_infra_path"])
            c_t0d = self.export_and_validate(
                conn, out_tables["targets_0d_transit_res11"], p_t0d,
                validator.get_contract("targets_0d_transit_res11"), "[REG-VAL-11]",
                require_misc=False, order_by="target_res11, tuple_slug, entity_id", strict_row_group=True,
            )
            c_nms = self.export_and_validate(
                conn, out_tables["elected_nms_poles_infra_res11"], p_nms,
                validator.get_contract("elected_nms_poles_infra_res11"), "[REG-VAL-11]",
                require_misc=False, order_by="target_res11, pole_stratum_slug, pole_id", strict_row_group=True,
            )
            exported_files.extend([p_t0d, p_nms])

            write_valhalla_v3_manifests_atomic(
                v3_paths,
                table_updates={
                    "infra_targets": {
                        "dir": "infra_targets",
                        "targets_0d_transit_res11": {"filename": p_t0d.name, "rows": int(c_t0d), "size_bytes": int(p_t0d.stat().st_size)},
                        "elected_nms_poles_infra_res11": {"filename": p_nms.name, "rows": int(c_nms), "size_bytes": int(p_nms.stat().st_size)},
                    }
                },
                lineage_hashes=res["lineage_hashes"],
            )
            c_sp = ParquetContractValidator.get_valhalla_edges_res11_cache_contract()
            c_mc = ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()
            for part_p in list(res["validated_partitions"]):
                ctr = c_sp if "__edges_res11__" in part_p.name else c_mc
                ParquetContractValidator.validate_file(conn, part_p, ctr, require_misc=False, rule_tag="[REG-VAL-11]")
            stage55_enabled = bool(self.config["infra_build_transit_probes.enabled"])
            pub_res = (
                {"infra_manifest_path": "deferred_to_stage55"}
                if stage55_enabled
                else proc.publish_stage50_infra_manifest(
                    v3_paths=v3_paths, lineage_hashes=res["lineage_hashes"],
                    run_id=self.run_dir.name, overture_release=ov_release, overture_dataset=ov_dataset,
                    stage_id="infra_build_routing_pillars",
                )
            )
            logger.info(
                f"[REG-VAL-11] [GLOBAL-ARC-52] INFRA Stage 50 complete: targets_0d_transit={c_t0d:,}, elected_nms_poles_infra={c_nms:,}, "
                f"edges_res11={res['sparse']['complete_tiles']}/{res['sparse']['required_tiles']}, "
                f"macro_edges_res9={res['macro']['complete_tiles']}/{res['macro']['required_tiles']}, "
                f"infra_manifest={pub_res['infra_manifest_path']}."
            )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    InfraBuildRoutingPillarsExecutor(config, run_dir, dag_id, inputs_dict).execute()
