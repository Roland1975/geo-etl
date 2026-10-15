# executors/exec_22_build_isochrone_origins.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_22_build_isochrone_origins import IsochroneOriginsProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class BuildIsochroneOriginsExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE] & [GLOBAL-ARC-31] Routing Origins Preparator.
    Determines mathematically precise H3 Res 15 routing centroids from eligible transportation networks.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Routing Origins Preparator under alias '{self.alias_name}'.")

        try:
            resolutions = self.config["global.h3_resolutions"]
            if not resolutions:
                raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions is empty.")
            resolution = int(resolutions[0])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        context_id = f"exec_origins_{self.alias_name}"
        conn = get_duckdb_connection(self.config, context_id=context_id)
        processor = IsochroneOriginsProcessor(conn)

        try:
            source_tables: Dict[str, str] = {}
            for schema in ["transportation_segment", "transit_route"]:
                candidate = self.find_upstream_file(f"{schema}_{self.toi_name}.parquet")
                if candidate is not None:
                    view_name = f"view_{schema}"
                    conn.execute(
                        f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{candidate.as_posix()}')"
                    )
                    source_tables[schema] = view_name

            out_table = "out_routing_origins"
            out_file = self.out_dir / f"routing_origins_{self.toi_name}.parquet"

            processor.process_origins(
                source_tables=source_tables,
                output_table_name=out_table,
                resolution=resolution
            )

            contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
            self.export_and_validate(
                conn=conn,
                table_name=out_table,
                out_parquet=out_file,
                contract=contract,
                rule_tag="[GLOBAL-ARC-36]",
                require_misc=False
            )

            self.finalize_audits(audit_fn=trigger_continuous_audits)

        except Exception as e:
            logger.error(f"Failed during Routing Origins execution: {str(e)}")
            raise e
        finally:
            conn.close()

        logger.info("Routing Origins generation successfully completed.")


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    BuildIsochroneOriginsExecutor(config, run_dir, alias_name, inputs_dict).execute()