# core/utils/reduce_reports/reduce_cartesian_hydrator.py
# VERSION ID: 01

from typing import Any, List, Optional, Tuple
import duckdb

from core.utils.stats.stats_config_dims import ENTITY_STAGE_IDS


def resolve_target_res_filter(
    conn: duckdb.DuckDBPyConnection,
    report_id: str,
    stage_id: str,
    h3_res: Optional[int] = None,
) -> str:
    if report_id == "build_isochrone_origins" and h3_res is None:
        return ""
    try:
        cols = [str(r[0]) for r in conn.execute("DESCRIBE v_cube").fetchall()]
    except duckdb.Error:
        return ""
    if "h3_res" not in cols:
        return ""
    if h3_res is not None:
        return f" AND h3_res = {int(h3_res)}"
    return (
        f" AND h3_res = (SELECT h3_res FROM v_cube WHERE report_id = '{report_id}' AND stage_id = '{stage_id}' "
        f"AND COALESCE(section_id, 'multi_dim') = 'multi_dim' ORDER BY CASE WHEN h3_cell > 0 THEN 0 ELSE 1 END ASC, h3_res DESC LIMIT 1)"
    )


def hydrate_cartesian_cube_query(
    conn: duckdb.DuckDBPyConnection,
    report_id: str,
    stage_id: str,
    num_dims: int,
    limit: Optional[int] = None,
    h3_res: Optional[int] = None,
) -> List[Tuple[Any, ...]]:
    """[TOOL-STATS-01] & [GLOBAL-ARC-25] Late Cartesian Hydration with hierarchical locking[cite: 1]."""
    nd = max(1, min(5, num_dims))
    rng = range(1, nd + 1)
    res_flt = resolve_target_res_filter(conn, report_id, stage_id, h3_res)
    base_where = f"WHERE report_id = '{report_id}' AND stage_id = '{stage_id}' AND COALESCE(section_id, 'multi_dim') = 'multi_dim'{res_flt}"
    if (stage_id in ENTITY_STAGE_IDS or stage_id == "build_super_entity_store") and nd >= 3:
        ctes = ", ".join(
            [f"dom_1_2 AS (SELECT DISTINCT dim_1, dim_2 FROM v_cube {base_where})"]
            + [f"dom_{i} AS (SELECT DISTINCT dim_{i} FROM v_cube {base_where})" for i in range(3, nd + 1)]
        )
        grid_sel = "dom_1_2.dim_1, dom_1_2.dim_2, " + ", ".join(f"dom_{i}.dim_{i}" for i in range(3, nd + 1))
        grid_from = " CROSS JOIN ".join(["dom_1_2"] + [f"dom_{i}" for i in range(3, nd + 1)])
    elif report_id == "build_isochrone_origins" and nd >= 3:
        ctes = ", ".join(
            [
                f"dom_1 AS (SELECT DISTINCT dim_1 FROM v_cube {base_where})",
                f"dom_2_3 AS (SELECT DISTINCT dim_2, dim_3 FROM v_cube {base_where})",
            ]
            + [f"dom_{i} AS (SELECT DISTINCT dim_{i} FROM v_cube {base_where})" for i in range(4, nd + 1)]
        )
        tail_sel = (", " + ", ".join(f"dom_{i}.dim_{i}" for i in range(4, nd + 1))) if nd >= 4 else ""
        grid_sel = f"dom_1.dim_1, dom_2_3.dim_2, dom_2_3.dim_3{tail_sel}"
        grid_from = " CROSS JOIN ".join(["dom_1", "dom_2_3"] + [f"dom_{i}" for i in range(4, nd + 1)])
    else:
        ctes = ", ".join(f"dom_{i} AS (SELECT DISTINCT dim_{i} FROM v_cube {base_where})" for i in rng)
        grid_sel = ", ".join(f"dom_{i}.dim_{i}" for i in rng)
        grid_from = " CROSS JOIN ".join(f"dom_{i}" for i in rng)

    if report_id == "topology_face_to_face" and nd >= 5:
        topo_where = "WHERE (g.dim_3 = 'ISOLATED' AND g.dim_4 = 'NONE' AND g.dim_5 = '0') OR (g.dim_3 != 'ISOLATED' AND g.dim_4 != 'NONE' AND g.dim_5 != '0')"
    elif report_id in ("build_division_store", "build_super_entity_store", "build_feature_store"):
        topo_where = "WHERE COALESCE(a.cnt, 0) > 0"
    elif stage_id in ENTITY_STAGE_IDS and report_id in ("addresses_address", "places_place") and nd == 2 and h3_res is None:
        topo_where = "WHERE COALESCE(a.cnt, 0) > 0"
    else:
        topo_where = ""

    sql = (
        f"WITH {ctes}, cartesian_grid AS (SELECT {grid_sel} FROM {grid_from}), "
        f"sparse_agg AS (SELECT {', '.join(f'dim_{i}' for i in rng)}, SUM(n_obs)::BIGINT AS cnt, SUM(n_active)::BIGINT AS act FROM v_cube {base_where} GROUP BY {', '.join(str(i) for i in rng)}) "
        f"SELECT {', '.join(f'g.dim_{i}' for i in rng)}, COALESCE(a.cnt, 0::BIGINT) AS cnt, COALESCE(a.act, 0::BIGINT) AS act, "
        f"ROUND(COALESCE(a.cnt, 0) * 100.0 / NULLIF(SUM(COALESCE(a.cnt, 0)) OVER (), 0), 2) AS pct "
        f"FROM cartesian_grid g LEFT JOIN sparse_agg a ON {' AND '.join(f'g.dim_{i} = a.dim_{i}' for i in rng)} "
        f"{topo_where} ORDER BY cnt DESC, {', '.join(f'g.dim_{i} ASC' for i in rng)} {f'LIMIT {limit}' if limit else ''}"
    )
    return conn.execute(sql).fetchall()