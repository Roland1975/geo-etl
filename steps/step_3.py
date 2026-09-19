# steps/step_3.py
# VERSION ID: ST332
import logging
from pathlib import Path
from typing import Dict, Any
from core.engine import get_duckdb_connection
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
    
    try:
        toi_bbox = config["global.toi"]
        minx, miny, maxx, maxy = toi_bbox[0], toi_bbox[1], toi_bbox[2], toi_bbox[3]
        
        prune_area = float(config["step_3.prune_debris_area_m2"])
        prune_length = float(config["step_3.prune_debris_length_m"])
        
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
            
            logger.info(f"   -> Processing {schema} (Clipping & Pruning)...")
            
            # 1. Spatial Intersection (Generates Fragments)
            query_clip = f"""
                CREATE OR REPLACE TEMP TABLE temp_clipped AS 
                SELECT 
                    * EXCLUDE(geometry),
                    ST_Intersection(geometry, ST_GeomFromWKB(?::BLOB)) AS geometry
                FROM read_parquet('{in_path}')
                WHERE ST_Intersects(geometry, ST_GeomFromWKB(?::BLOB));
            """
            conn.execute(query_clip, [toi_lambert_wkb, toi_lambert_wkb])
            
            # 2. [REG-GEO-PRN-01] Conditional Micro-Debris Pruning
            # Cast ST_GeometryType to VARCHAR and use ILIKE to prevent BinderExceptions
            query_prune = f"""
                CREATE OR REPLACE TEMP TABLE temp_pruned AS
                SELECT * FROM temp_clipped
                WHERE ST_IsEmpty(geometry) = false
                AND (
                    CASE 
                        WHEN ST_GeometryType(geometry)::VARCHAR ILIKE '%POLYGON%' THEN ST_Area(geometry) >= {prune_area}
                        WHEN ST_GeometryType(geometry)::VARCHAR ILIKE '%LINESTRING%' THEN ST_Length(geometry) >= {prune_length}
                        ELSE TRUE
                    END
                );
            """
            conn.execute(query_prune)
            
            # 3. Export to GeoParquet
            if bool(config["global.export_parquet"]):
                conn.execute(f"""
                    COPY temp_pruned TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD');
                """)
                logger.info(f"      [✔] Exported Pruned GeoParquet: {out_file.name}")
                
            conn.execute("DROP TABLE temp_clipped")
            conn.execute("DROP TABLE temp_pruned")
            
    except Exception as e:
        logger.error(f"Failed during Step 3 execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Step 3 Spatial Clipping successfully completed.")