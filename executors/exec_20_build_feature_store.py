# executors/exec_20_build_feature_store.py
# VERSION ID: 05
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Spatial Feature Store Generation (Node Schema).
    Agnostic execution: fully driven by its dynamically assigned 'alias_name'.
    Iterates dynamically over upstream dependencies resolved via inputs_dict.
    Pivots the architecture to a spatial primary key (h3_index) via flat vertical relations [GLOBAL-ARC-45].
    """
    logger.info(f"Starting Executor: Spatial Feature Store (Node Schema) under alias '{alias_name}'.")

    try:
        toi_name = str(config["global.toi_name"])
        target_resolutions = config["global.h3_resolutions"]
        if not isinstance(target_resolutions, list) or not target_resolutions:
            raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions must be a non-empty list.")

    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise

    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    context_id = f"exec_fs_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = FeatureStoreProcessor(conn)

    try:
        source_tables = []
        for schema in OVERTURE_SCHEMAS:
            schema_flag_key = f"{alias_name}.{schema}"
            if schema_flag_key in config and not bool(config[schema_flag_key]):
                continue

            other_longer_schemas = [s for s in OVERTURE_SCHEMAS if s != schema and s.startswith(f"{schema}_")]
            input_files = []
            for dep_dir in inputs_dict.values():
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

        for res in target_resolutions:
            out_table = f"out_feature_store_res{res}"
            out_file = out_dir / f"feature_store_res{res}_{toi_name}.parquet"

            logger.info(f"      -> Building Node Schema for Resolution {res}...")
            processor.process_feature_store(
                source_tables=source_tables,
                output_table_name=out_table,
                resolution=int(res)
            )

            export_pq = bool(config["global.export_parquet"])
            if export_pq:
                row_group_clause = (
                    f", ROW_GROUP_SIZE {int(config['global.parquet_row_group_size'])}"
                    if "global.parquet_row_group_size" in config
                    else ""
                )
                conn.execute(
                    f"COPY {out_table} TO '{out_file.as_posix()}' "
                    f"(FORMAT PARQUET, COMPRESSION 'ZSTD'{row_group_clause})"
                )
                logger.info(f"         [✔] Exported Spatial Feature Store: {out_file.name}")

                contract = ParquetContractValidator.get_node_schema_contract()
                ParquetContractValidator.validate_file(
                    conn, out_file, contract, require_misc=False, rule_tag="[REG-H3-SCH-02]"
                )
                logger.info("         [✔] Data Contract [REG-H3-SCH-02] validated successfully.")

        exported_files = sorted(out_dir.glob("*.parquet"))
        trigger_continuous_audits(config, run_dir, alias_name, exported_files)

    except Exception as e:
        logger.error(f"Failed during Spatial Feature Store execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Spatial Feature Store successfully completed.")