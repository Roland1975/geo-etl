# executors/exec_overture_build_habitable_origins.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_overture_build_habitable_origins import OvertureHabitableOriginsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import materialize_derived_hardlinks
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
        logger.info(f"Starting Executor: OVERTURE Stage 58 Habitable Origins under stage '{self.dag_id}'.")
        self.require_config_keys(
            "road_magnets_cfg_csv",
            "habitable_origins_memory_limit_gb",
            "export_ascii_reports",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.metric_crs",
            "global.export_parquet",
        )
        upstream_road = (
            self.inputs_dict["overture_build_road_network"]
            if "overture_build_road_network" in self.inputs_dict
            else None
        )
        if upstream_road is not None:
            logger.info(
                f"[REG-DL-03] Consuming upstream overture_build_road_network context: "
                f"{upstream_road.as_posix()}"
            )

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        derived_root = self.run_dir / "derived"
        morph_dir = derived_root / "morphology"
        derived_dir = derived_root / "routing"

        req_morph: Dict[str, Path] = {
            cid: morph_dir / f"{cid}.parquet"
            for cid in ("ov_road_topology_res12", "ov_road_magnets_res12")
        }
        road_src = self._resolve_src_derived_root(upstream_road, "morphology")
        if road_src is not None and road_src.resolve() != derived_root.resolve():
            needed_subs: List[str] = []
            for sub in ("divisions", "profiles"):
                local_sub = derived_root / sub
                if (road_src / sub).is_dir() and (not local_sub.is_dir() or not any(local_sub.iterdir())):
                    needed_subs.append(sub)
            if any(not p.is_file() for p in req_morph.values()) and (road_src / "morphology").is_dir():
                needed_subs.append("morphology")
            if needed_subs:
                hl = materialize_derived_hardlinks(road_src, derived_root, subdirs=needed_subs)
                logger.info(
                    f"[REG-DL-03] Materialized upstream derived subdirs {needed_subs} into '{derived_root.as_posix()}' "
                    f"from '{road_src.as_posix()}' (linked={hl['linked']}, copied={hl['copied']}, skipped={hl['skipped']})."
                )

        missing = [p for p in req_morph.values() if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 58 inputs under capsule '{derived_root.as_posix()}': {[p.name for p in missing]}."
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
