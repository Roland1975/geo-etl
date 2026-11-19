# tests/global_arc/scale_up/mixin_scale_up.py
# VERSION ID: 03

from pathlib import Path
from typing import List
import yaml

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


class ScaleUpSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-30], [GLOBAL-ARC-40], [GLOBAL-ARC-42], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-46] & [GLOBAL-ARC-48] Shared helper resolving stage perimeters from SSOT YAML specifications."""

    @staticmethod
    def get_spec_perimeters(spec_id: str) -> List[str]:
        specs_dir = Path(f"docs/{get_latest_doc_version()}/yaml/specs")
        for yf in sorted(specs_dir.rglob("*.yaml")):
            data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            for spec in data.get("specifications", []):
                if spec.get("id") == spec_id:
                    return [str(p) for p in spec.get("perimeters", []) if str(p) != "GLOBAL"]
        return []