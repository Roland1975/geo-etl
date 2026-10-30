# core/audit/utils_contract_validator.py
# VERSION ID: 04

import logging
from pathlib import Path
from typing import Dict, Type
import duckdb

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
    if is_wide_res11:
        u11 = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT h3_res11, LAG(h3_res11) OVER () AS p11 "
            f"FROM read_parquet('{str_path}')) WHERE p11 > h3_res11"
        ).fetchone()
        if u11 and u11[0] > 0:
            _raise_contract_error(
                f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: not ordered by h3_res11.",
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
        is_flat_h3 = "isochrone_h3_cell" in expected_contract
        is_wide_res11 = "h3_res11" in expected_contract
        is_div_bridge = "h3_cell" in expected_contract and "hierarchy_level" in expected_contract
        if is_flat_h3 or is_wide_res11 or is_div_bridge:
            for act_col, act_type in actual_cols.items():
                if "[" in act_type or any(
                    t in act_type.upper() for t in ("LIST", "ARRAY", "STRUCT", "MAP")
                ):
                    _raise_contract_error(
                        f"[GLOBAL-ARC-45] Flat Schema Violation in {fname}: "
                        f"Nested column '{act_col}' ({act_type}) is strictly forbidden."
                    )
        for col_name, exp_type in expected_contract.items():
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
                    _raise_contract_error(
                        f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {act_type}"
                    )
                if exp_type != "GEOMETRY" and n_exp != n_act:
                    _raise_contract_error(
                        f"{rule_tag} CRS/Geometry mismatch for '{col_name}'. Expected {exp_type}, got {act_type}"
                    )
            elif exp_type.startswith(("BIGINT[", "VARCHAR[")):
                if not act_type.startswith(exp_type[:7]):
                    _raise_contract_error(
                        f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}"
                    )
            elif exp_type.startswith(("MAP", "STRUCT")):
                pfx = "MAP" if exp_type.startswith("MAP") else "STRUCT"
                if not act_type.startswith(pfx) or (exp_type != pfx and n_exp != n_act):
                    _raise_contract_error(
                        f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}"
                    )
            elif n_exp != n_act:
                _raise_contract_error(
                    f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}"
                )
        if require_misc and ("misc" not in actual_cols or not actual_cols["misc"].startswith("STRUCT")):
            _raise_contract_error(f"{rule_tag} Contract Violation: 'misc' missing in {fname}")
        if not is_empty:
            _verify_z_order_sorting(conn, str_path, fname, is_flat_h3, is_wide_res11, is_div_bridge)
        return True
    except duckdb.Error as e:
        logger.error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}")
        raise duckdb.Error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}") from e