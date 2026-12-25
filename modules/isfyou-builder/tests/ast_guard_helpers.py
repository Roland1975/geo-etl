# tests/ast_guard_helpers.py
"""[BUILDER-ARCH-01] Shared AST, caching, and isolation helpers for architecture guard tests."""

import ast
import functools
import os
from pathlib import Path
import re
from typing import Dict, List, Set, Tuple

MODULE_ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS: Set[str] = {"data", "tmp", ".mypy_cache", ".pytest_cache", "__pycache__", ".git"}
FORBIDDEN_IMPORTS: Set[str] = {
    "executors", "geo_etl", "modules", "orchestrator", "boto3", "botocore", "awscli",
    "docker", "s3fs", "aiobotocore", "pyarrow", "fastparquet", "duckdb", "git", "gitpython",
}
SUBPROCESS_ALLOWED_FILES: Set[str] = {"tools/publish_public.py"}
FORBIDDEN_EXEC_BINARIES: Set[str] = {"git", "aws", "docker"}
FORBIDDEN_OS_EXEC_PREFIXES: Tuple[str, ...] = ("system", "popen", "exec", "spawn")
FORBIDDEN_LITERAL_REFS: Tuple[str, ...] = (
    ".aws/", "docker.sock", "/home/", "/Users/", "/datadisk/", "batch_scheduler.py", "orchestrator/",
)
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


@functools.lru_cache(maxsize=1)
def iter_repo_files() -> Tuple[Path, ...]:
    """Return tracked workspace files outside excluded runtime/cache directories."""
    out: List[Path] = []
    for root, dirs, files in os.walk(MODULE_ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        out.extend(Path(root) / fname for fname in sorted(files))
    return tuple(out)


@functools.lru_cache(maxsize=None)
def read_text_cached(path: Path) -> str:
    """Read a workspace text file as UTF-8 with LRU caching."""
    return path.read_text(encoding="utf-8", errors="ignore")


@functools.lru_cache(maxsize=None)
def parse_py_cached(path: Path) -> ast.Module:
    """Parse a Python source file into an AST module with LRU caching."""
    return ast.parse(path.read_text(encoding="utf-8"))


def collect_local_tag_vars(fn_node: ast.AST) -> Set[str]:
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


def find_multi_imports(tree: ast.AST, rel: str) -> List[str]:
    """Return PEP-8 E401 multi-import violations (`import a, b`) found in an AST."""
    return [f"{rel}:{n.lineno} import {', '.join(a.name for a in n.names)}" for n in ast.walk(tree) if isinstance(n, ast.Import) and len(n.names) > 1]


def find_raises_outside_functions(tree: ast.AST, rel: str) -> List[str]:
    """Return `ast.Raise` nodes located outside any FunctionDef or AsyncFunctionDef."""
    in_fn = {id(s) for sc in ast.walk(tree) if isinstance(sc, (ast.FunctionDef, ast.AsyncFunctionDef)) for s in ast.walk(sc) if isinstance(s, ast.Raise)}
    return [f"OUTSIDE_FN_RAISE {rel}:{n.lineno}" for n in ast.walk(tree) if isinstance(n, ast.Raise) and id(n) not in in_fn]


def unresolved_impl_patterns(raw_impl: object) -> List[str]:
    """Return invalid or unresolved relative path/glob entries from a spec implementation string."""
    items = [tok.strip() for tok in raw_impl.split(",")] if isinstance(raw_impl, str) else []
    if not items or not all(items):
        return ["<empty>"]
    return [p for p in items if Path(p).is_absolute() or ".." in Path(p).parts or not any(m.is_file() for m in MODULE_ROOT.glob(p))]


def is_sys_path(node: ast.AST) -> bool:
    """Return True when an AST expression represents `sys.path`."""
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sys" and node.attr == "path"


def find_isolation_ast_violations(tree: ast.AST, rel: str) -> List[str]:
    """Return AST isolation violations for dynamic imports, shell/exec, subprocess, AWS env, and host literal refs."""
    violations: List[str] = []
    assigned: Dict[str, ast.AST] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    assigned[t.id] = n.value
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            assigned[n.target.id] = n.value

    def _is_forbidden_os_fn(name: str) -> bool:
        return name in FORBIDDEN_OS_EXEC_PREFIXES[:2] or name.startswith(FORBIDDEN_OS_EXEC_PREFIXES[2:])

    def _is_os_environ(expr: ast.AST) -> bool:
        return (isinstance(expr, ast.Name) and expr.id == "environ") or (
            isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id == "os" and expr.attr == "environ"
        )

    def _first_cmd_binary(expr: ast.AST, allow_str: bool) -> str:
        cur = assigned.get(expr.id, expr) if isinstance(expr, ast.Name) else expr
        if isinstance(cur, (ast.List, ast.Tuple)) and cur.elts:
            first = cur.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.strip():
                return Path(first.value.strip().split()[0]).name.lower()
        elif allow_str and isinstance(cur, ast.Constant) and isinstance(cur.value, str) and cur.value.strip():
            return Path(cur.value.strip().split()[0]).name.lower()
        elif allow_str and isinstance(cur, ast.JoinedStr) and cur.values:
            first_v = cur.values[0]
            if isinstance(first_v, ast.Constant) and isinstance(first_v.value, str) and first_v.value.strip():
                return Path(first_v.value.strip().split()[0]).name.lower()
        return ""

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top == "importlib":
                    violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} import {alias.name}")
                elif top == "subprocess" and rel not in SUBPROCESS_ALLOWED_FILES:
                    violations.append(f"FORBIDDEN_SUBPROCESS {rel}:{node.lineno} import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            top = mod.split(".")[0]
            if top == "importlib":
                violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} from {mod}")
            elif top == "subprocess" and rel not in SUBPROCESS_ALLOWED_FILES:
                violations.append(f"FORBIDDEN_SUBPROCESS {rel}:{node.lineno} from {mod}")
            elif mod == "os":
                for alias in node.names:
                    if _is_forbidden_os_fn(alias.name):
                        violations.append(f"FORBIDDEN_OS_EXEC {rel}:{node.lineno} from os import {alias.name}")
        elif isinstance(node, ast.Subscript) and _is_os_environ(node.value):
            slc = node.slice
            if isinstance(slc, ast.Constant) and isinstance(slc.value, str) and slc.value.upper().startswith("AWS_"):
                violations.append(f"FORBIDDEN_AWS_ENV {rel}:{node.lineno} environ[{slc.value!r}]")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for tok in FORBIDDEN_LITERAL_REFS:
                if tok in node.value:
                    violations.append(f"FORBIDDEN_LITERAL {rel}:{node.lineno} contains {tok!r}")
        elif isinstance(node, ast.Call):
            fn = node.func
            is_subproc_call = False
            if isinstance(fn, ast.Name):
                if fn.id in {"__import__", "import_module"}:
                    violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} {fn.id}()")
                elif fn.id == "getenv" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and node.args[0].value.upper().startswith("AWS_"):
                    violations.append(f"FORBIDDEN_AWS_ENV {rel}:{node.lineno} getenv({node.args[0].value!r})")
                elif fn.id in {"run", "Popen", "call", "check_call", "check_output"}:
                    is_subproc_call = True
            elif isinstance(fn, ast.Attribute):
                recv, attr = fn.value, fn.attr
                if isinstance(recv, ast.Name) and recv.id == "importlib" and attr == "import_module":
                    violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} importlib.import_module()")
                elif isinstance(recv, ast.Name) and recv.id == "builtins" and attr == "__import__":
                    violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} builtins.__import__()")
                elif isinstance(recv, ast.Name) and recv.id == "os" and _is_forbidden_os_fn(attr):
                    violations.append(f"FORBIDDEN_OS_EXEC {rel}:{node.lineno} os.{attr}()")
                elif isinstance(recv, ast.Name) and recv.id == "os" and attr == "getenv":
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and node.args[0].value.upper().startswith("AWS_"):
                        violations.append(f"FORBIDDEN_AWS_ENV {rel}:{node.lineno} os.getenv({node.args[0].value!r})")
                elif _is_os_environ(recv) and attr in {"get", "setdefault", "pop"}:
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and node.args[0].value.upper().startswith("AWS_"):
                        violations.append(f"FORBIDDEN_AWS_ENV {rel}:{node.lineno} os.environ.{attr}({node.args[0].value!r})")
                elif isinstance(recv, ast.Name) and recv.id == "subprocess":
                    is_subproc_call = True
                    if rel not in SUBPROCESS_ALLOWED_FILES:
                        violations.append(f"FORBIDDEN_SUBPROCESS {rel}:{node.lineno} subprocess.{attr}()")
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and bool(kw.value.value):
                    violations.append(f"FORBIDDEN_SHELL_TRUE {rel}:{node.lineno} shell=True")
            cmd_exprs = [*node.args[:1], *(kw.value for kw in node.keywords if kw.arg == "args")]
            for c_expr in cmd_exprs:
                exe = _first_cmd_binary(c_expr, allow_str=is_subproc_call)
                if exe in FORBIDDEN_EXEC_BINARIES:
                    violations.append(f"FORBIDDEN_EXEC_BINARY {rel}:{node.lineno} {exe}")
    return violations
