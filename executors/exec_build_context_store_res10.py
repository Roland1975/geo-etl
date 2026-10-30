# executors/exec_build_context_store_res10.py
# VERSION ID: 06

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_context_store_res10 import ContextStoreRes10Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseRoutingExecutor

logger = logging.getLogger(__name__)


class BuildContextStoreRes10Executor(BaseRoutingExecutor):
    """
    [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] DAG Stage 51: Structured Context Store Res 10 (STRUCT & MAP).
    """
    def _discover_inputs(
        self
    ) -> Tuple[Dict[str, str], Optional[str], Optional[str], Dict[Tuple[str, int], str], Optional[str]]:
        flt_tables = self.discover_upstream_schema_exprs(dep_id="filter_entity_store")

        topo_file = self.find_upstream_file("face_to_face_store.parquet")
        topo_expr = f"read_parquet('{topo_file.as_posix()}')" if topo_file else None

        super_file = self.find_upstream_file("super_entities_atomic.parquet")
        super_expr = f"read_parquet('{super_file.as_posix()}')" if super_file else None

        active_res = int(self.config["global.active_h3_resolution"])
        fs_file = self.find_upstream_file(f"feature_store_res{active_res}.parquet")
        fs_expr = f"read_parquet('{fs_file.as_posix()}')" if fs_file else None

        polyfill_exprs: Dict[Tuple[str, int], str] = {}
        poly_dir = self.inputs_dict["polyfill_isochrones"] if "polyfill_isochrones" in self.inputs_dict else None
        for _, mode, contour, _ in self.iter_routing_profiles(sep="_"):
            iso_name = self.iso_filename(mode, contour)
            legacy_iso_name = f"isochrones_{mode}_{contour}m_{self.toi_name}.parquet"
            if poly_dir is not None and (poly_dir / iso_name).exists():
                p_cand: Optional[Path] = poly_dir / iso_name
            elif poly_dir is not None and (poly_dir / legacy_iso_name).exists():
                p_cand = poly_dir / legacy_iso_name
            else:
                p_cand = self.find_upstream_file(iso_name)
            if p_cand is not None and p_cand.exists():
                polyfill_exprs[(mode, contour)] = f"read_parquet('{p_cand.as_posix()}')"

        return flt_tables, topo_expr, fs_expr, polyfill_exprs, super_expr

    def execute(self) -> None:
        logger.info(f"Starting Executor: Context Store Res 10 (STRUCT & MAP) under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.accessibility_targets"]
            _ = self.config[f"{self.dag_id}.cube_dimensions"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}") from e

        flt_tables, topo_expr, fs_expr, polyfill_exprs, super_expr = self._discover_inputs()
        contract = ParquetContractValidator.get_context_store_res10_contract()
        out_table = "out_context_store_res10"
        out_parquet = self.out_dir / "context_store_res10.parquet"

        with self.managed_processor(ContextStoreRes10Processor, context_id=f"exec_{self.dag_id}") as (conn, processor):
            processor.process_context_store(
                flt_tables=flt_tables,
                topo_store_expr=topo_expr,
                fs_res9_expr=fs_expr,
                polyfill_exprs=polyfill_exprs,
                output_table_name=out_table,
                super_atomic_expr=super_expr
            )
            count = self.export_and_validate(
                conn=conn,
                table_name=out_table,
                out_parquet=out_parquet,
                contract=contract,
                rule_tag="[REG-WIDE-01]",
                require_misc=False,
                order_by="h3_res10, h3_res9, h3_res8",
                strict_row_group=True
            )
            logger.info(
                f"Successfully built Context Store Res 10 -> \033[1;92m{count}\033[0m cells saved "
                f"({out_parquet.name}). | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="context_store_res10*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildContextStoreRes10Executor(config, run_dir, dag_id, inputs_dict).execute()