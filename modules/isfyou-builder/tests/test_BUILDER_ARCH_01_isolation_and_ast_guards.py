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
    "executors", "geo_etl", "modules", "boto3", "botocore", "awscli",
    "pyarrow", "fastparquet", "duckdb", "git", "gitpython",
}
FORBIDDEN_LEGACY_TOKENS: Tuple[str, ...] = (
    "build-private", "data/portal/dist/private", "PRIVATE_S3_SYNC_COMMANDS",
    "BuilderPrivateMixin", "builder_private", "private_dist_dir", "private_s3_release_plan",
)
FORBIDDEN_CLI_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("docker exec", re.compile(r"\bdocker\s+exec\b")),
    ("git", re.compile(r"\bgit\s+(?:status|log|diff|add|commit|push|pull|checkout|reset|branch|fetch|merge|rebase|rev-parse|clone)\b")),
    ("aws", re.compile(r"\baws\s+(?:s3|sts|iam|configure)\b")),
)
BUILDER_TAG_RE = re.compile(r"\[(BUILDER-[A-Z0-9-]+)\]")
ONESHOT_MISSION_RE = re.compile(r"^docs/missions/0[5-9]\d|^docs/missions/[1-9]\d{2}")


def _iter_repo_files() -> List[Path]:
    """Return tracked workspace files outside excluded runtime/cache directories."""
    return [p for p in sorted(MODULE_ROOT.rglob("*")) if p.is_file() and not any(part in SKIP_DIRS for part in p.relative_to(MODULE_ROOT).parts)]


def _collect_local_tag_vars(fn_node: ast.AST) -> Set[str]:
    """Collect local variable names assigned a [BUILDER-*] tagged string inside a function."""
    tagged: Set[str] = set()
    for stmt in getattr(fn_node, "body", []):
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assign) and BUILDER_TAG_RE.search(ast.unparse(node.value)):
                tagged.update(t.id for t in node.targets if isinstance(t, ast.Name))
            elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
                if BUILDER_TAG_RE.search(ast.unparse(node.value)):
                    tagged.add(node.target.id)
    return tagged


def _find_multi_imports(tree: ast.AST, rel: str) -> List[str]:
    """Return PEP-8 E401 multi-import violations (`import a, b`) found in an AST."""
    return [f"{rel}:{n.lineno} import {', '.join(a.name for a in n.names)}" for n in ast.walk(tree) if isinstance(n, ast.Import) and len(n.names) > 1]


def _find_raises_outside_functions(tree: ast.AST, rel: str) -> List[str]:
    """Return `ast.Raise` nodes located outside any FunctionDef or AsyncFunctionDef."""
    in_fn = {id(s) for sc in ast.walk(tree) if isinstance(sc, (ast.FunctionDef, ast.AsyncFunctionDef)) for s in ast.walk(sc) if isinstance(s, ast.Raise)}
    return [f"OUTSIDE_FN_RAISE {rel}:{n.lineno}" for n in ast.walk(tree) if isinstance(n, ast.Raise) and id(n) not in in_fn]


def _unresolved_impl_patterns(raw_impl: object) -> List[str]:
    """Return invalid or unresolved relative path/glob entries from a spec implementation string."""
    items = [tok.strip() for tok in raw_impl.split(",")] if isinstance(raw_impl, str) else []
    if not items or not all(items):
        return ["<empty>"]
    return [p for p in items if Path(p).is_absolute() or ".." in Path(p).parts or not any(m.is_file() for m in MODULE_ROOT.glob(p))]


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
            expected_hdr = {f"# {rel}", f"; {rel}"} if suffix == ".ini" else {f"# {rel}"}
            if first not in expected_hdr:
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
                    if stripped and not stripped.startswith((";", "#", "[")) and re.search(r"\s[;#]", raw_ln):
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
                methods = [it for it in node.body if isinstance(it, (ast.FunctionDef, ast.AsyncFunctionDef))]
                if not (1 <= len(methods) <= 4):
                    mixin_violations.append(f"{rel}:{node.name} has {len(methods)} defs (expected 1..4)")

    assert not header_violations, f"[BUILDER-ARCH-01] Header violations: {header_violations}"
    assert not budget_violations, f"[BUILDER-ARCH-01] Fractal budget violations: {budget_violations}"
    assert not mixin_violations, f"[BUILDER-ARCH-01] Mixin method count violations: {mixin_violations}"


def test_BUILDER_ARCH_01_ast_config_get_and_tagged_raises() -> None:
    """Enforce zero permissive config.get(), zero bare/outside-function raise, and [BUILDER-*] tagged exceptions."""
    config_get_violations: List[str] = []
    raise_violations: List[str] = []

    for pkg in ("config", "core", "tools"):
        for py_path in sorted((MODULE_ROOT / pkg).rglob("*.py")):
            rel = py_path.relative_to(MODULE_ROOT).as_posix()
            tree = ast.parse(py_path.read_text(encoding="utf-8"))
            raise_violations.extend(_find_raises_outside_functions(tree, rel))

            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                    recv = node.func.value
                    if (isinstance(recv, ast.Name) and recv.id in {"config", "cfg"}) or (
                        isinstance(recv, ast.Attribute) and recv.attr in {"config", "cfg"}
                    ):
                        config_get_violations.append(f"{rel}:{node.lineno}")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    local_tags = _collect_local_tag_vars(node)
                    for sub in ast.walk(node):
                        if not isinstance(sub, ast.Raise):
                            continue
                        if sub.exc is None:
                            raise_violations.append(f"BARE_RAISE {rel}:{sub.lineno}")
                            continue
                        exc_src = ast.unparse(sub.exc)
                        if BUILDER_TAG_RE.search(exc_src) or (
                            isinstance(sub.exc, ast.Call)
                            and any(isinstance(a, ast.Name) and a.id in local_tags for a in sub.exc.args)
                        ):
                            continue
                        raise_violations.append(f"UNTAGGED_RAISE {rel}:{sub.lineno} -> {exc_src}")

    assert not config_get_violations, f"[BUILDER-ARCH-01] Forbidden config.get(): {config_get_violations}"
    assert not raise_violations, f"[BUILDER-ARCH-01] Raise contract violations: {raise_violations}"
    assert _find_raises_outside_functions(ast.parse("raise RuntimeError('[BUILDER-ARCH-01] top')\n"), "<synth>")
    assert _find_raises_outside_functions(ast.parse("class C:\n    raise ValueError('cls')\n"), "<synth>")
    assert not _find_raises_outside_functions(ast.parse("def f() -> None:\n    raise RuntimeError('[BUILDER-ARCH-01] ok')\n"), "<synth>")


def test_BUILDER_ARCH_01_ssot_spec_tag_and_test_bijection() -> None:
    """Verify exact bijection between 5 BUILDER-* YAML specs, [BUILDER-*] tags, and 6 test suites."""
    spec_files = sorted((MODULE_ROOT / "docs/ssot/yaml/specs").glob("BUILDER_*.yaml"))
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
            bad_impl = _unresolved_impl_patterns(entry["implementation"])
            assert not bad_impl, f"[BUILDER-ARCH-01] Unresolved implementation in {sf.name} ({spec_id}): {bad_impl}"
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
            found_tags.update(BUILDER_TAG_RE.findall(path.read_text(encoding="utf-8", errors="ignore")))

    assert not (found_tags - spec_ids), f"[BUILDER-ARCH-01] Orphan [BUILDER-*] tags: {sorted(found_tags - spec_ids)}"
    assert not (spec_ids - found_tags), f"[BUILDER-ARCH-01] Unreferenced BUILDER-* specs: {sorted(spec_ids - found_tags)}"
    assert _unresolved_impl_patterns("docs/missions/001..006_*.md") == ["docs/missions/001..006_*.md"]
    assert _unresolved_impl_patterns("../escape.py") == ["../escape.py"] and _unresolved_impl_patterns("Makefile, ") == ["<empty>"]


def _is_sys_path(node: ast.AST) -> bool:
    """Return True when an AST expression represents `sys.path`."""
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sys" and node.attr == "path"


def test_BUILDER_ARCH_01_monorepo_isolation_and_zero_legacy_leaks() -> None:
    """Enforce zero cross-perimeter imports, PEP-8 E401 multi-imports, sys.path mutation, Parquet, and legacy leaks."""
    import_violations: List[str] = []
    multi_import_violations: List[str] = []
    sys_path_violations: List[str] = []
    parquet_violations: List[str] = []
    legacy_violations: List[str] = []
    cli_violations: List[str] = []
    self_rel = Path(__file__).resolve().relative_to(MODULE_ROOT).as_posix()

    assert not (MODULE_ROOT / "core/mixins/builder_private").exists()
    for path in _iter_repo_files():
        rel = path.relative_to(MODULE_ROOT).as_posix()
        if path.suffix.lower() in {".parquet", ".geoparquet"}:
            parquet_violations.append(rel)

        if path.suffix == ".py":
            tree = ast.parse(path.read_text(encoding="utf-8"))
            multi_import_violations.extend(_find_multi_imports(tree, rel))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    import_violations.extend(f"{rel}:{node.lineno} import {a.name}" for a in node.names if a.name.split(".")[0] in FORBIDDEN_IMPORTS)
                elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in FORBIDDEN_IMPORTS:
                    import_violations.append(f"{rel}:{node.lineno} from {node.module}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and _is_sys_path(node.func.value) and node.func.attr in {"append", "insert", "extend", "pop", "remove", "clear"}:
                    sys_path_violations.append(f"{rel}:{node.lineno} sys.path.{node.func.attr}")
                elif isinstance(node, (ast.Assign, ast.AugAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    sys_path_violations.extend(f"{rel}:{node.lineno} sys.path assign" for tgt in targets if _is_sys_path(tgt))

        if rel == self_rel or ONESHOT_MISSION_RE.match(rel) or path.suffix.lower() in {".jpeg", ".jpg", ".png"}:
            continue
        txt = path.read_text(encoding="utf-8", errors="ignore")
        legacy_violations.extend(f"{rel} contains '{tok}'" for tok in FORBIDDEN_LEGACY_TOKENS if tok in txt)
        if (rel.startswith(("config/", "core/", "tools/")) and path.suffix == ".py") or rel == "Makefile" or (rel.startswith("makefiles/") and path.suffix == ".mk"):
            cli_violations.extend(f"{rel} matches forbidden '{lbl}' CLI invocation" for lbl, pat in FORBIDDEN_CLI_PATTERNS if pat.search(txt))

    assert not import_violations, f"[BUILDER-ARCH-01] Forbidden imports: {import_violations}"
    assert not multi_import_violations, f"[BUILDER-ARCH-01] PEP-8 E401 multi-imports: {multi_import_violations}"
    assert not sys_path_violations, f"[BUILDER-ARCH-01] Forbidden sys.path mutations: {sys_path_violations}"
    assert not parquet_violations, f"[BUILDER-ARCH-01] Parquet outside data/: {parquet_violations}"
    assert not legacy_violations, f"[BUILDER-ARCH-01] Legacy private tokens detected: {legacy_violations}"
    assert not cli_violations, f"[BUILDER-ARCH-01] Forbidden CLI invocations: {cli_violations}"
    assert _find_multi_imports(ast.parse("import os, sys\n"), "<synth>")
    assert not _find_multi_imports(ast.parse("import os\nimport sys\n"), "<synth>")
