# executors/exec_22_build_isochrone_origins.py
# VERSION ID: 04

import logging
from pathlib import Path
from typing import Dict, Any, List

from core.engine import get_duckdb_connection
from core.logic_22_build_isochrone_origins import IsochroneOriginsProcessor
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
        logger.info(f"Starting Executor: Routing Origins Preparator under alias '{self.alias_name}'.")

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
        contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")

        logger.info(
            f"   -> Computing H3 Res {anchor_res} Network-Anchored Origins across resolutions {resolutions} "
            f"(Active Resolution: {active_res})... | {format_dual_docker_telemetry()}"
        )

        context_id = f"exec_origins_master_{self.alias_name}"
        conn_master = get_duckdb_connection(self.config, context_id=context_id)
        master_proc = IsochroneOriginsProcessor(conn_master, config=self.config)

        try:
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

            def _process_resolution_batch(batch_res: List[int], chunk_id: int) -> None:
                res = int(batch_res[0])
                conn_worker = get_duckdb_connection(
                    self.config, context_id=f"exec_origins_worker_{self.alias_name}_res{res}"
                )
                worker_proc = IsochroneOriginsProcessor(conn_worker, config=self.config)
                try:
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
                        require_misc=False
                    )
                    logger.info(
                        f"         [✔] Exported & Validated Origins (Res {res}): {out_file.name} "
                        f"(\033[1;92m{count}\033[0m origins) | {format_dual_docker_telemetry()}"
                    )
                finally:
                    conn_worker.close()

            master_proc.process_resolutions_concurrently(
                [int(r) for r in resolutions],
                _process_resolution_batch
            )
            self.finalize_audits(glob_pattern="routing_origins_res*.parquet", audit_fn=trigger_continuous_audits)

        except Exception as e:
            logger.error(f"Failed during Routing Origins execution: {str(e)}")
            raise e
        finally:
            conn_master.close()

        logger.info("Routing Origins generation successfully completed.")


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    BuildIsochroneOriginsExecutor(config, run_dir, alias_name, inputs_dict).execute()