# core/base_mapreduce_processor.py

from core.base_processor import BaseProcessor
from core.mixins.base_mapreduce import ConcurrencyPoolMixin


class BaseMapReduceProcessor(ConcurrencyPoolMixin, BaseProcessor):
    """
    [GLOBAL-ARC-42] & [GLOBAL-ARC-48] Base OOP Map-Reduce Processor
    inheriting ConcurrencyPoolMixin and BaseProcessor.
    """