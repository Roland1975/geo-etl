# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_code_deduplication.py

import ast
from pathlib import Path
import h3

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc31CodeDeduplication(BaseGeoETLTest):
    """[GLOBAL-ARC-31], [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Static Guardrails for UDFs, OOP bases, and subpackages."""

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
            assert bases & {"BaseProcessor", "BaseMapReduceProcessor"}

        for mixin_file in sorted(Path("core/mixins").rglob("*.py")):
            if mixin_file.name not in ("__init__.py", "mixin_relation_introspection.py"):
                assert "DESCRIBE SELECT *" not in read_code_without_comments(mixin_file)

        for exec_file in sorted(Path("executors").glob("exec_*.py")):
            clean_exec = read_code_without_comments(exec_file)
            assert "get_duckdb_connection(" not in clean_exec
            assert "self.managed_processor(" in clean_exec
            tree = ast.parse(exec_file.read_text(encoding="utf-8"), filename=exec_file.as_posix())
            bases = {b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef) for b in n.bases if isinstance(b, ast.Name)}
            assert "BaseExecutor" in bases

        register_core_spatial_udfs(self.db)
        sample_h3 = int(h3.latlng_to_cell(50.8123, 4.3512, 12), 16)
        for r in range(0, 13):
            expected = int(h3.cell_to_parent(hex(sample_h3)[2:], r), 16)
            got = self.db.execute(f"SELECT h3_to_parent_macro({sample_h3}::BIGINT, {r})").fetchone()
            assert got is not None and got[0] == expected
        for edge_sql in ("NULL::BIGINT", "0::BIGINT", "-1::BIGINT"):
            edge_got = self.db.execute(f"SELECT h3_to_parent_macro({edge_sql}, 8)").fetchone()
            assert edge_got is not None and edge_got[0] == 0

        for src_p in sorted(Path("core/sql").rglob("*.sql")) + sorted(Path("core").glob("logic_*.py")) + sorted(Path("core/mixins").rglob("*.py")):
            src_txt = read_code_without_comments(src_p, strip_sql_comments=(src_p.suffix == ".sql"))
            assert "h3_to_parent_udf(" not in src_txt, f"[GLOBAL-ARC-49] Forbidden h3_to_parent_udf() in {src_p.as_posix()}"

        ent_store_code = read_code_without_comments(Path("core/logic_build_entity_store.py"))
        assert "h3_latlng_to_cell_udf(" in ent_store_code and "h3_to_parent_macro(" not in ent_store_code
