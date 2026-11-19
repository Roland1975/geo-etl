# executors/mixins/base_executor/mixin_upstream_files.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class UpstreamFilesMixin:
    """[GLOBAL-ARC-31] & [REG-GEN-SRC-01] Upstream Parquet file resolution mixin."""
    config: Dict[str, Any]
    dag_id: str
    toi_name: str
    inputs_dict: Dict[str, Path]
    get_active_schemas: Callable[[], List[str]]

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

    def _resolve_pq(self, dep_id: str, filename: str) -> Optional[str]:
        stg_dir = self.inputs_dict[dep_id] if dep_id in self.inputs_dict else None
        pq_path = (
            (stg_dir / filename)
            if (stg_dir is not None and (stg_dir / filename).exists())
            else self.find_upstream_file(filename)
        )
        return f"read_parquet('{pq_path.as_posix()}')" if pq_path else None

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