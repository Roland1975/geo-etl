# tools/export_codebase.py
"""[ORCH-ARC-01] Autonomous AST repo tree exporter and Fail-Fast fractal budget auditor for orchestrator."""

import argparse, ast, configparser, os, re, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
import yaml

DEFAULT_ROOT_DIR: Path = Path(__file__).resolve().parent.parent
NEAR_THRESHOLD_PCT, MIXIN_MAX_DEFS = 85, 4
EXCLUDED_DIRS: FrozenSet[str] = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", ".venv", "data", "tmp", "override", "_archive", "logs",
})
EXCLUDED_EXTS: FrozenSet[str] = frozenset({
    ".pyc", ".pyo", ".parquet", ".log", ".png", ".jpg", ".jpeg", ".gif",
    ".pdf", ".zip", ".gz", ".db", ".sqlite", ".so", ".whl",
})
EXCLUDED_FILES: FrozenSet[str] = frozenset({".DS_Store", ".env", ".gitkeep"})
_EPHEMERAL_MISSION_RE = re.compile(r"^docs/missions/(?:0[5-9]\d|[1-9]\d\d)_")
_TAG_RE = re.compile(r"\[(?:ORCH|GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+\]")
_FRACTAL_INI_KEYS: Tuple[Tuple[str, str], ...] = (
    ("CONFTEST", "max_lines_conftest"), ("YAML_SPEC", "max_lines_yaml_spec"),
    ("INI", "max_lines_ini"), ("TEST", "max_lines_test"),
    ("TOOL", "max_lines_tools"), ("PROD", "max_lines_prod"), ("PYTHON", "max_lines_python"),
)


def _atomic_write_text(path: Path, content: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.tmp.{os.getpid()}"
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, target)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"[ORCH-ARC-01] Failed atomic write '{target.as_posix()}': {exc}") from exc


def load_fractal_ceilings(root_dir: Path) -> Dict[str, int]:
    """[ORCH-ARC-01] Loads strict positive fractal line ceilings from config/ini/orchestrator.ini."""
    ini_path = Path(root_dir).resolve() / "config/ini/orchestrator.ini"
    if not ini_path.is_file():
        raise FileNotFoundError(f"[ORCH-ARC-01] Missing orchestrator.ini: '{ini_path.as_posix()}'.")
    parser = configparser.ConfigParser(inline_comment_prefixes=())
    parser.read(ini_path, encoding="utf-8")
    if "fractal_limits" not in parser:
        raise ValueError(f"[ORCH-ARC-01] Missing [fractal_limits] section in '{ini_path.as_posix()}'.")
    sec, ceilings = parser["fractal_limits"], {}
    for cat, ini_key in _FRACTAL_INI_KEYS:
        if ini_key not in sec:
            raise ValueError(f"[ORCH-ARC-01] Missing fractal_limits.{ini_key} in '{ini_path.as_posix()}'.")
        try: val = int(sec[ini_key].strip())
        except ValueError as exc:
            raise ValueError(f"[ORCH-ARC-01] Invalid integer for fractal_limits.{ini_key}: '{sec[ini_key]}'.") from exc
        if val <= 0:
            raise ValueError(f"[ORCH-ARC-01] Non-positive fractal_limits.{ini_key}: {val} (expected > 0).")
        ceilings[cat] = val
    return ceilings


def classify_fractal_category(rel_path: str) -> Optional[str]:
    """[ORCH-ARC-01] Classifies a relative repository path into its fractal ceiling category."""
    norm = rel_path.replace("\\", "/").lstrip("/")
    if norm == "tests/conftest.py": return "CONFTEST"
    if norm.startswith("docs/ssot/") and "/yaml/specs/" in norm and norm.endswith(".yaml"): return "YAML_SPEC"
    if norm.startswith("config/ini/") and norm.endswith(".ini"): return "INI"
    if not norm.endswith(".py"): return None
    if norm.startswith("tests/"): return "TEST"
    if norm.startswith("tools/"): return "TOOL"
    return "PROD" if (norm == "main.py" or norm.startswith("config/")) else "PYTHON"


def compute_ast_def_budget(path: Path, rel_path: str) -> Tuple[int, Optional[int], str]:
    """[ORCH-ARC-01] Computes AST def count and optional mixin cap (1..4 def on tools/mixins/)."""
    norm = rel_path.replace("\\", "/").lstrip("/")
    if not norm.endswith(".py") or not path.is_file(): return 0, None, "-/-"
    try: tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=norm)
    except SyntaxError: return 0, None, "?/-"
    n_def = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
    if norm.startswith("tools/mixins/") and not norm.endswith("__init__.py"):
        return n_def, MIXIN_MAX_DEFS, f"{n_def}/{MIXIN_MAX_DEFS}"
    return n_def, None, f"{n_def}/-"


def get_physical_files(root_dir: Path) -> List[str]:
    """[ORCH-ARC-01] Lists sorted relative workspace files excluding caches, binaries, and ephemeral missions."""
    base = Path(root_dir).resolve()
    if not base.is_dir():
        raise FileNotFoundError(f"[ORCH-ARC-01] Root directory does not exist: '{base.as_posix()}'.")
    collected: List[str] = []
    for cur_root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        rel_dir = "" if Path(cur_root) == base else Path(cur_root).relative_to(base).as_posix()
        for fname in sorted(files):
            if fname in EXCLUDED_FILES or any(fname.endswith(ext) for ext in EXCLUDED_EXTS): continue
            rel = f"{rel_dir}/{fname}" if rel_dir else fname
            if not _EPHEMERAL_MISSION_RE.match(rel): collected.append(rel)
    return sorted(collected)


def _format_python_signatures(raw_txt: str, rel_path: str) -> List[str]:
    try: tree = ast.parse(raw_txt, filename=rel_path)
    except SyntaxError: return []
    def _argc(fn: Any) -> str:
        c = sum(1 for a in (fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs) if a.arg not in ("self", "cls"))
        return str(c) if c else ""
    out: List[str] = []
    for n in tree.body:
        if isinstance(n, ast.ClassDef):
            bases = f"({','.join(ast.unparse(b) for b in n.bases)})" if n.bases else ""
            ms = [f"{'async ' if isinstance(m, ast.AsyncFunctionDef) else ''}{m.name}({_argc(m)})" for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            out.append(f"  class {n.name}{bases}: {';'.join(ms)}" if ms else f"  class {n.name}{bases}")
    fns = [f"{'async def' if isinstance(f, ast.AsyncFunctionDef) else 'def'} {f.name}({_argc(f)})" for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if fns: out.append("  " + ";".join(fns))
    return out


def _format_structured_suffix(rel_path: str, raw_txt: str, lines: List[str]) -> str:
    if rel_path.endswith(".ini"):
        secs = re.findall(r"^\s*\[([^\]]+)\]", raw_txt, flags=re.MULTILINE)
        keys = re.findall(r"^\s*([a-zA-Z0-9_]+)\s*=", raw_txt, flags=re.MULTILINE)
        return f" sections=[{','.join(secs)}] keys=[{','.join(keys[:6])}{f',+{len(keys) - 6}' if len(keys) > 6 else ''}]"
    if rel_path.endswith((".yaml", ".yml")):
        try: doc = yaml.safe_load(raw_txt)
        except yaml.YAMLError: doc = None
        if isinstance(doc, dict): return f" keys=[{','.join(str(k) for k in doc.keys())}]"
    if rel_path == "Makefile" or rel_path.endswith(".mk"):
        tgts = list(dict.fromkeys(t for t in re.findall(r"^([a-zA-Z0-9_.-]+)\s*:(?!=)", raw_txt, flags=re.MULTILINE) if t != ".PHONY"))
        return f" targets=[{','.join(tgts)}]"
    if rel_path.endswith(".md"):
        clean = [h for ln in lines if re.match(r"^#\s+\S", ln) and (h := re.sub(r"^#+\s*", "", ln).strip()) != rel_path]
        return f" — {clean[0][:64]}" if clean else ""
    if rel_path.endswith(".txt"):
        p_vars = sorted(set(re.findall(r"\{([A-Z0-9_]+)\}", raw_txt)))
        return f" vars=[{','.join(p_vars)}]" if p_vars else ""
    return ""


def summarize_repo_file_ast(rel_path: str, ceilings: Dict[str, int], root_dir: Path) -> List[str]:
    """[ORCH-ARC-01] Summarizes one file with fractal budget quota, tags, and AST or structured metadata."""
    fpath = Path(root_dir).resolve() / rel_path
    raw_txt = fpath.read_text(encoding="utf-8", errors="replace") if fpath.is_file() else ""
    lines = raw_txt.splitlines()
    n_lines, cat = len(lines), classify_fractal_category(rel_path)
    max_l = ceilings[cat] if cat is not None else None
    _, _, def_label = compute_ast_def_budget(fpath, rel_path)
    sfx = "!OVER" if (max_l is not None and n_lines > max_l) else ("!NEAR" if (max_l is not None and n_lines * 100 >= max_l * NEAR_THRESHOLD_PCT) else "")
    head = f"{rel_path} [{n_lines}/{max_l}L{sfx} | def={def_label}]" if (max_l is not None and def_label != "-/-") else (f"{rel_path} [{n_lines}/{max_l}L{sfx}]" if max_l is not None else f"{rel_path} [{n_lines} / -]")
    tags = [] if rel_path.endswith(".md") else sorted(set(_TAG_RE.findall(raw_txt)))
    tags_s = f" tags=[{','.join(t.strip('[]') for t in tags)}]" if tags else ""
    return ([f"{head}{tags_s}"] + _format_python_signatures(raw_txt, rel_path)) if rel_path.endswith(".py") else [f"{head}{tags_s}{_format_structured_suffix(rel_path, raw_txt, lines)}"]


def sync_repo_tree(root_dir: Optional[Path] = None, out_path: Optional[Path] = None) -> Path:
    """[ORCH-ARC-01] Atomically writes AST-summarized repository inventory to tmp/repo_tree.txt."""
    base = Path(root_dir).resolve() if root_dir is not None else DEFAULT_ROOT_DIR
    ceilings, files = load_fractal_ceilings(base), get_physical_files(base)
    target = Path(out_path) if out_path is not None else (base / "tmp/repo_tree.txt")
    body: List[str] = [f"# [ORCH-ARC-01] orchestrator AST repo tree ({len(files)} files)"]
    for rel in files: body.extend(summarize_repo_file_ast(rel, ceilings, base))
    _atomic_write_text(target, "\n".join(body) + "\n")
    return target


def audit_fractal_budgets(root_dir: Optional[Path] = None) -> Dict[str, Any]:
    """[ORCH-ARC-01] Audits all classified workspace files against orchestrator.ini ceilings and mixin def caps."""
    base = Path(root_dir).resolve() if root_dir is not None else DEFAULT_ROOT_DIR
    ceilings, entries, over, near = load_fractal_ceilings(base), [], [], []
    for rel in get_physical_files(base):
        if (cat := classify_fractal_category(rel)) is None: continue
        fpath = base / rel
        n_lines, max_l = len(fpath.read_text(encoding="utf-8", errors="replace").splitlines()), ceilings[cat]
        n_def, max_def, def_label = compute_ast_def_budget(fpath, rel)
        is_over = (n_lines > max_l) or (max_def is not None and (n_def == 0 or n_def > max_def))
        is_near = (not is_over) and (n_lines * 100 >= max_l * NEAR_THRESHOLD_PCT)
        rec: Dict[str, Any] = {"path": rel, "category": cat, "lines": n_lines, "ceiling": max_l, "def_count": n_def, "def_ceiling": max_def, "def_budget": def_label, "status": "OVER" if is_over else ("NEAR" if is_near else "OK")}
        entries.append(rec)
        if is_over: over.append(rec)
        elif is_near: near.append(rec)
    return {"checked": len(entries), "over": over, "near": near, "entries": entries, "ceilings": ceilings}


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-ARC-01] CLI entry point supporting --tree-only, --budget, --out, and --root-dir."""
    parser = argparse.ArgumentParser(description="[ORCH-ARC-01] Orchestrator AST repo tree and fractal budget CLI.")
    parser.add_argument("--tree-only", action="store_true", help="Generate tmp/repo_tree.txt with AST summaries.")
    parser.add_argument("--budget", action="store_true", help="Audit fractal line and mixin def budgets (exit 1 on OVER).")
    parser.add_argument("--out", type=str, default=None, help="Optional output path for --tree-only.")
    parser.add_argument("--root-dir", type=str, default=None, help="Target orchestrator root directory.")
    args = parser.parse_args(argv)
    base = Path(args.root_dir).resolve() if args.root_dir else DEFAULT_ROOT_DIR
    if args.tree_only or not args.budget:
        written = sync_repo_tree(root_dir=base, out_path=Path(args.out) if args.out else None)
        print(f"[ORCH-ARC-01] Wrote repo tree to '{written.as_posix()}'.")
    if args.budget:
        res = audit_fractal_budgets(root_dir=base)
        print(f"[ORCH-ARC-01] Budget audit: {res['checked']} files checked, {len(res['over'])} OVER, {len(res['near'])} NEAR")
        for tag, bucket in (("OVER", res["over"]), ("NEAR", res["near"])):
            for item in bucket: print(f"  {tag}: {item['path']} [{item['lines']}/{item['ceiling']}L | def={item['def_budget']}]")
        return 1 if res["over"] else 0
    return 0


__all__ = [
    "DEFAULT_ROOT_DIR", "EXCLUDED_DIRS", "EXCLUDED_EXTS", "EXCLUDED_FILES", "NEAR_THRESHOLD_PCT",
    "MIXIN_MAX_DEFS", "load_fractal_ceilings", "classify_fractal_category", "compute_ast_def_budget",
    "get_physical_files", "summarize_repo_file_ast", "sync_repo_tree", "audit_fractal_budgets", "main",
]

if __name__ == "__main__": sys.exit(main())
