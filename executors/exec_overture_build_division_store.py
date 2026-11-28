# executors/exec_overture_build_division_store.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.logic_overture_build_division_store import OvertureDivisionStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class OvertureBuildDivisionStoreExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-01], [REG-DL-02], [REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11],
    [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-33], [GLOBAL-ARC-36], [GLOBAL-ARC-43],
    [GLOBAL-ARC-45], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 30: Dataset-Scoped Division Store (L1..L5), H3 Res 9 Bridge & Country Envelopes.
    """

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 30 Division Store under stage '{self.dag_id}'.")
        self.require_config_keys(
            "division_levels_cfg_csv",
            "point_fallback_buffer_m",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.active_h3_resolution",
            "global.export_parquet",
            "global.metric_crs",
        )
        upstream_dir = (
            self.inputs_dict["overture_diff_and_audit"]
            if "overture_diff_and_audit" in self.inputs_dict
            else None
        )
        if upstream_dir is not None:
            logger.info(f"[REG-DL-03] Consuming upstream overture_diff_and_audit context: {upstream_dir.as_posix()}")

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        derived_dir = target_dir / "derived" / "divisions"
        bbox_key = f"global.toi_{dataset}"
        try:
            dataset_bbox = [float(x) for x in self.config[bbox_key]]
        except KeyError as e:
            raise KeyError(
                f"[GLOBAL-CFG-2] [REG-DL-03] Missing dataset BBOX key '{bbox_key}' for OVERTURE dataset '{dataset}'."
            ) from e

        raw_div_pq = target_dir / f"raw_divisions_division_{dataset}.parquet"
        raw_area_pq = target_dir / f"raw_divisions_division_area_{dataset}.parquet"
        if not raw_div_pq.is_file() or not raw_area_pq.is_file():
            raise FileNotFoundError(
                f"[REG-DL-01] [REG-DL-03] Missing raw Overture division Parquets under '{target_dir.as_posix()}': "
                f"division={raw_div_pq.is_file()}, division_area={raw_area_pq.is_file()}."
            )

        active_res = int(self.config["global.active_h3_resolution"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_build_division_store.export_ascii_reports"])
        metric_crs = str(self.config["global.metric_crs"])
        buf_m = float(self.config["overture_build_division_store.point_fallback_buffer_m"])

        contour_contract = ParquetContractValidator.get_overture_division_contour_contract(metric_crs=metric_crs)
        bridge_contract = ParquetContractValidator.get_overture_division_bridge_contract()
        envelopes_contract = ParquetContractValidator.get_country_envelopes_contract(metric_crs=metric_crs)

        level_specs = OvertureDivisionStoreProcessor.resolve_overture_division_level_specs(self.config)
        level_tables = {lvl: f"out_ov_div_{label}" for lvl, label, _ in level_specs}
        bridge_table = "out_ov_div_h3_res9_bridge"
        envelopes_table = "out_ov_country_envelopes"
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureDivisionStoreProcessor,
            context_id=f"exec_{self.dag_id}",
            dataset_bbox=dataset_bbox,
            active_h3_resolution=active_res,
            point_fallback_buffer_m=buf_m,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                processor.process_overture_divisions(
                    div_expr=f"read_parquet('{raw_div_pq.as_posix()}')",
                    area_expr=f"read_parquet('{raw_area_pq.as_posix()}')",
                    level_tables=level_tables,
                    bridge_table_name=bridge_table,
                    envelopes_table_name=envelopes_table,
                )
                derived_dir.mkdir(parents=True, exist_ok=True)
                files_meta: List[Tuple[str, Path, int]] = []
                total_contours = 0
                for lvl, label, out_fname in level_specs:
                    out_pq = derived_dir / out_fname
                    cnt = self.export_and_validate(
                        conn=conn,
                        table_name=level_tables[lvl],
                        out_parquet=out_pq,
                        contract=contour_contract,
                        rule_tag="[GLOBAL-ARC-36]",
                        require_misc=False,
                        order_by="division_id",
                        strict_row_group=True,
                    )
                    total_contours += cnt
                    files_meta.append((label, out_pq, cnt))
                    if export_pq:
                        exported_files.append(out_pq)

                bridge_pq = derived_dir / "division_h3_res9_bridge.parquet"
                bridge_cnt = self.export_and_validate(
                    conn=conn,
                    table_name=bridge_table,
                    out_parquet=bridge_pq,
                    contract=bridge_contract,
                    rule_tag="[GLOBAL-ARC-45]",
                    require_misc=False,
                    order_by="h3_cell, hierarchy_level, division_id",
                    strict_row_group=True,
                )
                files_meta.append(("division_h3_res9_bridge", bridge_pq, bridge_cnt))
                if export_pq:
                    exported_files.append(bridge_pq)

                envelopes_pq = derived_dir / "country_envelopes.parquet"
                env_cnt = self.export_and_validate(
                    conn=conn,
                    table_name=envelopes_table,
                    out_parquet=envelopes_pq,
                    contract=envelopes_contract,
                    rule_tag="[GLOBAL-ARC-36]",
                    require_misc=False,
                    order_by="country_iso2",
                    strict_row_group=True,
                )
                files_meta.append(("country_envelopes", envelopes_pq, env_cnt))
                if export_pq:
                    exported_files.append(envelopes_pq)

                manifest_path = processor.write_divisions_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta
                )
                if export_reports:
                    _, rep_txt = processor.generate_overture_division_audit_report(self.out_dir, derived_dir)
                    logger.info(f"   📋 Generated OVERTURE Stage 30 Division Report: {rep_txt.as_posix()}")

                logger.info(
                    f"[REG-DL-03] OVERTURE Stage 30 Division Store built -> "
                    f"contours={total_contours}, bridge={bridge_cnt}, envelopes={env_cnt}, "
                    f"manifest={manifest_path.as_posix()}."
                )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureBuildDivisionStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
