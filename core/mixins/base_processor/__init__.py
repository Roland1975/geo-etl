# core/mixins/base_processor/__init__.py
# VERSION ID: 02

from core.mixins.base_processor.mixin_category_paths import CategoryPathsMixin
from core.mixins.base_processor.mixin_empty_contract import EmptyContractMixin
from core.mixins.base_processor.mixin_relation_introspection import (
    RelationIntrospectionMixin,
)
from core.mixins.base_processor.mixin_semantic_expressions import (
    SemanticExpressionsMixin,
)


class SchemaIntrospectionMixin(RelationIntrospectionMixin, EmptyContractMixin):
    """
    [GLOBAL-ARC-14] & [GLOBAL-ARC-31] DuckDB relation introspection, canonical parent entity_id
    resolution, and 0-row SSOT contract relation creation mixin.
    """


class SemanticFilterIntrospectionMixin(CategoryPathsMixin, SemanticExpressionsMixin):
    """
    [GLOBAL-ARC-15], [GLOBAL-ARC-31] & [REG-FLT-SEM-01] Shared semantic path and bi-level
    category introspection mixin for base processors.
    """


__all__ = [
    "RelationIntrospectionMixin",
    "EmptyContractMixin",
    "SchemaIntrospectionMixin",
    "CategoryPathsMixin",
    "SemanticExpressionsMixin",
    "SemanticFilterIntrospectionMixin",
]