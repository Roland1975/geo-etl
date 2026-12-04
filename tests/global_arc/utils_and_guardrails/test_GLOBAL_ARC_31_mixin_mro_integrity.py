# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py

import ast
from pathlib import Path
from typing import Dict, Set
import pytest

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_pyramid_poles_nms import BuildPyramidPolesNmsProcessor
from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.logic_compute_local_nuisances_res12 import ComputeLocalNuisancesRes12Processor
from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.logic_infra_build_transit_baseline import InfraBuildTransitBaselineProcessor
from core.logic_infra_build_valhalla_graph import InfraBuildValhallaGraphProcessor
from core.logic_infra_prep_gtfs import InfraPrepGtfsProcessor
from core.logic_infra_swap_and_healthcheck import InfraSwapAndHealthcheckProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.logic_overture_build_division_store import OvertureDivisionStoreProcessor
from core.logic_overture_diff_and_audit import OvertureDiffAndAuditLogic
from core.logic_overture_fetch_raw import OvertureFetchRawLogic
from core.logic_overture_profile_territory_rules import OvertureTerritoryProfilerProcessor
from core.logic_overture_validate_contracts import OvertureValidateContractsLogic
from core.logic_prep_origins_res11 import PrepOriginsRes11Processor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.logic_prep_targets_1d_line import PrepTargets1dLineProcessor
from core.logic_prep_targets_2d_multi_street import PrepTargets2dMultiStreetProcessor
from core.logic_prep_targets_2d_single_street import PrepTargets2dSingleStreetProcessor
from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.logic_route_valhalla_sparse_res11 import RouteValhallaSparseRes11Processor
from core.logic_snap_facade_entities_res12 import SnapFacadeEntitiesRes12Processor
from core.logic_wide_query import WideTableQueryEngine
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.utils.utils_dag_routing import resolve_overture_derived_divisions_dir
from tests.base_test import BaseGeoETLTest
from tools.audit_fractal import AuditFractalTool
from tools.audit_overture import AuditOvertureTool
from tools.audit_workspace import AuditWorkspaceTool, run_workspace_audit
from tools.base_tool import BaseCLITool
from tools.batch_scheduler import BatchSchedulerTool
from tools.batch_spawn_plan import BatchSpawnPlanTool
from tools.build_transit_baseline import TransitBaselineTool
from tools.build_valhalla_isochrones import ValhallaIsochronesTool
from tools.check_qa import CheckQaTool
from tools.export_codebase import ExportCodebaseTool
from tools.export_validate import ExportValidateTool
from tools.fetch_overture import FetchOvertureTool
from tools.generate_docs import GenerateDocsTool
from tools.impact_graph import ImpactGraphTool
from tools.inspect_capsule import InspectCapsuleTool
from tools.migrate_infra_layout import MigrateInfraLayoutTool
from tools.overture_admin import OvertureAdminTool
from tools.prepare_infra_sources import PrepareInfraSourcesTool
from tools.qa_viewer import QaViewerTool
from tools.schema_probe import SchemaProbeTool
from tools.sql_probe import SqlProbeTool
from tools.sync_headers import SyncHeadersTool
from tools.toggle_aliases import ToggleAliasesTool
from tools.toi_country_selector import ToiCountrySelectorTool


class TestGlobalArc31MixinMroIntegrity(BaseGeoETLTest):
    """
    [GLOBAL-ARC-31] & [GLOBAL-ARC-24] Verifies:
    1. Zero NotImplementedError stubs in mixins,
    2. Orthogonal micro-mixins (zero sibling inheritance inside mixin_*.py to prevent C3 MRO conflicts),
    3. Zero ': Callable' attribute shadowing in tools/mixins/,
    4. Active rejection of non-orthogonal mixins by AuditWorkspaceTool._audit_single_mixin_ast,
    5. Valid C3 MRO linearization on all Core Processors and CLI Tools.
    """

    def test_GLOBAL_ARC_31_no_mro_stub_shadowing_and_orthogonal_mixins(self) -> None:
        mixin_files = [
            p for r in (Path("core/mixins"), Path("executors/mixins"), Path("tools/mixins"))
            for p in sorted(r.rglob("*.py")) if p.name != "__init__.py"
        ]
        pkg_classes: Dict[Path, Set[str]] = {}
        for mf in mixin_files:
            t = ast.parse(mf.read_text(encoding="utf-8"))
            pkg_classes.setdefault(mf.parent, set()).update(
                n.name for n in t.body if isinstance(n, ast.ClassDef)
            )

        violations = []
        for mf in mixin_files:
            rel = mf.as_posix()
            siblings = pkg_classes.get(mf.parent, set())
            violations.extend(AuditWorkspaceTool._audit_single_mixin_ast(mf, rel, siblings))
            tree = ast.parse(mf.read_text(encoding="utf-8"), filename=rel)
            for walk_node in ast.walk(tree):
                if isinstance(walk_node, ast.Raise) and walk_node.exc is not None:
                    exc_name = (
                        walk_node.exc.id if isinstance(walk_node.exc, ast.Name)
                        else (walk_node.exc.func.id if isinstance(walk_node.exc, ast.Call) and isinstance(walk_node.exc.func, ast.Name) else "")
                    )
                    if exc_name == "NotImplementedError":
                        violations.append(f"{rel}:{walk_node.lineno}: forbidden NotImplementedError stub")

        bad_mixin = self.tmp_path / "mixin_bad.py"
        bad_mixin.write_text(
            "from typing import Callable\n"
            "class BadMixin(SiblingMixin):\n"
            "    helper: Callable[..., int]\n"
            "    def run(self) -> int:\n"
            "        return 1\n",
            encoding="utf-8",
        )
        neg_errs = AuditWorkspaceTool._audit_single_mixin_ast(
            bad_mixin, "tools/mixins/dummy/mixin_bad.py", {"BadMixin", "SiblingMixin"}
        )
        assert any("forbidden sibling mixin inheritance" in e for e in neg_errs)
        assert any("tools micro-mixin must have 0 base classes" in e for e in neg_errs)
        assert any("forbidden ': Callable' attribute" in e for e in neg_errs)

        bad_nested_mixin = self.tmp_path / "mixin_nested.py"
        bad_nested_mixin.write_text(
            "class NestedMixin:\n    def outer(self) -> int:\n        def _inner() -> int: return 1\n"
            "        async def _async_inner() -> int: return 2\n        return _inner()\n",
            encoding="utf-8",
        )
        nested_mixin_errs = AuditWorkspaceTool._audit_single_mixin_ast(
            bad_nested_mixin, "tools/mixins/dummy/mixin_nested.py", {"NestedMixin"}
        )
        assert any("forbidden nested def/async def" in e and "_inner:" in e and "_async_inner:" in e for e in nested_mixin_errs)

        sim_root = self.tmp_path / "nested_util_sim"
        bad_util = sim_root / "core/utils/sample_pkg/bad_nested_util.py"
        bad_util.parent.mkdir(parents=True, exist_ok=True)
        bad_util.write_text(
            "# core/utils/sample_pkg/bad_nested_util.py\ndef outer() -> int:\n"
            "    def _inner() -> int: return 1\n    async def _async_inner() -> int: return 2\n    return _inner()\n",
            encoding="utf-8",
        )
        _, _, _, _, util_ast_errs = AuditWorkspaceTool.collect_stem_and_mixin_ast_issues(sim_root, [bad_util])
        assert any("forbidden nested def/async def" in e and "_inner:" in e and "_async_inner:" in e for e in util_ast_errs)
        assert run_workspace_audit(root_dir=sim_root, files_filter=["core/utils/sample_pkg/bad_nested_util.py"]) == 1

        perf_tree = ast.parse(Path("core/utils/execution/exec_perf_logger.py").read_text(encoding="utf-8"))
        perf_defs = [n.name for n in ast.walk(perf_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        perf_nested = [c.name for fn in ast.walk(perf_tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(perf_defs) == 4 and not perf_nested and "_heartbeat_loop" in perf_defs

        assert resolve_overture_derived_divisions_dir(None, self.tmp_path) is None
        assert resolve_overture_derived_divisions_dir({"global.overture_base_dir": "ov"}, self.tmp_path) is None
        ov_div_dir = self.tmp_path / "ov_lake" / "2026-10-21.0" / "brussels" / "derived" / "divisions"
        ov_cfg = {"global.overture_base_dir": "ov_lake", "ingest_overture_transit.overture_release": "2026-10-21.0", "ingest_overture_transit.overture_source_dataset": "brussels"}
        assert resolve_overture_derived_divisions_dir(ov_cfg, self.tmp_path) is None
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        assert resolve_overture_derived_divisions_dir(ov_cfg, self.tmp_path) == ov_div_dir

        for proc_cls in (
            SemanticMappingProcessor, SemanticFilteringProcessor, WideTableQueryEngine,
            SpatialIndexingProcessor, EntityClippedStoreProcessor,
            RoadMagnetsRes12Processor, SnapFacadeEntitiesRes12Processor,
            ComputeLocalNuisancesRes12Processor, BuildDaasIndexRes12Processor,
            PrepOriginsRes11Processor, BuildPyramidPolesNmsProcessor, PrepTargets0dPointProcessor, PrepTargets1dLineProcessor,
            PrepTargets2dSingleStreetProcessor, PrepTargets2dMultiStreetProcessor,
            RouteValhallaSparseRes11Processor, ProbeRegionalMacroRoutesProcessor,
            BackpropTtEdgesRes12Processor,
            ComputeTtMatrixRes12Processor, WideFeatureTableRes12Processor,
            InfraPrepGtfsProcessor, InfraBuildTransitBaselineProcessor,
            InfraBuildValhallaGraphProcessor, InfraSwapAndHealthcheckProcessor,
            InfraBuildIsochronesRes9Processor, OvertureFetchRawLogic, OvertureValidateContractsLogic,
            OvertureDiffAndAuditLogic, OvertureDivisionStoreProcessor, OvertureTerritoryProfilerProcessor,
        ):
            assert proc_cls.get_relation_columns is SchemaIntrospectionMixin.get_relation_columns
            assert proc_cls.resolve_entity_id_expr is SchemaIntrospectionMixin.resolve_entity_id_expr
            assert proc_cls.create_empty_contract_relation is SchemaIntrospectionMixin.create_empty_contract_relation

        for tool_cls in (
            AuditFractalTool, AuditOvertureTool, AuditWorkspaceTool, BatchSchedulerTool, BatchSpawnPlanTool, PrepareInfraSourcesTool,
            TransitBaselineTool, ValhallaIsochronesTool, CheckQaTool, ExportCodebaseTool, ExportValidateTool,
            FetchOvertureTool, GenerateDocsTool, ImpactGraphTool, InspectCapsuleTool, MigrateInfraLayoutTool,
            OvertureAdminTool, QaViewerTool, SchemaProbeTool, SqlProbeTool, SyncHeadersTool, ToggleAliasesTool,
            ToiCountrySelectorTool,
        ):
            assert issubclass(tool_cls, BaseCLITool) and len(tool_cls.__mro__) >= 3

        mypy_ini = Path("mypy.ini")
        assert mypy_ini.is_file(), "[GLOBAL-ARC-24] Missing mypy.ini at repository root."
        mypy_txt = mypy_ini.read_text(encoding="utf-8")
        assert "check_untyped_defs = True" in mypy_txt and "strict_optional = True" in mypy_txt
        for internal_pkg in ("config", "core", "executors", "tests", "tools"):
            assert f"[mypy-{internal_pkg}" not in mypy_txt, f"[GLOBAL-ARC-24] Internal package '{internal_pkg}' must not be ignored in mypy.ini."
        qa_txt = Path("tools/check_qa.py").read_text(encoding="utf-8")
        assert '"-m", "mypy", "config", "core", "executors", "tests", "tools", "main.py"' in qa_txt, (
            "[GLOBAL-ARC-24] tools/check_qa.py must invoke mypy on all 6 targets (config, core, executors, tests, tools, main.py)."
        )

        if violations:
            pytest.fail("[GLOBAL-ARC-31] Mixin MRO or orthogonality violation:\n" + "\n".join(violations))
