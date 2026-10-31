# core/utils/reduce_reports/reduce_super_renderer.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import List, Optional, Tuple
import duckdb

from config.settings import CONFIG
from core.utils.reduce_reports.reduce_cartesian_hydrator import (
    hydrate_cartesian_cube_query,
)
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.stats.stats_config_dims import SUPER_ENTITY_ANOMALY_TYPES

logger = logging.getLogger(__name__)


def write_report_txt(
    out_path: Path, lines: List[str], row_count: int, base_dir: Optional[Path] = None
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    rel_label = (
        out_path.relative_to(base_dir).as_posix()
        if (base_dir and out_path.is_relative_to(base_dir))
        else out_path.name
    )
    logger.info(
        f"   -> Generated ASCII Report: \033[1;96m{rel_label}\033[0m (\033[1;92m{row_count}\033[0m rows)."
    )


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
        conn,
        "build_super_entity_store",
        "build_super_entity_store",
        num_dims=5,
        limit=stage_limit,
        h3_res=resolution,
    )
    if not h_rows:
        return
    t1_fmt: List[Tuple[str, ...]] = [
        (
            str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]),
            f"{int(r[5]):,}", f"{int(r[6]):,}", f"{float(r[7] or 0.0):.2f}%",
        )
        for r in h_rows
    ]
    dist_sql = (
        Path("core/sql/reduce_res8_super_entity_stats.sql")
        .read_text(encoding="utf-8")
        .format(resolution=resolution)
    )
    t2_fmt: List[Tuple[str, ...]] = [
        (
            str(r[0]), str(r[1]), f"{int(r[2]):,}",
            *[f"{float(r[i] or 0.0):.2f}" for i in range(3, 8)],
            *(
                ("-", "-", "-", "-")
                if str(r[1]) == "PASS_4_ORPHAN"
                else [f"{float(r[i] or 0.0):.1f}" for i in range(8, 12)]
            ),
        )
        for r in conn.execute(dist_sql).fetchall()
    ]
    anom_map = {
        str(r[0]): int(r[1])
        for r in conn.execute(
            f"SELECT dim_1, SUM(n_obs)::BIGINT FROM v_cube WHERE report_id = 'build_super_entity_store' "
            f"AND section_id = 'empty_shell_anomalies' AND h3_res = {resolution} GROUP BY 1"
        ).fetchall()
    }
    t3_fmt: List[Tuple[str, ...]] = [
        (a, f"{anom_map.get(a, 0):,}", "OK" if anom_map.get(a, 0) == 0 else "WARN")
        for a in SUPER_ENTITY_ANOMALY_TYPES
    ]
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
        "=" * 115,
        f"STAGE : build_super_entity_store (Res {resolution} — 5D SuperPOI Matching, Score/Distance Stats & Empty-Shell Audit)",
        "=" * 115, "",
        "--- TABLE 1: 5D MATCHING & ORPHAN MATRIX ---",
        format_ascii_table(("Entity Role", "Primary Cat", "Host Target", "Match Pass", "Division", "Entities", "Matched", "Pct"), t1_fmt), "",
        "--- TABLE 2: SEMANTIC SCORE & SPATIAL DISTANCE DISTRIBUTION ---",
        format_ascii_table(("Entity Role", "Match Pass", "Count", "Score Min", "Score Avg", "Score Std", "Score Med", "Score Max", "Dist Min(m)", "Dist Avg(m)", "Dist Med(m)", "Dist Max(m)"), t2_fmt), "",
        "--- TABLE 3: ANTI-EMPTY-SHELL HEALTH CHECK ---",
        format_ascii_table(("Anomaly Type", "Affected Entities", "Status"), t3_fmt), "",
    ]
    if t4_fmt:
        lines.extend([
            "--- TABLE 4: BUILDING TOPOLOGY & ADDRESS RECONCILIATION ---",
            format_ascii_table(("Building Cat", "Topo Match Status", "Resolution Mode", "Buildings", "Pct"), t4_fmt),
            "",
        ])
    write_report_txt(
        out_dir / "report_build_super_entity_store.txt",
        lines,
        len(t1_fmt) + len(t2_fmt) + len(t3_fmt) + len(t4_fmt),
        out_dir,
    )