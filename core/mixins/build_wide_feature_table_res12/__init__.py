# core/mixins/build_wide_feature_table_res12/__init__.py
# VERSION ID: 01

from core.mixins.build_wide_feature_table_res12.mixin_wide_res12_matrix import (
    WideRes12MatrixMixin,
)
from core.mixins.build_wide_feature_table_res12.mixin_wide_res12_tuples import (
    WideRes12TuplesMixin,
)

__all__ = ["WideRes12TuplesMixin", "WideRes12MatrixMixin"]
