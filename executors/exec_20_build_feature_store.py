# executors/exec_20_build_feature_store.py
# VERSION ID: 06

import logging
from pathlib import Path
from typing import Dict, Any, List

from core.engine import get_duckdb_connection
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)


class BuildFeatureStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE] & [GLOBAL-ARC-31] Spatial Feature Store Generation (Node Schema).
    Iterates dynamically over upstream dependencies resolved via inputs_dict.
    Pivots the architecture to a spatial primary key (h3_index) via flat vertical relations [GLOBAL-ARC-45].
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Spatial Feature Store (Node Schema) under alias '{self.alias_name}'.")

        try:
            target_resolutions = self.config["global.h3_resolutions"]
            if not isinstance(target_resolutions, list) or not target_resolutions:
                raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions must be a non-empty list.")
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        context_id = f"exec_fs_{self.alias_name}"
        conn = get_duckdb_connection(self.config, context_id=context_id)
        processor = FeatureStoreProcessor(conn)

        try:
            source_tables: List[str] = []
            for schema in OVERTURE_SCHEMAS:
                schema_flag_key = f"{self.alias_name}.{schema}"
                if schema_flag_key in self.config and not bool(self.config[schema_flag_key]):
                    continue

                other_longer_schemas = [s for s in OVERTURE_SCHEMAS if s != schema and s.startswith(f"{schema}_")]
                input_files = []
                for dep_dir in self.inputs_dict.values():
                    candidates = [
                        c for c in dep_dir.glob(f"{schema}_*.parquet")
                        if not any(c.stem.startswith(f"{longer}_") for longer in other_longer_schemas)
                    ]
                    if candidates:
                        input_files.extend(candidates)
                        break

                if not input_files:
                    continue

                in_path = input_files[0].as_posix()
                view_name = f"view_{schema}"
                conn.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{in_path}')")
                source_tables.append(view_name)

            logger.info(
                f"   -> Processing {len(source_tables)} active schemas into Unified Spatial Node Schema "
                f"across {len(target_resolutions)} resolutions..."
            )

            contract = ParquetContractValidator.get_node_schema_contract()
            for res in target_resolutions:
                out_table = f"out_feature_store_res{res}"
                out_file = self.out_dir / f"feature_store_res{res}_{self.toi_name}.parquet"

                logger.info(f"      -> Building Node Schema for Resolution {res}...")
                processor.process_feature_store(
                    source_tables=source_tables,
                    output_table_name=out_table,
                    resolution=int(res)
                )

                self.export_and_validate(
                    conn=conn,
                    table_name=out_table,
                    out_parquet=out_file,
                    contract=contract,
                    rule_tag="[REG-H3-SCH-02]",
                    require_misc=False
                )
                if bool(self.config["global.export_parquet"]):
                    logger.info(f"         [✔] Exported & Validated Spatial Feature Store: {out_file.name}")

            self.finalize_audits(audit_fn=trigger_continuous_audits)

        except Exception as e:
            logger.error(f"Failed during Spatial Feature Store execution: {str(e)}")
            raise e
        finally:
            conn.close()

        logger.info("Spatial Feature Store successfully completed.")


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    BuildFeatureStoreExecutor(config, run_dir, alias_name, inputs_dict).execute()