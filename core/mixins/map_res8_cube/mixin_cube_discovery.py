# core/mixins/map_res8_cube/mixin_cube_discovery.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.mixins.base_processor import SchemaIntrospectionMixin
from core.utils.utils_execution import get_stage_run_dir


class CubeDiscoveryMixin(SchemaIntrospectionMixin):
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Stage directory and Parquet file discovery for Stage 98[cite: 1]."""
    config: Dict[str, Any]

    def _resolve_stage_dir(
        self, run_dir: Path, dag_id: str, inputs_dict: Optional[Dict[str, Path]] = None
    ) -> Path:
        if inputs_dict and dag_id in inputs_dict and inputs_dict[dag_id].exists():
            return inputs_dict[dag_id]
        cand = get_stage_run_dir(self.config, run_dir, dag_id)
        return cand if cand.exists() else (run_dir / dag_id)

    @staticmethod
    def _find_parquet(
        stage_dir: Path, stem: str, all_schemas: Optional[List[str]] = None
    ) -> Optional[Path]:
        if not stage_dir.exists():
            return None
        if (stage_dir / f"{stem}.parquet").exists():
            return stage_dir / f"{stem}.parquet"
        longer = [s for s in (all_schemas or []) if s != stem and s.startswith(f"{stem}_")]
        matches = [
            c
            for c in sorted(stage_dir.glob(f"{stem}_*.parquet"))
            if not any(c.stem.startswith(f"{lg}_") for lg in longer)
        ]
        return matches[0] if matches else None