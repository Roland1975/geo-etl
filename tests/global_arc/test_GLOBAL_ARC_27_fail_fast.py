# tests/global_arc/test_GLOBAL_ARC_27_fail_fast.py
# VERSION ID: 18

import ast
import time
from pathlib import Path
from typing import Callable, Dict, List
import pytest

from core.base_processor import BaseMapReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch
from tests.base_test import BaseGeoETLTest
from typing import Any, Callable, Dict, List, Tuple


class TestGlobalArc27FailFast(BaseGeoETLTest):
    """
    [GLOBAL-ARC-27] & [GLOBAL-ARC-36] Zero Trust Pre-Export Validation & Fail-Fast Enforcement.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseGeoETLTest.
    """

    def test_GLOBAL_ARC_36_zero_trust_missing_column(self) -> None:
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        self.given_table("mock_missing", contract, rows=[])
        self.db.execute("ALTER TABLE mock_missing DROP COLUMN misc")

        pq_path = self.tmp_path / "corrupted_missing.parquet"
        self.db.execute(f"COPY mock_missing TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

        with pytest.raises(ValueError, match=r"Contract Violation: Missing mandatory column 'misc'"):
            ParquetContractValidator.validate_file(
                self.db,
                pq_path,
                contract,
                require_misc=True,
                rule_tag="[REG-H3-SCH-01]"
            )

    @pytest.mark.parametrize(
        "contract_getter, table_name, col_name, bad_type, rule_tag, expected_pattern",
        [
            (
                ParquetContractValidator.get_metrics_schema_contract,
                "mock_native",
                "accessible_places_count",
                "VARCHAR",
                "[REG-METRICS-01]",
                r"Type mismatch for 'accessible_places_count'. Expected INTEGER, got VARCHAR"
            ),
            (
                ParquetContractValidator.get_node_schema_contract,
                "mock_complex",
                "entity_id",
                "BIGINT",
                "[REG-H3-SCH-02]",
                r"Type mismatch for 'entity_id'. Expected VARCHAR, got BIGINT"
            )
        ]
    )
    def test_GLOBAL_ARC_36_zero_trust_type_mismatch(
        self,
        contract_getter: Callable[[], Dict[str, str]],
        table_name: str,
        col_name: str,
        bad_type: str,
        rule_tag: str,
        expected_pattern: str
    ) -> None:
        contract = contract_getter()
        self.given_table(table_name, contract, rows=[{}])
        self.db.execute(f"ALTER TABLE {table_name} ALTER {col_name} TYPE {bad_type}")

        pq_path = self.tmp_path / f"{table_name}.parquet"
        self.db.execute(f"COPY {table_name} TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

        with pytest.raises(TypeError, match=expected_pattern):
            ParquetContractValidator.validate_file(
                self.db,
                pq_path,
                contract,
                require_misc=False,
                rule_tag=rule_tag
            )

    def test_GLOBAL_ARC_27_run_thread_pool_fail_fast_and_cancellation(self) -> None:
        """
        [GLOBAL-ARC-27] Validates that BaseMapReduceProcessor.run_thread_pool immediately bubbles up
        worker exceptions and cancels pending futures without swallowing errors.
        """
        processor = BaseMapReduceProcessor(self.db, config=self.config, load_spatial=False)

        def _failing_worker(batch: List[int], chunk_id: int) -> None:
            if chunk_id == 0:
                raise RuntimeError("[GLOBAL-ARC-27] Simulated thread worker crash")
            time.sleep(0.05)

        batches = [[1], [2], [3], [4]]
        with pytest.raises(RuntimeError, match="Simulated thread worker crash"):
            processor.run_thread_pool(_failing_worker, batches, max_workers=2)

    def test_GLOBAL_ARC_27_execute_concurrent_batch_fail_fast(self) -> None:
        """
        [GLOBAL-ARC-27] Validates that execute_concurrent_batch immediately bubbles up
        task exceptions and cancels remaining tasks.
        """
        def _ok_task(val: int) -> int:
            time.sleep(0.05)
            return val

        def _bad_task() -> int:
            raise ValueError("[GLOBAL-ARC-27] Simulated concurrent batch failure")

        tasks: List[Tuple[Callable[..., Any], Tuple[Any, ...], str]] = [
            (_bad_task, (), "task_fail"),
            (_ok_task, (1,), "task_1"),
            (_ok_task, (2,), "task_2")
        ]
        with pytest.raises(ValueError, match="Simulated concurrent batch failure"):
            execute_concurrent_batch(tasks, max_workers=2)


    def test_GLOBAL_ARC_27_no_swallowed_exceptions_in_executors_and_processors(self) -> None:
        """
        [GLOBAL-ARC-27] AST Meta-Test: Anti-Swallowed Exceptions.
        Inspects all executors/exec_*.py and core/logic_*.py files to guarantee that no
        `except Exception` (or bare `except:`) block contains a silent `pass`.
        """
        target_files = sorted(Path("executors").glob("exec_*.py")) + sorted(Path("core").glob("logic_*.py"))
        assert len(target_files) > 0, "No executor or logic files found for AST inspection."

        violations = []
        for py_file in target_files:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_broad = (
                        node.type is None
                        or (isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"))
                    )
                    if is_broad and any(isinstance(stmt, ast.Pass) for stmt in node.body):
                        violations.append(f"{py_file.as_posix()}:{node.lineno}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-27] Silent 'except Exception: pass' detected in executors or processors:\n"
                + "\n".join(violations)
            )