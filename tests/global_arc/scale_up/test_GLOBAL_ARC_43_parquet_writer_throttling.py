# tests/global_arc/scale_up/test_GLOBAL_ARC_43_parquet_writer_throttling.py
# VERSION ID: 02

from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc43ParquetWriterThrottling(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-43] Verifies that all Parquet export modules enforce ROW_GROUP_SIZE throttling."""

    def test_GLOBAL_ARC_43_parquet_writer_throttling(self) -> None:
        direct_copy_modules = [
            Path("executors/mixins/mixin_export_audit.py"),
            Path("core/logic_ingest_overture_transit.py"),
            Path("core/logic_build_entity_store.py"),
            Path("core/logic_build_entity_clipped_store.py"),
            Path("core/logic_build_isochrones.py"),
            Path("core/logic_polyfill_isochrones.py"),
            Path("core/logic_smooth_isochrones.py"),
            Path("core/logic_compute_metrics.py"),
        ]
        violations = []
        for mod in direct_copy_modules:
            if not mod.exists() or "ROW_GROUP_SIZE" not in read_code_without_comments(mod, strip_sql_comments=True):
                violations.append(f"{mod.as_posix()}: missing explicit ROW_GROUP_SIZE in Parquet COPY export")

        for stage_id in self.get_spec_perimeters("GLOBAL-ARC-43"):
            exec_file, logic_file = Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")
            exec_code = read_code_without_comments(exec_file) if exec_file.exists() else ""
            logic_code = read_code_without_comments(logic_file, strip_sql_comments=True) if logic_file.exists() else ""
            if "strict_row_group=True" not in exec_code and "ROW_GROUP_SIZE" not in logic_code:
                violations.append(f"{stage_id}: missing strict_row_group=True or ROW_GROUP_SIZE")

        if violations:
            pytest.fail("[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations))