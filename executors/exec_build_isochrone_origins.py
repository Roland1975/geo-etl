# executors/exec_build_isochrone_origins.py
# VERSION ID: 06

import logging
from pathlib import Path
from typing import Dict, Any
import duckdb

from core.logic_build_isochrone_origins import IsochroneOriginsProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits, format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class BuildIsochroneOriginsExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-31] & [GLOBAL-ARC-42] Multi-Resolution Routing Origins Preparator.
    [REG-VAL-04] & [REG-VAL-08] Anchors macro-cells across H3 resolutions [8, 9, 10] onto real
    network cells at H3 Resolution 12 via concentric ring search.
    """
    def _discover_network_files(self) -> Dict[str, str]:
        discovered: Dict[str, str] = {}
        for schema in ["transportation_segment", "transit_route"]:
            candidate = self.find_upstream_file(f"{schema}_{self.toi_name}.parquet")
            if candidate is not None:
                discovered[schema] = candidate.as_posix()
        return discovered

    def execute(self) -> None:
        logger.info(f"Starting Executor: Routing Origins Preparator under stage '{self.dag_id}'.")

        try:
            resolutions = self.config["global.h3_resolutions"]
            if not isinstance(resolutions, list) or not resolutions:
                raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions must be a non-empty list.")
            active_res = int(self.config["global.active_h3_resolution"])
            anchor_res = int(self.config["global.origin_anchor_h3_resolution"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        discovered_files = self._discover_network_files()
        contract = ParquetContractValidator._get_contract("exec_build_isochrone_origins")

        logger.info(
            f"   -> Computing H3 Res {anchor_res} Network-Anchored Origins across resolutions {resolutions} "
            f"(Active Resolution: {active_res})... | {format_dual_docker_telemetry()}"
        )

        with self.managed_processor(
            IsochroneOriginsProcessor, context_id=f"exec_origins_master_{self.dag_id}"
        ) as (conn_master, master_proc):
            master_views: Dict[str, str] = {}
            for schema, fpath in discovered_files.items():
                vname = f"view_master_{schema}"
                conn_master.execute(f"CREATE OR REPLACE VIEW {vname} AS SELECT * FROM read_parquet('{fpath}')")
                master_views[schema] = vname

            active_res12_cells = master_proc.extract_active_anchor_cells(
                master_views, anchor_res=anchor_res, target_conn=conn_master
            )
            logger.info(
                f"   -> Extracted \033[1;96m{len(active_res12_cells)}\033[0m active H3 Res {anchor_res} "
                f"network anchor cells. | {format_dual_docker_telemetry()}"
            )

            def _worker_body(
                conn_worker: duckdb.DuckDBPyConnection,
                worker_proc: IsochroneOriginsProcessor,
                res: int,
                chunk_id: int
            ) -> None:
                worker_views: Dict[str, str] = {}
                for schema, fpath in discovered_files.items():
                    vname = f"view_{schema}_res{res}"
                    conn_worker.execute(
                        f"CREATE OR REPLACE VIEW {vname} AS SELECT * FROM read_parquet('{fpath}')"
                    )
                    worker_views[schema] = vname

                out_table = f"out_routing_origins_res{res}"
                out_file = self.out_dir / f"routing_origins_res{res}_{self.toi_name}.parquet"

                logger.info(f"      -> [Worker {chunk_id}] Resolving Ring-Anchored Origins for Resolution {res}...")
                worker_proc.process_origins(
                    source_tables=worker_views,
                    output_table_name=out_table,
                    resolution=res,
                    active_res12_cells=active_res12_cells,
                    target_conn=conn_worker
                )

                count = self.export_and_validate(
                    conn=conn_worker,
                    table_name=out_table,
                    out_parquet=out_file,
                    contract=contract,
                    rule_tag="[GLOBAL-ARC-36]",
                    require_misc=False,
                    strict_row_group=True
                )
                logger.info(
                    f"         [✔] Exported & Validated Origins (Res {res}): {out_file.name} "
                    f"(\033[1;92m{count}\033[0m origins) | {format_dual_docker_telemetry()}"
                )

            self.run_multi_resolution_workers(
                IsochroneOriginsProcessor,
                [int(r) for r in resolutions],
                _worker_body,
                master_proc=master_proc,
                context_prefix=f"exec_origins_worker_{self.dag_id}"
            )
            self.finalize_audits(glob_pattern="routing_origins_res*.parquet", audit_fn=trigger_continuous_audits)

        logger.info("Routing Origins generation successfully completed.")


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildIsochroneOriginsExecutor(config, run_dir, dag_id, inputs_dict).execute()