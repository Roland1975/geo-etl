# tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py
"""[BUILDER-ARCH-01] AST, fractal budget, SSOT bijection, and monorepo isolation guards."""

import ast
from pathlib import Path
import re
from typing import Dict, List, Set
import yaml

from tests import ast_guard_helpers as agh


def test_BUILDER_ARCH_01_headers_and_fractal_budgets() -> None:
    """Enforce 1-line headers, fractal line ceilings, INI hygiene, and mixin method counts."""
    header_violations: List[str] = []
    budget_violations: List[str] = []
    mixin_violations: List[str] = []

    for path in agh.iter_repo_files():
        rel, suffix = path.relative_to(agh.MODULE_ROOT).as_posix(), path.suffix
        if suffix in {".py", ".mk", ".yaml", ".ini"} or path.name == "Makefile":
            lines = agh.read_text_cached(path).splitlines()
            first = lines[0] if lines else ""
            expected_hdr = {f"# {rel}", f"; {rel}"} if suffix == ".ini" else {f"# {rel}"}
            if first not in expected_hdr:
                header_violations.append(f"{rel}: {first!r}")
            line_count = len(lines)
            for label, cond, limit in (
                ("PROD", rel.startswith(("config/", "core/")) and suffix == ".py", 350),
                ("TOOL", rel.startswith("tools/") and suffix == ".py", 250),
                ("CONFTEST", rel == "tests/conftest.py", 60),
                ("TEST", rel.startswith("tests/") and rel != "tests/conftest.py" and suffix == ".py", 300),
                ("INI", rel.startswith("config/ini/") and suffix == ".ini", 140),
                ("YAML_SPEC", rel.startswith("docs/ssot/yaml/specs/") and suffix == ".yaml", 45),
            ):
                if cond and line_count > limit:
                    budget_violations.append(f"{label} {rel}: {line_count}/{limit}L")
            if rel.startswith("config/ini/") and suffix == ".ini":
                budget_violations.extend(
                    f"INI_INLINE_COMMENT {rel}:{idx}"
                    for idx, raw_ln in enumerate(lines, start=1)
                    if (s := raw_ln.strip()) and not s.startswith((";", "#", "[")) and re.search(r"\s[;#]", raw_ln)
                )
        if rel.startswith("core/mixins/") and suffix == ".py" and path.name != "__init__.py":
            for node in agh.parse_py_cached(path).body:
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

    for py_path in agh.iter_repo_files():
        rel = py_path.relative_to(agh.MODULE_ROOT).as_posix()
        if py_path.suffix != ".py" or not rel.startswith(("config/", "core/", "tools/")):
            continue
        tree = agh.parse_py_cached(py_path)
        raise_violations.extend(agh.find_raises_outside_functions(tree, rel))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                recv = node.func.value
                if (isinstance(recv, ast.Name) and recv.id in {"config", "cfg"}) or (
                    isinstance(recv, ast.Attribute) and recv.attr in {"config", "cfg"}
                ):
                    config_get_violations.append(f"{rel}:{node.lineno}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                local_tags = agh.collect_local_tag_vars(node)
                for sub in ast.walk(node):
                    if not isinstance(sub, ast.Raise):
                        continue
                    if sub.exc is None:
                        raise_violations.append(f"BARE_RAISE {rel}:{sub.lineno}")
                    elif not (
                        agh.BUILDER_TAG_RE.search(exc_src := ast.unparse(sub.exc))
                        or (isinstance(sub.exc, ast.Call) and any(isinstance(a, ast.Name) and a.id in local_tags for a in sub.exc.args))
                    ):
                        raise_violations.append(f"UNTAGGED_RAISE {rel}:{sub.lineno} -> {exc_src}")

    assert not config_get_violations, f"[BUILDER-ARCH-01] Forbidden config.get(): {config_get_violations}"
    assert not raise_violations, f"[BUILDER-ARCH-01] Raise contract violations: {raise_violations}"
    assert agh.find_raises_outside_functions(ast.parse("raise RuntimeError('[BUILDER-ARCH-01] top')\n"), "<synth>")
    assert agh.find_raises_outside_functions(ast.parse("class C:\n    raise ValueError('cls')\n"), "<synth>")
    assert not agh.find_raises_outside_functions(ast.parse("def f() -> None:\n    raise RuntimeError('[BUILDER-ARCH-01] ok')\n"), "<synth>")


def test_BUILDER_ARCH_01_ssot_spec_tag_and_test_bijection() -> None:
    """Verify exact bijection between 5 BUILDER-* YAML specs, [BUILDER-*] tags, and 6 test suites."""
    spec_files = sorted((agh.MODULE_ROOT / "docs/ssot/yaml/specs").glob("BUILDER_*.yaml"))
    assert len(spec_files) == 5, f"Expected 5 BUILDER_*.yaml specs, found {len(spec_files)}"

    spec_bindings: Dict[str, List[str]] = {}
    for sf in spec_files:
        doc = yaml.safe_load(agh.read_text_cached(sf))
        assert isinstance(doc, dict) and isinstance(doc.get("specifications"), list)
        for entry in doc["specifications"]:
            spec_id, bindings = str(entry["id"]), entry["test_binding"]
            assert isinstance(bindings, list) and bindings, f"{sf.name} test_binding must be non-empty list"
            prefix = f"test_{spec_id.replace('-', '_')}_"
            for tb in bindings:
                assert tb.startswith(prefix) and tb.endswith(".py"), f"Invalid test_binding '{tb}' for {spec_id}"
                assert (agh.MODULE_ROOT / "tests" / tb).is_file(), f"Missing bound test file: tests/{tb}"
            bad_impl = agh.unresolved_impl_patterns(entry["implementation"])
            assert not bad_impl, f"[BUILDER-ARCH-01] Unresolved implementation in {sf.name} ({spec_id}): {bad_impl}"
            spec_bindings[spec_id] = list(bindings)

    spec_ids = set(spec_bindings.keys())
    bound_tests = {tb for tbs in spec_bindings.values() for tb in tbs}
    actual_tests = {p.name for p in (agh.MODULE_ROOT / "tests").glob("test_*.py")}
    assert len(actual_tests) == 6, f"Expected 6 tests/test_*.py suites, found {sorted(actual_tests)}"
    assert actual_tests == bound_tests, f"Test bijection mismatch: actual={sorted(actual_tests)} bound={sorted(bound_tests)}"

    found_tags: Set[str] = {
        tag
        for path in agh.iter_repo_files()
        if not (rel := path.relative_to(agh.MODULE_ROOT).as_posix()).startswith("docs/ssot/yaml/specs/")
        and not agh.ONESHOT_MISSION_RE.match(rel)
        and (path.suffix in {".py", ".yaml", ".ini", ".mk", ".css", ".js"} or path.name == "Makefile")
        for tag in agh.BUILDER_TAG_RE.findall(agh.read_text_cached(path))
    }
    assert not (found_tags - spec_ids), f"[BUILDER-ARCH-01] Orphan [BUILDER-*] tags: {sorted(found_tags - spec_ids)}"
    assert not (spec_ids - found_tags), f"[BUILDER-ARCH-01] Unreferenced BUILDER-* specs: {sorted(spec_ids - found_tags)}"
    assert agh.unresolved_impl_patterns("docs/missions/001..006_*.md") == ["docs/missions/001..006_*.md"]
    assert agh.unresolved_impl_patterns("../escape.py") == ["../escape.py"] and agh.unresolved_impl_patterns("Makefile, ") == ["<empty>"]


def test_BUILDER_ARCH_01_monorepo_isolation_and_zero_legacy_leaks() -> None:
    """Enforce zero cross-perimeter imports, PEP-8 E401 multi-imports, sys.path mutation, Parquet, and legacy leaks."""
    import_violations: List[str] = []
    multi_import_violations: List[str] = []
    sys_path_violations: List[str] = []
    parquet_violations: List[str] = []
    legacy_violations: List[str] = []
    cli_violations: List[str] = []
    isolation_violations: List[str] = []
    self_rel = Path(__file__).resolve().relative_to(agh.MODULE_ROOT).as_posix()

    assert {"orchestrator", "docker", "s3fs", "aiobotocore", "pty", "ctypes"}.issubset(agh.FORBIDDEN_IMPORTS)
    assert agh.SUBPROCESS_ALLOWED_BINARIES == {"rsync"}
    assert not (agh.MODULE_ROOT / "core/mixins/builder_private").exists()
    for path in agh.iter_repo_files():
        rel = path.relative_to(agh.MODULE_ROOT).as_posix()
        if path.suffix.lower() in {".parquet", ".geoparquet"}:
            parquet_violations.append(rel)
        if path.suffix == ".py":
            tree = agh.parse_py_cached(path)
            multi_import_violations.extend(agh.find_multi_imports(tree, rel))
            if rel.startswith(("config/", "core/", "tools/")):
                isolation_violations.extend(agh.find_isolation_ast_violations(tree, rel))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    import_violations.extend(f"{rel}:{node.lineno} import {a.name}" for a in node.names if a.name.split(".")[0] in agh.FORBIDDEN_IMPORTS)
                elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in agh.FORBIDDEN_IMPORTS:
                    import_violations.append(f"{rel}:{node.lineno} from {node.module}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and agh.is_sys_path(node.func.value) and node.func.attr in {"append", "insert", "extend", "pop", "remove", "clear"}:
                    sys_path_violations.append(f"{rel}:{node.lineno} sys.path.{node.func.attr}")
                elif isinstance(node, (ast.Assign, ast.AugAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    sys_path_violations.extend(f"{rel}:{node.lineno} sys.path assign" for tgt in targets if agh.is_sys_path(tgt))
        if agh.ONESHOT_MISSION_RE.match(rel) or path.suffix.lower() in {".jpeg", ".jpg", ".png"}:
            continue
        txt = agh.read_text_cached(path)
        if rel not in {self_rel, "tests/ast_guard_helpers.py"}:
            legacy_violations.extend(f"{rel} contains '{tok}'" for tok in agh.FORBIDDEN_LEGACY_TOKENS if tok in txt)
        if (rel.startswith(("config/", "core/", "tools/")) and path.suffix == ".py") or rel == "Makefile" or (rel.startswith("makefiles/") and path.suffix == ".mk"):
            cli_violations.extend(f"{rel} matches forbidden '{lbl}' CLI invocation" for lbl, pat in agh.FORBIDDEN_CLI_PATTERNS if pat.search(txt))
        if rel == "Makefile" or (rel.startswith("makefiles/") and path.suffix == ".mk"):
            isolation_violations.extend(f"FORBIDDEN_LITERAL {rel} contains {tok!r}" for tok in agh.FORBIDDEN_LITERAL_REFS if tok in txt)

    assert not import_violations, f"[BUILDER-ARCH-01] Forbidden imports: {import_violations}"
    assert not multi_import_violations, f"[BUILDER-ARCH-01] PEP-8 E401 multi-imports: {multi_import_violations}"
    assert not sys_path_violations, f"[BUILDER-ARCH-01] Forbidden sys.path mutations: {sys_path_violations}"
    assert not parquet_violations, f"[BUILDER-ARCH-01] Parquet outside data/: {parquet_violations}"
    assert not legacy_violations, f"[BUILDER-ARCH-01] Legacy private tokens detected: {legacy_violations}"
    assert not cli_violations, f"[BUILDER-ARCH-01] Forbidden CLI invocations: {cli_violations}"
    assert not isolation_violations, f"[BUILDER-ARCH-01] AST/Makefile isolation violations: {isolation_violations}"
    assert agh.find_multi_imports(ast.parse("import os, sys\n"), "<synth>")
    assert not agh.find_multi_imports(ast.parse("import os\nimport sys\n"), "<synth>")

    # Synthetic positive and negative AST isolation probes across all guard classes
    for rel_ok, src_ok in (
        ("tools/publish_public.py", "import subprocess\nsubprocess.run(['rsync', '-av', 'a/', 'b/'], check=False)\n"),
        ("tools/publish_public.py", "import subprocess\nrsync_cmd = ['rsync', '-av', 'a/', 'b/']\nsubprocess.run(rsync_cmd, check=False)\n"),
        ("tools/publish_public.py", "import subprocess as sp\nsp.run(args=['rsync', '-av', 'a/', 'b/'])\n"),
        ("core/sample.py", "import re\nimport os\np = re.compile('^ok$')\nv = os.getenv('PATH') or os.getenv(key='PATH') or os.environ.get(key='LANG', default='C')\n"),
        ("core/sample.py", "def run(cmd: list[str]) -> list[str]:\n    return cmd\nrun(['echo', 'ok'])\n"),
    ):
        assert not agh.find_isolation_ast_violations(ast.parse(src_ok), rel_ok), f"Unexpected violation for {rel_ok}: {src_ok!r}"

    bad_probe_groups = (
        ("core/a.py", "DYNAMIC_IMPORT", (
            "import importlib\nimportlib.import_module('os')\n", "from importlib import import_module\nimport_module('os')\n",
            "__import__('os')\n", "import builtins\nbuiltins.__import__('os')\n",
            "import builtins as b\nb.__import__('os')\n", "import importlib as il\nil.import_module('os')\n",
            "from importlib import import_module as im\nim('os')\n",
        )),
        ("core/a.py", "FORBIDDEN_OS_EXEC", (
            "import os\nos.system('id')\n", "import os\nos.popen('id')\n",
            "import os\nos.execvp('sh', ['sh'])\n", "import os\nos.spawnl(os.P_WAIT, '/bin/sh')\n",
            "from os import system\n", "import os as _os\n_os.system('id')\n",
            "import os\nos.posix_spawn('/bin/sh', ['sh'], {})\n",
            "import os as _os\n_os.posix_spawnp('sh', ['sh'], {})\n", "from os import posix_spawn as ps\n",
        )),
        ("core/a.py", "FORBIDDEN_DYNAMIC_EXEC", (
            "eval('1')\n", "exec('pass')\n", "compile('1', '<x>', 'eval')\n",
            "import builtins as b\nb.eval('1')\n", "from builtins import compile as c\nc('1', '<x>', 'eval')\n",
        )),
        ("core/a.py", "FORBIDDEN_LOWLEVEL_IMPORT", ("import pty\n", "from ctypes import CDLL\n")),
        ("core/a.py", "FORBIDDEN_SUBPROCESS", (
            "import subprocess\nsubprocess.run(['rsync', '-av'], check=False)\n",
            "import subprocess as sp\nsp.run(['rsync'])\n",
        )),
        ("tools/publish_public.py", "FORBIDDEN_SHELL_TRUE", ("import subprocess\nsubprocess.run(['rsync', '-av'], shell=True)\n",)),
        ("tools/publish_public.py", "FORBIDDEN_EXEC_BINARY", (
            "import subprocess\nsubprocess.run(['git', 'status'])\n", "import subprocess\nsubprocess.run(('aws', 's3', 'ls'))\n",
            "import subprocess\nsubprocess.run('docker ps')\n", "import subprocess\nsubprocess.run(['sh', '-c', 'git status'])\n",
            "import subprocess\nsubprocess.run(['bash', '-c', 'id'])\n", "import subprocess\nsubprocess.run(['curl', 'https://x'])\n",
            "import subprocess as sp\nsp.run(args=['env'])\n", "import subprocess\nsubprocess.run(cmd)\n",
        )),
        ("core/a.py", "FORBIDDEN_AWS_ENV", (
            "import os\nos.getenv('AWS_ACCESS_KEY_ID')\n", "import os\nx = os.environ['AWS_SECRET_ACCESS_KEY']\n",
            "import os\nos.environ.get('AWS_PROFILE')\n", "import os\nos.environ.setdefault('AWS_REGION', 'eu-central-1')\n",
            "import os\nos.environ.pop('AWS_SESSION_TOKEN', None)\n",
            "from os import environ as env\nx = env['AWS_SECRET_ACCESS_KEY']\n",
            "from os import getenv as g\ng('AWS_ACCESS_KEY_ID')\n",
            "import os\nos.getenv(key='AWS_ACCESS_KEY_ID')\n", "import os\nos.environ.get(key='AWS_SECRET_ACCESS_KEY')\n",
            "import os\nos.environ.pop(key='AWS_SESSION_TOKEN', default=None)\n",
            "import os\nos.environ.setdefault(key='AWS_REGION', default='eu')\n",
            "from os import environ as env\nenv.get(key='AWS_PROFILE')\n",
        )),
        ("core/a.py", "FORBIDDEN_LITERAL", tuple(f"p = 'prefix_{tok}_suffix'\n" for tok in agh.FORBIDDEN_LITERAL_REFS)),
    )
    for rel_probe, expected_prefix, snippets in bad_probe_groups:
        for src_probe in snippets:
            hits = agh.find_isolation_ast_violations(ast.parse(src_probe), rel_probe)
            assert any(h.startswith(expected_prefix) for h in hits), f"Expected {expected_prefix} for {rel_probe}: {src_probe!r}, got {hits}"
    for bad_cli in ("docker run", "docker compose", "docker cp", "docker build", "aws s3api", "aws ec2", "aws kms", "aws secretsmanager", "aws ssm"):
        assert any(pat.search(bad_cli) for _, pat in agh.FORBIDDEN_CLI_PATTERNS), f"Expected CLI pattern match for {bad_cli!r}"
    assert not any(pat.search("rsync -av --delete a/ b/") for _, pat in agh.FORBIDDEN_CLI_PATTERNS)
