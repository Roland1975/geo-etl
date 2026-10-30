# core/utils/utils_reduce_reports.py
# VERSION ID: 05

import logging
from pathlib import Path
from typing import Any, List, Optional, Tuple
import duckdb

from config.settings import CONFIG
from core.utils.utils_stats import (
    ENTITY_STAGE_IDS,
    SUPER_ENTITY_ANOMALY_TYPES,
    format_ascii_table,
)

logger = logging.getLogger(__name__)


def resolve_target_res_filter(
    conn: duckdb.DuckDBPyConnection, report_id: str, stage_id: str, h3_res: Optional[int] = None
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
    h3_res: Optional[int] = None
) -> List[Tuple[Any, ...]]:
    """[TOOL-STATS-01] & [GLOBAL-ARC-25] Late Cartesian Hydration with hierarchical locking."""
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

    return conn.execute(f"""
        WITH {ctes},
        cartesian_grid AS (SELECT {grid_sel} FROM {grid_from}),
        sparse_agg AS (
            SELECT {", ".join(f"dim_{i}" for i in rng)}, SUM(n_obs)::BIGINT AS cnt, SUM(n_active)::BIGINT AS act
            FROM v_cube {base_where} GROUP BY {", ".join(str(i) for i in rng)}
        )
        SELECT {", ".join(f"g.dim_{i}" for i in rng)}, COALESCE(a.cnt, 0::BIGINT) AS cnt, COALESCE(a.act, 0::BIGINT) AS act,
               ROUND(COALESCE(a.cnt, 0) * 100.0 / NULLIF(SUM(COALESCE(a.cnt, 0)) OVER (), 0), 2) AS pct
        FROM cartesian_grid g LEFT JOIN sparse_agg a ON {" AND ".join(f"g.dim_{i} = a.dim_{i}" for i in rng)}
        {topo_where} ORDER BY cnt DESC, {", ".join(f"g.dim_{i} ASC" for i in rng)} {f"LIMIT {limit}" if limit else ""}
    """).fetchall()


def write_report_txt(out_path: Path, lines: List[str], row_count: int, base_dir: Optional[Path] = None) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    rel_label = out_path.relative_to(base_dir).as_posix() if (base_dir and out_path.is_relative_to(base_dir)) else out_path.name
    logger.info(f"   -> Generated ASCII Report: \033[1;96m{rel_label}\033[0m (\033[1;92m{row_count}\033[0m rows).")


def render_super_entity_report(
    conn: duckdb.DuckDBPyConnection,
    out_dir: Path,
    resolution: int,
    report_limit: Optional[int] = None,
) -> None:
    stage_limit = (
        int(report_limit)
        if report_limit is not None
        else int(CONFIG["reduce_res8_reports.default_stage_report_limit"])
    )
    h_rows = hydrate_cartesian_cube_query(
        conn, "build_super_entity_store", "build_super_entity_store",
        num_dims=5, limit=stage_limit, h3_res=resolution,
    )
    if not h_rows:
        return
    t1_fmt: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), f"{int(r[5]):,}", f"{int(r[6]):,}", f"{float(r[7] or 0.0):.2f}%") for r in h_rows]
    dist_sql = Path("core/sql/reduce_res8_super_entity_stats.sql").read_text(encoding="utf-8").format(resolution=resolution)
    t2_fmt: List[Tuple[str, ...]] = [
        (str(r[0]), str(r[1]), f"{int(r[2]):,}", *[f"{float(r[i] or 0.0):.2f}" for i in range(3, 8)], *(("-", "-", "-", "-") if str(r[1]) == "PASS_4_ORPHAN" else [f"{float(r[i] or 0.0):.1f}" for i in range(8, 12)]))
        for r in conn.execute(dist_sql).fetchall()
    ]
    anom_map = {str(r[0]): int(r[1]) for r in conn.execute(f"SELECT dim_1, SUM(n_obs)::BIGINT FROM v_cube WHERE report_id = 'build_super_entity_store' AND section_id = 'empty_shell_anomalies' AND h3_res = {resolution} GROUP BY 1").fetchall()}
    t3_fmt: List[Tuple[str, ...]] = [(a, f"{anom_map.get(a, 0):,}", "OK" if anom_map.get(a, 0) == 0 else "WARN") for a in SUPER_ENTITY_ANOMALY_TYPES]
    topo_rows = conn.execute(
        f"SELECT dim_1, dim_2, dim_3, SUM(n_obs)::BIGINT AS cnt, "
        f"ROUND(SUM(n_obs) * 100.0 / NULLIF(SUM(SUM(n_obs)) OVER (), 0), 2) AS pct "
        f"FROM v_cube WHERE report_id = 'build_super_entity_store' AND section_id = 'topo_reconciliation' "
        f"AND h3_res = {resolution} GROUP BY 1, 2, 3 ORDER BY cnt DESC, 1 ASC, 2 ASC"
    ).fetchall()
    t4_fmt: List[Tuple[str, ...]] = [
        (str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{float(r[4] or 0.0):.2f}%")
        for r in topo_rows
    ]
    lines = [
        "=" * 115, f"STAGE : build_super_entity_store (Res {resolution} — 5D SuperPOI Matching, Score/Distance Stats & Empty-Shell Audit)", "=" * 115, "",
        "--- TABLE 1: 5D MATCHING & ORPHAN MATRIX ---", format_ascii_table(("Entity Role", "Primary Cat", "Host Target", "Match Pass", "Division", "Entities", "Matched", "Pct"), t1_fmt), "",
        "--- TABLE 2: SEMANTIC SCORE & SPATIAL DISTANCE DISTRIBUTION ---", format_ascii_table(("Entity Role", "Match Pass", "Count", "Score Min", "Score Avg", "Score Std", "Score Med", "Score Max", "Dist Min(m)", "Dist Avg(m)", "Dist Med(m)", "Dist Max(m)"), t2_fmt), "",
        "--- TABLE 3: ANTI-EMPTY-SHELL HEALTH CHECK ---", format_ascii_table(("Anomaly Type", "Affected Entities", "Status"), t3_fmt), "",
    ]
    if t4_fmt:
        lines.extend([
            "--- TABLE 4: BUILDING TOPOLOGY & ADDRESS RECONCILIATION ---",
            format_ascii_table(("Building Cat", "Topo Match Status", "Resolution Mode", "Buildings", "Pct"), t4_fmt),
            "",
        ])
    write_report_txt(out_dir / "report_build_super_entity_store.txt", lines, len(t1_fmt) + len(t2_fmt) + len(t3_fmt) + len(t4_fmt), out_dir)