# core/mixins/build_entity_clipped_store/__init__.py
# VERSION ID: 02

from core.mixins.build_entity_clipped_store.mixin_clip_worker import ClipWorkerMixin

build_clip_chunk_sql = ClipWorkerMixin.build_clip_chunk_sql

__all__ = ["ClipWorkerMixin", "build_clip_chunk_sql"]