# tools/repo_tree.py
"""[BUILDER-DEVEX-01] Deterministic module tree generator with fractal budgets and AST skeleton."""

import argparse
import ast
import os
from pathlib import Path
import re
import sys
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple

NEAR_THRESHOLD_PCT: int = 85
SKIP_DIRS: FrozenSet[str] = frozenset({
    ".git",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "tmp",
    "data",
    "dist",
    ".venv",
    "venv",
    "env",
    ".vscode",
    ".idea",
})
SKIP_SUFFIXES: FrozenSet[str] = frozenset({".pyc", ".pyo"})
ONESHOT_MISSION_RE: re.Pattern[str] = re.compile(
    r"^docs/missions/(?:_archive(?:/|$)|(?:0[5-9][0-9]|[1-9][0-9][0-9])_)"
)


def classify_fractal_limit(rel_posix: str) -> Optional[int]:
    """Return the normative fractal line ceiling for a module-relative POSIX path, or None."""
    if rel_posix == "tests/conftest.py":
        return 60
    if rel_posix.endswith(".py"):
        if rel_posix.startswith(("config/", "core/")):
            return 350
        if rel_posix.startswith("tools/"):
            return 250
        if rel_posix.startswith("tests/"):
            return 300
        return None
    if rel_posix.startswith("config/ini/") and rel_posix.endswith(".ini"):
        return 140
    if rel_posix.startswith("docs/ssot/yaml/specs/") and rel_posix.endswith(".yaml"):
        return 45
    return None


def _iter_module_files(root_dir: Path) -> List[Tuple[str, Path]]:
    """Walk root_dir deterministically while pruning excluded runtime, data, cache, and oneshot OM paths."""
    collected: List[Tuple[str, Path]] = []
    for current_root, dirs, files in os.walk(root_dir):
        current_path = Path(current_root)
        rel_dir = "" if current_path == root_dir else current_path.relative_to(root_dir).as_posix()
        dirs[:] = sorted(
            d for d in dirs if d not in SKIP_DIRS and not (rel_dir == "docs/missions" and d == "_archive")
        )
        for filename in sorted(files):
            file_path = current_path / filename
            if file_path.suffix.lower() in SKIP_SUFFIXES:
                continue
            rel_posix = file_path.relative_to(root_dir).as_posix()
            if ONESHOT_MISSION_RE.match(rel_posix):
                continue
            collected.append((rel_posix, file_path))
    collected.sort(key=lambda item: item[0])
    return collected


def _extract_ast_skeleton(source: str, rel_posix: str) -> List[str]:
    """Extract top-level classes (with method counts/names) and functions from Python source."""
    try:
        tree = ast.parse(source, filename=rel_posix)
    except SyntaxError:
        return ["  [AST SyntaxError]"]

    skeleton: List[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [
                child.name
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            if methods:
                skeleton.append(f"  class {node.name} [{len(methods)} defs]: {', '.join(methods)}")
            else:
                skeleton.append(f"  class {node.name} [0 defs]")
        elif isinstance(node, ast.FunctionDef):
            skeleton.append(f"  def {node.name}")
        elif isinstance(node, ast.AsyncFunctionDef):
            skeleton.append(f"  async def {node.name}")
    return skeleton


def _format_file_entry(rel_posix: str, file_path: Path) -> Tuple[List[str], bool, bool]:
    """Format a single file header with fractal budget annotations and optional Python AST skeleton."""
    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ([f"{rel_posix} (binary)"], False, False)

    line_count = len(text.splitlines())
    limit = classify_fractal_limit(rel_posix)
    is_near = False
    is_over = False

    if limit is None:
        header = f"{rel_posix} ({line_count}L)"
    else:
        pct = (line_count * 100) // limit
        if line_count > limit:
            is_over = True
            header = f"{rel_posix} ({line_count}/{limit}L {pct}% !OVER)"
        elif line_count * 100 >= limit * NEAR_THRESHOLD_PCT:
            is_near = True
            header = f"{rel_posix} ({line_count}/{limit}L {pct}% !NEAR)"
        else:
            header = f"{rel_posix} ({line_count}/{limit}L {pct}%)"

    entry_lines: List[str] = [header]
    if rel_posix.endswith(".py"):
        entry_lines.extend(_extract_ast_skeleton(text, rel_posix))
    return (entry_lines, is_near, is_over)


def render_repo_tree(root_dir: Path) -> Tuple[str, Dict[str, int]]:
    """Render deterministic module tree text and summary metrics for root_dir."""
    resolved_root = Path(root_dir).resolve()
    if not resolved_root.is_dir():
        raise FileNotFoundError(f"[BUILDER-DEVEX-01] Root directory not found: {root_dir}")

    entries = _iter_module_files(resolved_root)
    body_lines: List[str] = []
    near_count = 0
    over_count = 0

    for rel_posix, file_path in entries:
        entry_lines, is_near, is_over = _format_file_entry(rel_posix, file_path)
        body_lines.extend(entry_lines)
        if is_near:
            near_count += 1
        if is_over:
            over_count += 1

    header_lines: List[str] = [
        "# [BUILDER-DEVEX-01] Deterministic module tree with fractal budgets and AST skeleton",
        (
            f"# files={len(entries)} near={near_count} over={over_count} "
            f"near_threshold={NEAR_THRESHOLD_PCT}% excluded=data,tmp,caches,oneshot_oms"
        ),
    ]
    all_lines = [*header_lines, *body_lines]
    rendered = "\n".join(all_lines) + "\n"
    stats: Dict[str, int] = {
        "files": len(entries),
        "near": near_count,
        "over": over_count,
        "lines": len(all_lines),
    }
    return (rendered, stats)


def write_repo_tree(root_dir: Path, output_path: Path) -> Dict[str, int]:
    """Render and persist the deterministic module tree to output_path (UTF-8)."""
    rendered, stats = render_repo_tree(root_dir)
    target_path = output_path if output_path.is_absolute() else (Path(root_dir) / output_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(rendered, encoding="utf-8")
    return stats


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for deterministic module tree generation."""
    parser = argparse.ArgumentParser(
        description="[BUILDER-DEVEX-01] Generate deterministic module tree with fractal budgets and AST skeleton."
    )
    parser.add_argument("--root-dir", default=".")
    parser.add_argument("--output", default="tmp/repo_tree.txt")
    args = parser.parse_args(argv)
    stats = write_repo_tree(Path(args.root_dir), Path(args.output))
    print(
        f"[TREE] {args.output} "
        f"(files={stats['files']}, lines={stats['lines']}, near={stats['near']}, over={stats['over']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
