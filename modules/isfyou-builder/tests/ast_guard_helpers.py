# tests/ast_guard_helpers.py
"""[BUILDER-ARCH-01] Shared AST, caching, and isolation helpers for architecture guard tests."""

import ast
import functools
import os
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple

MODULE_ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS: Set[str] = {"data", "tmp", ".mypy_cache", ".pytest_cache", "__pycache__", ".git"}
FORBIDDEN_IMPORTS: Set[str] = {
    "executors", "geo_etl", "modules", "orchestrator", "boto3", "botocore", "awscli",
    "docker", "s3fs", "aiobotocore", "pyarrow", "fastparquet", "duckdb", "git", "gitpython",
    "pty", "ctypes",
}
LOWLEVEL_FORBIDDEN_IMPORTS: Set[str] = {"pty", "ctypes"}
SUBPROCESS_ALLOWED_FILES: Set[str] = {"tools/publish_public.py"}
SUBPROCESS_ALLOWED_BINARIES: Set[str] = {"rsync"}
SUBPROCESS_EXEC_FUNCS: Set[str] = {
    "run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput",
}
FORBIDDEN_OS_EXEC_PREFIXES: Tuple[str, ...] = ("system", "popen", "exec", "spawn", "posix_spawn")
FORBIDDEN_DYNAMIC_EXEC_FUNCS: Set[str] = {"eval", "exec", "compile"}
TRACKED_ALIAS_MODS: Set[str] = {"os", "subprocess", "builtins", "importlib"}
FORBIDDEN_LITERAL_REFS: Tuple[str, ...] = (
    ".aws/", "docker.sock", "/home/", "/Users/", "/datadisk/", "batch_scheduler.py", "orchestrator/",
)
FORBIDDEN_LEGACY_TOKENS: Tuple[str, ...] = (
    "build-private", "data/portal/dist/private", "PRIVATE_S3_SYNC_COMMANDS",
    "BuilderPrivateMixin", "builder_private", "private_dist_dir", "private_s3_release_plan",
)
FORBIDDEN_CLI_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("docker", re.compile(r"\bdocker\s+(?:exec|run|compose|cp|build)\b")),
    ("git", re.compile(r"\bgit\s+(?:status|log|diff|add|commit|push|pull|checkout|reset|branch|fetch|merge|rebase|rev-parse|clone)\b")),
    ("aws", re.compile(r"\baws\s+(?:s3|s3api|sts|iam|configure|ec2|kms|secretsmanager|ssm)\b")),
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
    """Return AST isolation violations for aliases, dynamic import/exec, os/subprocess exec, AWS env, and host refs."""
    violations: List[str] = []
    assigned: Dict[str, ast.AST] = {}
    mod_aliases: Dict[str, str] = {m: m for m in TRACKED_ALIAS_MODS}
    sym_aliases: Dict[str, Tuple[str, str]] = {
        "__import__": ("builtins", "__import__"), "eval": ("builtins", "eval"), "exec": ("builtins", "exec"),
        "compile": ("builtins", "compile"), "environ": ("os", "environ"), "getenv": ("os", "getenv"),
        "import_module": ("importlib", "import_module"),
    }
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    assigned[t.id] = n.value
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            assigned[n.target.id] = n.value
        elif isinstance(n, ast.Import):
            for alias in n.names:
                if (top := alias.name.split(".")[0]) in TRACKED_ALIAS_MODS:
                    mod_aliases[alias.asname or top] = top
        elif isinstance(n, ast.ImportFrom) and (top := (n.module or "").split(".")[0]) in TRACKED_ALIAS_MODS:
            for alias in n.names:
                sym_aliases[alias.asname or alias.name] = (top, alias.name)

    def _is_forbidden_os_fn(name: str) -> bool:
        return name in FORBIDDEN_OS_EXEC_PREFIXES[:2] or name.startswith(FORBIDDEN_OS_EXEC_PREFIXES[2:])

    def _is_os_environ_attr(expr: ast.AST) -> bool:
        return isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and mod_aliases.get(expr.value.id) == "os" and expr.attr == "environ"

    def _is_os_environ(expr: ast.AST) -> bool:
        if isinstance(expr, ast.Name):
            if sym_aliases.get(expr.id) == ("os", "environ"):
                return True
            rhs = assigned.get(expr.id)
            return rhs is not None and rhs is not expr and _is_os_environ_attr(rhs)
        return _is_os_environ_attr(expr)

    def _resolve_str(expr: ast.AST) -> Optional[str]:
        cur = assigned.get(expr.id, expr) if isinstance(expr, ast.Name) else expr
        return cur.value if isinstance(cur, ast.Constant) and isinstance(cur.value, str) else None

    def _aws_key(expr: ast.AST) -> Optional[str]:
        val = _resolve_str(expr)
        return val if val is not None and val.upper().startswith("AWS_") else None

    def _first_cmd_binary(expr: ast.AST) -> str:
        cur = assigned.get(expr.id, expr) if isinstance(expr, ast.Name) else expr
        raw: Optional[str] = None
        if isinstance(cur, (ast.List, ast.Tuple)) and cur.elts:
            raw = _resolve_str(cur.elts[0])
        elif isinstance(cur, ast.Constant) and isinstance(cur.value, str):
            raw = cur.value
        elif isinstance(cur, ast.JoinedStr) and cur.values and isinstance(cur.values[0], ast.Constant) and isinstance(cur.values[0].value, str):
            raw = cur.values[0].value
        return Path(raw.strip().split()[0]).name.lower() if raw and raw.strip() else ""

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top == "importlib":
                    violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} import {alias.name}")
                elif top == "subprocess" and rel not in SUBPROCESS_ALLOWED_FILES:
                    violations.append(f"FORBIDDEN_SUBPROCESS {rel}:{node.lineno} import {alias.name}")
                elif top in LOWLEVEL_FORBIDDEN_IMPORTS:
                    violations.append(f"FORBIDDEN_LOWLEVEL_IMPORT {rel}:{node.lineno} import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod, top = (node.module or ""), (node.module or "").split(".")[0]
            if top == "importlib":
                violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} from {mod}")
            elif top == "subprocess" and rel not in SUBPROCESS_ALLOWED_FILES:
                violations.append(f"FORBIDDEN_SUBPROCESS {rel}:{node.lineno} from {mod}")
            elif top in LOWLEVEL_FORBIDDEN_IMPORTS:
                violations.append(f"FORBIDDEN_LOWLEVEL_IMPORT {rel}:{node.lineno} from {mod}")
            elif mod == "os":
                violations.extend(f"FORBIDDEN_OS_EXEC {rel}:{node.lineno} from os import {a.name}" for a in node.names if _is_forbidden_os_fn(a.name))
            elif mod == "builtins":
                for a in node.names:
                    if a.name == "__import__":
                        violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} from builtins import __import__")
                    elif a.name in FORBIDDEN_DYNAMIC_EXEC_FUNCS:
                        violations.append(f"FORBIDDEN_DYNAMIC_EXEC {rel}:{node.lineno} from builtins import {a.name}")
        elif isinstance(node, ast.Subscript) and _is_os_environ(node.value):
            if (aws_k := _aws_key(node.slice)) is not None:
                violations.append(f"FORBIDDEN_AWS_ENV {rel}:{node.lineno} environ[{aws_k!r}]")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            violations.extend(f"FORBIDDEN_LITERAL {rel}:{node.lineno} contains {tok!r}" for tok in FORBIDDEN_LITERAL_REFS if tok in node.value)
        elif isinstance(node, ast.Call):
            fn, is_subproc_call, target = node.func, False, None
            if isinstance(fn, ast.Name):
                target = sym_aliases.get(fn.id)
            elif isinstance(fn, ast.Attribute):
                recv, attr = fn.value, fn.attr
                if isinstance(recv, ast.Name) and recv.id in mod_aliases:
                    target = (mod_aliases[recv.id], attr)
                elif _is_os_environ(recv) and attr in {"get", "setdefault", "pop"}:
                    target = ("os.environ", attr)
            if target in {("builtins", "__import__"), ("importlib", "import_module")}:
                violations.append(f"DYNAMIC_IMPORT {rel}:{node.lineno} {target[0]}.{target[1]}()")
            elif target is not None and target[0] == "builtins" and target[1] in FORBIDDEN_DYNAMIC_EXEC_FUNCS:
                violations.append(f"FORBIDDEN_DYNAMIC_EXEC {rel}:{node.lineno} builtins.{target[1]}()")
            elif target is not None and target[0] == "os" and _is_forbidden_os_fn(target[1]):
                violations.append(f"FORBIDDEN_OS_EXEC {rel}:{node.lineno} os.{target[1]}()")
            elif target == ("os", "getenv") or (target is not None and target[0] == "os.environ"):
                for k_expr in (*node.args[:1], *(kw.value for kw in node.keywords if kw.arg == "key")):
                    if (aws_k := _aws_key(k_expr)) is not None:
                        violations.append(f"FORBIDDEN_AWS_ENV {rel}:{node.lineno} {target[0]}.{target[1]}({aws_k!r})")
            elif target is not None and target[0] == "subprocess":
                if rel not in SUBPROCESS_ALLOWED_FILES:
                    violations.append(f"FORBIDDEN_SUBPROCESS {rel}:{node.lineno} subprocess.{target[1]}()")
                is_subproc_call = target[1] in SUBPROCESS_EXEC_FUNCS
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and bool(kw.value.value):
                    violations.append(f"FORBIDDEN_SHELL_TRUE {rel}:{node.lineno} shell=True")
            if is_subproc_call:
                cmd_exprs = [*node.args[:1], *(kw.value for kw in node.keywords if kw.arg == "args")]
                if not cmd_exprs:
                    violations.append(f"FORBIDDEN_EXEC_BINARY {rel}:{node.lineno} <missing>")
                for c_expr in cmd_exprs:
                    if (exe := _first_cmd_binary(c_expr)) not in SUBPROCESS_ALLOWED_BINARIES:
                        violations.append(f"FORBIDDEN_EXEC_BINARY {rel}:{node.lineno} {exe or '<unresolved>'}")
    return violations
