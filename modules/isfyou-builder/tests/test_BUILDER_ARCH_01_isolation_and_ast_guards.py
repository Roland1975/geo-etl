# tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py
"""[BUILDER-ARCH-01] AST, fractal budget, SSOT bijection, and monorepo isolation guards."""

import ast
from pathlib import Path
import re
from typing import Dict, List, Set, Tuple
import yaml

MODULE_ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS: Set[str] = {"data", "tmp", ".mypy_cache", ".pytest_cache", "__pycache__", ".git"}
FORBIDDEN_IMPORTS: Set[str] = {
    "executors",
    "geo_etl",
    "modules",
    "boto3",
    "botocore",
    "awscli",
    "pyarrow",
    "fastparquet",
    "duckdb",
    "git",
    "gitpython",
}
FORBIDDEN_LEGACY_TOKENS: Tuple[str, ...] = (
    "build-private",
    "data/portal/dist/private",
    "PRIVATE_S3_SYNC_COMMANDS",
    "BuilderPrivateMixin",
    "builder_private",
    "private_dist_dir",
    "private_s3_release_plan",
)
BUILDER_TAG_RE = re.compile(r"\[(BUILDER-[A-Z0-9-]+)\]")
ONESHOT_MISSION_RE = re.compile(r"^docs/missions/0[5-9]\d|^docs/missions/[1-9]\d{2}")


def _iter_repo_files() -> List[Path]:
    """Return tracked workspace files outside excluded runtime/cache directories."""
    files: List[Path] = []
    for path in sorted(MODULE_ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(MODULE_ROOT).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        files.append(path)
    return files


def _collect_local_tag_vars(fn_node: ast.AST) -> Set[str]:
    """Collect local variable names assigned a [BUILDER-*] tagged string inside a function."""
    tagged: Set[str] = set()
    for stmt in getattr(fn_node, "body", []):
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assign) and BUILDER_TAG_RE.search(ast.unparse(node.value)):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        tagged.add(target.id)
            elif (
                isinstance(node, ast.AnnAssign)
                and node.value is not None
                and isinstance(node.target, ast.Name)
                and BUILDER_TAG_RE.search(ast.unparse(node.value))
            ):
                tagged.add(node.target.id)
    return tagged


def test_BUILDER_ARCH_01_headers_and_fractal_budgets() -> None:
    """Enforce 1-line headers, fractal line ceilings, INI hygiene, and mixin method counts."""
    header_violations: List[str] = []
    budget_violations: List[str] = []

    for path in _iter_repo_files():
        rel = path.relative_to(MODULE_ROOT).as_posix()
        suffix = path.suffix
        if suffix in {".py", ".mk", ".yaml", ".ini"} or path.name == "Makefile":
            lines = path.read_text(encoding="utf-8").splitlines()
            first = lines[0] if lines else ""
            if suffix == ".ini":
                if first not in {f"# {rel}", f"; {rel}"}:
                    header_violations.append(f"{rel}: {first!r}")
            elif first != f"# {rel}":
                header_violations.append(f"{rel}: {first!r}")

            line_count = len(lines)
            if rel.startswith(("config/", "core/")) and suffix == ".py" and line_count > 350:
                budget_violations.append(f"PROD {rel}: {line_count}/350L")
            elif rel.startswith("tools/") and suffix == ".py" and line_count > 250:
                budget_violations.append(f"TOOL {rel}: {line_count}/250L")
            elif rel == "tests/conftest.py" and line_count > 60:
                budget_violations.append(f"CONFTEST {rel}: {line_count}/60L")
            elif rel.startswith("tests/") and suffix == ".py" and line_count > 300:
                budget_violations.append(f"TEST {rel}: {line_count}/300L")
            elif rel.startswith("config/ini/") and suffix == ".ini":
                if line_count > 140:
                    budget_violations.append(f"INI {rel}: {line_count}/140L")
                for idx, raw_ln in enumerate(lines, start=1):
                    stripped = raw_ln.strip()
                    if not stripped or stripped.startswith((";", "#", "[")):
                        continue
                    if re.search(r"\s[;#]", raw_ln):
                        budget_violations.append(f"INI_INLINE_COMMENT {rel}:{idx}")
            elif rel.startswith("docs/ssot/yaml/specs/") and suffix == ".yaml" and line_count > 45:
                budget_violations.append(f"YAML_SPEC {rel}: {line_count}/45L")

    mixin_violations: List[str] = []
    for mixin_path in sorted((MODULE_ROOT / "core/mixins").rglob("*.py")):
        if mixin_path.name == "__init__.py":
            continue
        tree = ast.parse(mixin_path.read_text(encoding="utf-8"))
        rel = mixin_path.relative_to(MODULE_ROOT).as_posix()
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = [
                    item for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                if not (1 <= len(methods) <= 4):
                    mixin_violations.append(f"{rel}:{node.name} has {len(methods)} defs (expected 1..4)")

    assert not header_violations, f"[BUILDER-ARCH-01] Header violations: {header_violations}"
    assert not budget_violations, f"[BUILDER-ARCH-01] Fractal budget violations: {budget_violations}"
    assert not mixin_violations, f"[BUILDER-ARCH-01] Mixin method count violations: {mixin_violations}"


def test_BUILDER_ARCH_01_ast_config_get_and_tagged_raises() -> None:
    """Enforce zero permissive config.get(), zero bare raise, and [BUILDER-*] tagged exceptions."""
    config_get_violations: List[str] = []
    raise_violations: List[str] = []

    for pkg in ("config", "core", "tools"):
        for py_path in sorted((MODULE_ROOT / pkg).rglob("*.py")):
            rel = py_path.relative_to(MODULE_ROOT).as_posix()
            tree = ast.parse(py_path.read_text(encoding="utf-8"))

            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                    recv = node.func.value
                    if isinstance(recv, ast.Name) and recv.id in {"config", "cfg"}:
                        config_get_violations.append(f"{rel}:{node.lineno}")
                    elif isinstance(recv, ast.Attribute) and recv.attr in {"config", "cfg"}:
                        config_get_violations.append(f"{rel}:{node.lineno}")

            for scope in ast.walk(tree):
                if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    local_tags = _collect_local_tag_vars(scope)
                    for sub in ast.walk(scope):
                        if not isinstance(sub, ast.Raise):
                            continue
                        if sub.exc is None:
                            raise_violations.append(f"BARE_RAISE {rel}:{sub.lineno}")
                            continue
                        exc_src = ast.unparse(sub.exc)
                        if BUILDER_TAG_RE.search(exc_src):
                            continue
                        if isinstance(sub.exc, ast.Call) and any(
                            isinstance(arg, ast.Name) and arg.id in local_tags for arg in sub.exc.args
                        ):
                            continue
                        raise_violations.append(f"UNTAGGED_RAISE {rel}:{sub.lineno} -> {exc_src}")

    assert not config_get_violations, f"[BUILDER-ARCH-01] Forbidden config.get(): {config_get_violations}"
    assert not raise_violations, f"[BUILDER-ARCH-01] Raise contract violations: {raise_violations}"


def test_BUILDER_ARCH_01_ssot_spec_tag_and_test_bijection() -> None:
    """Verify exact bijection between 5 BUILDER-* YAML specs, [BUILDER-*] tags, and 6 test suites."""
    specs_dir = MODULE_ROOT / "docs/ssot/yaml/specs"
    spec_files = sorted(specs_dir.glob("BUILDER_*.yaml"))
    assert len(spec_files) == 5, f"Expected 5 BUILDER_*.yaml specs, found {len(spec_files)}"

    spec_bindings: Dict[str, List[str]] = {}
    for sf in spec_files:
        doc = yaml.safe_load(sf.read_text(encoding="utf-8"))
        assert isinstance(doc, dict) and isinstance(doc.get("specifications"), list)
        for entry in doc["specifications"]:
            spec_id = str(entry["id"])
            bindings = entry["test_binding"]
            assert isinstance(bindings, list) and bindings, f"{sf.name} test_binding must be non-empty list"
            prefix = f"test_{spec_id.replace('-', '_')}_"
            for tb in bindings:
                assert tb.startswith(prefix) and tb.endswith(".py"), f"Invalid test_binding '{tb}' for {spec_id}"
                assert (MODULE_ROOT / "tests" / tb).is_file(), f"Missing bound test file: tests/{tb}"
            spec_bindings[spec_id] = list(bindings)

    spec_ids = set(spec_bindings.keys())
    bound_tests = {tb for tbs in spec_bindings.values() for tb in tbs}
    actual_tests = {p.name for p in (MODULE_ROOT / "tests").glob("test_*.py")}
    assert len(actual_tests) == 6, f"Expected 6 tests/test_*.py suites, found {sorted(actual_tests)}"
    assert actual_tests == bound_tests, f"Test bijection mismatch: actual={sorted(actual_tests)} bound={sorted(bound_tests)}"

    found_tags: Set[str] = set()
    for path in _iter_repo_files():
        rel = path.relative_to(MODULE_ROOT).as_posix()
        if rel.startswith("docs/ssot/yaml/specs/") or ONESHOT_MISSION_RE.match(rel):
            continue
        if path.suffix in {".py", ".yaml", ".ini", ".mk", ".css", ".js"} or path.name == "Makefile":
            txt = path.read_text(encoding="utf-8", errors="ignore")
            found_tags.update(BUILDER_TAG_RE.findall(txt))

    orphan_tags = sorted(found_tags - spec_ids)
    orphan_specs = sorted(spec_ids - found_tags)
    assert not orphan_tags, f"[BUILDER-ARCH-01] Orphan [BUILDER-*] tags: {orphan_tags}"
    assert not orphan_specs, f"[BUILDER-ARCH-01] Unreferenced BUILDER-* specs: {orphan_specs}"


def test_BUILDER_ARCH_01_monorepo_isolation_and_zero_legacy_leaks() -> None:
    """Enforce zero cross-perimeter imports, zero sys.path mutation, zero Parquet, and zero legacy tokens."""
    import_violations: List[str] = []
    sys_path_violations: List[str] = []
    parquet_violations: List[str] = []
    legacy_violations: List[str] = []
    self_rel = Path(__file__).resolve().relative_to(MODULE_ROOT).as_posix()

    assert not (MODULE_ROOT / "core/mixins/builder_private").exists()

    for path in _iter_repo_files():
        rel = path.relative_to(MODULE_ROOT).as_posix()
        if path.suffix.lower() in {".parquet", ".geoparquet"}:
            parquet_violations.append(rel)

        if path.suffix == ".py":
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root_pkg = alias.name.split(".")[0]
                        if root_pkg in FORBIDDEN_IMPORTS:
                            import_violations.append(f"{rel}:{node.lineno} import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root_pkg = node.module.split(".")[0]
                    if root_pkg in FORBIDDEN_IMPORTS:
                        import_violations.append(f"{rel}:{node.lineno} from {node.module}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    recv = node.func.value
                    if (
                        isinstance(recv, ast.Attribute)
                        and isinstance(recv.value, ast.Name)
                        and recv.value.id == "sys"
                        and recv.attr == "path"
                        and node.func.attr in {"append", "insert", "extend", "pop", "remove", "clear"}
                    ):
                        sys_path_violations.append(f"{rel}:{node.lineno} sys.path.{node.func.attr}")
                elif isinstance(node, (ast.Assign, ast.AugAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for tgt in targets:
                        if (
                            isinstance(tgt, ast.Attribute)
                            and isinstance(tgt.value, ast.Name)
                            and tgt.value.id == "sys"
                            and tgt.attr == "path"
                        ):
                            sys_path_violations.append(f"{rel}:{node.lineno} sys.path assign")

        if rel == self_rel or ONESHOT_MISSION_RE.match(rel) or path.suffix.lower() in {".jpeg", ".jpg", ".png"}:
            continue
        txt = path.read_text(encoding="utf-8", errors="ignore")
        for token in FORBIDDEN_LEGACY_TOKENS:
            if token in txt:
                legacy_violations.append(f"{rel} contains '{token}'")

    assert not import_violations, f"[BUILDER-ARCH-01] Forbidden imports: {import_violations}"
    assert not sys_path_violations, f"[BUILDER-ARCH-01] Forbidden sys.path mutations: {sys_path_violations}"
    assert not parquet_violations, f"[BUILDER-ARCH-01] Parquet outside data/: {parquet_violations}"
    assert not legacy_violations, f"[BUILDER-ARCH-01] Legacy private tokens detected: {legacy_violations}"
