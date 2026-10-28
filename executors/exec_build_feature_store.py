# executors/exec_build_feature_store.py
# VERSION ID: 12

import logging
from pathlib import Path
from typing import Dict, Any, List, Tuple
import duckdb

from core.logic_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits, format_dual_docker_telemetry
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)


class BuildFeatureStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [REG-SUPER-01] Spatial Feature Store Generation (Node Schema).
    Builds multi-resolution Feature Stores ([8, 9, 10]) concurrently across isolated DuckDB connections.
    Reads consolidated entities from super_entities_atomic.parquet when available alongside linear networks from filter_entity_store.
    """
    def _discover_source_files(self) -> List[Tuple[str, str]]:
        active_schemas = set(self.get_active_schemas())
        discovered: List[Tuple[str, str]] = []

        super_atomic_file = self.find_upstream_file("super_entities_atomic.parquet")
        super_covered_schemas = {
            "addresses_address",
            "buildings_building",
            "base_land_use",
            "base_water",
            "places_place",
            "transit_stop",
            "transportation_segment",
            "transit_route",
        }
        if super_atomic_file is not None and super_atomic_file.exists():
            discovered.append(("super_entities_atomic", super_atomic_file.as_posix()))

        for schema in OVERTURE_SCHEMAS:
            if active_schemas and schema not in active_schemas:
                continue
            if super_atomic_file is not None and super_atomic_file.exists() and schema in super_covered_schemas:
                continue

            other_longer_schemas = [s for s in OVERTURE_SCHEMAS if s != schema and s.startswith(f"{schema}_")]
            input_files: List[Path] = []
            for dep_dir in self.inputs_dict.values():
                exact_cand = dep_dir / f"{schema}.parquet"
                if exact_cand.exists():
                    input_files.append(exact_cand)
                    break
                candidates = [
                    c for c in sorted(dep_dir.glob(f"{schema}_*.parquet"))
                    if not any(c.stem.startswith(f"{longer}_") for longer in other_longer_schemas)
                ]
                if candidates:
                    input_files.extend(candidates)
                    break

            if input_files:
                discovered.append((schema, input_files[0].as_posix()))

        return discovered

    def execute(self) -> None:
        logger.info(f"Starting Executor: Spatial Feature Store (Node Schema) under stage '{self.dag_id}'.")

        try:
            target_resolutions = self.config["global.h3_resolutions"]
            if not isinstance(target_resolutions, list) or not target_resolutions:
                raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions must be a non-empty list.")
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        discovered_sources = self._discover_source_files()
        contract = ParquetContractValidator.get_node_schema_contract()

        logger.info(
            f"   -> Processing {len(discovered_sources)} upstream sources into Unified Spatial Node Schema "
            f"across {len(target_resolutions)} resolutions {target_resolutions} concurrently... | {format_dual_docker_telemetry()}"
        )

        def _worker_body(
            conn_worker: duckdb.DuckDBPyConnection,
            worker_proc: FeatureStoreProcessor,
            res: int,
            chunk_id: int
        ) -> None:
            source_tables: List[str] = []
            for schema, in_path in discovered_sources:
                view_name = f"view_{schema}_res{res}"
                conn_worker.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{in_path}')")
                source_tables.append(view_name)

            out_table = f"out_feature_store_res{res}"
            out_file = self.out_dir / f"feature_store_res{res}.parquet"

            logger.info(f"      -> [Worker {chunk_id}] Building Node Schema for Resolution {res}...")
            worker_proc.process_feature_store(
                source_tables=source_tables,
                output_table_name=out_table,
                resolution=res,
                target_conn=conn_worker
            )

            self.export_and_validate(
                conn=conn_worker,
                table_name=out_table,
                out_parquet=out_file,
                contract=contract,
                rule_tag="[REG-H3-SCH-02]",
                require_misc=False,
                strict_row_group=True
            )
            if bool(self.config["global.export_parquet"]):
                logger.info(
                    f"         [✔] Exported & Validated Spatial Feature Store: {out_file.name} | {format_dual_docker_telemetry()}"
                )

        self.run_multi_resolution_workers(
            FeatureStoreProcessor,
            [int(r) for r in target_resolutions],
            _worker_body,
            context_prefix=f"exec_fs_worker_{self.dag_id}"
        )
        self.finalize_audits(audit_fn=trigger_continuous_audits)
        logger.info("Spatial Feature Store successfully completed.")


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildFeatureStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()