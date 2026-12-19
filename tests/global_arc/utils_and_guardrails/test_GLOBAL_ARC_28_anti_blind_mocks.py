# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_28_anti_blind_mocks.py

import inspect
import logging
import re
import tempfile
from pathlib import Path
import pytest

from config.settings import load_config
from core import telemetry_docker
from core.utils.logging import parquet_telemetry_sink as sink
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.mock_config import TEST_CONFIG_OVERRIDES, build_test_override_ini, format_test_override_delta
from tests.tool.batch_scheduler.mixin_batch_scheduler import collect_unisolated_batch_make_calls


class TestGlobalArc28AntiBlindMocks(BaseGeoETLTest):
    """
    [GLOBAL-ARC-28] SSOT-Driven Mocks Enforcement (Meta-Test).
    Scans all test files dynamically to ensure developers (or AI) do not bypass the
    ContractMockBuilder / BaseGeoETLTest by writing raw SQL table creations or direct COPY SELECTs.
    """

    def test_GLOBAL_ARC_28_strict_mock_compliance(self) -> None:
        tests_dir = Path("tests")
        forbidden_patterns = [
            re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+", re.IGNORECASE | re.DOTALL),
            re.compile(r"COPY\s*\(\s*SELECT", re.IGNORECASE | re.DOTALL),
            re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?VIEW\s+", re.IGNORECASE | re.DOTALL),
        ]
        allowed_files = {
            "utils_mock.py",
            "base_test.py",
            "test_GLOBAL_ARC_28_anti_blind_mocks.py",
        }
        violations = []

        for py_file in sorted(tests_dir.rglob("*.py")):
            if py_file.name in allowed_files:
                continue
            clean_code = read_code_without_comments(py_file)
            for pattern in forbidden_patterns:
                for m in pattern.finditer(clean_code):
                    line_no = clean_code[:m.start()].count("\n") + 1
                    violations.append(f"{py_file.name} (Line {line_no}): {m.group(0).strip()}")

        assert forbidden_patterns[0].search("CREATE OR REPLACE TEMP TABLE foo AS SELECT 1")
        assert forbidden_patterns[1].search("COPY (\n  SELECT 1\n) TO 'x.parquet'")
        assert forbidden_patterns[2].search("CREATE OR REPLACE TEMP VIEW bar AS SELECT 1")
        isolated_keys = (
            "engine.temp_dir",
            "global.output_base_dir",
            "global.valhalla_cache_dir",
            "global.transit_baseline_dir",
            "global.metrics_dir",
            "global.infra_maps_dir",
        )
        for key in isolated_keys:
            assert Path(self.config[key]).is_relative_to(self.tmp_path), f"[GLOBAL-ARC-28] {key} not isolated in tmp_path"

        tmp_root = Path(tempfile.gettempdir())
        for fn in (build_test_override_ini, format_test_override_delta):
            def_p = inspect.signature(fn).parameters["override_path"].default
            assert isinstance(def_p, Path) and def_p.is_relative_to(tmp_root) and not def_p.as_posix().startswith("tmp/"), f"[GLOBAL-ARC-28] {fn.__name__} override_path leaks: {def_p}"
        for sec, kv in TEST_CONFIG_OVERRIDES.items():
            for k, v in kv.items():
                if isinstance(v, str):
                    assert not v.startswith("data/"), f"[GLOBAL-ARC-28] TEST_CONFIG_OVERRIDES[{sec}.{k}] leaks into data/: {v}"
        for key in isolated_keys:
            sec, k = key.split(".", 1)
            assert Path(TEST_CONFIG_OVERRIDES[sec][k]).is_relative_to(tmp_root), f"[GLOBAL-ARC-28] {key} override must point under tempdir"
        prod_cfg = load_config(ini_dir_name="ini", apply_override=False)
        assert prod_cfg["global.transit_baseline_dir"] == "data/infra/transit_baseline"
        assert prod_cfg["global.metrics_dir"] == "data/metrics"
        assert prod_cfg["global.infra_maps_dir"] == "data/infra/maps"

        # Hermetic teardown regression check: reset_telemetry_singletons purges FileHandler/ParquetRunEventHandler & singletons without removing third-party handlers
        root_logger = logging.getLogger()
        prev_level = root_logger.level
        fh = logging.FileHandler(self.tmp_path / "leak_check.log")
        pq_h = sink.ParquetRunEventHandler()
        third_party_h = logging.NullHandler()
        try:
            root_logger.addHandler(fh)
            root_logger.addHandler(pq_h)
            root_logger.addHandler(third_party_h)
            root_logger.setLevel(logging.DEBUG)
            sink._SINK_STATE["run_dir"] = self.tmp_path
            telemetry_docker._ACTIVE_RUN_DIR = self.tmp_path
            self.reset_telemetry_singletons(prev_root_level=prev_level)
            assert sink._SINK_STATE["run_dir"] is None
            assert telemetry_docker._ACTIVE_RUN_DIR is None
            assert root_logger.level == prev_level
            assert fh not in root_logger.handlers and pq_h not in root_logger.handlers
            assert third_party_h in root_logger.handlers
        finally:
            root_logger.removeHandler(third_party_h)

        # Global AST guard across all tests/**/*.py for unisolated subprocess.* make batch-*/om-* calls
        assert collect_unisolated_batch_make_calls(sorted(tests_dir.rglob("*.py"))) == []
        bad_sub, ok_sub = self.tmp_path / "bad_batch_make.py", self.tmp_path / "ok_batch_make.py"
        bad_sub.write_text(
            'import os, subprocess\n'
            'x = "status"\n'
            'subprocess.run(["make", "-n", "batch-status"])\n'
            'subprocess.Popen(["make", "om-lint"], env=os.environ.copy())\n'
            'cmd = ["make", "-n", "batch-resume"]\n'
            'subprocess.run(cmd)\n'
            'subprocess.run(["make", "-n", f"batch-{x}"])\n'
            'subprocess.run("make -n batch-status", shell=True)\n',
            encoding="utf-8",
        )
        ok_sub.write_text(
            'import subprocess\nfrom pathlib import Path\n'
            'from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env\n'
            'cmd = ["make", "-n", "batch-resume"]\n'
            'iso_env = _isolated_batch_env(Path("."))\n'
            'subprocess.run(["make", "-n", "batch-status"], env=_isolated_batch_env(Path(".")))\n'
            'subprocess.run(cmd, env=iso_env)\n',
            encoding="utf-8",
        )
        assert len(collect_unisolated_batch_make_calls([bad_sub])) == 5
        assert collect_unisolated_batch_make_calls([ok_sub]) == []

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-28] Blind Mock Violation!\n"
                "Raw SQL mock generation detected. You MUST use ContractMockBuilder or BaseGeoETLTest to inherit the YAML SSOT.\n"
                "Violations found in:\n" + "\n".join(violations)
            )