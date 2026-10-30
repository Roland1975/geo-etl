# core/logic_build_super_entity_store.py
# VERSION ID: 10

import logging
from pathlib import Path
import time
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_super_entity_store import SuperEntityMasterMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf
from core.utils.utils_super_entity import (
    ROLE_MAP,
    build_div_and_topo_lookups,
    register_lexical_macros,
)

logger = logging.getLogger(__name__)
_MATCHING_SQL = Path("core/sql/build_super_entity_store_matching.sql")
_ATOMIC_SQL = Path("core/sql/build_super_entity_store_atomic.sql")
_SITES_SQL = Path("core/sql/build_super_entity_store_sites.sql")

__all__ = ["ROLE_MAP", "SuperEntityStoreProcessor"]


class SuperEntityStoreProcessor(SuperEntityMasterMixin, BaseProcessor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [GLOBAL-ARC-36]
    Dual-Table C++ DuckDB SuperEntity & SuperPOI Consolidation Engine across all 8 active themes[cite: 1].
    Pre-computes Res 9 Road <-> Transit <-> Building topological flags (`topo_flags`)[cite: 1].
    """
    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_super_entities(
        self,
        flt_tables: Dict[str, str],
        div_bridge_expr: Optional[str],
        topo_store_expr: Optional[str],
        out_atomic_table: str,
        out_sites_table: str,
    ) -> None:
        t0 = time.time()
        radii = self.config["build_super_entity_store.matching_radii_m"]
        weights = self.config["build_super_entity_store.scoring_weights"]
        lex_threshold = float(self.config["build_super_entity_store.lexical_similarity_threshold"])
        hosting_cats = [
            str(c) for c in self.config["build_super_entity_store.semantic_hosting_categories"]
        ]
        dom_case_sql = register_lexical_macros(self.conn, self.config)
        build_div_and_topo_lookups(
            self,
            div_bridge_expr,
            topo_store_expr,
            flt_tables if isinstance(flt_tables, dict) else {},
        )
        if self._populate_master_entities(flt_tables, dom_case_sql) == 0:
            logger.warning("[GLOBAL-ARC-14] Empty state detected for build_super_entity_store.")
            self.create_empty_contract_relation(
                out_atomic_table,
                ParquetContractValidator.get_super_entities_atomic_contract(),
                is_view=False,
            )
            self.create_empty_contract_relation(
                out_sites_table,
                ParquetContractValidator.get_super_sites_consolidated_contract(),
                is_view=False,
            )
            return

        hosting_sql = ", ".join(f"'{c}'" for c in hosting_cats) if hosting_cats else "''"
        matching_sql = _MATCHING_SQL.read_text(encoding="utf-8").format(
            pass2_bld_m=float(radii["pass2_meta_building_m"]),
            pass2_lu_m=float(radii["pass2_meta_land_use_m"]),
            pass3_prox_m=float(radii["pass3_strict_proximity_m"]),
            pass1_tol_m=float(weights["pass1_containment_tol_m"]),
            pass1_min_score=float(weights["pass1_min_score"]),
            pass3_min_score=float(weights["pass3_min_score"]),
            domain_match_score=float(weights["domain_match_score"]),
            hosting_compat_score=float(weights["hosting_compat_score"]),
            house_number_bonus=float(weights["house_number_bonus"]),
            lex_threshold=lex_threshold,
            hosting_cats_sql=hosting_sql,
        )
        self.conn.execute(matching_sql)
        self.conn.execute(
            _ATOMIC_SQL.read_text(encoding="utf-8").format(out_atomic_table=out_atomic_table)
        )
        self.conn.execute(
            _SITES_SQL.read_text(encoding="utf-8").format(out_sites_table=out_sites_table)
        )
        log_perf(
            "1. Dual-Table SuperEntity & SuperPOI Consolidation",
            t0,
            "build_super_entity_store",
            conn=self.conn,
        )