# tools/mixins/audit_workspace/mixin_csv_footprint_auditor.py

from typing import Dict, List, Set

from core.utils.utils_config import resolve_active_csv_footprint as _resolve_ssot_footprint


class CsvFootprintAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Dynamic enabled=true CSV footprint resolution and I1..I9 SSOT audit."""

    @staticmethod
    def resolve_active_csv_footprint(csv_rows: Dict[str, List[Dict[str, str]]]) -> Dict[str, Set[str]]:
        fp = _resolve_ssot_footprint(csv_rows)
        return {
            "active_perimeters": set(fp["active_perimeters"]),
            "active_countries": set(fp["active_countries"]),
            "active_bundles": set(fp["active_bundles"]),
            "active_gtfs_profiles": set(fp["active_gtfs_profiles"]),
            "active_operators": set(fp["active_operators"]),
        }

    @classmethod
    def collect_active_footprint_issues(cls, csv_rows: Dict[str, List[Dict[str, str]]]) -> List[str]:
        return list(_resolve_ssot_footprint(csv_rows)["issues"])
