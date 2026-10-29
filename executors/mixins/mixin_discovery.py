# executors/mixins/mixin_discovery.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import OVERTURE_SCHEMAS


class UpstreamDiscoveryMixin:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [REG-GEN-SRC-01] Upstream Parquet file and active schema discovery mixin.
    """
    config: Dict[str, Any]
    dag_id: str
    toi_name: str
    inputs_dict: Dict[str, Path]

    def find_upstream_file(self, filename: str) -> Optional[Path]:
        for dep_dir in self.inputs_dict.values():
            candidate = dep_dir / filename
            if candidate.exists():
                return candidate
            if filename.endswith(".parquet") and not filename.endswith(f"_{self.toi_name}.parquet"):
                legacy = dep_dir / f"{filename[:-8]}_{self.toi_name}.parquet"
                if legacy.exists():
                    return legacy
        return None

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

    def discover_upstream_schema_exprs(
        self, schemas: Optional[List[str]] = None, dep_id: str = "filter_entity_store"
    ) -> Dict[str, str]:
        target_schemas = schemas if schemas is not None else self.get_active_schemas()
        dep_dir = self.inputs_dict[dep_id] if dep_id in self.inputs_dict else None
        exprs: Dict[str, str] = {}
        for schema in target_schemas:
            fname, legacy_fname = f"{schema}.parquet", f"{schema}_{self.toi_name}.parquet"
            if dep_dir is not None and (dep_dir / fname).exists():
                cand: Optional[Path] = dep_dir / fname
            elif dep_dir is not None and (dep_dir / legacy_fname).exists():
                cand = dep_dir / legacy_fname
            else:
                cand = self.find_upstream_file(fname)
            if cand is not None and cand.exists():
                exprs[schema] = f"read_parquet('{cand.as_posix()}')"
        return exprs