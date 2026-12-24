# tests/test_ORCH_ARC_01_isolation_and_fractal_limits.py
"""[ORCH-ARC-01] AST, fractal ceilings, governance, SSOT bijection, standalone import, and KV-cache guards."""

import ast, json, os, re, subprocess, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Set, Tuple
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
_ORCH_TAG_RE, _INLINE_INI_COMMENT_RE, _STATIC_VAR_RE = re.compile(r"\[(ORCH-[A-Z0-9-]+)\]"), re.compile(r"\s[;#]"), re.compile(r"\{[A-Za-z0-9_]+\}")
_BANNED_ETL_TOKENS: Tuple[str, ...] = ("make iso-activate", "make etl", "make infra", "make overture", "make exports", "valhalla-stop", "valhalla-restart")
_OM_SECTIONS: Tuple[str, ...] = ("## Contexte", "## Faits & Mesures", "## Rapports Sources", "## Objectif & Invariants", "## Pistes d'Exploration", "## Validation")
_PROMPT_PLACEHOLDERS: Dict[str, Tuple[str, ...]] = {
    "inv_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{DRAFT_CONTENT}"),
    "inv_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}", "{DRAFT_CONTENT}"),
    "inv_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{DRAFT_CONTENT}"),
    "run_read.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"),
    "run_plan.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}", "{AUTO_PLAN_BLOCK}"),
    "run_write.txt": ("{BUILD_ID}", "{OM_SLUG}", "{LOG_FILE}", "{PROMPT_FILE}", "{REPORT_FILE}"),
}


def _iter_py_files(packages: Tuple[str, ...]) -> List[Path]:
    return [p for pkg in packages if (ORCH_ROOT / pkg).is_dir() for p in sorted((ORCH_ROOT / pkg).rglob("*.py")) if "__pycache__" not in p.parts]


def _has_local_module(root: Path, dotted: str) -> bool:
    parts = [p for p in dotted.split(".") if p]
    return bool(parts) and (root.joinpath(*parts, "__init__.py").is_file() or root.joinpath(*parts[:-1], f"{parts[-1]}.py").is_file())


def _is_sys_path_expr(node: ast.AST) -> bool:
    return _is_sys_path_expr(node.value) if isinstance(node, ast.Subscript) else (
        isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id == "sys"
    )


def _collect_tagged_vars(scope: ast.AST) -> Set[str]:
    tagged: Set[str] = set()
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign) and _ORCH_TAG_RE.search(ast.unparse(node.value)):
            tagged.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name) and _ORCH_TAG_RE.search(ast.unparse(node.value)):
            tagged.add(node.target.id)
    return tagged


def test_headers_fractal_budgets_ini_hygiene_and_mixins() -> None:
    """[ORCH-ARC-01] Verifies 1-line headers, 0 OVER fractal budgets, INI inline comment hygiene, and mixin def caps."""
    for rel in get_physical_files(ORCH_ROOT):
        if rel.startswith("docs/prompts/") and rel.endswith(".txt"):
            continue
        p = ORCH_ROOT / rel
        if p.suffix in _HEADER_EXTS or p.name in _HEADER_NAMES or rel == "docs/ssot/prompt_initio.txt":
            validate_file_header(rel, p.read_text(encoding="utf-8"))
    budget = audit_fractal_budgets(ORCH_ROOT)
    assert budget["over"] == [], f"[ORCH-ARC-01] Fractal OVER violations: {budget['over']}"
    ini_files = sorted((ORCH_ROOT / "config/ini").glob("*.ini"))
    assert ini_files, "[ORCH-ARC-01] Expected at least one INI file under config/ini/."
    for ini_path in ini_files:
        for line_no, ln in enumerate(ini_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = ln.strip()
            if stripped and not stripped.startswith((";", "#")):
                assert not _INLINE_INI_COMMENT_RE.search(ln), f"[ORCH-ARC-01] Inline INI comment at {ini_path.name}:{line_no}"
    mixins_dir = ORCH_ROOT / "tools/mixins"
    if mixins_dir.is_dir():
        for py_file in sorted(mixins_dir.rglob("*.py")):
            if py_file.name == "__init__.py" or "__pycache__" in py_file.parts:
                continue
            rel = py_file.relative_to(ORCH_ROOT).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            total_defs = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
            assert 1 <= total_defs <= 4, f"[ORCH-ARC-01] Mixin '{rel}' def count {total_defs} outside 1..4."
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    m_cnt = sum(1 for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)))
                    assert 1 <= m_cnt <= 4, f"[ORCH-ARC-01] Mixin class '{rel}:{node.name}' methods {m_cnt} outside 1..4."


def test_ast_fail_fast_guards_in_config_and_tools() -> None:
    """[ORCH-ARC-01] Forbids config.get(), bare/untagged raise (config/tools), and bare except: (config/tools/tests)."""
    violations: List[str] = []
    for py_file in _iter_py_files(("config", "tools", "tests")):
        rel_p = py_file.relative_to(ORCH_ROOT)
        rel, is_prod = rel_p.as_posix(), rel_p.parts[0] in {"config", "tools"}
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        mod_tagged = _collect_tagged_vars(tree) if is_prod else set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                violations.append(f"{rel}:{node.lineno}: forbidden bare except")
            elif not is_prod:
                continue
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                recv = node.func.value
                if (isinstance(recv, ast.Name) and recv.id in {"config", "cfg"}) or (isinstance(recv, ast.Attribute) and recv.attr in {"config", "cfg"}):
                    violations.append(f"{rel}:{node.lineno}: forbidden permissive '{ast.unparse(node.func)}()'")
            elif isinstance(node, ast.Raise):
                if node.exc is None:
                    violations.append(f"{rel}:{node.lineno}: forbidden bare raise")
                else:
                    exc_src = ast.unparse(node.exc)
                    ref_names = {n.id for n in ast.walk(node.exc) if isinstance(n, ast.Name)}
                    if not _ORCH_TAG_RE.search(exc_src) and not (ref_names & mod_tagged):
                        violations.append(f"{rel}:{node.lineno}: untagged raise '{exc_src}'")
    assert violations == [], f"[ORCH-ARC-01] Fail-Fast AST violations: {violations}"


def test_ast_isolation_homonyms_relative_imports_and_sys_path() -> None:
    """[ORCH-ARC-01] Enforces Strangler Fig AST isolation, local homonyms, bounded relative imports, and zero sys.path mutation."""
    violations: List[str] = []
    for py_file in _iter_py_files(("config", "tools", "tests")):
        rel_path = py_file.relative_to(ORCH_ROOT)
        rel, rel_pkg_parts = rel_path.as_posix(), rel_path.parts[:-1]
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for al in node.names:
                    root_pkg = al.name.split(".", 1)[0]
                    if root_pkg in _BANNED_IMPORT_ROOTS:
                        violations.append(f"{rel}:{node.lineno}: banned import '{al.name}'")
                    elif root_pkg in _HOMONYM_ROOTS and not _has_local_module(ORCH_ROOT, al.name):
                        violations.append(f"{rel}:{node.lineno}: missing local homonym '{al.name}'")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    if node.level > len(rel_pkg_parts):
                        violations.append(f"{rel}:{node.lineno}: relative import level={node.level} escapes root")
                    continue
                if not node.module:
                    continue
                root_pkg = node.module.split(".", 1)[0]
                if root_pkg in _BANNED_IMPORT_ROOTS:
                    violations.append(f"{rel}:{node.lineno}: banned import from '{node.module}'")
                elif root_pkg in _HOMONYM_ROOTS and not _has_local_module(ORCH_ROOT, node.module):
                    violations.append(f"{rel}:{node.lineno}: missing local homonym '{node.module}'")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _SYS_PATH_MUTATORS and _is_sys_path_expr(node.func.value):
                violations.append(f"{rel}:{node.lineno}: forbidden sys.path.{node.func.attr}")
            elif isinstance(node, ast.Assign) and any(_is_sys_path_expr(t) for t in node.targets):
                violations.append(f"{rel}:{node.lineno}: forbidden sys.path assignment")
            elif isinstance(node, ast.AugAssign) and _is_sys_path_expr(node.target):
                violations.append(f"{rel}:{node.lineno}: forbidden sys.path augmented assignment")
    assert violations == [], f"[ORCH-ARC-01] AST isolation violations: {violations}"


def test_standalone_module_importability_without_cycles() -> None:
    """[ORCH-ARC-01] Verifies every config/ and tools/ module imports cleanly standalone with zero circular imports."""
    modules = [
        ".".join(p.relative_to(ORCH_ROOT).with_suffix("").parts[:-1] if p.name == "__init__.py" else p.relative_to(ORCH_ROOT).with_suffix("").parts)
        for p in _iter_py_files(("config", "tools"))
    ]
    assert len(modules) >= 40, f"[ORCH-ARC-01] Expected >=40 config/tools modules, found {len(modules)}"
    probe_code = (
        "import importlib, json, sys\n"
        "mods = json.loads(sys.argv[1])\n"
        "errs = []\n"
        "for m in mods:\n"
        "    for k in [k for k in list(sys.modules) if k in ('config', 'tools') or k.startswith(('config.', 'tools.'))]:\n"
        "        sys.modules.pop(k, None)\n"
        "    try:\n"
        "        importlib.import_module(m)\n"
        "    except Exception as exc:\n"
        "        errs.append(f'{m}: {type(exc).__name__}: {exc}')\n"
        "if errs:\n"
        "    print('\\n'.join(errs), file=sys.stderr)\n"
        "    sys.exit(1)\n"
    )
    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run([sys.executable, "-c", probe_code, json.dumps(modules)], cwd=str(ORCH_ROOT), env=clean_env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"[ORCH-ARC-01] Standalone import cycle/error detected:\n{proc.stderr}"


def test_governance_ceilings_and_ssot_orch_bijection() -> None:
    """[ORCH-ARC-01] Validates AGENTS.md/meta_prompt.yaml ceilings, 4 SSOT YAML specs, and ORCH-* tag/test bijection."""
    agents_raw = (ORCH_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(agents_raw.encode("utf-8")) <= 8_000
    for kw in ("Strangler Fig", "repo_tree.txt", "orchestrator/", "AWS_*", "Single-Writer", "ORCH-ARC-01"):
        assert kw in agents_raw, f"[ORCH-ARC-01] Missing '{kw}' in AGENTS.md"
    mp_raw = (ORCH_ROOT / "meta_prompt.yaml").read_text(encoding="utf-8")
    assert len(mp_raw.splitlines()) <= 135 and len(mp_raw.encode("utf-8")) <= 14_000
    mp_doc: Any = yaml.safe_load(mp_raw)
    assert isinstance(mp_doc, dict) and {"document", "ai_directives", "ast_symbol_tree_guide", "cli_investigation_routing", "ssot_governance", "paths", "agent_harness_contract"}.issubset(mp_doc.keys())
    specs_dir = ORCH_ROOT / "docs/ssot/yaml/specs"
    expected_counts: Dict[str, int] = {"ORCH-ARC-01": 3, "ORCH-AGY-01": 2, "ORCH-BATCH-01": 7}
    known_spec_ids: Set[str] = set(); active_spec_ids: Set[str] = set(); active_bindings: Set[str] = set()
    for fname in ("00_document.yaml", "ORCH_ARC_01.yaml", "ORCH_BATCH_01.yaml", "ORCH_AGY_01.yaml"):
        sp = specs_dir / fname
        assert sp.is_file(), f"[ORCH-ARC-01] Missing SSOT spec '{fname}'"
        raw = sp.read_text(encoding="utf-8")
        assert len(raw.splitlines()) <= 45 and len(raw.encode("utf-8")) <= 24_576
        parsed: Any = yaml.safe_load(raw)
        assert isinstance(parsed, dict)
        if fname == "00_document.yaml":
            assert isinstance(parsed.get("document"), dict) and {"title", "scope", "description"} <= set(parsed["document"].keys())
            continue
        entries = parsed.get("specifications")
        assert isinstance(entries, list) and len(entries) == 1
        spec: Dict[str, Any] = entries[0]
        sid, status, binding = str(spec["id"]), str(spec["status"]), spec["test_binding"]
        known_spec_ids.add(sid)
        assert sid in expected_counts and status == "active", f"[ORCH-ARC-01] Spec '{sid}' must be active"
        assert isinstance(binding, list) and len(binding) == expected_counts[sid]
        expected_prefix, spec_tests = f"test_{sid.replace('-', '_')}_", [str(b) for b in binding]
        assert len(spec_tests) == len(set(spec_tests)) and all(t.startswith(expected_prefix) and t.endswith(".py") for t in spec_tests)
        assert active_bindings.isdisjoint(spec_tests), f"[ORCH-ARC-01] Overlapping test_binding in '{sid}'"
        active_spec_ids.add(sid); active_bindings.update(spec_tests)
    actual_tests = {p.name for p in (ORCH_ROOT / "tests").glob("test_*.py")}
    assert len(actual_tests) == 12 and active_bindings == actual_tests
    found_tags: Set[str] = {tag for rel in get_physical_files(ORCH_ROOT) for tag in _ORCH_TAG_RE.findall((ORCH_ROOT / rel).read_text(encoding="utf-8", errors="replace"))}
    assert found_tags <= known_spec_ids, f"[ORCH-ARC-01] Orphan tags found: {sorted(found_tags - known_spec_ids)}"
    assert active_spec_ids <= found_tags, f"[ORCH-ARC-01] Unreferenced active specs: {sorted(active_spec_ids - found_tags)}"


def test_prompt_initio_and_prompts_integrity_and_kv_cache() -> None:
    """[ORCH-ARC-01] Verifies prompt_initio markers, 3 OM templates, and 6 KV-cache (>85%) inv/run prompts."""
    pi_raw = (ORCH_ROOT / "docs/ssot/prompt_initio.txt").read_text(encoding="utf-8")
    assert len(pi_raw.encode("utf-8")) < 2_500 and pi_raw.splitlines()[0] == "# docs/ssot/prompt_initio.txt"
    start_m, end_m = ">>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]", "<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]"
    assert start_m in pi_raw and end_m in pi_raw and pi_raw.index(start_m) < pi_raw.index(end_m)
    prompts_dir = ORCH_ROOT / "docs/prompts"
    for fname, mode, mut in (("om_read.txt", "READ_ONLY", "FORBIDDEN"), ("om_plan.txt", "READ_ONLY_PLAN", "FORBIDDEN"), ("om_write.txt", "WRITE_COMMIT", "ALLOWED")):
        raw = (prompts_dir / fname).read_text(encoding="utf-8")
        assert len(raw.encode("utf-8")) < 2_500
        assert raw.splitlines()[:4] == [
            "# docs/missions/<id>_<slug>.md", f"# Mission <id> [{mode}] — <Titre>",
            f"<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->", f"<!-- OM_TEMPLATE: {fname[:-4]} -->",
        ]
        assert (positions := [raw.index(sec) for sec in _OM_SECTIONS]) == sorted(positions)
    for fname, req_vars in _PROMPT_PLACEHOLDERS.items():
        txt = (prompts_dir / fname).read_text(encoding="utf-8")
        assert len(txt.encode("utf-8")) < 2_500 and txt.startswith("[TÉLÉMÉTRIE DÉBUT]")
        for tok in ("START_TS", "END_TS", "[TÉLÉMÉTRIE FIN]", "Single-Writer", "tmp/repo_tree.txt", "orchestrator"):
            assert tok in txt, f"[ORCH-ARC-01] Missing token '{tok}' in {fname}"
        for banned in _BANNED_ETL_TOKENS:
            assert banned not in txt.lower(), f"[ORCH-ARC-01] Banned ETL token '{banned}' in {fname}"
        assert "\n- BUILD=" in txt, f"[ORCH-ARC-01] Missing '\\n- BUILD=' boundary in {fname}"
        static_prefix, dynamic_suffix = txt.split("\n- BUILD=", 1)
        assert _STATIC_VAR_RE.findall(static_prefix) == [], f"[ORCH-ARC-01] Variable leaked into static prefix of {fname}"
        assert (len(static_prefix) / len(txt)) > 0.85, f"[ORCH-ARC-01] Static prefix ratio <= 0.85 in {fname}"
        full_dynamic = "- BUILD=" + dynamic_suffix
        for var in req_vars:
            assert var in full_dynamic, f"[ORCH-ARC-01] Missing placeholder '{var}' in dynamic suffix of {fname}"
