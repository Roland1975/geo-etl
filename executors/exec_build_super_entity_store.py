# executors/exec_build_super_entity_store.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_super_entity_store import SuperEntityStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits

logger = logging.getLogger(__name__)


class BuildSuperEntityStoreExecutor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36] & [GLOBAL-ARC-43]
    DAG Stage 18: SuperEntity & SuperPOI Consolidation Executor (Dual-Table C3).
    Generates super_entities_atomic.parquet and super_sites_consolidated.parquet.
    """
    def _discover_inputs(self) -> Tuple[Dict[str, str], Optional[str], Optional[str]]:
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=[
                "buildings_building",
                "base_land_use",
                "addresses_address",
                "places_place",
                "transit_stop",
                "base_water",
                "transportation_segment",
                "transit_route",
            ],
            dep_id="filter_entity_store"
        )
        div_file = self.find_upstream_file("division_h3_res9_bridge.parquet")
        div_expr = f"read_parquet('{div_file.as_posix()}')" if div_file else None

        topo_file = self.find_upstream_file("face_to_face_store.parquet")
        topo_expr = f"read_parquet('{topo_file.as_posix()}')" if topo_file else None
        return flt_tables, div_expr, topo_expr

    def execute(self) -> None:
        logger.info(f"Starting Executor: SuperEntity & SuperPOI Store (Dual-Table) under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.matching_radii_m"]
            _ = self.config[f"{self.dag_id}.scoring_weights"]
            _ = self.config[f"{self.dag_id}.lexical_similarity_threshold"]
            _ = self.config[f"{self.dag_id}.street_prefixes_fr_nl"]
            _ = self.config[f"{self.dag_id}.street_suffixes_nl"]
            _ = self.config[f"{self.dag_id}.semantic_fusion_domains"]
            _ = self.config[f"{self.dag_id}.semantic_hosting_categories"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise

        flt_tables, div_expr, topo_expr = self._discover_inputs()
        contract_atomic = ParquetContractValidator.get_super_entities_atomic_contract()
        contract_sites = ParquetContractValidator.get_super_sites_consolidated_contract()

        out_atomic_table = "out_super_entities_atomic"
        out_sites_table = "out_super_sites_consolidated"
        out_atomic_pq = self.out_dir / "super_entities_atomic.parquet"
        out_sites_pq = self.out_dir / "super_sites_consolidated.parquet"

        with self.managed_processor(SuperEntityStoreProcessor, context_id=f"exec_{self.dag_id}") as (conn, processor):
            processor.process_super_entities(
                flt_tables=flt_tables,
                div_bridge_expr=div_expr,
                topo_store_expr=topo_expr,
                out_atomic_table=out_atomic_table,
                out_sites_table=out_sites_table
            )

            cnt_atomic = self.export_and_validate(
                conn=conn,
                table_name=out_atomic_table,
                out_parquet=out_atomic_pq,
                contract=contract_atomic,
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_cell, entity_role, entity_id",
                strict_row_group=True
            )
            cnt_sites = self.export_and_validate(
                conn=conn,
                table_name=out_sites_table,
                out_parquet=out_sites_pq,
                contract=contract_sites,
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_cell, site_type, site_id",
                strict_row_group=True
            )
            logger.info(
                f"Successfully built SuperEntity Store -> \033[1;92m{cnt_atomic}\033[0m atomic entities & "
                f"\033[1;92m{cnt_sites}\033[0m consolidated sites saved. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="super_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildSuperEntityStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()