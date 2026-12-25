# tests/ast_guard_helpers.py
"""[BUILDER-ARCH-01] Shared AST, caching, and isolation helpers for architecture guard tests."""

import ast
import functools
import os
from pathlib import Path
import re
from typing import List, Set, Tuple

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
