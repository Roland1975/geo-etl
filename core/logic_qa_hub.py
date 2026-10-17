# core/logic_qa_hub.py
# VERSION ID: 30

import json
import logging
import duckdb
from pathlib import Path
from typing import Dict, Any, Optional, List

from core.utils_qa_hub import (
    _h3_to_polygon_wkt,
    _extract_poi_semantics,
    _extract_building_semantics,
    extract_origin_triple_geojson
)
from core.udfs_spatial import safe_register_udf
from core.base_processor import BaseProcessor

logger = logging.getLogger(__name__)

__all__ = [
    "_h3_to_polygon_wkt",
    "_extract_poi_semantics",
    "_extract_building_semantics",
    "extract_origin_triple_geojson",
    "QAHubExtractor"
]


class QAHubExtractor(BaseProcessor):
    """
    [UI-PORTAL-02] & [GLOBAL-ARC-31] QA Hub & Spoke MVC Extractor inheriting BaseProcessor.
    [GLOBAL-ARC-45] Strict Flat Relational Schema compliance (Zero LIST/ARRAY, Zero UNNEST).
    [GLOBAL-ARC-47] Supports decoupled Isochrone stages (build_isochrones, polyfill_isochrones, smooth_isochrones).
    [REG-H3-RES-01] Agnostic resolution support via origin_h3_cell and active_res.
    [REG-FLT-DEDUP-01] Reconciles master entities and siblings_ids for POIs and Transit Stops.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        safe_register_udf(self.conn, "h3_to_polygon_wkt", _h3_to_polygon_wkt, [int], str, null_handling="special")
        
    def _fetch_entities(
        self,
        target_table_path: Optional[Path],
        matrix_file: Path,
        fs_file: Path,
        cell_col: str,
        origin_h3: int,
        theme: str,
        expected_count: int,
        sql_tpl: str
    ) -> List[Any]:
        if expected_count == 0 or not target_table_path or not target_table_path.exists():
            return []
        try:
            tbl_desc = self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{target_table_path.as_posix()}')").fetchall()
            tbl_cols = [str(r[0]) for r in tbl_desc]
        except duckdb.Error:
            tbl_cols = []

        join_cond = (
            "t.id = a.entity_id OR list_contains(COALESCE(t.siblings_ids, []::VARCHAR[]), a.entity_id)"
            if "siblings_ids" in tbl_cols
            else "t.id = a.entity_id"
        )
        query = sql_tpl.format(
            matrix_file_path=matrix_file.as_posix(),
            fs_file_path=fs_file.as_posix(),
            cell_col=cell_col,
            origin_h3=origin_h3,
            theme=theme,
            target_table_path=target_table_path.as_posix(),
            join_cond=join_cond
        )
        try:
            return self.conn.execute(query).fetchall()
        except duckdb.Error as e:
            logger.warning(f"[UI-PORTAL-02] Failed to query semantics natively for {theme}: {e}")
            return []

    def extract_hub_context(
        self,
        run_dir: Path,
        role_dirs: Dict[str, Path],
        toi_name: str,
        costing: str = "pedestrian",
        contour: int = 15,
        limit: int = 5,
        active_res: int = 9
    ) -> Dict[str, Any]:
        metrics_dir = role_dirs.get("accessibility_metrics")
        matrix_dir = role_dirs.get("coverage_matrix")
        raw_iso_dir = role_dirs.get("isochrone_raw")
        smooth_iso_dir = role_dirs.get("isochrone_smoothing")
        filtered_dir = role_dirs.get("semantic_filtering")
        fs_dir = role_dirs.get("spatial_feature_store")
        topo_dir = role_dirs.get("topology")

        if not metrics_dir or not matrix_dir or not fs_dir:
            logger.warning("[UI-PORTAL-02] Missing core directories in DAG dependency. QA Hub bypassed.")
            return {"error": "Missing QA role directories", "origins": []}

        iso_filename = f"isochrones_{costing}_{contour}m_{toi_name}.parquet"
        metrics_file = metrics_dir / f"metrics_{costing}_{contour}m_{toi_name}.parquet"
        matrix_file = matrix_dir / iso_filename
        fs_file = fs_dir / f"feature_store_res{active_res}_{toi_name}.parquet"
        if not fs_file.exists():
            fs_candidates = sorted(fs_dir.glob(f"feature_store_res*_{toi_name}.parquet"))
            if fs_candidates:
                fs_file = fs_candidates[0]

        raw_iso_file = (raw_iso_dir / iso_filename) if raw_iso_dir else (run_dir / "build_isochrones" / iso_filename)
        smooth_iso_file = (smooth_iso_dir / iso_filename) if smooth_iso_dir else (run_dir / "smooth_isochrones" / iso_filename)

        filtered_places = filtered_dir / f"places_place_{toi_name}.parquet" if filtered_dir else None
        filtered_transit = filtered_dir / f"transit_stop_{toi_name}.parquet" if filtered_dir else None
        filtered_buildings = filtered_dir / f"buildings_building_{toi_name}.parquet" if filtered_dir else None

        if not metrics_file.exists() or not matrix_file.exists() or not fs_file.exists():
            logger.warning("[UI-PORTAL-02] Missing metrics, fs or isochrones. QA Hub bypassed.")
            return {"error": "Missing Parquet files", "origins": []}

        matrix_desc = self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{matrix_file.as_posix()}')").fetchall()
        matrix_cols = [str(r[0]) for r in matrix_desc]
        cell_col = "isochrone_h3_cell" if "isochrone_h3_cell" in matrix_cols else matrix_cols[3]

        metrics_desc = self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{metrics_file.as_posix()}')").fetchall()
        metrics_cols = [str(r[0]) for r in metrics_desc]
        routes_col_expr = (
            "accessible_transit_routes_count"
            if "accessible_transit_routes_count" in metrics_cols
            else "0::INTEGER AS accessible_transit_routes_count"
        )

        origins_rows = self.conn.execute(f"""
            SELECT
                origin_h3_cell,
                printf('%x', origin_h3_cell),
                accessible_places_count,
                accessible_transit_stops_count,
                {routes_col_expr},
                accessible_buildings_count
            FROM read_parquet('{metrics_file.as_posix()}')
            WHERE costing = '{costing}' AND contour = {contour}
            ORDER BY origin_h3_cell ASC LIMIT {limit}
        """).fetchall()

        entities_sql_tpl = Path("steps/sql/qa_hub_entities.sql").read_text(encoding="utf-8")
        buildings_sql_tpl = Path("steps/sql/qa_hub_buildings.sql").read_text(encoding="utf-8")
        origins_data = []

        for origin_h3, origin_h3_str, p_cnt, t_cnt, r_cnt, b_cnt in origins_rows:
            feature_collection = extract_origin_triple_geojson(
                self.conn, origin_h3, matrix_file, matrix_cols, cell_col, raw_iso_file, smooth_iso_file
            )

            pois = []
            for pr in self._fetch_entities(filtered_places, matrix_file, fs_file, cell_col, origin_h3, "places", p_cnt, entities_sql_tpl):
                misc_dict = json.loads(pr[1]) if pr[1] else {}
                sem = _extract_poi_semantics(misc_dict, pr[5], pr[6], pr[7])
                pois.append({
                    "id": pr[0], "category": sem["category"], "basic_category": sem["basic_category"],
                    "micro_category": sem["micro_category"], "name": sem["name"],
                    "lon": pr[2], "lat": pr[3], "represented_count": int(pr[4] or 1)
                })

            stops = []
            for sr in self._fetch_entities(filtered_transit, matrix_file, fs_file, cell_col, origin_h3, "transit", t_cnt, entities_sql_tpl):
                misc_dict = json.loads(sr[1]) if sr[1] else {}
                stops.append({
                    "id": sr[0], "category": str(sr[8] or misc_dict.get("operator") or "Unknown"),
                    "name": str(sr[5] or misc_dict.get("name") or "Unnamed"),
                    "lon": sr[2], "lat": sr[3], "represented_count": int(sr[4] or 1)
                })

            buildings = []
            if b_cnt > 0 and filtered_buildings and filtered_buildings.exists():
                f2f_join, select_f2f = "", "0 AS found, '[]'::VARCHAR AS facing_segments_json"
                if topo_dir and (topo_dir / f"face_to_face_store_{toi_name}.parquet").exists():
                    topo_store = topo_dir / f"face_to_face_store_{toi_name}.parquet"
                    f2f_join = f"LEFT JOIN read_parquet('{topo_store.as_posix()}') f2f ON b.id = f2f.building_id"
                    select_f2f = "CASE WHEN len(f2f.facing_segments) > 0 THEN 1 ELSE 0 END AS found, CAST(to_json(f2f.facing_segments) AS VARCHAR) AS facing_segments_json"

                bld_query = buildings_sql_tpl.format(
                    select_f2f=select_f2f, filtered_buildings_path=filtered_buildings.as_posix(),
                    f2f_join=f2f_join, matrix_file_path=matrix_file.as_posix(),
                    fs_file_path=fs_file.as_posix(), cell_col=cell_col, origin_h3=origin_h3
                )
                try:
                    for br in self.conn.execute(bld_query).fetchall():
                        misc_dict = json.loads(br[1]) if br[1] else {}
                        b_sem = _extract_building_semantics(br[0], misc_dict, br[6], br[7])
                        buildings.append({
                            "id": br[0], "category": b_sem["category"], "subtype": b_sem["subtype"], "class": b_sem["class"],
                            "name": b_sem["name"], "lon": br[2], "lat": br[3], "found": br[4],
                            "facing_segments": json.loads(br[5]) if br[5] else [], "represented_count": 1
                        })
                except duckdb.Error as e:
                    logger.warning(f"[UI-PORTAL-02] Failed to query Buildings semantics natively: {e}")

            origins_data.append({
                "origin_h3": origin_h3,
                "origin_h3_str": origin_h3_str,
                "metrics": {
                    "places_count": p_cnt,
                    "transit_count": t_cnt,
                    "transit_routes_count": r_cnt,
                    "buildings_count": b_cnt
                },
                "geojson": feature_collection,
                "pois": sorted(pois, key=lambda x: str(x.get("category", ""))),
                "stops": sorted(stops, key=lambda x: str(x.get("category", ""))),
                "buildings": sorted(buildings, key=lambda x: str(x.get("category", "")))
            })

        return {"run_id": run_dir.name, "costing": costing, "contour": contour, "limit": limit, "origins": origins_data}