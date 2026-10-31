# core/utils/stats/stats_wide_helpers.py
# VERSION ID: 01

from typing import List


def resolve_wide_res11_dim_sql(dim_name: str, available_cols: List[str]) -> str:
    clean = dim_name.strip()
    return f"COALESCE(CAST({clean} AS VARCHAR), 'false')" if clean in available_cols else "'false'"


def pad_dim_expressions(exprs: List[str], max_dims: int = 5) -> List[str]:
    padded = list(exprs[:max_dims])
    return padded + ["''"] * max(0, max_dims - len(padded))