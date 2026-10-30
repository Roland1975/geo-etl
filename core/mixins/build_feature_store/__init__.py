# core/mixins/build_feature_store/__init__.py
# VERSION ID: 01

from core.mixins.build_feature_store.mixin_category_paths import CategoryPathsMixin
from core.mixins.build_feature_store.mixin_semantic_expressions import (
    SemanticExpressionsMixin,
)


class SemanticFilterIntrospectionMixin(CategoryPathsMixin, SemanticExpressionsMixin):
    """
    [GLOBAL-ARC-15], [GLOBAL-ARC-31] & [REG-FLT-SEM-01] Shared semantic path and bi-level
    category introspection mixin for SemanticFilteringProcessor and FeatureStoreProcessor[cite: 1].
    """


__all__ = [
    "CategoryPathsMixin",
    "SemanticExpressionsMixin",
    "SemanticFilterIntrospectionMixin",
]