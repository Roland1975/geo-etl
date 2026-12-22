# executors/exec_overture_build_road_network.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_overture_build_division_store import OvertureDivisionStoreProcessor
from core.logic_overture_build_road_network import OvertureRoadNetworkProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import materialize_derived_hardlinks
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_OUT_TABLES: Dict[str, str] = {
    "ov_road_topology_res12": "ov_topo",
    "ov_road_magnets_res12": "ov_mag",
    "ov_division_lookup": "ov_div",
    "ov_highway_access_targets": "ov_hw",
}


class OvertureBuildRoadNetworkExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 48: Overture-only 1:N road topology, 1:1 H3 Res 12 road magnets, 0D divisions & highway targets.
    """

    @staticmethod
    def _resolve_src_derived_root(up_dir: Optional[Path], sub: str) -> Optional[Path]:
        if up_dir is None:
            return None
        if up_dir.name == sub and up_dir.is_dir():
            return up_dir.parent
        if (up_dir / "derived" / sub).is_dir():
            return up_dir / "derived"
        if (up_dir.parent / "derived" / sub).is_dir():
            return up_dir.parent / "derived"
        if (up_dir / sub).is_dir():
            return up_dir
        return None

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 48 Road Network Store under stage '{self.dag_id}'.")
        self.require_config_keys(
            "road_magnets_cfg_csv",
            "street_lexical_rules_cfg_csv",
            "daas_variables_cfg_csv",
            "filter_entity_store_cfg_csv",
            "road_densify_step_m",
            "true_intersection_max_dist_m",
            "road_network_memory_limit_gb",
            "export_ascii_reports",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.metric_crs",
            "global.default_country_iso2",
            "global.export_parquet",
        )
        upstream_div = (
            self.inputs_dict["overture_build_division_store"]
            if "overture_build_division_store" in self.inputs_dict
            else None
        )
        if upstream_div is not None:
            logger.info(
                f"[REG-DL-03] Consuming upstream overture_build_division_store context: "
                f"{upstream_div.as_posix()}"
            )

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        derived_root = self.run_dir / "derived"
        derived_dir = derived_root / "morphology"
        div_dir = derived_root / "divisions"
        div_bridge_pq = div_dir / "division_h3_res9_bridge.parquet"

        if not div_bridge_pq.is_file() and upstream_div is not None:
            src_root = self._resolve_src_derived_root(upstream_div, "divisions")
            if src_root is not None and src_root.resolve() != derived_root.resolve():
                subdirs: List[str] = ["divisions"]
                if (src_root / "profiles").is_dir() and not (derived_root / "profiles").is_dir():
                    subdirs.append("profiles")
                hl_counts = materialize_derived_hardlinks(src_root, derived_root, subdirs=subdirs)
                logger.info(
                    f"[REG-DL-03] Materialized upstream derived subdirs {subdirs} into '{derived_root.as_posix()}' "
                    f"from '{src_root.as_posix()}' (linked={hl_counts['linked']}, copied={hl_counts['copied']}, skipped={hl_counts['skipped']})."
                )

        raw_roads_pq = target_dir / f"raw_transportation_segment_{dataset}.parquet"
        missing = [p for p in (raw_roads_pq, div_bridge_pq) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 48 inputs (capsule='{derived_root.as_posix()}', raw='{target_dir.as_posix()}'): "
                f"{[p.name for p in missing]}."
            )

        div_contours: Dict[int, str] = {}
        for lvl, _, out_fname in OvertureDivisionStoreProcessor.resolve_overture_division_level_specs(self.config):
            c_p = div_dir / out_fname
            if c_p.is_file():
                div_contours[lvl] = f"read_parquet('{c_p.as_posix()}')"

        metric_crs = str(self.config["global.metric_crs"])
        mem_gb = int(self.config["overture_build_road_network.road_network_memory_limit_gb"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_build_road_network.export_ascii_reports"])
        validator = ParquetContractValidator(metric_crs=metric_crs)
        out_tables = dict(_OUT_TABLES)
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureRoadNetworkProcessor,
            context_id=f"exec_{self.dag_id}",
            road_network_memory_limit_gb=mem_gb,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                processor.process_overture_road_network(
                    raw_roads_expr=f"read_parquet('{raw_roads_pq.as_posix()}')",
                    div_bridge_expr=f"read_parquet('{div_bridge_pq.as_posix()}')",
                    div_contour_exprs=div_contours,
                    out_tables=out_tables,
                )
                derived_dir.mkdir(parents=True, exist_ok=True)
                p_topo = derived_dir / "ov_road_topology_res12.parquet"
                p_mag = derived_dir / "ov_road_magnets_res12.parquet"
                p_div = derived_dir / "ov_division_lookup.parquet"
                p_hw = derived_dir / "ov_highway_access_targets.parquet"
                files_meta: List[Tuple[str, Path, int]] = [
                    ("ov_road_topology_res12", p_topo, self.export_and_validate(conn, out_tables["ov_road_topology_res12"], p_topo, validator.get_contract("ov_road_topology_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12, class_prio, segment_id", strict_row_group=True)),
                    ("ov_road_magnets_res12", p_mag, self.export_and_validate(conn, out_tables["ov_road_magnets_res12"], p_mag, validator.get_contract("ov_road_magnets_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                    ("ov_division_lookup", p_div, self.export_and_validate(conn, out_tables["ov_division_lookup"], p_div, validator.get_contract("ov_division_lookup"), "[REG-DL-03]", require_misc=False, order_by="div_hash_id", strict_row_group=True)),
                    ("ov_highway_access_targets", p_hw, self.export_and_validate(conn, out_tables["ov_highway_access_targets"], p_hw, validator.get_contract("ov_highway_access_targets"), "[REG-DL-03]", require_misc=False, order_by="target_slug, target_res12", strict_row_group=True)),
                ]
                if export_pq:
                    exported_files.extend(p for _, p, _ in files_meta)

                manifest_path = processor.write_road_network_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta,
                )
                if export_reports:
                    _, rep_txt = processor.generate_road_network_audit_report(self.out_dir, derived_dir, out_tables)
                    logger.info(f"   📋 Generated OVERTURE Stage 48 Road Network Report: {rep_txt.as_posix()}")

                summary_str = ", ".join(f"{k}={c}" for k, _, c in files_meta)
                logger.info(
                    f"[REG-DL-03] OVERTURE Stage 48 Road Network Store built -> {summary_str}, "
                    f"manifest={manifest_path.as_posix()}."
                )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureBuildRoadNetworkExecutor(config, run_dir, dag_id, inputs_dict).execute()
