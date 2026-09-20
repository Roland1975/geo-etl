# steps/step_3.py
# VERSION ID: ST341
import logging
from pathlib import Path
from typing import Dict, Any
from core.engine import get_duckdb_connection
from core.qgis_generator import QGISWorkspaceGenerator
from core.logic_step_3 import Step3Processor
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run_step_3(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-GEO-PRN-01] Spatial Clipping & Topological Pruning (1-N Fragmentation).
    Uses conditional spatial evaluation to prune micro-debris without destroying mixed geometries.
    """
    if not bool(config["step_3.enabled"]):
        logger.info("Step 3 is disabled. Skipping.")
        return

    logger.info("✂️  Starting Step 3: Spatial Clipping & Micro-Debris Pruning")
    
    input_dir = Path(str(config["step_3.input_dir"]))
    out_dir = run_dir / "step_3"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    context_id = "step3_clip"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step3Processor(conn)
    
    try:
        prune_area = float(config["step_3.prune_debris_area_m2"])
        prune_length = float(config["step_3.prune_debris_length_m"])
        
        try:
            h3_resolutions = config["step_1.h3_resolutions"]
        except KeyError:
            h3_resolutions = [8, 9, 10]
        base_res = h3_resolutions[0] if isinstance(h3_resolutions, list) and h3_resolutions else 8
        
        toi_bbox = config["global.toi"]
        minx, miny, maxx, maxy = toi_bbox[0], toi_bbox[1], toi_bbox[2], toi_bbox[3]
        toi_wkt = f"POLYGON(({minx} {miny}, {maxx} {miny}, {maxx} {maxy}, {minx} {maxy}, {minx} {miny}))"
        
        # [REG-GEO-01] Dynamic reprojection of TOI to Lambert 2008 (EPSG:3812) for metric operations
        conn.execute(f"""
            CREATE TEMP TABLE temp_toi AS 
            SELECT ST_Transform(ST_GeomFromText('{toi_wkt}'), 'EPSG:4326', 'EPSG:3812') AS geom
        """)
        
        # Strict Mypy compliance: handling potential None return from fetchone()
        row = conn.execute("SELECT ST_AsWKB(geom) FROM temp_toi").fetchone()
        if not row:
            raise ValueError("Failed to project TOI bounding box to Lambert 2008.")
        toi_lambert_wkb = row[0]
        
        for schema in OVERTURE_SCHEMAS:
            if not bool(config[f"step_3.{schema}"]):
                continue
                
            input_files = list(input_dir.glob(f"{schema}_*.parquet"))
            if not input_files:
                logger.warning(f"No input Parquet files found for schema {schema} in {input_dir}. Skipping.")
                continue
                
            in_path = input_files[0].as_posix()
            base_name = input_files[0].stem
            out_file = out_dir / f"{base_name}_clipped.parquet"
            out_table = f"out_clip_{schema}"
            
            logger.info(f"   -> Processing {schema} (1-N Fragmentation & Pruning)...")
            
            # [GLOBAL-ARC-10] Fetch exact geometry types to enforce contract dynamically
            types_res = conn.execute(f"SELECT DISTINCT ST_GeometryType(geometry) FROM read_parquet('{in_path}') WHERE geometry IS NOT NULL").fetchall()
            geom_types = set([str(r[0]).upper() for r in types_res if r[0]])
            
            if len(geom_types) > 1:
                expected_geom = "GEOMETRY"
            elif len(geom_types) == 1:
                expected_geom = list(geom_types)[0]
                if "POLYGON" in expected_geom and not expected_geom.startswith("MULTI"): expected_geom = "MULTIPOLYGON"
                if "LINE" in expected_geom and not expected_geom.startswith("MULTI"): expected_geom = "MULTILINESTRING"
                if "POINT" in expected_geom and not expected_geom.startswith("MULTI"): expected_geom = "MULTIPOINT"
            else:
                expected_geom = "GEOMETRY"
            
            processor.process_clipping(
                source_expression=f"read_parquet('{in_path}')",
                output_table_name=out_table,
                resolution=base_res,
                expected_geom_type=expected_geom,
                prune_area=prune_area,
                prune_length=prune_length
            )
            
            if bool(config["global.export_parquet"]):
                conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
                logger.info(f"      [✔] Exported Pruned GeoParquet: {out_file.name}")
            
    except Exception as e:
        logger.error(f"Failed during Step 3 execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Step 3 Spatial Clipping successfully completed.")

    logger.info("Starting automated QGIS Workspace generation for Step 3 (Fragmentation)...")
    conn_qgis = get_duckdb_connection(config, context_id="step3_qgis")
    try:
        generator = QGISWorkspaceGenerator(
            conn=conn_qgis,
            step4_dir=out_dir, 
            toi_name=str(config["global.toi_name"]),
            costing_models=[],
            contours=[],
            h3_resolution=base_res
        )
        files_generated = generator.generate_fragmentation_workspaces(out_dir)
        logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS fragmentation workspace(s) in {out_dir / 'workspaces'}.")
    except Exception as e:
        # [GLOBAL-ARC-27] Enforce Fail Fast if generation crashes
        logger.error(f"Failed to generate QGIS workspaces for Step 3: {str(e)}")
        raise e
    finally:
        conn_qgis.close()