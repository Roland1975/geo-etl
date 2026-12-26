# tests/test_ORCH_ARC_01_isolation_and_fractal_limits.py
"""[ORCH-ARC-01] AST, fractal ceilings, governance, SSOT bijection, standalone import, and KV-cache guards."""

import ast, functools, json, os, re, subprocess, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple
import yaml

from tools.base_tool import resolve_orchestrator_root
from tools.export_codebase import audit_fractal_budgets, get_physical_files
from tools.sync_headers import validate_file_header

ORCH_ROOT: Path = resolve_orchestrator_root()
_HEADER_EXTS: FrozenSet[str] = frozenset({".py", ".yaml", ".yml", ".ini", ".mk", ".sh"})
_HEADER_NAMES: FrozenSet[str] = frozenset({"Makefile", "AGENTS.md"})
_BANNED_IMPORT_ROOTS: FrozenSet[str] = frozenset({"executors", "geo_etl", "modules", "orchestrator", "boto3", "botocore", "awscli"})
_HOMONYM_ROOTS: FrozenSet[str] = frozenset({"core", "config", "tools", "main"})
_SYS_PATH_MUTATORS: FrozenSet[str] = frozenset({"insert", "append", "extend", "pop", "remove", "clear"})
_SUBPROC_BANNED: FrozenSet[str] = frozenset({"call", "check_call", "check_output"})
_ORCH_TAG_RE, _INLINE_INI_COMMENT_RE, _STATIC_VAR_RE = re.compile(r"\[(ORCH-[A-Z0-9-]+)\]"), re.compile(r"\s[;#]"), re.compile(r"\{[A-Za-z0-9_]+\}")
_FORBIDDEN_AWS_REF_RE = re.compile(r"(?i)(?:~/\.aws|\.aws/(?:credentials|config)|(?:accessKeys|credentials)[A-Za-z0-9_.-]*\.csv|\baws\s+(?:s3|s3api|sts|iam|ec2|configure|secretsmanager)\b)")
_AGENTS_DOUBLE_READ_RE = re.compile(r"(?i)\b(?:lis|lire|relis|relire|read)\b[^\n]*AGENTS\.md")
_BANNED_ETL_TOKENS: Tuple[str, ...] = ("make iso-activate", "make etl", "make infra", "make overture", "make exports", "valhalla-stop", "valhalla-restart")
_OM_SECTIONS: Tuple[str, ...] = ("## Contexte", "## Faits & Mesures", "## Rapports Sources", "## Objectif & Invariants", "## Pistes d'Exploration", "## Validation")
_PROMPT_PLACEHOLDERS: Dict[str, Tuple[str, ...]] = {"inv_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{DRAFT_CONTENT}"), "inv_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{DRAFT_CONTENT}"), "inv_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}", "{DRAFT_CONTENT}"), "run_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"), "run_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}"), "run_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}")}


def _iter_py_files(packages: Tuple[str, ...]) -> List[Path]: return [p for pkg in packages if (ORCH_ROOT / pkg).is_dir() for p in sorted((ORCH_ROOT / pkg).rglob("*.py")) if "__pycache__" not in p.parts]
def _has_local_module(root: Path, dotted: str) -> bool: parts = [p for p in dotted.split(".") if p]; return bool(parts) and (root.joinpath(*parts, "__init__.py").is_file() or root.joinpath(*parts[:-1], f"{parts[-1]}.py").is_file())
def _is_sys_path_expr(node: ast.AST, sys_aliases: Set[str]) -> bool: return _is_sys_path_expr(node.value, sys_aliases) if isinstance(node, ast.Subscript) else (isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id in sys_aliases)
def _is_os_banned(name: str) -> bool: return name in {"system", "popen"} or name.startswith(("exec", "spawn"))

def _collect_tagged_vars(scope: ast.AST) -> Set[str]:
    tagged: Set[str] = set()
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign) and _ORCH_TAG_RE.search(ast.unparse(node.value)): tagged.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name) and _ORCH_TAG_RE.search(ast.unparse(node.value)): tagged.add(node.target.id)
    return tagged

def test_headers_fractal_budgets_ini_hygiene_and_mixins() -> None:
    """[ORCH-ARC-01] Verifies 1-line headers, 0 OVER fractal budgets, INI inline comment hygiene, and mixin def caps."""
    for rel in get_physical_files(ORCH_ROOT):
        p = ORCH_ROOT / rel
        if not (rel.startswith("docs/prompts/") and rel.endswith(".txt")) and (p.suffix in _HEADER_EXTS or p.name in _HEADER_NAMES or rel == "docs/ssot/prompt_initio.txt"): validate_file_header(rel, p.read_text(encoding="utf-8"))
    assert (budget := audit_fractal_budgets(ORCH_ROOT))["over"] == [], f"[ORCH-ARC-01] Fractal OVER violations: {budget['over']}"
    assert (ini_files := sorted((ORCH_ROOT / "config/ini").glob("*.ini"))), "[ORCH-ARC-01] Expected at least one INI file under config/ini/."
    for ini_path in ini_files:
        for line_no, ln in enumerate(ini_path.read_text(encoding="utf-8").splitlines(), start=1):
            if (stripped := ln.strip()) and not stripped.startswith((";", "#")): assert not _INLINE_INI_COMMENT_RE.search(ln), f"[ORCH-ARC-01] Inline INI comment at {ini_path.name}:{line_no}"
    mixins_dir = ORCH_ROOT / "tools/mixins"
    for py_file in (sorted(mixins_dir.rglob("*.py")) if mixins_dir.is_dir() else []):
        if py_file.name == "__init__.py" or "__pycache__" in py_file.parts: continue
        rel = py_file.relative_to(ORCH_ROOT).as_posix(); tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        total_defs = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
        assert 1 <= total_defs <= 4, f"[ORCH-ARC-01] Mixin '{rel}' def count {total_defs} outside 1..4."
        for node in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            m_cnt = sum(1 for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)))
            assert 1 <= m_cnt <= 4, f"[ORCH-ARC-01] Mixin class '{rel}:{node.name}' methods {m_cnt} outside 1..4."

def test_ast_fail_fast_guards_in_config_and_tools() -> None:
    """[ORCH-ARC-01] Forbids config.get(), bare/untagged raise (config/tools), and bare except: (config/tools/tests)."""
    violations: List[str] = []
    for py_file in _iter_py_files(("config", "tools", "tests")):
        rel_p = py_file.relative_to(ORCH_ROOT); rel, is_prod = rel_p.as_posix(), rel_p.parts[0] in {"config", "tools"}
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel); mod_tagged = _collect_tagged_vars(tree) if is_prod else set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None: violations.append(f"{rel}:{node.lineno}: forbidden bare except")
            elif not is_prod: continue
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                recv = node.func.value
                if (isinstance(recv, ast.Name) and recv.id in {"config", "cfg"}) or (isinstance(recv, ast.Attribute) and recv.attr in {"config", "cfg"}): violations.append(f"{rel}:{node.lineno}: forbidden permissive '{ast.unparse(node.func)}()'")
            elif isinstance(node, ast.Raise):
                if node.exc is None: violations.append(f"{rel}:{node.lineno}: forbidden bare raise")
                else:
                    exc_src, ref_names = ast.unparse(node.exc), {n.id for n in ast.walk(node.exc) if isinstance(n, ast.Name)}
                    if not _ORCH_TAG_RE.search(exc_src) and not (ref_names & mod_tagged): violations.append(f"{rel}:{node.lineno}: untagged raise '{exc_src}'")
    assert violations == [], f"[ORCH-ARC-01] Fail-Fast AST violations: {violations}"

@functools.lru_cache(maxsize=64)
def _pkg_exports(root: Path, module: str) -> Optional[FrozenSet[str]]:
    if not (init_p := root.joinpath(*module.split("."), "__init__.py")).is_file(): return None
    exports: Set[str] = set()
    for n in ast.parse(init_p.read_text(encoding="utf-8"), filename=init_p.as_posix()).body:
        if isinstance(n, ast.Import): exports.update(a.asname or a.name.split(".", 1)[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom): exports.update(a.asname or a.name for a in n.names if a.name != "*")
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): exports.add(n.name)
        elif isinstance(n, ast.Assign): exports.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name): exports.add(n.target.id)
    return frozenset(exports)

def _audit_ast_isolation(src: str, rel: str, root: Path, *, is_prod: bool = False) -> List[str]:
    violations, rel_pkg_parts, tree = ([] if not (is_prod and (m := _FORBIDDEN_AWS_REF_RE.search(src))) else [f"{rel}: forbidden AWS ref '{m.group(0)}'"]), Path(rel).parts[:-1], ast.parse(src, filename=rel)
    sys_al, site_al, addsitedir_al, ilib_al, imp_fn_al, sp_al, sp_run_al, sp_ban_al, os_al, os_ban_al = {"sys"}, {"site"}, {"addsitedir"}, {"importlib"}, {"__import__", "import_module"}, {"subprocess"}, set(), set(), {"os"}, set()
    mod_al: Dict[str, Set[str]] = {"sys": sys_al, "site": site_al, "importlib": ilib_al, "subprocess": sp_al, "os": os_al}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for al in n.names:
                if al.name in mod_al: mod_al[al.name].add(al.asname or al.name)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            for al in n.names:
                tgt = al.asname or al.name
                if n.module == "site" and al.name == "addsitedir": addsitedir_al.add(tgt)
                elif (n.module == "importlib" and al.name == "import_module") or (n.module == "builtins" and al.name == "__import__"): imp_fn_al.add(tgt)
                elif n.module == "subprocess" and al.name in {"run", "Popen"}: sp_run_al.add(tgt)
                elif n.module == "subprocess" and al.name in _SUBPROC_BANNED: sp_ban_al.add(tgt)
                elif n.module == "os" and _is_os_banned(al.name): os_ban_al.add(tgt)
    git_vars = {n.target.id for n in ast.walk(tree) if is_prod and isinstance(n, ast.For) and isinstance(n.target, ast.Name) and isinstance(n.iter, (ast.List, ast.Tuple)) and n.iter.elts and all(isinstance(e, (ast.List, ast.Tuple)) and e.elts and isinstance(e.elts[0], ast.Constant) and e.elts[0].value == "git" for e in n.iter.elts)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                rp = al.name.split(".", 1)[0]
                if rp in _BANNED_IMPORT_ROOTS: violations.append(f"{rel}:{node.lineno}: banned import '{al.name}'")
                elif rp in _HOMONYM_ROOTS and not _has_local_module(root, al.name): violations.append(f"{rel}:{node.lineno}: missing local homonym '{al.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                if node.level > len(rel_pkg_parts): violations.append(f"{rel}:{node.lineno}: relative import level={node.level} escapes root")
                continue
            if not node.module: continue
            names = {al.name for al in node.names}
            if node.module == "sys" and ({"path", "*"} & names): violations.append(f"{rel}:{node.lineno}: forbidden sys.path import")
            if node.module == "site" and ({"addsitedir", "*"} & names): violations.append(f"{rel}:{node.lineno}: forbidden site.addsitedir import")
            if is_prod and node.module == "subprocess" and (({"*"} | _SUBPROC_BANNED) & names): violations.append(f"{rel}:{node.lineno}: forbidden subprocess import")
            if is_prod and node.module == "os" and ("*" in names or any(_is_os_banned(x) for x in names)): violations.append(f"{rel}:{node.lineno}: forbidden os import")
            rp = node.module.split(".", 1)[0]
            if rp in _BANNED_IMPORT_ROOTS: violations.append(f"{rel}:{node.lineno}: banned import from '{node.module}'")
            elif rp in _HOMONYM_ROOTS:
                if not _has_local_module(root, node.module): violations.append(f"{rel}:{node.lineno}: missing local homonym '{node.module}'")
                elif (exps := _pkg_exports(root, node.module)) is not None:
                    for al in node.names:
                        if al.name != "*" and not _has_local_module(root, f"{node.module}.{al.name}") and al.name not in exps: violations.append(f"{rel}:{node.lineno}: missing local homonym '{node.module}.{al.name}'")
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute) and fn.attr in _SYS_PATH_MUTATORS and _is_sys_path_expr(fn.value, sys_al): violations.append(f"{rel}:{node.lineno}: forbidden sys.path.{fn.attr}")
            elif isinstance(fn, ast.Name) and fn.id in {"getattr", "setattr"} and len(node.args) >= 2 and isinstance(node.args[0], ast.Name) and node.args[0].id in sys_al and ((isinstance(node.args[1], ast.Constant) and node.args[1].value == "path") or (is_prod and not isinstance(node.args[1], ast.Constant))): violations.append(f"{rel}:{node.lineno}: forbidden {fn.id}(sys, ...) on sys.path")
            elif (isinstance(fn, ast.Name) and fn.id in addsitedir_al) or (isinstance(fn, ast.Attribute) and fn.attr == "addsitedir" and isinstance(fn.value, ast.Name) and fn.value.id in site_al): violations.append(f"{rel}:{node.lineno}: forbidden site.addsitedir call")
            elif (isinstance(fn, ast.Name) and fn.id in imp_fn_al) or (isinstance(fn, ast.Attribute) and fn.attr == "import_module" and isinstance(fn.value, ast.Name) and fn.value.id in ilib_al):
                arg0 = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "name"), None)
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str) and arg0.value:
                    dr = arg0.value.split(".", 1)[0]
                    if dr in _BANNED_IMPORT_ROOTS: violations.append(f"{rel}:{node.lineno}: banned dynamic import '{arg0.value}'")
                    elif dr in _HOMONYM_ROOTS and not _has_local_module(root, arg0.value): violations.append(f"{rel}:{node.lineno}: missing local homonym '{arg0.value}'")
                elif is_prod: violations.append(f"{rel}:{node.lineno}: non-constant dynamic import")
            elif is_prod and ((isinstance(fn, ast.Attribute) and fn.attr in _SUBPROC_BANNED and isinstance(fn.value, ast.Name) and fn.value.id in sp_al) or (isinstance(fn, ast.Name) and fn.id in sp_ban_al)): violations.append(f"{rel}:{node.lineno}: forbidden subprocess call")
            elif is_prod and ((isinstance(fn, ast.Attribute) and _is_os_banned(fn.attr) and isinstance(fn.value, ast.Name) and fn.value.id in os_al) or (isinstance(fn, ast.Name) and fn.id in os_ban_al)): violations.append(f"{rel}:{node.lineno}: forbidden os call")
            elif is_prod and ((isinstance(fn, ast.Attribute) and fn.attr in {"run", "Popen"} and isinstance(fn.value, ast.Name) and fn.value.id in sp_al) or (isinstance(fn, ast.Name) and fn.id in sp_run_al)):
                c_arg = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "args"), None)
                is_git = (isinstance(c_arg, (ast.List, ast.Tuple)) and bool(c_arg.elts) and isinstance(c_arg.elts[0], ast.Constant) and c_arg.elts[0].value == "git") or (isinstance(c_arg, ast.Name) and c_arg.id in git_vars)
                e_kw = next((kw.value for kw in node.keywords if kw.arg == "env"), None)
                if not is_git and (e_kw is None or (isinstance(e_kw, ast.Constant) and e_kw.value is None)): violations.append(f"{rel}:{node.lineno}: subprocess missing explicit env=")
        elif isinstance(node, ast.Assign) and any(_is_sys_path_expr(t, sys_al) for t in node.targets): violations.append(f"{rel}:{node.lineno}: forbidden sys.path assignment")
        elif isinstance(node, ast.AugAssign) and _is_sys_path_expr(node.target, sys_al): violations.append(f"{rel}:{node.lineno}: forbidden sys.path augmented assignment")
    return violations

def test_ast_isolation_homonyms_relative_imports_and_sys_path() -> None:
    """[ORCH-ARC-01] Enforces Strangler Fig AST isolation, aliases, dynamic/homonym/sys.path/site, AWS refs, and subprocess/os guards."""
    violations = [v for py_file in _iter_py_files(("config", "tools", "tests")) for rel_p in (py_file.relative_to(ORCH_ROOT),) for v in _audit_ast_isolation(py_file.read_text(encoding="utf-8"), rel_p.as_posix(), ORCH_ROOT, is_prod=rel_p.parts[0] in {"config", "tools"})]
    assert violations == [], f"[ORCH-ARC-01] AST isolation violations: {violations}"
    for snip, prod, tok in (
        ("import importlib as il\nil.import_module('boto3.session')", False, "banned dynamic import"), ("import_module('tools.missing_mod')", False, "missing local homonym"), ("__import__(name='modules.isfyou')", False, "banned dynamic import"), ("from importlib import import_module as im\nim(var)", True, "non-constant dynamic import"), ("__import__(mod)", True, "non-constant dynamic import"), ("from sys import path", False, "sys.path"), ("import sys as s\ns.path.insert(0, '/app')", False, "sys.path"), ("import sys as s\ns.path[0] = '/app'", False, "sys.path"), ("import sys\ngetattr(sys, 'path')", False, "sys.path"), ("import sys as s\ngetattr(s, 'path')", False, "sys.path"), ("import sys as s\nsetattr(s, 'path', [])", False, "sys.path"), ("import sys\ngetattr(sys, attr)", True, "sys.path"),
        ("from site import addsitedir\naddsitedir('/tmp')", False, "addsitedir"), ("import site as st\nst.addsitedir('/tmp')", False, "addsitedir"), ("def f():\n    from tools import publish_ssot", False, "tools.publish_ssot"), ("def f():\n    from tools import check_qa", False, "tools.check_qa"), ("P = '~/.aws/credentials'", True, "AWS ref"), ("CMD = 'aws s3 ls'", True, "AWS ref"), ("CMD = 'aws configure list'", True, "AWS ref"), ("CMD = 'aws secretsmanager list-secrets'", True, "AWS ref"), ("F = 'credentials_prod.csv'", True, "AWS ref"),
        ("import subprocess as sp\nsp.run(['bash', 'x.sh'])", True, "missing explicit env="), ("from subprocess import Popen as P\nP(['echo'])", True, "missing explicit env="), ("import subprocess\nsubprocess.Popen(['echo', 'hi'], env=None)", True, "missing explicit env="), ("import subprocess\nsubprocess.call(['id'])", True, "forbidden subprocess"), ("import subprocess as sp\nsp.check_call(['id'])", True, "forbidden subprocess"), ("import subprocess\nsubprocess.check_output(['id'])", True, "forbidden subprocess"), ("from subprocess import call\ncall(['id'])", True, "forbidden subprocess"), ("from subprocess import *", True, "forbidden subprocess"),
        ("import os\nos.system('ls')", True, "forbidden os"), ("import os as o\no.popen('ls')", True, "forbidden os"), ("import os\nos.execvp('sh', ['sh'])", True, "forbidden os"), ("import os\nos.spawnl(0, 'sh', 'sh')", True, "forbidden os"), ("from os import system as run_sh\nrun_sh('ls')", True, "forbidden os"), ("from os import *", True, "forbidden os"),
    ):
        assert any(tok in v for v in _audit_ast_isolation(snip, "tools/probe.py", ORCH_ROOT, is_prod=prod)), f"Expected '{tok}' for: {snip}"
    for ok_snip, prod in (("import subprocess\nfor g in (['git', 'status'],):\n    subprocess.run(g)\n", True), ("from subprocess import run as r\nr(['echo', 'ok'], env={})\n", True), ("import importlib\nimportlib.import_module(var)\n", False)):
        assert _audit_ast_isolation(ok_snip, "tools/ok.py", ORCH_ROOT, is_prod=prod) == []

def test_standalone_module_importability_without_cycles() -> None:
    """[ORCH-ARC-01] Verifies every config/ and tools/ module imports standalone without cycles and under python3 -P from /app."""
    modules = [".".join(p.relative_to(ORCH_ROOT).with_suffix("").parts[:-1] if p.name == "__init__.py" else p.relative_to(ORCH_ROOT).with_suffix("").parts) for p in _iter_py_files(("config", "tools"))]
    assert len(modules) >= 40, f"[ORCH-ARC-01] Expected >=40 config/tools modules, found {len(modules)}"
    probe_code = "import importlib, json, sys; errs = []\nfor m in json.loads(sys.argv[1]):\n    [sys.modules.pop(k, None) for k in list(sys.modules) if k in ('config', 'tools') or k.startswith(('config.', 'tools.'))]\n    try: importlib.import_module(m)\n    except Exception as exc: errs.append(f'{m}: {type(exc).__name__}: {exc}')\nif errs: print('\\n'.join(errs), file=sys.stderr); sys.exit(1)\n"
    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run([sys.executable, "-c", probe_code, json.dumps(modules)], cwd=str(ORCH_ROOT), env=clean_env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"[ORCH-ARC-01] Standalone import cycle/error detected:\n{proc.stderr}"
    p_code = "import importlib, json, sys; from pathlib import Path\nmods, orch, parent = json.loads(sys.argv[1]), Path(sys.argv[2]).resolve(), str(Path(sys.argv[3]).resolve())\nassert '' not in sys.path and parent not in sys.path, f'unsafe sys.path: {sys.path}'\nchecked = []\nfor m in mods:\n    [sys.modules.pop(k, None) for k in list(sys.modules) if k in ('config', 'tools') or k.startswith(('config.', 'tools.'))]\n    importlib.import_module(m); checked.append(m)\n    for k, mod in list(sys.modules.items()):\n        if (k in ('config', 'tools') or k.startswith(('config.', 'tools.'))) and (f := getattr(mod, '__file__', None)):\n            assert Path(f).resolve().is_relative_to(orch), f'homonym leak {k} -> {f}'\nassert len(checked) == len(mods)\n"
    proc_p = subprocess.run([sys.executable, "-P", "-c", p_code, json.dumps(modules), str(ORCH_ROOT.resolve()), str(ORCH_ROOT.parent.resolve())], cwd=str(ORCH_ROOT.parent), env={**clean_env, "PYTHONPATH": str(ORCH_ROOT.resolve())}, capture_output=True, text=True, check=False)
    assert proc_p.returncode == 0, f"[ORCH-ARC-01] python3 -P homonym probe failed:\n{proc_p.stderr}"

def test_governance_ceilings_and_ssot_orch_bijection() -> None:
    """[ORCH-ARC-01] Validates AGENTS.md/meta_prompt.yaml/contract ceilings, 4 SSOT YAML specs, and ORCH-* bijection."""
    agents_raw, mp_raw = (ORCH_ROOT / "AGENTS.md").read_text(encoding="utf-8"), (ORCH_ROOT / "meta_prompt.yaml").read_text(encoding="utf-8")
    assert len(agents_raw.encode("utf-8")) <= 5_500 and all(kw in agents_raw for kw in ("Strangler Fig", "repo_tree.txt", "orchestrator/", "AWS_*", "Single-Writer", "ORCH-ARC-01"))
    assert len(mp_raw.splitlines()) <= 135 and len(mp_raw.encode("utf-8")) <= 5_500 and len((ORCH_ROOT / "config/agent_harness_contract.yaml").read_bytes()) <= 10_500
    mp_doc: Any = yaml.safe_load(mp_raw)
    assert isinstance(mp_doc, dict) and {"document", "ai_directives", "ast_symbol_tree_guide", "cli_investigation_routing", "ssot_governance", "paths", "agent_harness_contract"}.issubset(mp_doc.keys())
    specs_dir, expected_counts = ORCH_ROOT / "docs/ssot/yaml/specs", {"ORCH-ARC-01": 3, "ORCH-AGY-01": 2, "ORCH-BATCH-01": 7}
    known_spec_ids: Set[str] = set(); active_spec_ids: Set[str] = set(); active_bindings: Set[str] = set()
    for fname in ("00_document.yaml", "ORCH_ARC_01.yaml", "ORCH_BATCH_01.yaml", "ORCH_AGY_01.yaml"):
        sp = specs_dir / fname; assert sp.is_file(), f"[ORCH-ARC-01] Missing SSOT spec '{fname}'"
        raw = sp.read_text(encoding="utf-8"); assert len(raw.splitlines()) <= 45 and len(raw.encode("utf-8")) <= 24_576
        parsed: Any = yaml.safe_load(raw); assert isinstance(parsed, dict)
        if fname == "00_document.yaml":
            assert isinstance(parsed.get("document"), dict) and {"title", "scope", "description"} <= set(parsed["document"].keys()); continue
        entries = parsed.get("specifications"); assert isinstance(entries, list) and len(entries) == 1
        spec: Dict[str, Any] = entries[0]; sid, status, binding = str(spec["id"]), str(spec["status"]), spec["test_binding"]; known_spec_ids.add(sid)
        assert sid in expected_counts and status == "active" and isinstance(binding, list) and len(binding) == expected_counts[sid]
        expected_prefix, spec_tests = f"test_{sid.replace('-', '_')}_", [str(b) for b in binding]
        assert len(spec_tests) == len(set(spec_tests)) and all(t.startswith(expected_prefix) and t.endswith(".py") for t in spec_tests) and active_bindings.isdisjoint(spec_tests)
        active_spec_ids.add(sid); active_bindings.update(spec_tests)
    actual_tests = {p.name for p in (ORCH_ROOT / "tests").glob("test_*.py")}
    assert len(actual_tests) == 12 and active_bindings == actual_tests
    found_tags: Set[str] = {tag for rel in get_physical_files(ORCH_ROOT) for tag in _ORCH_TAG_RE.findall((ORCH_ROOT / rel).read_text(encoding="utf-8", errors="replace"))}
    assert found_tags <= known_spec_ids and active_spec_ids <= found_tags

def test_prompt_initio_and_prompts_integrity_and_kv_cache() -> None:
    """[ORCH-ARC-01] Verifies prompt_initio markers, 3 OM templates, 6 KV-cache (>85%) inv/run prompts, and anti-double-read AGENTS.md guard."""
    pi_raw = (ORCH_ROOT / "docs/ssot/prompt_initio.txt").read_text(encoding="utf-8")
    start_m, end_m = ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]", "<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]"
    assert len(pi_raw.encode("utf-8")) < 2_500 and pi_raw.splitlines()[0] == "# docs/ssot/prompt_initio.txt" and start_m in pi_raw and end_m in pi_raw and pi_raw.index(start_m) < pi_raw.index(end_m)
    prompts_dir = ORCH_ROOT / "docs/prompts"
    for fname, mode, mut in (("om_read.txt", "READ_ONLY", "FORBIDDEN"), ("om_plan.txt", "READ_ONLY_PLAN", "FORBIDDEN"), ("om_write.txt", "WRITE_COMMIT", "ALLOWED")):
        raw = (prompts_dir / fname).read_text(encoding="utf-8")
        assert len(raw.encode("utf-8")) < 2_500 and raw.splitlines()[:4] == ["# docs/missions/<id>_<slug>.md", f"# Mission <id> [{mode}] — <Titre>", f"<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->", f"<!-- OM_TEMPLATE: {fname[:-4]} -->"]
        assert (positions := [raw.index(sec) for sec in _OM_SECTIONS]) == sorted(positions)
    for fname, req_vars in _PROMPT_PLACEHOLDERS.items():
        txt = (prompts_dir / fname).read_text(encoding="utf-8")
        assert len(txt.encode("utf-8")) < 2_500 and txt.startswith("[TÉLÉMÉTRIE DÉBUT]") and "\n- BUILD=" in txt
        assert all(tok in txt for tok in ("START_TS", "END_TS", "[TÉLÉMÉTRIE FIN]", "Single-Writer", "tmp/repo_tree.txt", "orchestrator"))
        assert all(banned not in txt.lower() for banned in _BANNED_ETL_TOKENS)
        assert _AGENTS_DOUBLE_READ_RE.search(txt) is None, f"[ORCH-ARC-01] Redundant AGENTS.md read directive in '{fname}'"
        static_prefix, dynamic_suffix = txt.split("\n- BUILD=", 1)
        assert _STATIC_VAR_RE.findall(static_prefix) == [] and (len(static_prefix) / len(txt)) > 0.85 and all(var in ("- BUILD=" + dynamic_suffix) for var in req_vars)
    assert "Respecte `AGENTS.md`" in (prompts_dir / "run_write.txt").read_text(encoding="utf-8"), "[ORCH-ARC-01] Missing normative AGENTS.md reminder in run_write.txt"
    for bad_line in ("O(1) : lis `AGENTS.md`, `meta_prompt.yaml`", "Relis `AGENTS.md` si besoin", "Please read AGENTS.md first"):
        assert _AGENTS_DOUBLE_READ_RE.search(bad_line) is not None, f"[ORCH-ARC-01] Anti-double-read probe missed: {bad_line}"
    for ok_line in ("1. Respecte `AGENTS.md` et `meta_prompt.yaml` : bilinguisme.", "AGENTS.md is auto-injected by AGY CLI."):
        assert _AGENTS_DOUBLE_READ_RE.search(ok_line) is None, f"[ORCH-ARC-01] Anti-double-read false positive on: {ok_line}"
