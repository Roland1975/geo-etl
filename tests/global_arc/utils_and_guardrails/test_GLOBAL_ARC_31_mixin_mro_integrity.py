# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py
# VERSION ID: 02

import ast
from pathlib import Path
import pytest

from core.logic_build_context_store_res10 import ContextStoreRes10Processor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_feature_store import FeatureStoreProcessor
from core.logic_build_super_entity_store import SuperEntityStoreProcessor
from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.logic_map_res8_cube import Res8CubeMapProcessor
from core.logic_reduce_res8_reports import Res8ReportsReduceProcessor
from core.logic_topology_face_to_face import TopologyProcessor
from core.mixins.base_processor import SchemaIntrospectionMixin
from tests.base_test import BaseGeoETLTest


class TestGlobalArc31MixinMroIntegrity(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Verifies that mixins never shadow SchemaIntrospectionMixin or BaseProcessor via NotImplementedError stubs[cite: 1]."""

    def test_GLOBAL_ARC_31_no_mro_stub_shadowing_in_mixins(self) -> None:
        mixin_files = (
            sorted(Path("core/mixins").rglob("*.py"))
            + sorted(Path("executors/mixins").rglob("*.py"))
            + sorted(Path("tools/mixins").rglob("*.py"))
        )
        violations = []
        for mf in mixin_files:
            tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.Raise) and node.exc is not None:
                    exc_name = (
                        node.exc.id if isinstance(node.exc, ast.Name)
                        else (node.exc.func.id if isinstance(node.exc, ast.Call) and isinstance(node.exc.func, ast.Name) else "")
                    )
                    if exc_name == "NotImplementedError":
                        violations.append(f"{mf.as_posix()}:{node.lineno}: forbidden NotImplementedError stub")

        for proc_cls in (
            SpatialIndexingProcessor,
            EntityClippedStoreProcessor,
            TopologyProcessor,
            SuperEntityStoreProcessor,
            FeatureStoreProcessor,
            ContextStoreRes10Processor,
            WideFeatureTableRes11Processor,
            Res8CubeMapProcessor,
            Res8ReportsReduceProcessor,
        ):
            assert proc_cls.get_relation_columns is SchemaIntrospectionMixin.get_relation_columns
            assert proc_cls.resolve_entity_id_expr is SchemaIntrospectionMixin.resolve_entity_id_expr
            assert proc_cls.create_empty_contract_relation is SchemaIntrospectionMixin.create_empty_contract_relation

        if violations:
            pytest.fail("[GLOBAL-ARC-31] Mixin MRO shadowing violation:\n" + "\n".join(violations))