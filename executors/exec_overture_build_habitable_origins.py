# executors/exec_overture_build_habitable_origins.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.logic_overture_build_habitable_origins import OvertureHabitableOriginsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_OUT_TABLES: Dict[str, str] = {
    "ov_origins_res11": "ov_orig",
    "ov_origin_res12_to_res11_map": "ov_omap",
}


class OvertureBuildHabitableOriginsExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 58: Dataset-scoped 7-class habitable origins (Res 10/9/8/7/6) and 1:1 Res 12 -> Res 11 offset map.
    """

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 58 Habitable Origins under stage '{self.dag_id}'.")
        self.require_config_keys(
            "road_magnets_cfg_csv",
            "habitable_origins_memory_limit_gb",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.metric_crs",
            "global.export_parquet",
        )
        if "overture_build_road_network" in self.inputs_dict:
            logger.info(
                f"[REG-DL-03] Consuming upstream overture_build_road_network context: "
                f"{self.inputs_dict['overture_build_road_network'].as_posix()}"
            )

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        morph_dir = target_dir / "derived" / "morphology"
        derived_dir = target_dir / "derived" / "routing"

        req_morph: Dict[str, Path] = {
            cid: morph_dir / f"{cid}.parquet"
            for cid in ("ov_road_topology_res12", "ov_road_magnets_res12")
        }
        missing = [p for p in req_morph.values() if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 58 inputs under '{target_dir.as_posix()}': {[p.name for p in missing]}."
            )

        morph_exprs = {cid: f"read_parquet('{p.as_posix()}')" for cid, p in req_morph.items()}
        metric_crs = str(self.config["global.metric_crs"])
        mem_gb = int(self.config["overture_build_habitable_origins.habitable_origins_memory_limit_gb"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_build_habitable_origins.export_ascii_reports"])
        validator = ParquetContractValidator(metric_crs=metric_crs)
        out_tables = dict(_OUT_TABLES)
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureHabitableOriginsProcessor,
            context_id=f"exec_{self.dag_id}",
            habitable_origins_memory_limit_gb=mem_gb,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                processor.process_overture_habitable_origins(morph_exprs=morph_exprs, out_tables=out_tables)
                derived_dir.mkdir(parents=True, exist_ok=True)
                p_orig = derived_dir / "ov_origins_res11.parquet"
                p_omap = derived_dir / "ov_origin_res12_to_res11_map.parquet"
                files_meta: List[Tuple[str, Path, int]] = [
                    ("ov_origins_res11", p_orig, self.export_and_validate(conn, out_tables["ov_origins_res11"], p_orig, validator.get_contract("ov_origins_res11"), "[REG-DL-03]", require_misc=False, order_by="origin_res11", strict_row_group=True)),
                    ("ov_origin_res12_to_res11_map", p_omap, self.export_and_validate(conn, out_tables["ov_origin_res12_to_res11_map"], p_omap, validator.get_contract("ov_origin_res12_to_res11_map"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                ]
                if export_pq:
                    exported_files.extend(p for _, p, _ in files_meta)

                manifest_path = processor.write_origins_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta
                )
                if export_reports:
                    _, rep_txt = processor.generate_habitable_origins_audit_report(self.out_dir, derived_dir, out_tables)
                    logger.info(f"   📋 Generated OVERTURE Stage 58 Habitable Origins Report: {rep_txt.as_posix()}")

                summary_str = ", ".join(f"{k}={c}" for k, _, c in files_meta)
                logger.info(
                    f"[REG-DL-03] OVERTURE Stage 58 Habitable Origins built -> {summary_str}, "
                    f"manifest={manifest_path.as_posix()}."
                )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureBuildHabitableOriginsExecutor(config, run_dir, dag_id, inputs_dict).execute()
