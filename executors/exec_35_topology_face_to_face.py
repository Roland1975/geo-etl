# executors/exec_35_topology_face_to_face.py
# VERSION ID: 06

import logging
import ast
import json
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_35_topology_face_to_face import TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class TopologyFaceToFaceExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE] & [GLOBAL-ARC-31] Street-to-Building Topology.
    Agnostic execution driven by BaseExecutor.
    Scans inputs_dict for 'transportation_segment' and 'buildings_building' schemas [REG-GEO-02].
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Street-to-Building Topology (Face-to-Face) under alias '{self.alias_name}'")

        try:
            raw_params = self.config[f"{self.alias_name}.road_parameters"]
            if isinstance(raw_params, str):
                try:
                    road_params = json.loads(raw_params)
                except Exception:
                    road_params = ast.literal_eval(raw_params)
            else:
                road_params = raw_params
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise e

        road_file = self.find_upstream_file(f"transportation_segment_{self.toi_name}.parquet")
        bld_file = self.find_upstream_file(f"buildings_building_{self.toi_name}.parquet")

        out_table_a = "out_table_a_rays"
        out_table_b = "out_table_b_store"
        out_parquet_a = self.out_dir / f"face_to_face_rays_{self.toi_name}.parquet"
        out_parquet_b = self.out_dir / f"face_to_face_store_{self.toi_name}.parquet"

        context_id = f"exec_topo_{self.alias_name}"
        conn = get_duckdb_connection(self.config, context_id=context_id)
        processor = TopologyProcessor(conn)

        try:
            if not road_file or not bld_file:
                logger.warning("[GLOBAL-ARC-14] Missing upstream inputs. Generating Empty State contracts for Topology.")
                road_expr = "SELECT * FROM (VALUES (NULL)) WHERE 1=0"
                bld_expr = "SELECT * FROM (VALUES (NULL)) WHERE 1=0"
            else:
                road_expr = f"read_parquet('{road_file.as_posix()}')"
                bld_expr = f"read_parquet('{bld_file.as_posix()}')"

            processor.process_face_to_face(
                road_expr=road_expr,
                bld_expr=bld_expr,
                out_table_a=out_table_a,
                out_table_b=out_table_b,
                road_params=road_params
            )

            if bool(self.config["global.export_parquet"]):
                logger.info("Exporting Topology Tables to Parquet...")

            contract_a = ParquetContractValidator._get_contract("exec_35_topology_face_to_face", feature_type="rays")
            contract_b = ParquetContractValidator._get_contract("exec_35_topology_face_to_face", feature_type="store")

            count_a = self.export_and_validate(
                conn=conn,
                table_name=out_table_a,
                out_parquet=out_parquet_a,
                contract=contract_a,
                rule_tag="[GLOBAL-ARC-36]",
                require_misc=False
            )
            count_b = self.export_and_validate(
                conn=conn,
                table_name=out_table_b,
                out_parquet=out_parquet_b,
                contract=contract_b,
                rule_tag="[GLOBAL-ARC-36]",
                require_misc=False
            )

            logger.info(
                f"Successfully processed Topology -> Rays (Table A): \033[1;92m{count_a}\033[0m | "
                f"Store (Table B): \033[1;92m{count_b}\033[0m"
            )

        except Exception as e:
            logger.error(f"Critical execution error in Topology Thread: {e}")
            raise e
        finally:
            conn.close()

        self.finalize_audits(audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    TopologyFaceToFaceExecutor(config, run_dir, alias_name, inputs_dict).execute()