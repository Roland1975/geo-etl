# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_no_direct_connect.py

import ast
from pathlib import Path
from typing import List, Set
import pytest

from core.engine import clean_temp_spill, get_duckdb_connection
from tests.base_test import BaseGeoETLTest


class TestGlobalArc23NoDirectConnect(BaseGeoETLTest):
    """[GLOBAL-ARC-1] & [GLOBAL-ARC-23] AST Meta-Test & Engine Mode Fail-Fast Guardrails."""

    def test_GLOBAL_ARC_23_no_direct_duckdb_connect(self) -> None:
        target_files = [Path("main.py")]
        for folder in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                target_files.extend(sorted(folder.rglob("*.py")))

        violations: List[str] = []
        for py_file in target_files:
            if not py_file.exists() or py_file.as_posix() == "core/engine.py":
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.as_posix())
            duckdb_aliases: Set[str] = {"duckdb"}
            direct_connect_aliases: Set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "duckdb":
                            duckdb_aliases.add(alias.asname or alias.name)
                elif isinstance(node, ast.ImportFrom) and node.module == "duckdb":
                    for alias in node.names:
                        if alias.name == "connect":
                            direct_connect_aliases.add(alias.asname or alias.name)
                            violations.append(f"{py_file.as_posix()}:{node.lineno}: forbidden 'from duckdb import connect'")
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "connect" and isinstance(node.func.value, ast.Name) and node.func.value.id in duckdb_aliases:
                        violations.append(f"{py_file.as_posix()}:{node.lineno}: {ast.unparse(node)}")
                    elif isinstance(node.func, ast.Name) and node.func.id in direct_connect_aliases:
                        violations.append(f"{py_file.as_posix()}:{node.lineno}: {ast.unparse(node)}")

        if violations:
            pytest.fail("[GLOBAL-ARC-1] & [GLOBAL-ARC-23] Direct duckdb.connect() detected outside core/engine.py:\n" + "\n".join(violations))

        spill_root = self.tmp_path / "engine_spill"
        mem_cfg = {"engine.mode": "memory", "engine.temp_dir": spill_root.as_posix()}
        c_mem = get_duckdb_connection(mem_cfg, context_id="test_arc1_mem")
        try:
            assert not spill_root.exists()
        finally:
            c_mem.close()

        disk_cfg = {
            "engine.mode": "disk",
            "engine.temp_dir": spill_root.as_posix(),
            "engine.max_temp_directory_size": "100GB",
            "engine.max_memory_global": "4GB",
            "engine.max_memory_per_thread": "1GB",
            "global.cpu_max_workers": 2,
        }
        c_disk = get_duckdb_connection(disk_cfg, context_id="test_arc1_disk")
        try:
            assert (spill_root / "test_arc1_disk").is_dir()
        finally:
            c_disk.close()
        clean_temp_spill(disk_cfg)
        assert not spill_root.exists()

        bad_mode_cfg = dict(disk_cfg, **{"engine.mode": "dsk"})
        with pytest.raises(ValueError, match="GLOBAL-ARC-1"):
            get_duckdb_connection(bad_mode_cfg, context_id="test_arc1_bad")
        with pytest.raises(ValueError, match="GLOBAL-ARC-1"):
            clean_temp_spill(bad_mode_cfg)

        bad_ram_cfg = dict(disk_cfg, **{"engine.max_memory_per_thread": "bad_ram"})
        with pytest.raises(ValueError, match="GLOBAL-ARC-23"):
            get_duckdb_connection(bad_ram_cfg, context_id="worker_bad_ram")