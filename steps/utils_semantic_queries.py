# steps/utils_semantic_queries.py
# VERSION ID: 05
import re
import logging
import duckdb
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


def get_top_level_struct_keys(struct_str: str) -> List[str]:
    """
    Extracts the top-level keys from a DuckDB STRUCT string representation.
    """
    match = re.match(r'^STRUCT\((.*)\)$', struct_str, flags=re.DOTALL)
    if not match:
        return []

    inner = match.group(1)
    keys: List[str] = []
    current_segment: List[str] = []
    depth = 0

    for char in inner:
        if char in ('(', '{', '['):
            depth += 1
        elif char in (')', '}', ']'):
            depth -= 1

        if char == ',' and depth == 0:
            segment = "".join(current_segment).strip()
            if segment:
                k_match = re.match(r'^"?([a-zA-Z0-9_]+)"?\s+', segment)
                if k_match:
                    keys.append(k_match.group(1))
            current_segment = []
        else:
            current_segment.append(char)

    segment = "".join(current_segment).strip()
    if segment:
        k_match = re.match(r'^"?([a-zA-Z0-9_]+)"?\s+', segment)
        if k_match:
            keys.append(k_match.group(1))

    return keys


def get_field_stats(
    conn: duckdb.DuckDBPyConnection,
    file_path: str,
    field_path: str,
    is_array: bool = False,
    skip_top10: bool = False,
    toi_h3_totals: Optional[Dict[int, int]] = None
) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-02] Generates comprehensive statistics (presence, uniqueness, distribution) for a specific field.
    """
    stats: Dict[str, Any] = {'pct': 0.0, 'unique': 0, 'top10': []}
    try:
        res_tot = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}')").fetchone()
        total_rows = res_tot[0] if res_tot else 0
        if total_rows == 0:
            return stats

        res_cnt = conn.execute(f"SELECT COUNT({field_path}) FROM read_parquet('{file_path}')").fetchone()
        count_val = res_cnt[0] if res_cnt else 0
        stats['pct'] = (count_val * 100.0) / total_rows if total_rows > 0 else 0.0

        if is_array:
            uniq_query = (
                f"SELECT COUNT(DISTINCT unnest_val) FROM ("
                f"SELECT UNNEST({field_path}) as unnest_val FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL)"
            )
        else:
            uniq_query = f"SELECT COUNT(DISTINCT {field_path}) FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL"

        res_uniq = conn.execute(uniq_query).fetchone()
        stats['unique'] = res_uniq[0] if res_uniq else 0

        if count_val > 0:
            is_h3 = "h3_res" in field_path

            if is_h3 and toi_h3_totals:
                res_match = re.search(r'h3_res(\d+)', field_path)
                if res_match:
                    res_val = int(res_match.group(1))
                    total_toi = toi_h3_totals[res_val] if res_val in toi_h3_totals else 1
                    stats['toi_coverage'] = {
                        'cells': stats['unique'],
                        'total': total_toi,
                        'pct': min(100.0, (stats['unique'] / total_toi) * 100.0)
                    }
            elif not skip_top10 and not is_array and not is_h3:
                top10_query = f"""
                    SELECT CAST({field_path} AS VARCHAR) as val_str,
                           COUNT(*) as cnt,
                           (COUNT(*) * 100.0) / {total_rows} as pct
                    FROM read_parquet('{file_path}')
                    WHERE {field_path} IS NOT NULL
                    GROUP BY val_str
                    ORDER BY pct DESC
                    LIMIT 10
                """
                top10_res = conn.execute(top10_query).fetchall()
                stats['top10'] = [[str(r[0]), int(r[1]), float(r[2])] for r in top10_res]

    except duckdb.BinderException:
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        pass
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in get_field_stats: {e}")
        raise e

    return stats


def get_field_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> List[list]:
    try:
        query = (
            f"SELECT CAST({field_path} AS VARCHAR) as val, "
            f"(COUNT(*) * 100.0) / (SELECT COUNT(*) FROM read_parquet('{file_path}')) as pct "
            f"FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL GROUP BY val ORDER BY pct DESC"
        )
        rows = conn.execute(query).fetchall()
        return [[str(r[0]), float(r[1])] for r in rows]
    except duckdb.BinderException:
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        return []


def get_confidence_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> List[list]:
    try:
        query = f"""
            SELECT
                CASE
                    WHEN try_cast({field_path} AS DOUBLE) > 0.80 THEN '81-100%'
                    WHEN try_cast({field_path} AS DOUBLE) > 0.60 THEN '61-80%'
                    WHEN try_cast({field_path} AS DOUBLE) > 0.40 THEN '41-60%'
                    WHEN try_cast({field_path} AS DOUBLE) > 0.20 THEN '21-40%'
                    ELSE '0-20%'
                END as bin_label,
                (COUNT(*) * 100.0) / (SELECT COUNT(*) FROM read_parquet('{file_path}')) as pct,
                MIN(try_cast({field_path} AS DOUBLE)) as sort_val
            FROM read_parquet('{file_path}')
            WHERE {field_path} IS NOT NULL
            GROUP BY bin_label
            ORDER BY sort_val DESC
        """
        rows = conn.execute(query).fetchall()
        return [[str(r[0]), float(r[1])] for r in rows]
    except duckdb.BinderException:
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        return []


def get_spatial_and_h3_stats(
    conn: duckdb.DuckDBPyConnection,
    file_path: str,
    root_cols: List[str],
    step: str,
    toi_h3_totals: Dict[int, int]
) -> Dict[str, Any]:
    stats: Dict[str, Any] = {
        "polygons": {"area": None, "h3": {}, "unit": "km²"},
        "lines": {"length": None, "h3": {}, "unit": "km"},
        "points": {"h3": {}}
    }
    is_wgs84_step = step in ('step_0', 'semantic_mapping')

    try:
        geom_col = 'geometry'
        if 'geom_3812' in root_cols:
            geom_col = 'geom_3812'

        geom_expr = geom_col
        try:
            conn.execute(f"SELECT ST_GeometryType({geom_col}) FROM read_parquet('{file_path}') LIMIT 1")
        except duckdb.Error:
            geom_expr = f"ST_GeomFromWKB({geom_col})"

        h3_cols = [c for c in root_cols if c.startswith("h3_res")]

        res_poly = conn.execute(
            f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')"
        ).fetchone()
        poly_count = res_poly[0] if res_poly else 0
        if poly_count > 0:
            if is_wgs84_step:
                area_q = (
                    f"SELECT MIN(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0, "
                    f"MAX(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0, "
                    f"STDDEV(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0 "
                    f"FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')"
                )
                stats["polygons"]["unit"] = "km² (geography)"
            else:
                area_q = (
                    f"SELECT MIN(ST_Area({geom_expr}))/1000000.0, "
                    f"MAX(ST_Area({geom_expr}))/1000000.0, "
                    f"STDDEV(ST_Area({geom_expr}))/1000000.0 "
                    f"FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')"
                )
            try:
                res = conn.execute(area_q).fetchone()
                if res and res[0] is not None:
                    stats["polygons"]["area"] = {"min": res[0], "max": res[1], "stddev": res[2] or 0.0}
            except duckdb.Error:
                pass

            for h3_col in h3_cols:
                try:
                    res_h3 = conn.execute(
                        f"SELECT COUNT(DISTINCT h3_val) FROM ("
                        f"SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') "
                        f"WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON'))"
                    ).fetchone()
                    if not res_h3:
                        continue
                    unique_cells = res_h3[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals[res_val] if res_val in toi_h3_totals else 1
                        stats["polygons"]["h3"][h3_col] = {
                            "cells": unique_cells,
                            "total": total_toi,
                            "pct": min(100.0, (unique_cells / total_toi) * 100.0)
                        }
                except duckdb.Error:
                    pass

        res_line = conn.execute(
            f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')"
        ).fetchone()
        line_count = res_line[0] if res_line else 0
        if line_count > 0:
            if is_wgs84_step:
                len_q = (
                    f"SELECT MIN(ST_Length({geom_expr}::GEOGRAPHY))/1000.0, "
                    f"MAX(ST_Length({geom_expr}::GEOGRAPHY))/1000.0, "
                    f"STDDEV(ST_Length({geom_expr}::GEOGRAPHY))/1000.0 "
                    f"FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')"
                )
                stats["lines"]["unit"] = "km (geography)"
            else:
                len_q = (
                    f"SELECT MIN(ST_Length({geom_expr}))/1000.0, "
                    f"MAX(ST_Length({geom_expr}))/1000.0, "
                    f"STDDEV(ST_Length({geom_expr}))/1000.0 "
                    f"FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')"
                )
            try:
                res = conn.execute(len_q).fetchone()
                if res and res[0] is not None:
                    stats["lines"]["length"] = {"min": res[0], "max": res[1], "stddev": res[2] or 0.0}
            except duckdb.Error:
                pass

            for h3_col in h3_cols:
                try:
                    res_h3 = conn.execute(
                        f"SELECT COUNT(DISTINCT h3_val) FROM ("
                        f"SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') "
                        f"WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING'))"
                    ).fetchone()
                    if not res_h3:
                        continue
                    unique_cells = res_h3[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals[res_val] if res_val in toi_h3_totals else 1
                        stats["lines"]["h3"][h3_col] = {
                            "cells": unique_cells,
                            "total": total_toi,
                            "pct": min(100.0, (unique_cells / total_toi) * 100.0)
                        }
                except duckdb.Error:
                    pass

        res_pt = conn.execute(
            f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POINT', 'MULTIPOINT')"
        ).fetchone()
        point_count = res_pt[0] if res_pt else 0
        if point_count > 0:
            for h3_col in h3_cols:
                try:
                    res_h3 = conn.execute(
                        f"SELECT COUNT(DISTINCT h3_val) FROM ("
                        f"SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') "
                        f"WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POINT', 'MULTIPOINT'))"
                    ).fetchone()
                    if not res_h3:
                        continue
                    unique_cells = res_h3[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals[res_val] if res_val in toi_h3_totals else 1
                        stats["points"]["h3"][h3_col] = {
                            "cells": unique_cells,
                            "total": total_toi,
                            "pct": min(100.0, (unique_cells / total_toi) * 100.0)
                        }
                except duckdb.Error:
                    pass

    except duckdb.BinderException:
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        pass
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in get_spatial_and_h3_stats: {e}")
        raise e

    return stats