# executors/mixins/base_executor/mixin_active_schemas.py
# VERSION ID: 01

from typing import Any, Dict, List

from config.settings import OVERTURE_SCHEMAS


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