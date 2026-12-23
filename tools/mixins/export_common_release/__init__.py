# tools/mixins/export_common_release/__init__.py

from typing import FrozenSet, Tuple

COMMON_SCHEMA_VERSION: str = "common_release_v1"
COMMON_MANIFEST_FILENAME: str = "common_manifest.json"
COMMON_CATALOG_CSVS: Tuple[str, ...] = (
    "commercial_territories_cfg.csv",
    "commercial_portal_routing_cfg.csv",
    "commercial_columns_cfg.csv",
    "gtfs_sources_cfg.csv",
)
COMMON_EXPORTS_META_FILES: Tuple[Tuple[str, str], ...] = (
    ("release_manifest.json", "datarade/manifests/release_manifest.json"),
    ("s3_upload_manifest.json", "datarade/manifests/s3_upload_manifest.json"),
    ("territory_boundaries.geojson", "datarade/manifests/territory_boundaries.geojson"),
    ("DATA_DICTIONARY.csv", "datarade/docs/DATA_DICTIONARY.csv"),
    ("PORTAL_OFFERS_AND_PRICING_MATRIX.md", "datarade/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md"),
    ("PUBLISH_PLAYBOOK_DATARADE.md", "datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md"),
    ("MASTER_CATALOG_AND_PRICING_MATRIX.md", "datarade/docs/MASTER_CATALOG_AND_PRICING_MATRIX.md"),
)
COMMON_LEGAL_FILES: Tuple[str, ...] = (
    "ATTRIBUTION_AND_LICENSES.txt",
    "DIRECT_B2B_EULA_TEMPLATE.md",
    "PRIVACY_GDPR_STATEMENT.md",
)
RELEASE_SEAL_KEYS: Tuple[str, ...] = (
    "ssot_build_id",
    "ssot_snapshot_rel",
    "ssot_bundle_sha256",
    "common_export_rel",
    "common_bundle_sha256",
)
FORBIDDEN_COMMON_EXTS: FrozenSet[str] = frozenset({".py", ".pyc", ".pyo", ".parquet"})

from tools.mixins.export_common_release.mixin_common_release_guards import CommonReleaseGuardsMixin
from tools.mixins.export_common_release.mixin_common_release_writer import CommonReleaseWriterMixin

__all__ = [
    "COMMON_CATALOG_CSVS",
    "COMMON_EXPORTS_META_FILES",
    "COMMON_LEGAL_FILES",
    "COMMON_MANIFEST_FILENAME",
    "COMMON_SCHEMA_VERSION",
    "CommonReleaseGuardsMixin",
    "CommonReleaseWriterMixin",
    "FORBIDDEN_COMMON_EXTS",
    "RELEASE_SEAL_KEYS",
]
