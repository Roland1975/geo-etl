# core/mixins/build_feature_store/mixin_category_paths.py
# VERSION ID: 01

import logging
from typing import List, Optional
import duckdb

logger = logging.getLogger(__name__)


class CategoryPathsMixin:
    """
    [GLOBAL-ARC-15], [GLOBAL-ARC-31] & [REG-FLT-SEM-01] SSOT category path resolution and probing[cite: 1].
    """
    conn: duckdb.DuckDBPyConnection

    def _get_category_path(self, theme: str, feature_type: str) -> Optional[str]:
        try:
            from core.parquet_contracts import ParquetContractValidator

            mappings = ParquetContractValidator.get_semantic_filter_mappings()
            schema_key = f"{theme}_{feature_type}"
            if schema_key in mappings and mappings[schema_key]:
                clean_path = str(mappings[schema_key]).strip()
                return (
                    clean_path
                    if clean_path.startswith("misc.")
                    else f"misc.{clean_path}"
                )
        except (OSError, ValueError, KeyError) as e:
            logger.warning(
                f"Failed to retrieve category path from SSOT for {theme}_{feature_type}: {e}"
            )
        return None

    def _resolve_active_category_paths(
        self,
        source_expression: str,
        theme: str,
        feature_type: str,
    ) -> List[str]:
        primary_path = self._get_category_path(theme, feature_type)
        if not primary_path:
            return []

        candidates = [primary_path]
        if primary_path == "misc.subtype":
            candidates.append("misc.class")
        elif primary_path == "misc.basic_category":
            candidates.append("misc.category")

        active_paths: List[str] = []
        for candidate in candidates:
            try:
                self.conn.execute(
                    f"SELECT {candidate} FROM {source_expression} LIMIT 0"
                )
                active_paths.append(candidate)
            except duckdb.BinderException:
                continue
        return active_paths