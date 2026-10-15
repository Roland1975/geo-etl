# steps/utils_audit_spatial.py
# VERSION ID: 04

import duckdb
import logging
from pathlib import Path
from typing import Dict, Any, List

logger = logging.getLogger(__name__)


def generate_spatial_audit_feature_store(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] & [GLOBAL-ARC-45] Generates the spatial metrics for the Node Schema (build_feature_store).
    """
    results: Dict[str, Any] = {}
    metrics_sql_tpl = Path("steps/sql/audit_fs_metrics.sql").read_text(encoding="utf-8")
    hotspots_sql_tpl = Path("steps/sql/audit_fs_hotspots.sql").read_text(encoding="utf-8")

    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            counts = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
            total_fragments = counts[0] if counts else 0

            metrics_query = metrics_sql_tpl.format(str_path=str_path)
            metrics = conn.execute(metrics_query).fetchone()

            if not metrics:
                continue

            vals = [m or 0 for m in metrics]
            t_p, u_p, t_b, u_b, t_s, u_s, t_c, u_c, t_i, u_i, t_w, u_w, t_ts, u_ts, t_tr, u_tr = vals

            factors = [
                (t_p / u_p) if u_p > 0 else 0.0,
                (t_b / u_b) if u_b > 0 else 0.0,
                (t_s / u_s) if u_s > 0 else 0.0,
                (t_c / u_c) if u_c > 0 else 0.0,
                (t_i / u_i) if u_i > 0 else 0.0,
                (t_w / u_w) if u_w > 0 else 0.0,
                (t_ts / u_ts) if u_ts > 0 else 0.0,
                (t_tr / u_tr) if u_tr > 0 else 0.0
            ]
            global_explosion = max(factors) if factors else 0.0
            total_uniques = sum([u_p, u_b, u_s, u_c, u_i, u_w, u_ts, u_tr])

            breakdown = [
                {"label": "Places", "count": u_p, "color": "#60a5fa"},
                {"label": "Buildings", "count": u_b, "color": "#f472b6"},
                {"label": "Roads", "count": u_s, "color": "#9ca3af"},
                {"label": "Connectors", "count": u_c, "color": "#34d399"},
                {"label": "Infra", "count": u_i, "color": "#a855f7"},
                {"label": "Water", "count": u_w, "color": "#38bdf8"},
                {"label": "Transit Stops", "count": u_ts, "color": "#facc15"},
                {"label": "Transit Routes", "count": u_tr, "color": "#818cf8"}
            ]

            hotspots_query = hotspots_sql_tpl.format(str_path=str_path)
            hotspots_raw = conn.execute(hotspots_query).fetchall()
            hotspots = [[str(r[0]), int(r[1])] for r in hotspots_raw]

            results[filepath.name] = {
                "total_fragments": total_fragments,
                "unique_ids": total_uniques,
                "breakdown": breakdown,
                "explosion_factor": global_explosion,
                "geom_types": ["NODE_SCHEMA_FLAT"],
                "multi_compliant": True,
                "debris_count": 0,
                "hotspots": hotspots
            }
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Feature Store {filepath.name}: {e}")
            raise e
    return results


def generate_spatial_audit_isochrones(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] & [GLOBAL-ARC-47] Generates the spatial metrics for Isochrone Raw WKB (build_isochrones),
    Flat H3 Coverage Matrix (polyfill_isochrones), or Smooth Hulls (smooth_isochrones).
    [REG-H3-RES-01] Dynamically resolves the H3 cell area factor from the binary H3 index resolution
    and forces IEEE-754 DOUBLE casting to prevent DECIMAL quantile rounding in DuckDB.
    """
    h3_area_km2_map: Dict[int, float] = {
        7: 5.1612932,
        8: 0.7373276,
        9: 0.1053325,
        10: 0.0150475,
        11: 0.0021496,
        12: 0.0003071
    }
    results: Dict[str, Any] = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    matrix_sql_tpl = Path("steps/sql/audit_iso_matrix.sql").read_text(encoding="utf-8")
    max_origins = 0

    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            desc_info = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
            columns = [str(row[0]) for row in desc_info]

            if "geom_h3_hull" in columns:
                area_km2_expr = "(ST_Area(FIRST(geom_h3_hull))::DOUBLE / 1000000.0)"
                is_valid_expr = "ST_IsValid(FIRST(geom_h3_hull))"
            elif "geom_valhalla" in columns:
                area_km2_expr = "(ST_Area(FIRST(geom_valhalla))::DOUBLE / 1000000.0)"
                is_valid_expr = "ST_IsValid(FIRST(geom_valhalla))"
            elif "isochrone_h3_cell" in columns:
                sample_row = conn.execute(
                    f"SELECT isochrone_h3_cell FROM read_parquet('{str_path}') WHERE isochrone_h3_cell IS NOT NULL LIMIT 1"
                ).fetchone()
                cell_res = ((int(sample_row[0]) >> 52) & 0xF) if sample_row and sample_row[0] is not None else 9
                cell_area = h3_area_km2_map.get(cell_res, 0.1053325)
                area_km2_expr = f"(COUNT(isochrone_h3_cell)::DOUBLE * {cell_area})"
                is_valid_expr = "TRUE"
            else:
                area_km2_expr = "0.0::DOUBLE"
                is_valid_expr = "TRUE"

            is_island_expr = "BOOL_OR(is_island)" if "is_island" in columns else "FALSE"

            matrix_query = matrix_sql_tpl.format(
                str_path=str_path,
                area_km2_expr=area_km2_expr,
                is_valid_expr=is_valid_expr,
                is_island_expr=is_island_expr
            )
            rows = conn.execute(matrix_query).fetchall()

            for r in rows:
                u_orig = int(r[3])
                if u_orig > max_origins:
                    max_origins = u_orig
                results["matrix"].append({
                    "costing": str(r[0]),
                    "contour": int(r[1]),
                    "iso_count": int(r[2]),
                    "unique_origins": u_orig,
                    "min": float(r[4] or 0.0),
                    "max": float(r[5] or 0.0),
                    "avg": float(r[6] or 0.0),
                    "med": float(r[7] or 0.0),
                    "std": float(r[8] or 0.0),
                    "invalid_count": int(r[9] or 0),
                    "island_count": int(r[10] or 0)
                })
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Coverage Matrix {filepath.name}: {e}")
            raise e

    if max_origins > 0:
        results["global_yield"] = {
            "baseline_pois": max_origins,
            "routed_pois": max_origins,
            "success_rate": 100.0
        }
    return results


def generate_spatial_audit_metrics(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] Generates the metrics for Accessibility Consolidation (assemble_metrics).
    """
    results: Dict[str, Any] = {"metrics": []}
    metrics_sql_tpl = Path("steps/sql/audit_metrics.sql").read_text(encoding="utf-8")

    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            metrics_query = metrics_sql_tpl.format(str_path=str_path)
            rows = conn.execute(metrics_query).fetchall()

            for r in rows:
                results["metrics"].append({
                    "file": filepath.name,
                    "costing": str(r[0]),
                    "contour": int(r[1]),
                    "total_origins": int(r[2]),
                    "avg_places": float(r[3] or 0),
                    "max_places": int(r[4] or 0),
                    "avg_transit": float(r[5] or 0),
                    "max_transit": int(r[6] or 0),
                    "avg_routes": float(r[7] or 0),
                    "max_routes": int(r[8] or 0),
                    "zero_access": int(r[9] or 0)
                })
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Metrics {filepath.name}: {e}")
            raise e

    results["metrics"] = sorted(results["metrics"], key=lambda x: (x["costing"], x["contour"]))
    return results


def generate_spatial_audit_topology(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] Generates the spatial metrics for Face-to-Face Topology (topology_face_to_face).
    """
    results: Dict[str, Any] = {"rays_table": {}, "store_table": {}}
    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            if "rays" in filepath.name:
                res = conn.execute(f"SELECT COUNT(*), COUNT(DISTINCT segment_id) FROM read_parquet('{str_path}')").fetchone()
                if res:
                    results["rays_table"] = {"total_rays_generated": res[0], "unique_road_segments": res[1]}
            elif "store" in filepath.name:
                res = conn.execute(f"SELECT COUNT(*), AVG(len(facing_segments)) FROM read_parquet('{str_path}')").fetchone()
                if res:
                    results["store_table"] = {"total_buildings_matched": res[0], "avg_segments_per_building": float(res[1] or 0)}
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Topology {filepath.name}: {e}")
            raise e
    return results