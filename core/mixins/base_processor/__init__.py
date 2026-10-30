# core/mixins/base_processor/__init__.py
# VERSION ID: 01

from core.mixins.base_processor.mixin_empty_contract import EmptyContractMixin
from core.mixins.base_processor.mixin_relation_introspection import (
    RelationIntrospectionMixin,
)


class SchemaIntrospectionMixin(RelationIntrospectionMixin, EmptyContractMixin):
    """
    [GLOBAL-ARC-14] & [GLOBAL-ARC-31] DuckDB relation introspection, canonical parent entity_id
    resolution, and 0-row SSOT contract relation creation mixin[cite: 1].
    """


__all__ = [
    "RelationIntrospectionMixin",
    "EmptyContractMixin",
    "SchemaIntrospectionMixin",
]