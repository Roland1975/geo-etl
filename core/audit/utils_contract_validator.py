# core/audit/utils_contract_validator.py

import logging
from pathlib import Path
from typing import Dict, Type
import duckdb

from core.audit.utils_parquet_contracts import (
    DYNAMIC_TUPLE_PLACEHOLDERS,
    validate_dynamic_wide_res12_columns,
)

logger = logging.getLogger(__name__)


def _raise_contract_error(msg: str, exc_cls: Type[Exception] = TypeError) -> None:
    tagged_msg = msg if "[" in msg else f"[GLOBAL-ARC-36] {msg}"
    logger.error(tagged_msg)
    raise exc_cls(tagged_msg)


def _verify_z_order_sorting(
    conn: duckdb.DuckDBPyConnection,
    str_path: str,
    fname: str,
    is_flat_h3: bool,
    is_wide_res11: bool,
    is_div_bridge: bool,
    is_res12: bool = False,
    z_order_col: str = "",
    is_iso_res9: bool = False,
    is_tt_edges: bool = False,
    is_magnet_features: bool = False,
    is_targets_r11_composite: bool = False,
) -> None:
    prev_row = conn.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
    prev_preserve = str(prev_row[0]).lower() == "true" if prev_row else False
    conn.execute("PRAGMA preserve_insertion_order=true")
    try:
        if is_flat_h3:
            unsorted = conn.execute(
                f"SELECT COUNT(*) FROM (SELECT origin_h3_cell, isochrone_h3_cell, "
                f"LAG(origin_h3_cell) OVER () AS po, LAG(isochrone_h3_cell) OVER () AS pc, "
                f"ROW_NUMBER() OVER () AS rn FROM read_parquet('{str_path}')) "
                f"WHERE rn > 1 AND ((po IS NULL AND origin_h3_cell IS NOT NULL) OR po > origin_h3_cell "
                f"OR (po = origin_h3_cell AND ((pc IS NULL AND isochrone_h3_cell IS NOT NULL) OR pc > isochrone_h3_cell)))"
            ).fetchone()
            if unsorted and unsorted[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: "
                    f"Rows are not strictly ordered by (origin_h3_cell, isochrone_h3_cell).",
                    ValueError,
                )
        for active, c1, c2, c3 in (
            (is_tt_edges, "origin_res12", "target_res12", "mode"),
            (is_div_bridge, "h3_cell", "hierarchy_level", "division_id"),
            (is_iso_res9, "mode", "origin_h3", "target_res9"),
            (is_targets_r11_composite, "target_res11", "tuple_slug", "entity_id"),
        ):
            if active:
                u3 = conn.execute(
                    f"SELECT COUNT(*) FROM (SELECT {c1}, {c2}, {c3}, "
                    f"LAG({c1}) OVER () AS p1, LAG({c2}) OVER () AS p2, LAG({c3}) OVER () AS p3, "
                    f"ROW_NUMBER() OVER () AS rn FROM read_parquet('{str_path}')) "
                    f"WHERE rn > 1 AND ((p1 IS NULL AND {c1} IS NOT NULL) OR p1 > {c1} "
                    f"OR (p1 = {c1} AND ((p2 IS NULL AND {c2} IS NOT NULL) OR p2 > {c2})) "
                    f"OR (p1 = {c1} AND p2 = {c2} AND ((p3 IS NULL AND {c3} IS NOT NULL) OR p3 > {c3})))"
                ).fetchone()
                if u3 and u3[0] > 0:
                    _raise_contract_error(
                        f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: not ordered by ({c1}, {c2}, {c3}).",
                        ValueError,
                    )
        if is_magnet_features:
            umf = conn.execute(
                f"SELECT COUNT(*) FROM (SELECT COALESCE(h3_res12, 0) AS k1, entity_role AS k2, entity_id AS k3, "
                f"LAG(COALESCE(h3_res12, 0)) OVER () AS p1, LAG(entity_role) OVER () AS p2, "
                f"LAG(entity_id) OVER () AS p3, ROW_NUMBER() OVER () AS rn FROM read_parquet('{str_path}')) "
                f"WHERE k2 IS NULL OR k3 IS NULL OR (rn > 1 AND (p1 > k1 OR (p1 = k1 AND p2 > k2) "
                f"OR (p1 = k1 AND p2 = k2 AND p3 > k3)))"
            ).fetchone()
            if umf and umf[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: "
                    f"not ordered by (COALESCE(h3_res12, 0), entity_role, entity_id) or NULL entity_role/entity_id.",
                    ValueError,
                )
        for z_col, active in (
            ("h3_res11", is_wide_res11),
            ("h3_res12", is_res12),
            (z_order_col, bool(z_order_col)),
        ):
            if active:
                uz = conn.execute(
                    f"SELECT COUNT(*) FROM (SELECT {z_col}, LAG({z_col}) OVER () AS pz, "
                    f"ROW_NUMBER() OVER () AS rn FROM read_parquet('{str_path}')) "
                    f"WHERE rn > 1 AND ((pz IS NULL AND {z_col} IS NOT NULL) OR pz > {z_col})"
                ).fetchone()
                if uz and uz[0] > 0:
                    _raise_contract_error(
                        f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: not ordered by {z_col}.",
                        ValueError,
                    )
    finally:
        conn.execute(f"PRAGMA preserve_insertion_order={'true' if prev_preserve else 'false'}")


def validate_parquet_file_contract(
    conn: duckdb.DuckDBPyConnection,
    file_path: Path,
    expected_contract: Dict[str, str],
    require_misc: bool = True,
    rule_tag: str = "[GLOBAL-ARC-36]",
) -> bool:
    """[GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Parquet validator."""
    try:
        str_path, fname = file_path.as_posix(), file_path.name
        res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
        is_empty = res_count is not None and res_count[0] == 0
        desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
        actual_cols = {r[0]: r[1] for r in desc_rows}
        is_flat_h3 = "isochrone_h3_cell" in expected_contract or "origin_res12" in expected_contract
        is_wide_res12 = bool(DYNAMIC_TUPLE_PLACEHOLDERS.intersection(expected_contract))
        is_wide_res11 = "h3_res11" in expected_contract and "h3_res12" not in expected_contract
        is_res12 = "h3_res12" in expected_contract and "entity_role" not in expected_contract
        is_magnet_features = "h3_res12" in expected_contract and "entity_role" in expected_contract and "entity_id" in expected_contract
        is_targets_r11_composite = "target_res11" in expected_contract and "tuple_slug" in expected_contract and "entity_id" in expected_contract and "target_node_id" not in expected_contract and "parent_res9" not in expected_contract
        is_div_bridge = "h3_cell" in expected_contract and "hierarchy_level" in expected_contract
        is_iso_res9 = "origin_h3" in expected_contract and "target_res9" in expected_contract
        is_prep_flat = any(
            k in expected_contract
            for k in (
                "origin_res11",
                "origin_h3",
                "target_res11",
                "target_node_id",
                "parent_res9",
                "score_n1_retail_loco",
                "elected_cell_h3",
            )
        )
        z_order_col = (
            "parent_res9"
            if "parent_res9" in expected_contract
            else (
                "origin_res11"
                if ("origin_res11" in expected_contract and "h3_res12" not in expected_contract)
                else (
                    "target_node_id"
                    if "target_node_id" in expected_contract
                    else (
                        "target_res11"
                        if ("target_res11" in expected_contract and "target_node_id" not in expected_contract and not is_targets_r11_composite)
                        else ""
                    )
                )
            )
        )
        if is_flat_h3 or is_wide_res11 or is_wide_res12 or is_div_bridge or is_prep_flat:
            for act_col, act_type in actual_cols.items():
                if "[" in act_type or any(t in act_type.upper() for t in ("LIST", "ARRAY", "STRUCT", "MAP")):
                    _raise_contract_error(
                        f"[GLOBAL-ARC-45] Flat Schema Violation in {fname}: "
                        f"Nested column '{act_col}' ({act_type}) is strictly forbidden."
                    )
        for col_name, exp_type in expected_contract.items():
            if col_name in DYNAMIC_TUPLE_PLACEHOLDERS:
                continue
            if col_name not in actual_cols:
                _raise_contract_error(
                    f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {fname}",
                    ValueError,
                )
            act_type = actual_cols[col_name]
            n_exp = exp_type.replace('"', "").replace("'", "").replace(" ", "").lower()
            n_act = act_type.replace('"', "").replace("'", "").replace(" ", "").lower()
            if exp_type.startswith("GEOMETRY"):
                if not act_type.startswith("GEOMETRY"):
                    if is_empty and act_type == "BLOB":
                        continue
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {act_type}")
                if exp_type != "GEOMETRY" and n_exp != n_act:
                    _raise_contract_error(f"{rule_tag} CRS/Geometry mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
            elif exp_type.startswith(("BIGINT[", "VARCHAR[")):
                if not act_type.startswith(exp_type[:7]):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
            elif exp_type.startswith(("MAP", "STRUCT")):
                pfx = "MAP" if exp_type.startswith("MAP") else "STRUCT"
                if not act_type.startswith(pfx) or (exp_type != pfx and n_exp != n_act):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
            elif n_exp != n_act:
                _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
        if is_wide_res12:
            validate_dynamic_wide_res12_columns(actual_cols, expected_contract, fname, rule_tag, _raise_contract_error)
        if require_misc and ("misc" not in actual_cols or not actual_cols["misc"].startswith("STRUCT")):
            _raise_contract_error(f"{rule_tag} Contract Violation: 'misc' missing in {fname}")
        if not is_empty:
            _verify_z_order_sorting(
                conn,
                str_path,
                fname,
                "isochrone_h3_cell" in expected_contract,
                is_wide_res11,
                is_div_bridge,
                is_res12,
                z_order_col,
                is_iso_res9,
                "origin_res12" in expected_contract,
                is_magnet_features,
                is_targets_r11_composite,
            )
        return True
    except duckdb.Error as e:
        logger.error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}")
        raise duckdb.Error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}") from e
