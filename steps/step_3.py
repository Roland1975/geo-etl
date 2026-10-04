# steps/step_3.py
# VERSION ID: 02
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.logic_step_3 import Step3Processor
from core.parquet_contracts import ParquetContractValidator
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run_step_3(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-H3-SCH-02] Spatial Feature Store Generation (Node Schema).
    Pivots the architecture to a spatial primary key (h3_index) via vector arrays.
    """
    if not bool(config["step_3.enabled"]):
        logger.info("Step 3 is disabled. Skipping.")
        return

    logger.info("🧩 Starting Step 3: Spatial Feature Store (Node Schema)")
    
    input_dir = Path(str(config["step_3.input_dir"]))
    out_dir = run_dir / "step_3"
    out_dir.mkdir(parents=True, exist_ok=True)
    toi_name = str(config["global.toi_name"])
    
    context_id = "step3_feature_store"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step3Processor(conn)

    try:
        # [BUGFIX] Lecture de la nouvelle variable découplée pour ignorer la res 8
        target_resolutions = config["step_3.target_resolutions"]
        if not isinstance(target_resolutions, list) or not target_resolutions:
            raise ValueError("[GLOBAL-ARC-25] step_3.target_resolutions must be a non-empty list.")
        
        # Identify valid parquet files from Step 2
        source_tables = []
        for schema in OVERTURE_SCHEMAS:
            if not bool(config[f"step_3.{schema}"]):
                continue
                
            input_files = list(input_dir.glob(f"{schema}_*.parquet"))
            if not input_files:
                continue
                
            in_path = input_files[0].as_posix()
            view_name = f"view_{schema}"
            # Create a localized view to abstract paths for the processor
            conn.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{in_path}')")
            source_tables.append(view_name)
        
        logger.info(f"   -> Processing {len(source_tables)} active schemas into Unified Spatial Node Schema across {len(target_resolutions)} resolutions...")
        
        for res in target_resolutions:
            out_table = f"out_feature_store_res{res}"
            out_file = out_dir / f"feature_store_res{res}_{toi_name}.parquet"
            
            logger.info(f"      -> Building Node Schema for Resolution {res}...")
            processor.process_feature_store(
                source_tables=source_tables,
                output_table_name=out_table,
                resolution=int(res)
            )
            
            if bool(config["global.export_parquet"]):
                conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
                logger.info(f"         [✔] Exported Spatial Feature Store: {out_file.name}")
                
                # [GLOBAL-ARC-27] Enforce Data Contract via Fail-Fast
                contract = ParquetContractValidator.get_node_schema_contract()
                ParquetContractValidator.validate_file(conn, out_file, contract, require_misc=False, rule_tag="[REG-H3-SCH-02]")
                logger.info("         [✔] Data Contract [REG-H3-SCH-02] validated successfully.")

    except Exception as e:
        logger.error(f"Failed during Step 3 execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Step 3 Spatial Feature Store successfully completed.")

    logger.info("Starting automated QGIS Workspace generation for Step 3 (Feature Store)...")
    conn_qgis = get_duckdb_connection(config, context_id="step3_qgis")
    try:
        for res in target_resolutions:
            generator = QGISWorkspaceGenerator(
                conn=conn_qgis,
                step4_dir=out_dir, 
                toi_name=toi_name,
                costing_models=[],
                contours=[],
                h3_resolution=int(res),
                sample_size=int(config["ui_qgis.sample_size"])
            )
            # [UI-QGIS-10] Safely check for method presence
            if hasattr(generator, "generate_feature_store_workspaces"):
                files_generated = generator.generate_feature_store_workspaces(out_dir, "step_3")
                logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS Feature Store workspace(s) for Res {res} in {out_dir / 'workspaces'}.")
            else:
                logger.warning("QGISWorkspaceGenerator.generate_feature_store_workspaces method not yet implemented. Skipping UI generation.")
            
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspaces for Step 3: {str(e)}")
        raise e
    finally:
        conn_qgis.close()