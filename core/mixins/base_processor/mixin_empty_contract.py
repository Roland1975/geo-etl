# core/mixins/base_processor/mixin_empty_contract.py
# VERSION ID: 01

from typing import Dict, Optional
import duckdb


class EmptyContractMixin:
    """
    [GLOBAL-ARC-14], [GLOBAL-ARC-31] & [GLOBAL-ARC-37] Creates a 0-row VIEW or TABLE strictly typed to SSOT[cite: 1].
    """
    conn: duckdb.DuckDBPyConnection

    def create_empty_contract_relation(
        self,
        output_name: str,
        contract: Dict[str, str],
        is_view: bool = True,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> None:
        active_conn = target_conn if target_conn is not None else self.conn
        empty_cols = [
            f"NULL::GEOMETRY('EPSG:3812') AS {col}"
            if dtype == "GEOMETRY('EPSG:3812')"
            else (
                f"NULL::GEOMETRY AS {col}"
                if "GEOMETRY" in dtype
                else (
                    f"MAP([], [])::{dtype} AS {col}"
                    if dtype.startswith("MAP")
                    else (
                        f"[]::{dtype} AS {col}"
                        if dtype.endswith("[]")
                        else f"NULL::{dtype} AS {col}"
                    )
                )
            )
            for col, dtype in contract.items()
        ]
        rel_kw = "VIEW" if is_view else "TABLE"
        active_conn.execute(
            f"CREATE {rel_kw} {output_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0"
        )