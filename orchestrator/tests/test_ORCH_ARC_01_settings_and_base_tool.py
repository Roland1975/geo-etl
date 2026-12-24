# tests/test_ORCH_ARC_01_settings_and_base_tool.py
"""[ORCH-ARC-01] Hermetic unit tests for StrictConfig, orchestrator.ini coercion, BaseCLITool, and local AST guards."""

import ast
import hashlib
import json
import os
from pathlib import Path
from typing import FrozenSet, List

import pytest

from config import (
    CONFIG,
    DEFAULT_ORCHESTRATOR_INI,
    DEFAULT_ORCHESTRATOR_ROOT,
    StrictConfig,
    load_config,
)
from config.settings import _coerce_value
from tools import (
    BRUSSELS_TZ,
    BaseCLITool,
    atomic_write_json,
    atomic_write_text,
    format_ascii_table,
    now_brussels,
    resolve_orchestrator_root,
    resolve_repo_root,
    resolve_ssot_dir,
    sha256_file,
)

_BANNED_IMPORT_ROOTS: FrozenSet[str] = frozenset(
    {"executors", "geo_etl", "modules", "orchestrator", "boto3", "botocore", "awscli"}
)
_SYS_PATH_MUTATORS: FrozenSet[str] = frozenset({"insert", "append", "extend"})


def test_strict_config_and_value_coercion() -> None:
    """[ORCH-ARC-01] Verifies strict lookup, forbidden .get(), and typed INI coercion."""
    strict = StrictConfig({"batch.max_auto_resume": 1, "flag": True})
    assert strict["batch.max_auto_resume"] == 1
    with pytest.raises(KeyError, match=r"\[ORCH-ARC-01\]"):
        _ = strict["batch.unknown_key"]
    with pytest.raises(AttributeError, match=r"\[ORCH-ARC-01\]"):
        StrictConfig({"a": 1}).get("a")

    assert _coerce_value(" True ") is True
    assert _coerce_value("false") is False
    assert _coerce_value("2") == 2 and type(_coerce_value("2")) is int
    assert _coerce_value("-7") == -7 and type(_coerce_value("-7")) is int
    assert _coerce_value("43200.0") == 43200.0 and type(_coerce_value("43200.0")) is float
    assert _coerce_value("1e3") == 1000.0 and type(_coerce_value("1e3")) is float
    assert _coerce_value("nan") == "nan" and type(_coerce_value("nan")) is str
    assert _coerce_value("inf") == "inf" and type(_coerce_value("inf")) is str
    assert _coerce_value("-inf") == "-inf" and type(_coerce_value("-inf")) is str
    assert _coerce_value("data/batches") == "data/batches"


def test_load_config_anchoring_real_ini_and_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-ARC-01] Verifies root anchoring independent of cwd, case preservation, and fail-fast errors."""
    monkeypatch.chdir(tmp_path)
    loaded = load_config()
    assert DEFAULT_ORCHESTRATOR_INI == "config/ini/orchestrator.ini"
    assert DEFAULT_ORCHESTRATOR_ROOT == Path(__file__).resolve().parent.parent
    assert loaded["batch.max_timeout_sec"] == 43200.0
    assert loaded["batch.idle_timeout_sec"] == 1800.0
    assert loaded["batch.max_self_heal_attempts"] == 2
    assert loaded["batch.self_heal_timeout_sec"] == 900.0
    assert loaded["batch.max_auto_resume"] == 1
    assert loaded["batch.brain_conversations_warn_threshold"] == 250 and type(loaded["batch.brain_conversations_warn_threshold"]) is int
    assert loaded["batch.brain_orphan_warn_threshold"] == 200 and type(loaded["batch.brain_orphan_warn_threshold"]) is int
    assert loaded["batch.brain_orphan_min_age_hours"] == 24.0 and type(loaded["batch.brain_orphan_min_age_hours"]) is float
    assert loaded["fractal_limits.max_lines_prod"] == 350
    assert loaded["fractal_limits.max_lines_tools"] == 250
    assert loaded["fractal_limits.max_lines_test"] == 300
    assert loaded["fractal_limits.max_lines_ini"] == 140
    assert loaded["fractal_limits.max_lines_conftest"] == 60
    assert loaded["fractal_limits.max_lines_yaml_spec"] == 45
    assert loaded["paths.repo_root_rel"] == ".."
    assert loaded["paths.batches_rel"] == "data/batches"
    assert CONFIG["batch.max_timeout_sec"] == 43200.0

    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        load_config(root_dir=tmp_path)

    empty_ini = tmp_path / "config/ini/orchestrator.ini"
    empty_ini.parent.mkdir(parents=True, exist_ok=True)
    empty_ini.write_text("; empty config\n[empty]\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[ORCH-ARC-01\]"):
        load_config(root_dir=tmp_path)

    custom_ini = tmp_path / "custom.ini"
    custom_ini.write_text(
        "[Mixed]\nCamelKey = keep ; not_comment # intact\nFlagKey = true\nFloatKey = 12.5\n",
        encoding="utf-8",
    )
    custom_cfg = load_config(root_dir=tmp_path, ini_rel_path="custom.ini")
    assert custom_cfg["Mixed.CamelKey"] == "keep ; not_comment # intact"
    assert custom_cfg["Mixed.FlagKey"] is True
    assert custom_cfg["Mixed.FloatKey"] == 12.5


def test_base_tool_helpers_and_atomic_io(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-ARC-01] Verifies root resolution, Brussels time, ASCII table, SHA-256, and atomic IO."""
    orch_root = resolve_orchestrator_root()
    assert orch_root == Path(__file__).resolve().parent.parent
    assert resolve_orchestrator_root(tmp_path) == tmp_path.resolve()
    assert resolve_repo_root(orch_root) == orch_root.parent.resolve()
    assert resolve_repo_root(tmp_path / "sub", repo_root_rel="..") == tmp_path.resolve()

    epoch_dt = now_brussels(0.0)
    assert epoch_dt.tzinfo == BRUSSELS_TZ
    assert epoch_dt.strftime("%Y-%m-%d %H:%M:%S") == "1970-01-01 01:00:00"
    assert now_brussels().tzinfo == BRUSSELS_TZ

    tbl = format_ascii_table(("Key", "Val"), [("a", "10"), ("long_key", "2")])
    assert "| long_key | 2   |" in tbl and tbl.startswith("+-") and tbl.endswith("-+")
    empty_tbl = format_ascii_table(("Col",), [])
    assert empty_tbl.count("\n") == 3
    with pytest.raises(ValueError, match=r"\[ORCH-ARC-01\]"):
        format_ascii_table((), [])
    with pytest.raises(ValueError, match=r"\[ORCH-ARC-01\]"):
        format_ascii_table(("A", "B"), [("only_one",)])

    txt_target = tmp_path / "nested/sample.txt"
    atomic_write_text(txt_target, "hello orchestrator\n")
    assert txt_target.read_text(encoding="utf-8") == "hello orchestrator\n"
    assert list(txt_target.parent.glob(".*.tmp.*")) == []
    assert sha256_file(txt_target) == hashlib.sha256(b"hello orchestrator\n").hexdigest()
    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        sha256_file(tmp_path / "missing.bin")

    json_target = tmp_path / "nested/payload.json"
    atomic_write_json(json_target, {"b": 2, "a": 1})
    raw_json = json_target.read_text(encoding="utf-8")
    assert raw_json.endswith("\n") and raw_json.index('"a"') < raw_json.index('"b"')
    assert json.loads(raw_json) == {"a": 1, "b": 2}

    def _fail_replace(_src: Path, _dst: Path) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", _fail_replace)
    fail_target = tmp_path / "nested/fail.txt"
    with pytest.raises(RuntimeError, match=r"\[ORCH-ARC-01\]"):
        atomic_write_text(fail_target, "broken", rule_tag="[CUSTOM-TAG]")
    assert not fail_target.exists()
    assert list(fail_target.parent.glob(".*.tmp.*")) == []


def test_base_cli_tool_lifecycle_lazy_config_and_ssot(tmp_path: Path) -> None:
    """[ORCH-ARC-01] Verifies BaseCLITool initialization, lazy config loading, SSOT resolution, and wrappers."""
    ini_file = tmp_path / "config/ini/orchestrator.ini"
    ini_file.parent.mkdir(parents=True, exist_ok=True)
    ini_file.write_text("[batch]\nmax_auto_resume = 3\n", encoding="utf-8")

    tool = BaseCLITool(orchestrator_root=tmp_path)
    assert tool.orchestrator_root == tmp_path.resolve()
    assert tool.root_dir == tmp_path.resolve()
    assert tool.repo_root == tmp_path.resolve().parent
    assert tool._config is None
    assert tool.config["batch.max_auto_resume"] == 3
    assert isinstance(tool._config, StrictConfig)

    tool.config = {"override.key": "ok"}
    assert tool._config is None
    assert tool.config["override.key"] == "ok"
    assert tool.execute("noop") is None

    assert tool.resolve_ssot_dir() == tmp_path.resolve() / "docs/ssot"
    explicit_parent = tmp_path / "ext"
    (explicit_parent / "docs/ssot").mkdir(parents=True, exist_ok=True)
    assert resolve_ssot_dir(tmp_path, ssot_dir=explicit_parent) == explicit_parent / "docs/ssot"
    leaf_ssot = tmp_path / "leaf_ssot"
    leaf_ssot.mkdir()
    assert BaseCLITool(root_dir=tmp_path, ssot_dir=leaf_ssot).resolve_ssot_dir() == leaf_ssot
    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        resolve_ssot_dir(tmp_path, ssot_dir=tmp_path / "absent_ssot")
    with pytest.raises(FileNotFoundError, match=r"\[ORCH-ARC-01\]"):
        BaseCLITool(orchestrator_root=tmp_path, ssot_dir=tmp_path / "absent_ssot")

    wrapped = tmp_path / "wrapped/data.json"
    BaseCLITool.atomic_write_json(wrapped, {"ok": True})
    assert BaseCLITool.sha256_file(wrapped) == sha256_file(wrapped)
    wrapped_txt = tmp_path / "wrapped/note.txt"
    BaseCLITool.atomic_write_text(wrapped_txt, "ok")
    assert wrapped_txt.read_text(encoding="utf-8") == "ok"


def test_local_ast_isolation_and_lazy_settings_import() -> None:
    """[ORCH-ARC-01] Verifies zero cross-perimeter imports, zero sys.path mutation, and TYPE_CHECKING-only settings import."""
    orch_root = resolve_orchestrator_root()
    base_tree = ast.parse((orch_root / "tools/base_tool.py").read_text(encoding="utf-8"))
    for stmt in base_tree.body:
        if isinstance(stmt, ast.Import):
            assert all(not al.name.startswith("config.settings") for al in stmt.names)
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            assert not stmt.module.startswith("config.settings")

    violations: List[str] = []
    for pkg in ("config", "tools", "tests"):
        for py_file in sorted((orch_root / pkg).rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            rel = py_file.relative_to(orch_root).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for al in node.names:
                        if al.name.split(".", 1)[0] in _BANNED_IMPORT_ROOTS:
                            violations.append(f"{rel}:{node.lineno}: banned import '{al.name}'")
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    if node.module.split(".", 1)[0] in _BANNED_IMPORT_ROOTS:
                        violations.append(f"{rel}:{node.lineno}: banned import from '{node.module}'")
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in _SYS_PATH_MUTATORS
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "path"
                    and isinstance(node.func.value.value, ast.Name)
                    and node.func.value.value.id == "sys"
                ):
                    violations.append(f"{rel}:{node.lineno}: forbidden sys.path.{node.func.attr}")
    assert violations == [], f"[ORCH-ARC-01] Isolation violations: {violations}"
