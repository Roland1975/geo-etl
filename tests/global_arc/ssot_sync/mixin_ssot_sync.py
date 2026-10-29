# tests/global_arc/ssot_sync/mixin_ssot_sync.py
# VERSION ID: 02

from pathlib import Path
from typing import Dict, Set
import yaml

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest


class SsotSyncSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-30] Shared helpers for SSOT YAML syntax, test_binding, INI, and perimeters synchronization."""

    @staticmethod
    def latest_specs_dir() -> Path:
        return Path(f"docs/{get_latest_doc_version()}/yaml/specs")

    @staticmethod
    def latest_pipeline_dir() -> Path:
        return Path(f"docs/{get_latest_doc_version()}/yaml/pipeline")

    @classmethod
    def load_all_spec_perimeters(cls) -> Dict[str, Set[str]]:
        specs_dir = cls.latest_specs_dir()
        perimeters_map: Dict[str, Set[str]] = {}
        for yf in sorted(specs_dir.rglob("*.yaml")):
            data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            for spec in data.get("specifications", []):
                spec_id = str(spec.get("id", ""))
                if spec_id:
                    perimeters_map[spec_id] = {
                        str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL", "pre_flight")
                    }
        return perimeters_map