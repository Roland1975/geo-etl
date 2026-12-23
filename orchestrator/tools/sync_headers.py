# tools/sync_headers.py
"""[ORCH-ARC-01] Autonomous 1-line relative-path header synchronizer and validator for orchestrator."""

import argparse, importlib.util, os, re, sys
from pathlib import Path
from typing import FrozenSet, List, Optional, Tuple

DEFAULT_ROOT_DIR: Path = Path(__file__).resolve().parent.parent
EXCLUDED_DIRS: FrozenSet[str] = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", ".venv", "data", "tmp", "override", "_archive", "logs",
})
TARGET_EXTS: FrozenSet[str] = frozenset({".py", ".yaml", ".yml", ".ini", ".sh", ".md", ".txt", ".mk"})
TARGET_ROOT_FILES: FrozenSet[str] = frozenset({"Makefile", "Dockerfile", "requirements.txt", "README.md", "AGENTS.md"})
_ALLOWED_TXT_NAMES: FrozenSet[str] = frozenset({"requirements.txt", "prompt_initio.txt"})

LINE_COMMENT_RE = re.compile(
    r"^(?P<prefix>(?:#|;|--)\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+|Makefile|Dockerfile)\s*$"
)
HTML_COMMENT_RE = re.compile(
    r"^(?P<prefix><!--\s*)(?P<path>[a-zA-Z0-9_./-]+\.[a-zA-Z0-9_]+)(?P<suffix>\s*-->)\s*$"
)
VERSION_LINE_RE = re.compile(r"^(?:#|;|--|<!--)\s*VERSION ID:\s*\S+")


def default_prefix(fpath: Path) -> Tuple[str, str]:
    """[ORCH-ARC-01] Returns the canonical comment (prefix, suffix) pair for a file extension."""
    if fpath.suffix in {".html", ".j2"}: return "<!-- ", " -->"
    if fpath.suffix == ".sql": return "-- ", ""
    if fpath.suffix == ".ini" and fpath.name != "mypy.ini": return "; ", ""
    return "# ", ""


def validate_file_header(rel_path: str, content: str) -> None:
    """[ORCH-ARC-01] Fail-Fast validates 1-line relative path header and rejects obsolete VERSION ID lines."""
    lines = content.splitlines()
    idx = 1 if (lines and lines[0].startswith("#!")) else 0
    if len(lines) < idx + 1:
        raise ValueError(f"[ORCH-ARC-01] Header violation in '{rel_path}': fewer than {idx + 1} line(s).")
    header = lines[idx].strip()
    if header not in (f"# {rel_path}", f"; {rel_path}", f"-- {rel_path}", f"<!-- {rel_path} -->"):
        raise ValueError(f"[ORCH-ARC-01] Header violation in '{rel_path}': expected '<prefix> {rel_path}', got '{header}'.")
    for line_no, raw_ln in enumerate(lines[idx + 1 :], start=idx + 2):
        if VERSION_LINE_RE.match(raw_ln.strip()):
            raise ValueError(f"[ORCH-ARC-01] Obsolete VERSION ID header in '{rel_path}' at line {line_no}: '{raw_ln.strip()}'.")


def _sync_line(line: str, expected_path: str) -> Tuple[str, Optional[str]]:
    if (m_line := LINE_COMMENT_RE.match(line)) is not None:
        cur = m_line.group("path")
        return (f"{m_line.group('prefix')}{expected_path}", cur) if cur != expected_path else (line, None)
    if (m_html := HTML_COMMENT_RE.match(line)) is not None:
        cur = m_html.group("path")
        return (f"{m_html.group('prefix')}{expected_path}{m_html.group('suffix')}", cur) if cur != expected_path else (line, None)
    return line, None


def _run_sync_repo_tree(root_dir: Path) -> Path:
    try:
        from tools.export_codebase import sync_repo_tree
    except ModuleNotFoundError:
        mod_path = Path(__file__).resolve().parent / "export_codebase.py"
        spec = importlib.util.spec_from_file_location("orchestrator_export_codebase", mod_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"[ORCH-ARC-01] Cannot load export_codebase module from '{mod_path.as_posix()}'.")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sync_repo_tree = module.sync_repo_tree
    return sync_repo_tree(root_dir=root_dir)


def sync_all_headers(root_dir: Optional[Path] = None, sync_tree: bool = False) -> int:
    """[ORCH-ARC-01] Realigns drifted 1-line path headers, strips VERSION ID lines, and optionally syncs repo_tree."""
    base = Path(root_dir).resolve() if root_dir is not None else DEFAULT_ROOT_DIR
    if not base.is_dir():
        raise FileNotFoundError(f"[ORCH-ARC-01] Root directory does not exist: '{base.as_posix()}'.")
    updated = 0
    for cur_root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        for fname in sorted(files):
            fpath = Path(cur_root) / fname
            if fpath.suffix not in TARGET_EXTS and fname not in TARGET_ROOT_FILES: continue
            if fpath.suffix == ".txt" and fname not in _ALLOWED_TXT_NAMES: continue
            rel_path = fpath.relative_to(base).as_posix()
            try: raw_text = fpath.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError): continue
            if fname == "__init__.py" and not raw_text.strip():
                fpath.write_text(f"# {rel_path}\n", encoding="utf-8")
                updated += 1
                continue
            lines: List[str] = raw_text.splitlines()
            if not lines: continue
            target_idx = 1 if (lines[0].startswith("#!") and len(lines) > 1) else 0
            new_line, old_path = _sync_line(lines[target_idx], rel_path)
            has_obsolete = len(lines) > target_idx + 1 and bool(VERSION_LINE_RE.match(lines[target_idx + 1].strip()))
            if old_path is not None or has_obsolete:
                lines[target_idx] = new_line
                while len(lines) > target_idx + 1 and VERSION_LINE_RE.match(lines[target_idx + 1].strip()):
                    del lines[target_idx + 1]
                fpath.write_text("\n".join(lines) + ("\n" if raw_text.endswith("\n") else ""), encoding="utf-8")
                updated += 1
    if sync_tree: _run_sync_repo_tree(base)
    return updated


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-ARC-01] CLI entry point supporting --no-tree and --root-dir."""
    parser = argparse.ArgumentParser(
        description="[ORCH-ARC-01] Synchronize 1-line relative-path headers and optionally tmp/repo_tree.txt."
    )
    parser.add_argument("--no-tree", action="store_true", help="Skip tmp/repo_tree.txt regeneration.")
    parser.add_argument("--root-dir", type=str, default=None, help="Target orchestrator root directory.")
    args = parser.parse_args(argv)
    target_root = Path(args.root_dir).resolve() if args.root_dir else DEFAULT_ROOT_DIR
    updated = sync_all_headers(root_dir=target_root, sync_tree=not args.no_tree)
    print(f"[ORCH-ARC-01] Header sync complete: {updated} file(s) updated.")
    return 0


__all__ = [
    "DEFAULT_ROOT_DIR", "EXCLUDED_DIRS", "TARGET_EXTS", "TARGET_ROOT_FILES",
    "LINE_COMMENT_RE", "HTML_COMMENT_RE", "VERSION_LINE_RE",
    "default_prefix", "validate_file_header", "sync_all_headers", "main",
]

if __name__ == "__main__": sys.exit(main())
