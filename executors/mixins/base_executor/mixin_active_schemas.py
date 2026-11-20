# executors/mixins/base_executor/mixin_active_schemas.py
# VERSION ID: 02

import logging
from typing import Any, Dict, List, Optional

from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)


class ActiveSchemasMixin:
    """[GLOBAL-ARC-25] & [GLOBAL-ARC-31] Active thematic schema resolution mixin."""
    config: Dict[str, Any]
    dag_id: str

    def get_active_schemas(self) -> List[str]:
        active: List[str] = []
        for s in OVERTURE_SCHEMAS:
            stage_key, global_key = f"{self.dag_id}.{s}", f"global.{s}"
            if stage_key in self.config:
                if bool(self.config[stage_key]):
                    active.append(s)
            elif global_key in self.config and bool(self.config[global_key]):
                active.append(s)
        return active

    def resolve_enabled_schema_row(
        self, cfg_rows: Dict[str, Dict[str, str]], schema: str
    ) -> Optional[Dict[str, str]]:
        """[GLOBAL-ARC-25] Fail-Fast CSV row lookup for an active schema; returns None when disabled via CSV."""
        if schema not in cfg_rows:
            raise KeyError(f"[GLOBAL-ARC-25] Active schema '{schema}' missing from the '{self.dag_id}' CSV config.")
        row_cfg = cfg_rows[schema]
        if str(row_cfg["enabled"]).strip().lower() == "false":
            logger.info(f"   -> Skipping '{schema}' (disabled via '{self.dag_id}' CSV config override).")
            return None
        return row_cfg
