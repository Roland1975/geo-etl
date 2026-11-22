# core/audit/utils_contract_validator.py
# VERSION ID: 11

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
) -> None:
    if is_flat_h3:
        unsorted = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT origin_h3_cell, isochrone_h3_cell, "
            f"LAG(origin_h3_cell) OVER () AS po, LAG(isochrone_h3_cell) OVER () AS pc "
            f"FROM read_parquet('{str_path}')) "
            f"WHERE po > origin_h3_cell OR (po = origin_h3_cell AND pc > isochrone_h3_cell)"
        ).fetchone()
        if unsorted and unsorted[0] > 0:
            _raise_contract_error(
                f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: "
                f"Rows are not strictly ordered by (origin_h3_cell, isochrone_h3_cell).",
                ValueError,
            )
    is_tt_edges = "tt_edges" in fname
    for z_col, active in (
        ("h3_res11", is_wide_res11),
        ("h3_res12", is_res12),
        ("origin_res12", is_tt_edges),
        (z_order_col, bool(z_order_col)),
    ):
        if active:
            uz = conn.execute(
                f"SELECT COUNT(*) FROM (SELECT {z_col}, LAG({z_col}) OVER () AS pz "
                f"FROM read_parquet('{str_path}')) WHERE pz > {z_col}"
            ).fetchone()
            if uz and uz[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: not ordered by {z_col}.",
                    ValueError,
                )
    if is_div_bridge:
        udiv = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT h3_cell, hierarchy_level, division_id, "
            f"LAG(h3_cell) OVER () AS ph, LAG(hierarchy_level) OVER () AS pl, "
            f"LAG(division_id) OVER () AS pd FROM read_parquet('{str_path}')) "
            f"WHERE ph > h3_cell OR (ph = h3_cell AND pl > hierarchy_level) "
            f"OR (ph = h3_cell AND pl = hierarchy_level AND pd > division_id)"
        ).fetchone()
        if udiv and udiv[0] > 0:
            _raise_contract_error(
                f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: "
                f"not ordered by (h3_cell, hierarchy_level, division_id).",
                ValueError,
            )
    if is_iso_res9:
        uiso = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT mode, origin_h3, target_res9, "
            f"LAG(mode) OVER () AS pm, LAG(origin_h3) OVER () AS po, "
            f"LAG(target_res9) OVER () AS pt FROM read_parquet('{str_path}')) "
            f"WHERE pm > mode OR (pm = mode AND po > origin_h3) "
            f"OR (pm = mode AND po = origin_h3 AND pt > target_res9)"
        ).fetchone()
        if uiso and uiso[0] > 0:
            _raise_contract_error(
                f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: "
                f"not ordered by (mode, origin_h3, target_res9).",
                ValueError,
            )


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
                        if ("target_res11" in expected_contract and "entry_strategy" not in expected_contract)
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
                conn, str_path, fname, "isochrone_h3_cell" in expected_contract, is_wide_res11, is_div_bridge, is_res12, z_order_col, is_iso_res9
            )
        return True
    except duckdb.Error as e:
        logger.error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}")
        raise duckdb.Error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}") from e
