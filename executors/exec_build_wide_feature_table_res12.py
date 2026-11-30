# executors/exec_build_wide_feature_table_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_dir_name
from core.utils.utils_execution import resolve_active_overture_release, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildWideFeatureTableRes12Executor(BaseExecutor):
    """
    [REG-WIDE-01], [REG-WIDE-02], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 52: Dual Wide Boolean & Count Feature Tables at H3 Resolution 12 Executor.
    """

    def _discover_wide12_inputs(
        self,
    ) -> Tuple[
        Optional[str], Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str],
    ]:
        """1. Discovers Stage 52 dependencies plus optional division lookup, bridge, and contours for blind-spot audits."""
        div_lookup_p = self.run_dir / get_stage_dir_name(self.config, "build_road_magnets_res12") / "division_lookup.parquet"
        div_lookup_expr = f"read_parquet('{div_lookup_p.as_posix()}')" if div_lookup_p.is_file() else None
        div_bridge_expr: Optional[str] = None
        div_contours_expr: Optional[str] = None
        if "global.overture_base_dir" in self.config and "ingest_overture_transit.overture_source_dataset" in self.config:
            ov_base_raw = str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'")
            ov_base_cand = (self.run_dir.parents[2] / ov_base_raw) if len(self.run_dir.parents) >= 3 else Path(ov_base_raw)
            ov_base = ov_base_cand if ov_base_cand.is_dir() else Path(ov_base_raw)
            ds_name = str(self.config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
            try:
                rel_name = resolve_active_overture_release(self.config)
            except (FileNotFoundError, KeyError, ValueError):
                rel_name = ""
            derived_div_dir = ov_base / rel_name / ds_name / "derived" / "divisions" if rel_name else None
            if derived_div_dir is not None and derived_div_dir.is_dir():
                br_p = derived_div_dir / "division_h3_res9_bridge.parquet"
                if br_p.is_file():
                    div_bridge_expr = f"read_parquet('{br_p.as_posix()}')"
                for cname in ("division_L4_locality.parquet", "country_envelopes.parquet"):
                    c_p = derived_div_dir / cname
                    if c_p.is_file():
                        div_contours_expr = f"read_parquet('{c_p.as_posix()}')"
                        break
        return (
            self._resolve_pq("build_daas_index_res12", "super_magnet_index.parquet"),
            self._resolve_pq("snap_facade_entities_res12", "super_magnet_features.parquet"),
            self._resolve_pq("backprop_tt_edges_res12", "res12_tt_edges.parquet"),
            self._resolve_pq("prep_origins_res11", "origins_res11.parquet"),
            self._resolve_pq("prep_origins_res11", "origin_res12_to_res11_map.parquet"),
            self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet"),
            self._resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet"),
            self._resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet"),
            self._resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet"),
            self._resolve_pq("build_pyramid_poles_nms", "elected_nms_poles_res11.parquet"),
            div_lookup_expr,
            div_bridge_expr,
            div_contours_expr,
        )

    def execute(self) -> None:
        """1. Executes WideFeatureTableRes12Processor and exports/validates both Wide Res 12 Parquets."""
        logger.info(f"Starting Executor: Dual Wide Boolean & Count Feature Tables Res 12 under stage '{self.dag_id}'.")
        self.require_config_keys("min_footprint_pct", "wide_isochrone_tuples_cfg_csv", "macro_feature_groups_cfg_csv", "targets_0d_hygiene_cfg_csv", "use_isochrones_res9_mask")

        (
            idx_expr, feat_expr, edges_expr, orig_expr, origin_map_expr,
            t0d_expr, t1d_expr, t2d_s1_expr, t2d_sn_expr, epoles_expr,
            div_lookup_expr, div_bridge_expr, div_contours_expr,
        ) = self._discover_wide12_inputs()
        c_bool = ParquetContractValidator.get_wide_feature_bool_res12_contract()
        c_cnt = ParquetContractValidator.get_wide_feature_count_res12_contract()
        t_bool, t_cnt = "out_wide_feature_bool_res12", "out_wide_feature_count_res12"
        pq_bool = self.out_dir / "wide_feature_bool_res12.parquet"
        pq_cnt = self.out_dir / "wide_feature_count_res12.parquet"

        with self.managed_processor(WideFeatureTableRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            n_tuples = proc.process_wide_tables_res12(
                magnet_index_expr=idx_expr,
                magnet_features_expr=feat_expr,
                tt_edges_expr=edges_expr,
                out_bool_table=t_bool,
                out_count_table=t_cnt,
                origins_res11_expr=orig_expr,
                origin_map_expr=origin_map_expr,
                targets_0d_expr=t0d_expr,
                targets_1d_expr=t1d_expr,
                targets_2d_s1_expr=t2d_s1_expr,
                targets_2d_sn_expr=t2d_sn_expr,
                reports_out_dir=None,
                elected_poles_expr=epoles_expr,
                division_lookup_expr=div_lookup_expr,
                div_bridge_expr=div_bridge_expr,
                div_contours_expr=div_contours_expr,
            )
            cnt_b = self.export_and_validate(
                conn, t_bool, pq_bool, c_bool, rule_tag="[REG-WIDE-01]",
                require_misc=False, order_by="h3_res12", strict_row_group=True,
                presorted_chunks_dir=proc.bool_chunks_dir,
            )
            cnt_c = self.export_and_validate(
                conn, t_cnt, pq_cnt, c_cnt, rule_tag="[REG-WIDE-01]",
                require_misc=False, order_by="h3_res12", strict_row_group=True,
                presorted_chunks_dir=proc.count_chunks_dir,
            )
            if cnt_b > 0 and bool(self.config["build_wide_feature_table_res12.export_ascii_reports"]):
                bool_audit_expr = f"read_parquet('{pq_bool.as_posix()}')" if pq_bool.is_file() else t_bool
                cnt_audit_expr = f"read_parquet('{pq_cnt.as_posix()}')" if pq_cnt.is_file() else t_cnt
                proc.generate_wide_res12_audit_report(
                    self.out_dir, cnt_audit_expr, proc.last_slug_meta_list, proc.last_iso_col_specs
                )
                proc.generate_wide_res12_blind_spots_audit(
                    out_dir=self.out_dir, bool_expr=bool_audit_expr, count_expr=cnt_audit_expr,
                    magnet_index_expr=idx_expr, origins_res11_expr=orig_expr, targets_0d_expr=t0d_expr,
                    targets_1d_expr=t1d_expr, targets_2d_s1_expr=t2d_s1_expr, targets_2d_sn_expr=t2d_sn_expr,
                    tt_edges_expr=edges_expr, division_lookup_expr=div_lookup_expr,
                    div_bridge_expr=div_bridge_expr, div_contours_expr=div_contours_expr,
                )
            logger.info(
                f"Successfully built Dual Wide Res 12 Tables ({n_tuples} tuples/groups) -> "
                f"Bool: \033[1;92m{cnt_b}\033[0m | Count: \033[1;92m{cnt_c}\033[0m magnets saved."
            )
        self.finalize_audits(glob_pattern="wide_feature_*_res12.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildWideFeatureTableRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
