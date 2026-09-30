# steps/step_0.py
# VERSION ID: ST050
import sys
import subprocess
import logging
import duckdb
import zipfile
import shutil
from pathlib import Path
from typing import Dict, Any

from config.settings import OVERTURE_SCHEMAS
from core.engine import get_duckdb_connection

logger = logging.getLogger(__name__)

def _ingest_gtfs_stib(config: Dict[str, Any], out_dir: Path, toi_name: str, min_lon: float, min_lat: float, max_lon: float, max_lat: float) -> None:
    logger.info("Ingesting local GTFS archive...")
    gtfs_zip = Path(str(config["step_0.gtfs_archive_path"]))
    operator_name = str(config["step_0.gtfs_operator_name"])
    
    if not gtfs_zip.exists():
        logger.error(f"GTFS archive not found at {gtfs_zip.as_posix()}")
        return
        
    temp_dir = Path(str(config["engine.temp_dir"])) / "gtfs_extract"
    temp_dir.mkdir(parents=True, exist_ok=True)
    
    try:
        # Secure extraction of target GTFS files
        with zipfile.ZipFile(gtfs_zip, 'r') as zip_ref:
            for file in ['stops.txt', 'shapes.txt', 'trips.txt', 'routes.txt']:
                zip_ref.extract(file, temp_dir)
                
        conn = get_duckdb_connection(config, context_id="gtfs_ingestion")
        
        # 1. Stops Modeling (Points)
        stops_file = out_dir / f"transit_stop_{toi_name}.parquet"
        stops_sql = f"""
            COPY (
                SELECT 
                    stop_id AS id,
                    ST_GeomFromText('POINT(' || stop_lon || ' ' || stop_lat || ')') AS geometry,
                    'transit' AS theme,
                    'stop' AS type,
                    1 AS version,
                    {{'xmin': CAST(stop_lon AS DOUBLE), 'ymin': CAST(stop_lat AS DOUBLE), 'xmax': CAST(stop_lon AS DOUBLE), 'ymax': CAST(stop_lat AS DOUBLE)}} AS bbox,
                    current_timestamp::VARCHAR AS update_time,
                    {{'operator': '{operator_name}', 'name': stop_name, 'stop_code': stop_code}} AS misc
                FROM read_csv_auto('{temp_dir.as_posix()}/stops.txt', header=true, ALL_VARCHAR=TRUE)
                WHERE CAST(stop_lon AS DOUBLE) BETWEEN {min_lon} AND {max_lon}
                  AND CAST(stop_lat AS DOUBLE) BETWEEN {min_lat} AND {max_lat}
            ) TO '{stops_file.as_posix()}' (FORMAT PARQUET);
        """
        conn.execute(stops_sql)
        res_stops = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{stops_file.as_posix()}')").fetchone()
        logger.info(f"   -> Successfully ingested GTFS Stops -> \033[1;92m{res_stops[0] if res_stops else 0}\033[0m entries extracted.")
        
        # 2. Routes Modeling (Linestrings via shapes.txt)
        routes_file = out_dir / f"transit_route_{toi_name}.parquet"
        routes_sql = f"""
            COPY (
                WITH shape_geoms AS (
                    SELECT shape_id,
                           ST_MakeLine(list(ST_Point(TRY_CAST(shape_pt_lon AS DOUBLE), TRY_CAST(shape_pt_lat AS DOUBLE)) ORDER BY TRY_CAST(shape_pt_sequence AS INTEGER))) AS geometry
                    FROM read_csv_auto('{temp_dir.as_posix()}/shapes.txt', header=true, ALL_VARCHAR=TRUE)
                    GROUP BY shape_id
                ),
                route_info AS (
                    SELECT DISTINCT t.shape_id, r.route_id, r.route_short_name, r.route_long_name, r.route_type
                    FROM read_csv_auto('{temp_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t
                    JOIN read_csv_auto('{temp_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON t.route_id = r.route_id
                ),
                master_routes AS (
                    SELECT 
                        r.route_id || '_' || s.shape_id AS id,
                        s.geometry,
                        'transit' AS theme,
                        'route' AS type,
                        1 AS version,
                        {{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry), 'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox,
                        current_timestamp::VARCHAR AS update_time,
                        {{'operator': '{operator_name}', 'route_short_name': r.route_short_name, 'route_long_name': r.route_long_name, 'route_type': CAST(r.route_type AS VARCHAR)}} AS misc
                    FROM shape_geoms s
                    JOIN route_info r ON s.shape_id = r.shape_id
                )
                SELECT * FROM master_routes
                WHERE bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}
            ) TO '{routes_file.as_posix()}' (FORMAT PARQUET);
        """
        conn.execute(routes_sql)
        res_routes = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{routes_file.as_posix()}')").fetchone()
        logger.info(f"   -> Successfully ingested GTFS Routes -> \033[1;92m{res_routes[0] if res_routes else 0}\033[0m entries extracted.")
        
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] GTFS Ingestion failed: {e}")
        raise e
    finally:
        if 'conn' in locals():
            conn.close()
        shutil.rmtree(temp_dir, ignore_errors=True)

def _download_overture(config: Dict[str, Any], out_dir: Path, toi_name: str, bbox_str: str) -> None:
    logger.info("Downloading remote Overture Maps geometries...")
    
    try:
        release_version = str(config["step_0.overture_release"])
    except KeyError:
        release_version = ""
        
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if not s.startswith("transit_") and bool(config[f"step_0.{s}"])]
    
    if not schemas_to_run:
        logger.warning("No Overture schemas activated in settings.ini.")
        return

    for schema in schemas_to_run:
        theme, overture_type = schema.split('_', 1)
        out_file = out_dir / f"{schema}_{toi_name}.parquet"
        
        log_msg = f"   -> Downloading '{schema}' for BBOX: {bbox_str}"
        if release_version:
            log_msg += f" (Pinned Release: {release_version})"
        logger.info(log_msg)
        
        cmd = [
            "overturemaps", "download",
            "--bbox", bbox_str,
            "--type", overture_type,
            "-f", "geoparquet",
            "-o", str(out_file)
        ]
        
        if release_version:
            cmd.extend(["--release", release_version])
        
        try:
            subprocess.run(cmd, check=True)
            if not out_file.exists():
                logger.warning(f"No data found for {schema} in the specified BBOX. Skipping.")
                continue
            res = duckdb.query(f"SELECT COUNT(*) FROM read_parquet('{out_file.as_posix()}')").fetchone()
            count = res[0] if res else 0
            logger.info(f"      Successfully downloaded {schema} -> \033[1;92m{count}\033[0m entries extracted.")
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to download {schema} via Overture Maps CLI: {str(e)}")
            raise e

def run_step_0(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_0.enabled"]):
        logger.info("Step 0 (Download & Ingestion) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 0: Raw Network Extraction & GTFS Integration.")

    toi_name = str(config["global.toi_name"])
    toi = config["global.toi"]
    if not toi or not isinstance(toi, list) or len(toi) != 4:
        logger.error("[GLOBAL-ARC-25] Invalid or missing 'global.toi' bounding box in config.")
        sys.exit(1)
        
    min_lon, min_lat, max_lon, max_lat = toi
    bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    
    out_dir = run_dir / "step_0"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # Modular Execution (Overture and/or GTFS)
    if bool(config["step_0.overture_enabled"]):
        _download_overture(config, out_dir, toi_name, bbox_str)
        
    if bool(config["step_0.gtfs_stib_enabled"]):
        _ingest_gtfs_stib(config, out_dir, toi_name, min_lon, min_lat, max_lon, max_lat)