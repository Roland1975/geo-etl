# core/logic_build_portal.py

from pathlib import Path
from typing import Any, Dict

from core.base_builder import BaseBuilder
from core.mixins.builder_datarade import BuilderDataradeMixin
from core.mixins.builder_public import BuilderPublicMixin
from core.mixins.builder_sources import BuilderSourcesMixin


class PortalBuilderProcessor(
    BuilderSourcesMixin,
    BuilderPublicMixin,
    BuilderDataradeMixin,
    BaseBuilder,
):
    """[BUILDER-BUILD-03] Orchestrates read-only upstream loading and public/Datarade portal builds."""

    def __init__(self, root_dir: Path, config: Dict[str, Any]) -> None:
        super().__init__(root_dir=root_dir, config=config)

    def run_build(self, target: str = "public") -> Dict[str, Any]:
        clean_target = str(target).strip().lower()
        if clean_target not in ("public", "datarade", "all"):
            raise ValueError(
                f"[BUILDER-BUILD-03] Invalid build target '{target}' (expected: public, datarade, all)."
            )
        upstream_ctx = self.load_upstream_context()
        release_id = str(self.config["sources.release_id"]).strip()
        summary: Dict[str, Any] = {
            "target": clean_target,
            "release_id": release_id,
            "catalog_version": release_id,
            "ssot_build_id": str(upstream_ctx["ssot"]["build_id"]),
            "ssot_available": bool(upstream_ctx["ssot"]["available"]),
            "gtfs_operators_count": int(upstream_ctx["gtfs_operators_count"]),
        }
        if clean_target in ("public", "all"):
            summary["public"] = self.build_public_site(upstream_ctx)
        if clean_target in ("datarade", "all"):
            summary["datarade"] = self.build_datarade_kit(upstream_ctx)
        return summary
