# core/audit/utils_assertions.py

import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple
import duckdb

logger = logging.getLogger(__name__)


def enforce_strict_multipart_geometry(
    conn: duckdb.DuckDBPyConnection, table_name: str, geom_col: str, expected_type: str
) -> None:
    """
    [GLOBAL-ARC-10] & [GLOBAL-ARC-31] Geometric Data Contract.
    Enforces strict topological dimensions natively and drops edge artifacts.
    """
    if expected_type.upper() == "GEOMETRY":
        return

    query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
    rows = conn.execute(query).fetchall()
    if not rows:
        return

    types = []
    wkb_mapping = {
        1: "POINT", 2: "LINESTRING", 3: "POLYGON",
        4: "MULTIPOINT", 5: "MULTILINESTRING", 6: "MULTIPOLYGON", 7: "GEOMETRYCOLLECTION"
    }
    for row in rows:
        val = row[0]
        if isinstance(val, int):
            types.append(wkb_mapping.get(val % 1000, str(val)).upper())
        elif val is not None:
            types.append(str(val).upper().replace(" Z", "").replace(" M", ""))

    types = list(set(types))
    if len(types) > 1 or (types and types[0] != expected_type.upper()):
        raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")


def verify_row_count(conn: duckdb.DuckDBPyConnection, table_name: str, expected_count: int) -> bool:
    res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
    return (res[0] if res else 0) == expected_count


def verify_survival(conn: duckdb.DuckDBPyConnection, table_name: str, expected_id: str) -> bool:
    return len(conn.execute(f"SELECT id FROM {table_name} WHERE id = '{expected_id}'").fetchall()) == 1


def verify_elimination(conn: duckdb.DuckDBPyConnection, table_name: str, unexpected_id: str) -> bool:
    return len(conn.execute(f"SELECT id FROM {table_name} WHERE id = '{unexpected_id}'").fetchall()) == 0


def run_wide_res12_audit(
    conn: duckdb.DuckDBPyConnection,
    config: Dict[str, Any],
    out_dir: Path,
    bool_expr: str,
    count_expr: str,
    optional_exprs: Mapping[str, Optional[str]],
    out_html_override: Optional[Path] = None,
    run_label: str = "",
) -> Tuple[Path, Path, Path, Path, Dict[str, Any]]:
    """[REG-WIDE-02] Runs Stage 52 coverage/monotonicity and blind-spot probes via CQRS entrypoint."""
    from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor

    proc = WideFeatureTableRes12Processor(conn, config=config)
    cov_pq, cov_txt = proc.generate_wide_res12_audit_report(
        out_dir=out_dir,
        out_count_table=count_expr,
    )
    audit_pq, report_html, payload = proc.generate_wide_res12_blind_spots_audit(
        out_dir=out_dir,
        bool_expr=bool_expr,
        count_expr=count_expr,
        magnet_index_expr=optional_exprs["magnet_index_expr"] if "magnet_index_expr" in optional_exprs else None,
        origins_res11_expr=optional_exprs["origins_res11_expr"] if "origins_res11_expr" in optional_exprs else None,
        targets_0d_expr=optional_exprs["targets_0d_expr"] if "targets_0d_expr" in optional_exprs else None,
        targets_1d_expr=optional_exprs["targets_1d_expr"] if "targets_1d_expr" in optional_exprs else None,
        targets_2d_s1_expr=optional_exprs["targets_2d_s1_expr"] if "targets_2d_s1_expr" in optional_exprs else None,
        targets_2d_sn_expr=optional_exprs["targets_2d_sn_expr"] if "targets_2d_sn_expr" in optional_exprs else None,
        tt_edges_expr=optional_exprs["tt_edges_expr"] if "tt_edges_expr" in optional_exprs else None,
        division_lookup_expr=optional_exprs["division_lookup_expr"] if "division_lookup_expr" in optional_exprs else None,
        div_bridge_expr=optional_exprs["div_bridge_expr"] if "div_bridge_expr" in optional_exprs else None,
        div_contours_expr=optional_exprs["div_contours_expr"] if "div_contours_expr" in optional_exprs else None,
        out_html_override=out_html_override,
        run_label=run_label,
    )
    return cov_pq, cov_txt, audit_pq, report_html, payload
