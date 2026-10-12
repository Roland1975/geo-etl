# executors/exec_27_build_spatial_lookups.py
# VERSION ID: 02
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_27_build_spatial_lookups import SpatialLookupsProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Spatial Lookups Generator.
    Agnostic execution targeting 'buildings_building' and 'addresses_address'.
    """
    logger.info(f"Starting Executor: Spatial Lookups Generator under alias '{alias_name}'.")
    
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
    
    context_id = f"exec_lookups_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = SpatialLookupsProcessor(conn)

    targets = {
        "buildings_building": "building_to_h3",
        "addresses_address": "address_to_h3"
    }

    try:
        for schema, lookup_type in targets.items():
            src_file = None
            for dep_dir in inputs_dict.values():
                candidate = dep_dir / f"{schema}_{toi_name}.parquet"
                if candidate.exists():
                    src_file = candidate
                    break 
            
            if not src_file:
                logger.warning(f"Source file for {schema} not found in upstream dependencies. Skipping lookup generation.")
                continue

            view_name = f"view_{schema}"
            conn.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{src_file.as_posix()}')")
            
            out_table = f"out_{lookup_type}"
            out_file = out_dir / f"lookups_{lookup_type}_{toi_name}.parquet"
            
            logger.info(f"   -> Building Vertical Spatial Lookup: {lookup_type}...")
            processor.process_lookups(view_name, out_table, resolution)
            
            export_pq = bool(config["global.export_parquet"])
            if export_pq:
                conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
                
                contract = ParquetContractValidator._get_contract("exec_27_build_spatial_lookups", feature_type=lookup_type)
                ParquetContractValidator.validate_file(conn, out_file, contract, require_misc=False)

        exported_files = list(out_dir.glob("*.parquet"))
        trigger_continuous_audits(config, run_dir, alias_name, exported_files)

    except Exception as e:
        logger.error(f"Failed during Spatial Lookups execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Spatial Lookups successfully completed.")