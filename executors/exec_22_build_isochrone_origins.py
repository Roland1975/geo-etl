# executors/exec_22_build_isochrone_origins.py
# VERSION ID: 02
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_22_build_isochrone_origins import IsochroneOriginsProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Routing Origins Preparator.
    Determines mathematically precise routing centroids from eligible transportation networks.
    """
    logger.info(f"Starting Executor: Routing Origins Preparator under alias '{alias_name}'.")
    
    try:
        toi_name = str(config["global.toi_name"])
        resolutions = config["global.h3_resolutions"]
        if not resolutions:
            raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions is empty.")
        resolution = int(resolutions[0])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise
        
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    context_id = f"exec_origins_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = IsochroneOriginsProcessor(conn)

    try:
        source_tables = {}
        for schema in ["transportation_segment", "transit_route"]:
            for dep_dir in inputs_dict.values():
                candidate = dep_dir / f"{schema}_{toi_name}.parquet"
                if candidate.exists():
                    view_name = f"view_{schema}"
                    conn.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{candidate.as_posix()}')")
                    source_tables[schema] = view_name
                    break 
        
        out_table = "out_routing_origins"
        out_file = out_dir / f"routing_origins_{toi_name}.parquet"
        
        processor.process_origins(source_tables=source_tables, output_table_name=out_table, resolution=resolution)
        
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            
            contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
            ParquetContractValidator.validate_file(conn, out_file, contract, require_misc=False, rule_tag="[GLOBAL-ARC-36]")

        exported_files = list(out_dir.glob("*.parquet"))
        trigger_continuous_audits(config, run_dir, alias_name, exported_files)

    except Exception as e:
        logger.error(f"Failed during Routing Origins execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Routing Origins generation successfully completed.")