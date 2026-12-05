# executors/exec_overture_build_routing_targets.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.logic_overture_build_routing_targets import OvertureRoutingTargetsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_OUT_TABLES: Dict[str, str] = {
    "ov_origins_res11": "ov_orig",
    "ov_origin_res12_to_res11_map": "ov_omap",
    "targets_0d_overture_res11": "ov_t0d",
    "ov_targets_1d_line_res11": "ov_t1d",
    "ov_targets_2d_single_street": "ov_t2d_s1",
    "ov_targets_2d_multi_street": "ov_t2d_sn",
    "ov_elected_nms_poles_res11": "ov_nms_poles",
    "overture_n3_cell_masses_res9": "ov_n3_masses",
}


class OvertureBuildRoutingTargetsExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 60: Habitable origins (7 classes + H3 Res 10/9/8/7/6), Overture-only 0D/1D/2D targets (WKB QGIS),
    4 pure Overture NMS strata and pre-aggregated N3 Res 9 cell masses (0 GTFS).
    """

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 60 Routing Targets under stage '{self.dag_id}'.")
        self.require_config_keys(
            "road_magnets_cfg_csv",
            "routing_tuples_cfg_csv",
            "targets_0d_hygiene_cfg_csv",
            "pyramid_strata_nms_cfg_csv",
            "brands_affluence_cfg_csv",
            "filter_entity_store_cfg_csv",
            "enable_sovereign_hygiene_filter",
            "onramp_junction_max_dist_m",
            "facade_max_dist_m",
            "courtyard_fallback_max_dist_m",
            "bosa_door_max_dist_m",
            "path_crossing_max_dist_m",
            "routing_targets_memory_limit_gb",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.metric_crs",
            "global.export_parquet",
        )
        for dep_id in ("overture_build_morphology_store", "overture_profile_territory_rules"):
            if dep_id in self.inputs_dict:
                logger.info(f"[REG-DL-03] Consuming upstream {dep_id} context: {self.inputs_dict[dep_id].as_posix()}")

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        morph_dir = target_dir / "derived" / "morphology"
        derived_dir = target_dir / "derived" / "routing"

        req_morph: Dict[str, Path] = {
            cid: morph_dir / f"{cid}.parquet"
            for cid in (
                "ov_road_topology_res12",
                "ov_road_magnets_res12",
                "ov_highway_access_targets",
                "ov_super_magnet_features",
            )
        }
        req_raw: Dict[str, Path] = {
            sk: target_dir / f"raw_{sk}_{dataset}.parquet"
            for sk in ("buildings_building", "base_land_use", "addresses_address", "transportation_segment")
        }
        missing = [p for p in (*req_morph.values(), *req_raw.values()) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 60 inputs under '{target_dir.as_posix()}': {[p.name for p in missing]}."
            )

        brand_cat_pq = target_dir / "derived" / "profiles" / "poi_brand_catalog_full.parquet"
        if brand_cat_pq.is_file():
            logger.info(f"[REG-DL-03] Optional Stage 40 brand catalog detected: {brand_cat_pq.name}")

        morph_exprs = {cid: f"read_parquet('{p.as_posix()}')" for cid, p in req_morph.items()}
        raw_2d_exprs = {sk: f"read_parquet('{p.as_posix()}')" for sk, p in req_raw.items()}
        metric_crs = str(self.config["global.metric_crs"])
        mem_gb = int(self.config["overture_build_routing_targets.routing_targets_memory_limit_gb"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_build_routing_targets.export_ascii_reports"])
        validator = ParquetContractValidator(metric_crs=metric_crs)
        out_tables = dict(_OUT_TABLES)
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureRoutingTargetsProcessor,
            context_id=f"exec_{self.dag_id}",
            routing_targets_memory_limit_gb=mem_gb,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                processor.process_overture_routing_targets(
                    morph_exprs=morph_exprs, raw_2d_exprs=raw_2d_exprs, out_tables=out_tables
                )
                derived_dir.mkdir(parents=True, exist_ok=True)
                p_orig = derived_dir / "ov_origins_res11.parquet"
                p_omap = derived_dir / "ov_origin_res12_to_res11_map.parquet"
                p_t0d = derived_dir / "targets_0d_overture_res11.parquet"
                p_t1d = derived_dir / "ov_targets_1d_line_res11.parquet"
                p_t2s1 = derived_dir / "ov_targets_2d_single_street.parquet"
                p_t2sn = derived_dir / "ov_targets_2d_multi_street.parquet"
                p_nms = derived_dir / "ov_elected_nms_poles_res11.parquet"
                p_n3 = derived_dir / "overture_n3_cell_masses_res9.parquet"
                files_meta: List[Tuple[str, Path, int]] = [
                    ("ov_origins_res11", p_orig, self.export_and_validate(conn, out_tables["ov_origins_res11"], p_orig, validator.get_contract("ov_origins_res11"), "[REG-DL-03]", require_misc=False, order_by="origin_res11", strict_row_group=True)),
                    ("ov_origin_res12_to_res11_map", p_omap, self.export_and_validate(conn, out_tables["ov_origin_res12_to_res11_map"], p_omap, validator.get_contract("ov_origin_res12_to_res11_map"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                    ("targets_0d_overture_res11", p_t0d, self.export_and_validate(conn, out_tables["targets_0d_overture_res11"], p_t0d, validator.get_contract("targets_0d_overture_res11"), "[REG-DL-03]", require_misc=False, order_by="target_res11, tuple_slug, entity_id", strict_row_group=True)),
                    ("ov_targets_1d_line_res11", p_t1d, self.export_and_validate(conn, out_tables["ov_targets_1d_line_res11"], p_t1d, validator.get_contract("ov_targets_1d_line_res11"), "[REG-DL-03]", require_misc=False, order_by="target_res11, tuple_slug, entity_id", strict_row_group=True)),
                    ("ov_targets_2d_single_street", p_t2s1, self.export_and_validate(conn, out_tables["ov_targets_2d_single_street"], p_t2s1, validator.get_contract("ov_targets_2d_single_street"), "[REG-DL-03]", require_misc=False, order_by="target_node_id, tuple_slug, entity_id", strict_row_group=True)),
                    ("ov_targets_2d_multi_street", p_t2sn, self.export_and_validate(conn, out_tables["ov_targets_2d_multi_street"], p_t2sn, validator.get_contract("ov_targets_2d_multi_street"), "[REG-DL-03]", require_misc=False, order_by="target_node_id, tuple_slug, entity_id", strict_row_group=True)),
                    ("ov_elected_nms_poles_res11", p_nms, self.export_and_validate(conn, out_tables["ov_elected_nms_poles_res11"], p_nms, validator.get_contract("ov_elected_nms_poles_res11"), "[REG-DL-03]", require_misc=False, order_by="target_res11, pole_stratum_slug, pole_id", strict_row_group=True)),
                    ("overture_n3_cell_masses_res9", p_n3, self.export_and_validate(conn, out_tables["overture_n3_cell_masses_res9"], p_n3, validator.get_contract("overture_n3_cell_masses_res9"), "[REG-DL-03]", require_misc=False, order_by="h3_res9", strict_row_group=True)),
                ]
                if export_pq:
                    exported_files.extend(p for _, p, _ in files_meta)

                manifest_path = processor.write_routing_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta
                )
                if export_reports:
                    _, rep_txt = processor.generate_routing_targets_audit_report(self.out_dir, derived_dir, out_tables)
                    logger.info(f"   📋 Generated OVERTURE Stage 60 Routing Targets Report: {rep_txt.as_posix()}")

                summary_str = ", ".join(f"{k}={c}" for k, _, c in files_meta)
                logger.info(
                    f"[REG-DL-03] OVERTURE Stage 60 Routing Targets built -> {summary_str}, "
                    f"manifest={manifest_path.as_posix()}."
                )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureBuildRoutingTargetsExecutor(config, run_dir, dag_id, inputs_dict).execute()
