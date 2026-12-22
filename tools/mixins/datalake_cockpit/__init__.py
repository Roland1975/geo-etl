# tools/mixins/datalake_cockpit/__init__.py

from typing import Tuple

CANONICAL_9_HASH_KEYS: Tuple[str, ...] = (
    "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash",
    "osm_pbf_hash", "osm_graph_hash", "gtfs_bundle_hash",
    "tiles_hash", "valhalla_graph_hash", "cache_res6_hash",
)
OVERTURE_DERIVED_MANIFEST_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("divisions", "divisions", "divisions_manifest.json"),
    ("profiles", "profiles", "profiles_manifest.json"),
    ("road_network", "morphology", "road_network_manifest.json"),
    ("morphology", "morphology", "morphology_manifest.json"),
    ("origins", "routing", "origins_manifest.json"),
    ("routing", "routing", "routing_manifest.json"),
)

from tools.mixins.datalake_cockpit.mixin_cockpit_coherence import CockpitCoherenceMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_detail_pages import CockpitDetailPagesMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_baseline import CockpitE2eBaselineMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_indexer import (
    CORRIDOR_DATASET,
    CORRIDOR_FULL_TILES,
    GAP_MIN_DELTA_PCT,
    CockpitE2eIndexerMixin,
)
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_ingestion import CockpitE2eIngestionMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_timeline import CockpitE2eTimelineMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_vertical_svg import CockpitE2eVerticalSvgMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_layout_assets import CockpitLayoutAssetsMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_link_helpers import CockpitLinkHelpersMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_overview_pages import CockpitOverviewPagesMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_release_pins import CockpitReleasePinsMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_runs_indexer import CockpitRunsIndexerMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_store_scanner import CockpitStoreScannerMixin


class CockpitHtmlRenderer(
    CockpitE2eTimelineMixin,
    CockpitE2eVerticalSvgMixin,
    CockpitDetailPagesMixin,
    CockpitOverviewPagesMixin,
    CockpitLinkHelpersMixin,
    CockpitLayoutAssetsMixin,
):
    """[TOOL-DEVEX-12] & [GLOBAL-ARC-31] Composite static offline HTML5/CSS/JS renderer mixin."""


__all__ = [
    "CANONICAL_9_HASH_KEYS",
    "OVERTURE_DERIVED_MANIFEST_SPECS",
    "CORRIDOR_DATASET",
    "CORRIDOR_FULL_TILES",
    "GAP_MIN_DELTA_PCT",
    "CockpitStoreScannerMixin",
    "CockpitRunsIndexerMixin",
    "CockpitCoherenceMixin",
    "CockpitE2eIndexerMixin",
    "CockpitE2eIngestionMixin",
    "CockpitE2eBaselineMixin",
    "CockpitE2eTimelineMixin",
    "CockpitE2eVerticalSvgMixin",
    "CockpitLayoutAssetsMixin",
    "CockpitLinkHelpersMixin",
    "CockpitOverviewPagesMixin",
    "CockpitDetailPagesMixin",
    "CockpitReleasePinsMixin",
    "CockpitHtmlRenderer",
]
