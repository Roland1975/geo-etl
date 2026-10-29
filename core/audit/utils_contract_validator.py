# core/audit/utils_contract_validator.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Dict, Type
import duckdb

logger = logging.getLogger(__name__)


def _raise_contract_error(msg: str, exc_cls: Type[Exception] = TypeError) -> None:
    logger.error(msg)
    raise exc_cls(msg)


def validate_parquet_file_contract(
    conn: duckdb.DuckDBPyConnection,
    file_path: Path,
    expected_contract: Dict[str, str],
    require_misc: bool = True,
    rule_tag: str = "[GLOBAL-ARC-36]"
) -> bool:
    """
    [GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Physical GeoParquet schema, CRS, Flat Schema, and Z-Order sorting validator.
    """
    try:
        str_path = file_path.as_posix()
        res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
        is_empty = (res_count is not None and res_count[0] == 0)
        actual_cols = {
            r[0]: r[1] for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
        }
        is_flat_h3 = "isochrone_h3_cell" in expected_contract
        is_wide_res11 = "h3_res11" in expected_contract
        is_div_bridge = "h3_cell" in expected_contract and "hierarchy_level" in expected_contract
        if is_flat_h3 or is_wide_res11 or is_div_bridge:
            for act_col, act_type in actual_cols.items():
                if "[" in act_type or any(t in act_type.upper() for t in ("LIST", "ARRAY", "STRUCT", "MAP")):
                    _raise_contract_error(
                        f"[GLOBAL-ARC-45] Flat Schema Violation in {file_path.name}: "
                        f"Nested column '{act_col}' ({act_type}) is strictly forbidden."
                    )

        for col_name, exp_type in expected_contract.items():
            if col_name not in actual_cols:
                _raise_contract_error(
                    f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}",
                    ValueError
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
            elif exp_type.startswith("BIGINT[") and not act_type.startswith("BIGINT["):
                _raise_contract_error(
                    f"{rule_tag} Type mismatch for '{col_name}'. Expected array of BIGINT, got {act_type}"
                )
            elif exp_type.startswith("VARCHAR[") and not act_type.startswith("VARCHAR["):
                _raise_contract_error(
                    f"{rule_tag} Type mismatch for '{col_name}'. Expected array of VARCHAR, got {act_type}"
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
            _raise_contract_error(
                f"{rule_tag} Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}"
            )
        if is_flat_h3 and not is_empty:
            unsorted = conn.execute(
                f"SELECT COUNT(*) FROM ("
                f"SELECT origin_h3_cell, isochrone_h3_cell, "
                f"LAG(origin_h3_cell) OVER () AS po, LAG(isochrone_h3_cell) OVER () AS pc "
                f"FROM read_parquet('{str_path}')"
                f") WHERE po > origin_h3_cell OR (po = origin_h3_cell AND pc > isochrone_h3_cell)"
            ).fetchone()
            if unsorted and unsorted[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: "
                    f"Rows are not strictly ordered by (origin_h3_cell, isochrone_h3_cell).",
                    ValueError
                )
        if is_wide_res11 and not is_empty:
            unsorted_11 = conn.execute(
                f"SELECT COUNT(*) FROM ("
                f"SELECT h3_res11, LAG(h3_res11) OVER () AS p11 FROM read_parquet('{str_path}')"
                f") WHERE p11 > h3_res11"
            ).fetchone()
            if unsorted_11 and unsorted_11[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: "
                    f"Rows are not strictly ordered by h3_res11.",
                    ValueError
                )
        if is_div_bridge and not is_empty:
            unsorted_div = conn.execute(
                f"SELECT COUNT(*) FROM ("
                f"SELECT h3_cell, hierarchy_level, division_id, "
                f"LAG(h3_cell) OVER () AS ph, LAG(hierarchy_level) OVER () AS pl, LAG(division_id) OVER () AS pd "
                f"FROM read_parquet('{str_path}')"
                f") WHERE ph > h3_cell OR (ph = h3_cell AND pl > hierarchy_level) "
                f"OR (ph = h3_cell AND pl = hierarchy_level AND pd > division_id)"
            ).fetchone()
            if unsorted_div and unsorted_div[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: "
                    f"Rows are not strictly ordered by (h3_cell, hierarchy_level, division_id).",
                    ValueError
                )
        return True
    except duckdb.Error as e:
        logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
        raise e