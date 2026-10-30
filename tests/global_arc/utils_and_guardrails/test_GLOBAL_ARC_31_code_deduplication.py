# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_code_deduplication.py
# VERSION ID: 04

import ast
from pathlib import Path

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc31CodeDeduplication(BaseGeoETLTest):
    """[GLOBAL-ARC-31], [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Static Guardrails for UDFs, OOP bases, and subpackages[cite: 1]."""

    def test_GLOBAL_ARC_31_code_deduplication_guardrails(self) -> None:
        assert not list(Path("core").glob("udfs_*.py")), "Root core/udfs_*.py must be moved into core/udfs/."
        assert not list(Path("core").glob("utils_*.py")), "Root core/utils_*.py must be moved into core/audit/ or core/utils/."

        mappings = ParquetContractValidator.get_semantic_filter_mappings()
        assert mappings.get("places_place") == "basic_category"
        assert mappings.get("buildings_building") == "subtype"

        udfs_tree = ast.parse(Path("core/udfs/udfs_spatial.py").read_text(encoding="utf-8"))
        for node in ast.walk(udfs_tree):
            if isinstance(node, ast.FunctionDef) and node.name == "register_core_spatial_udfs":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "safe_register_udf":
                        has_arrow = any(
                            kw.arg == "type" and isinstance(kw.value, ast.Constant) and kw.value.value == "arrow"
                            for kw in sub.keywords
                        )
                        assert has_arrow, f"[GLOBAL-ARC-20] Non-arrow UDF at line {sub.lineno} in core/udfs/udfs_spatial.py"

        for folder in (Path("core"), Path("executors"), Path("tools")):
            for py_file in sorted(folder.rglob("*.py")):
                clean_code = read_code_without_comments(py_file)
                if py_file.name != "udfs_spatial.py":
                    assert ".create_function(" not in clean_code
                for dead_udf in (
                    "_h3_polygon_to_cells_udf",
                    "_h3_cells_to_multipolygon_wkb_udf",
                    "_h3_cell_to_res15_centroid_udf",
                    "_h3_cell_to_res15_centroid_arrow_udf",
                ):
                    assert dead_udf not in clean_code

        for logic_file in sorted(Path("core").glob("logic_*.py")):
            clean_code = read_code_without_comments(logic_file)
            assert "def process_resolutions_concurrently" not in clean_code
            assert "def _create_empty_relation_on" not in clean_code
            assert "DESCRIBE SELECT *" not in clean_code
            tree = ast.parse(logic_file.read_text(encoding="utf-8"), filename=logic_file.as_posix())
            bases = {b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef) for b in n.bases if isinstance(b, ast.Name)}
            assert bases & {"BaseProcessor", "BaseMapReduceProcessor", "BaseWideContextProcessor"}

        for mixin_file in sorted(Path("core/mixins").rglob("*.py")):
            if mixin_file.name not in ("__init__.py", "mixin_relation_introspection.py"):
                assert "DESCRIBE SELECT *" not in read_code_without_comments(mixin_file)

        for exec_file in sorted(Path("executors").glob("exec_*.py")):
            clean_exec = read_code_without_comments(exec_file)
            assert "get_duckdb_connection(" not in clean_exec
            assert "self.managed_processor(" in clean_exec or "self.run_multi_resolution_workers(" in clean_exec
            tree = ast.parse(exec_file.read_text(encoding="utf-8"), filename=exec_file.as_posix())
            bases = {b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef) for b in n.bases if isinstance(b, ast.Name)}
            assert bases & {"BaseExecutor", "BaseRoutingExecutor"}