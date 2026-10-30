# core/mixins/base_mapreduce/__init__.py
# VERSION ID: 01

from core.mixins.base_mapreduce.mixin_batch_concurrency import BatchConcurrencyMixin
from core.mixins.base_mapreduce.mixin_batch_spill import BatchSpillMapReduceMixin
from core.mixins.base_mapreduce.mixin_thread_concurrency import (
    ThreadPoolConcurrencyMixin,
)


class ConcurrencyPoolMixin(BatchConcurrencyMixin, ThreadPoolConcurrencyMixin):
    """
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-41], [GLOBAL-ARC-42] & [GLOBAL-ARC-48]
    Disjoint spatial/Z-Order batching and Fail-Fast Spawn ProcessPool / ThreadPool mixin[cite: 1].
    """


__all__ = [
    "BatchConcurrencyMixin",
    "ThreadPoolConcurrencyMixin",
    "ConcurrencyPoolMixin",
    "BatchSpillMapReduceMixin",
]