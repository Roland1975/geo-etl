# executors/exec_35_topology_face_to_face.py
# VERSION ID: 05
import logging
import ast
import json
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_35_topology_face_to_face import TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Street-to-Building Topology.
    Agnostic execution: fully driven by its dynamically assigned 'alias_name'.
    Scans inputs_dict for 'transportation_segment' and 'buildings_building' schemas.
    """
    logger.info(f"Starting Executor: Street-to-Building Topology (Face-to-Face) under alias '{alias_name}'")

    try:
        toi_name = str(config["global.toi_name"])

        raw_params = config[f"{alias_name}.road_parameters"]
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

    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    road_file = None
    bld_file = None

    for dep_dir in inputs_dict.values():
        if not road_file:
            candidate_road = dep_dir / f"transportation_segment_{toi_name}.parquet"
            if candidate_road.exists():
                road_file = candidate_road
        if not bld_file:
            candidate_bld = dep_dir / f"buildings_building_{toi_name}.parquet"
            if candidate_bld.exists():
                bld_file = candidate_bld

    out_table_a = "out_table_a_rays"
    out_table_b = "out_table_b_store"
    out_parquet_a = out_dir / f"face_to_face_rays_{toi_name}.parquet"
    out_parquet_b = out_dir / f"face_to_face_store_{toi_name}.parquet"

    context_id = f"exec_topo_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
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

        res_a = conn.execute(f"SELECT COUNT(*) FROM {out_table_a}").fetchone()
        res_b = conn.execute(f"SELECT COUNT(*) FROM {out_table_b}").fetchone()
        count_a = res_a[0] if res_a else 0
        count_b = res_b[0] if res_b else 0

        # [GLOBAL-ARC-25] & [GLOBAL-ARC-43] Strict lookup & Parquet Writer Throttling
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            row_group_clause = (
                f", ROW_GROUP_SIZE {int(config['global.parquet_row_group_size'])}"
                if "global.parquet_row_group_size" in config
                else ""
            )
            logger.info("Exporting Topology Tables to Parquet...")
            conn.execute(
                f"COPY {out_table_a} TO '{out_parquet_a.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD'{row_group_clause})"
            )
            conn.execute(
                f"COPY {out_table_b} TO '{out_parquet_b.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD'{row_group_clause})"
            )

            # [GLOBAL-ARC-36] Zero Trust Pre-Export Validation
            contract_a = ParquetContractValidator._get_contract("exec_35_topology_face_to_face", feature_type="rays")
            contract_b = ParquetContractValidator._get_contract("exec_35_topology_face_to_face", feature_type="store")

            if contract_a:
                ParquetContractValidator.validate_file(
                    conn, out_parquet_a, contract_a, require_misc=False, rule_tag="[GLOBAL-ARC-36]"
                )
            if contract_b:
                ParquetContractValidator.validate_file(
                    conn, out_parquet_b, contract_b, require_misc=False, rule_tag="[GLOBAL-ARC-36]"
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

    exported_files = sorted(out_dir.glob("*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)