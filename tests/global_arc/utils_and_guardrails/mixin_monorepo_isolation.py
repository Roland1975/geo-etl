# tests/global_arc/utils_and_guardrails/mixin_monorepo_isolation.py
"""[GLOBAL-ARC-31] Shared AST isolation scanner and root-tool non-descent assertions for monorepo perimeters."""

import ast, configparser, re
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple
from unittest.mock import patch
import yaml

from tests.base_test import BaseGeoETLTest
from tools.audit_dead_refs import AuditDeadRefsTool
from tools.audit_workspace import AuditWorkspaceTool
from tools.check_qa import CheckQaTool
from tools.export_codebase import ExportCodebaseTool, sync_repo_tree
from tools.mixins.audit_fractal import WorkspaceScannerMixin
from tools.mixins.audit_workspace import LineHeaderAuditorMixin, StrayScannerMixin
from tools.mixins.impact_graph import PythonAstImpactMixin
from tools.sync_headers import sync_all_headers

GEO_ETL_SCAN_ROOTS: Tuple[str, ...] = ("main.py", "config", "core", "executors", "tools", "tests")
ISOLATED_SKIP_DIRS: FrozenSet[str] = frozenset({"__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache"})
HOMONYM_ROOTS: FrozenSet[str] = frozenset({"core", "config", "tools", "main"})
SYS_PATH_MUTATORS: FrozenSet[str] = frozenset({"insert", "append", "extend"})
FRACTAL_CEILINGS: Dict[str, int] = {"PROD": 350, "SQL": 120, "TEST": 300, "TOOL": 250, "INI": 140, "CONFTEST": 60, "YAML_SPEC": 45}


class MonorepoIsolationSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Shared bidirectional AST scanner, root-tool non-descent, and config guards."""

    @staticmethod
    def resolve_local_module(scope_dir: Path, dotted: str) -> Optional[Tuple[Path, bool]]:
        if not (parts := [p for p in dotted.split(".") if p]): return None
        pkg_init, mod_py = scope_dir.joinpath(*parts, "__init__.py"), scope_dir.joinpath(*parts[:-1], f"{parts[-1]}.py")
        return (pkg_init, True) if pkg_init.is_file() else ((mod_py, False) if mod_py.is_file() else None)

    @staticmethod
    def collect_exported_symbols(py_path: Path, cache: Dict[Path, Set[str]]) -> Set[str]:
        if py_path in cache: return cache[py_path]
        syms: Set[str] = set()
        try: tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=py_path.as_posix())
        except SyntaxError: cache[py_path] = syms; return syms
        def _visit(stmts: Sequence[ast.stmt]) -> None:
            for st in stmts:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): syms.add(st.name)
                elif isinstance(st, ast.Assign):
                    names = [n.id for t in st.targets for n in ast.walk(t) if isinstance(n, ast.Name)]; syms.update(names)
                    if "__all__" in names: syms.update(c.value for c in ast.walk(st.value) if isinstance(c, ast.Constant) and isinstance(c.value, str))
                elif isinstance(st, (ast.AnnAssign, ast.AugAssign)) and isinstance(st.target, ast.Name):
                    if isinstance(st, ast.AnnAssign): syms.add(st.target.id)
                    if st.target.id == "__all__" and st.value is not None: syms.update(c.value for c in ast.walk(st.value) if isinstance(c, ast.Constant) and isinstance(c.value, str))
                elif isinstance(st, ast.Import): syms.update(al.asname or al.name.split(".", 1)[0] for al in st.names)
                elif isinstance(st, ast.ImportFrom): syms.update(al.asname or al.name for al in st.names if al.name != "*")
                elif isinstance(st, (ast.If, ast.Try, ast.With, ast.AsyncWith)):
                    for blk in ((st.body, st.orelse) if isinstance(st, ast.If) else ((st.body, st.orelse, st.finalbody, *(h.body for h in st.handlers)) if isinstance(st, ast.Try) else (st.body,))): _visit(blk)
        _visit(tree.body); cache[py_path] = syms; return syms

    @staticmethod
    def parent_hops(expr: ast.AST) -> Optional[int]:
        hops, cur = 0, expr
        while isinstance(cur, ast.Attribute) and cur.attr == "parent": hops += 1; cur = cur.value
        if isinstance(cur, ast.Subscript) and isinstance(cur.value, ast.Attribute) and cur.value.attr == "parents":
            sl = cur.slice
            idx: Optional[int] = sl.value if (isinstance(sl, ast.Constant) and isinstance(sl.value, int) and not isinstance(sl.value, bool)) else (-sl.operand.value if (isinstance(sl, ast.UnaryOp) and isinstance(sl.op, ast.USub) and isinstance(sl.operand, ast.Constant) and isinstance(sl.operand.value, int)) else None)
            return None if idx is None else (-1 if idx < 0 else hops + idx + 1)
        return hops if hops > 0 else None

    @staticmethod
    def collect_import_aliases(tree: ast.AST) -> Dict[str, Set[str]]:
        al_map: Dict[str, Set[str]] = {"sys": {"sys"}, "site": {"site"}, "importlib": {"importlib"}, "builtins": {"builtins"}, "addsitedir": {"addsitedir"}, "imp_fn": {"import_module", "__import__"}, "getset": {"getattr", "setattr"}}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for al in n.names:
                    if al.name in ("sys", "site", "importlib", "builtins"): al_map[al.name].add(al.asname or al.name)
            elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                for al in n.names:
                    tgt = al.asname or al.name
                    if n.module == "site" and al.name == "addsitedir": al_map["addsitedir"].add(tgt)
                    elif (n.module == "importlib" and al.name == "import_module") or (n.module == "builtins" and al.name == "__import__"): al_map["imp_fn"].add(tgt)
                    elif n.module == "builtins" and al.name in ("getattr", "setattr"): al_map["getset"].add(tgt)
        return al_map

    @classmethod
    def _is_sys_path_expr(cls, node: ast.AST, sys_al: Optional[Set[str]] = None) -> bool:
        if isinstance(node, ast.Subscript): return cls._is_sys_path_expr(node.value, sys_al)
        return isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id in (sys_al or {"sys"})

    @staticmethod
    def extract_dynamic_import_target(call: ast.Call, aliases: Optional[Mapping[str, Set[str]]] = None) -> Optional[str]:
        fn = call.func
        imp_al, ilib_al, bi_al = (aliases["imp_fn"], aliases["importlib"], aliases["builtins"]) if aliases is not None else ({"import_module", "__import__"}, {"importlib"}, {"builtins"})
        if not ((isinstance(fn, ast.Name) and fn.id in imp_al) or (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and ((fn.value.id in ilib_al and fn.attr == "import_module") or (fn.value.id in bi_al and fn.attr == "__import__")))): return None
        arg = call.args[0] if call.args else next((kw.value for kw in call.keywords if kw.arg == "name"), None)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str): return arg.value
        if isinstance(arg, ast.JoinedStr):
            prefix = ""
            for v in arg.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str): prefix += v.value
                else: break
            return prefix or None
        return None

    @classmethod
    def check_common_path_bypasses(cls, node: ast.AST, rel_repo: str, aliases: Optional[Mapping[str, Set[str]]] = None) -> Optional[str]:
        sys_al, site_al, asd_al, bi_al, gs_al = (aliases["sys"], aliases["site"], aliases["addsitedir"], aliases["builtins"], aliases["getset"]) if aliases is not None else ({"sys"}, {"site"}, {"addsitedir"}, {"builtins"}, {"getattr", "setattr"})
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module == "sys" and any(al.name in ("path", "*") for al in node.names): return f"{rel_repo}:{node.lineno}: forbidden 'from sys import path' sys.path bypass"
            if node.module == "site" and any(al.name in ("addsitedir", "*") for al in node.names): return f"{rel_repo}:{node.lineno}: forbidden 'from site import addsitedir' bypass"
        elif isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Name) and fn.id in asd_al) or (isinstance(fn, ast.Attribute) and fn.attr == "addsitedir" and isinstance(fn.value, ast.Name) and fn.value.id in site_al): return f"{rel_repo}:{node.lineno}: forbidden site.addsitedir() bypass"
            fn_name = fn.id if (isinstance(fn, ast.Name) and fn.id in gs_al) else (fn.attr if (isinstance(fn, ast.Attribute) and fn.attr in ("getattr", "setattr") and isinstance(fn.value, ast.Name) and fn.value.id in bi_al) else None)
            if fn_name is not None and len(node.args) >= 2 and isinstance(node.args[0], ast.Name) and node.args[0].id in sys_al and isinstance(node.args[1], ast.Constant) and node.args[1].value == "path": return f"{rel_repo}:{node.lineno}: forbidden {fn_name}(sys, 'path') sys.path reflection bypass"
        elif isinstance(node, ast.Assign) and any(cls._is_sys_path_expr(t, sys_al) for t in node.targets): return f"{rel_repo}:{node.lineno}: forbidden sys.path assignment bypass"
        elif isinstance(node, ast.AugAssign) and cls._is_sys_path_expr(node.target, sys_al): return f"{rel_repo}:{node.lineno}: forbidden sys.path augmented assignment bypass"
        return None

    @classmethod
    def check_geo_etl_sys_path_injection(cls, call: ast.Call, perimeter_name: str, rel_repo: str, sys_al: Optional[Set[str]] = None) -> Optional[str]:
        if not (isinstance(call.func, ast.Attribute) and call.func.attr in SYS_PATH_MUTATORS and cls._is_sys_path_expr(call.func.value, sys_al)): return None
        for sub in (s for a in list(call.args) + [kw.value for kw in call.keywords] for s in ast.walk(a)):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and perimeter_name in Path(sub.value.replace("\\", "/")).parts:
                return f"{rel_repo}:{call.lineno}: forbidden geo-etl sys.path injection targeting '{perimeter_name}' via '{sub.value}'"
        return None

    @classmethod
    def check_sys_path_escape(cls, call: ast.Call, py_file: Path, scope_dir: Path, rel_scope: Path, rel_repo: str, sys_al: Optional[Set[str]] = None) -> Optional[str]:
        if not (isinstance(call.func, ast.Attribute) and call.func.attr in SYS_PATH_MUTATORS and cls._is_sys_path_expr(call.func.value, sys_al)): return None
        file_depth, dir_depth, resolved_root, up_hops = len(rel_scope.parts), len(rel_scope.parts) - 1, scope_dir.resolve(), 0
        for sub in (s for a in list(call.args) + [kw.value for kw in call.keywords] for s in ast.walk(a)):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                if "/app" in sub.value: return f"{rel_repo}:{call.lineno}: forbidden sys.path escape to '{sub.value}'"
                if ".." in (s_parts := Path(sub.value).parts):
                    up_hops += s_parts.count("..")
                    if not (py_file.parent / sub.value).resolve().is_relative_to(resolved_root): return f"{rel_repo}:{call.lineno}: forbidden sys.path relative escape '{sub.value}'"
            elif (hops := cls.parent_hops(sub)) is not None and (hops < 0 or hops > file_depth): return f"{rel_repo}:{call.lineno}: forbidden sys.path parent escape (hops={hops} > depth={file_depth})"
        return f"{rel_repo}:{call.lineno}: forbidden sys.path '..' escape (up={up_hops} > depth={dir_depth})" if up_hops > dir_depth else None

    @classmethod
    def scan_perimeter_isolation(cls, root_dir: Path, *, perimeter_name: str, per_subdir: bool, banned_roots: FrozenSet[str]) -> List[str]:
        violations: List[str] = []
        geo_py: List[Path] = [p for e in GEO_ETL_SCAN_ROOTS for t in (root_dir / e,) for p in ([t] if t.is_file() and t.suffix == ".py" else ([x for x in sorted(t.rglob("*.py")) if "__pycache__" not in x.parts] if t.is_dir() else []))]
        for pf in geo_py:
            rel = pf.relative_to(root_dir).as_posix(); tree = ast.parse(pf.read_text(encoding="utf-8"), filename=rel); al_map = cls.collect_import_aliases(tree)
            for n in ast.walk(tree):
                if (byp := cls.check_common_path_bypasses(n, rel, al_map)) is not None: violations.append(byp)
                if isinstance(n, ast.Import): violations.extend(f"{rel}:{n.lineno}: geo-etl must not import '{al.name}'" for al in n.names if al.name == perimeter_name or al.name.startswith(f"{perimeter_name}."))
                elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module and (n.module == perimeter_name or n.module.startswith(f"{perimeter_name}.")): violations.append(f"{rel}:{n.lineno}: geo-etl must not import from '{n.module}'")
                elif isinstance(n, ast.Call):
                    if (dyn := cls.extract_dynamic_import_target(n, al_map)) and (dyn == perimeter_name or dyn.startswith(f"{perimeter_name}.")): violations.append(f"{rel}:{n.lineno}: geo-etl must not dynamically import '{dyn}'")
                    if (inj := cls.check_geo_etl_sys_path_injection(n, perimeter_name, rel, al_map["sys"])) is not None: violations.append(inj)
        perim_root = root_dir / perimeter_name
        if not perim_root.is_dir(): return violations
        sym_cache: Dict[Path, Set[str]] = {}
        for sdir in (sorted(d for d in perim_root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))) if per_subdir else [perim_root]):
            for pf in (p for p in sorted(sdir.rglob("*.py")) if not (ISOLATED_SKIP_DIRS & set(p.relative_to(sdir).parts))):
                rel_s, rel_repo = pf.relative_to(sdir), pf.relative_to(root_dir).as_posix(); tree = ast.parse(pf.read_text(encoding="utf-8"), filename=rel_repo); al_map = cls.collect_import_aliases(tree)
                for n in ast.walk(tree):
                    if (byp := cls.check_common_path_bypasses(n, rel_repo, al_map)) is not None: violations.append(byp)
                    if isinstance(n, ast.Import):
                        for al in n.names:
                            rp = al.name.split(".", 1)[0]
                            if rp in banned_roots: violations.append(f"{rel_repo}:{n.lineno}: banned cross-perimeter import '{al.name}'")
                            elif rp in HOMONYM_ROOTS and cls.resolve_local_module(sdir, al.name) is None: violations.append(f"{rel_repo}:{n.lineno}: cross-perimeter import '{al.name}' absent from {sdir.name}")
                    elif isinstance(n, ast.ImportFrom):
                        if n.level > 0:
                            if n.level > len(rel_s.parts) - 1: violations.append(f"{rel_repo}:{n.lineno}: relative import level={n.level} escapes {sdir.name}")
                        elif n.module and (rp := n.module.split(".", 1)[0]) in banned_roots: violations.append(f"{rel_repo}:{n.lineno}: banned cross-perimeter import from '{n.module}'")
                        elif n.module and rp in HOMONYM_ROOTS:
                            if (resolved := cls.resolve_local_module(sdir, n.module)) is None: violations.append(f"{rel_repo}:{n.lineno}: cross-perimeter import from '{n.module}' absent from {sdir.name}")
                            else: exp = cls.collect_exported_symbols(resolved[0], sym_cache); violations.extend(f"{rel_repo}:{n.lineno}: symbol leak '{al.name}' not in local '{n.module}'" for al in n.names if al.name != "*" and not (resolved[1] and cls.resolve_local_module(sdir, f"{n.module}.{al.name}") is not None) and al.name not in exp)
                    elif isinstance(n, ast.Call):
                        if (esc := cls.check_sys_path_escape(n, pf, sdir, rel_s, rel_repo, al_map["sys"])) is not None: violations.append(esc)
                        if (dyn := cls.extract_dynamic_import_target(n, al_map)) is not None:
                            if (rp := dyn.split(".", 1)[0]) in banned_roots: violations.append(f"{rel_repo}:{n.lineno}: banned cross-perimeter dynamic import '{dyn}'")
                            elif rp in HOMONYM_ROOTS and cls.resolve_local_module(sdir, dyn) is None: violations.append(f"{rel_repo}:{n.lineno}: cross-perimeter dynamic import '{dyn}' absent from {sdir.name}")
        return violations

    @staticmethod
    def write_synthetic_files(base: Path, files: Mapping[str, str]) -> None:
        for rel, content in files.items(): p = base / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(content, encoding="utf-8")

    def assert_root_tools_non_descent(self, sim_root: Path, *, scope_prefix: str, scope_part: str, iso_rel: str, orphan_fn: str) -> None:
        big_src = f"# wrong/hdr.py\ndef {orphan_fn}() -> int:\n    return 1\n" + ("x = 1\n" * 355)
        self.write_synthetic_files(sim_root, {"Makefile": "# Makefile\nall:\n\t@true\n", "docs/ssot/prompt_initio.txt": "# docs/ssot/prompt_initio.txt\n", "config/settings.py": "# config/settings.py\nVAL = 1\n", "tests/test_settings.py": "# tests/test_settings.py\n", iso_rel: f"# {iso_rel}\n", f"{scope_prefix}/big_orphan.py": big_src, f"{scope_prefix}/config/settings.py": "# wrong/settings.py\nLOCAL = 2\n", f"{scope_prefix}/bad.yaml": "broken: [unclosed\n"})
        empty_dir = sim_root / f"{scope_prefix}/empty_dir"; empty_dir.mkdir(parents=True, exist_ok=True)
        phys, tree_txt = ExportCodebaseTool.get_physical_files("ssot", root_dir=sim_root), sync_repo_tree(sim_root).read_text(encoding="utf-8")
        assert "config/settings.py" in phys and not any(scope_part in Path(p).parts for p in phys) and "config/settings.py" in tree_txt and f"{scope_part}/" not in tree_txt and AuditWorkspaceTool.collect_repo_tree_drift_issues(sim_root) == []
        sync_all_headers(root_dir=sim_root); assert (sim_root / f"{scope_prefix}/big_orphan.py").read_text(encoding="utf-8") == big_src
        assert not any(scope_part in Path(r[1]).parts for r in WorkspaceScannerMixin.scan_workspace_metrics(sim_root, FRACTAL_CEILINGS, FRACTAL_CEILINGS, include_all=True) + WorkspaceScannerMixin.scan_workspace_metrics(sim_root, FRACTAL_CEILINGS, FRACTAL_CEILINGS, files_filter=[f"{scope_prefix}/big_orphan.py"])) and AuditWorkspaceTool(root_dir=sim_root).execute(files_filter=[f"{scope_prefix}/bad.yaml", f"{scope_prefix}/config/settings.py"]) == 0
        with patch.object(WorkspaceScannerMixin, "resolve_dirty_files", return_value={f"{scope_prefix}/bad.yaml", f"{scope_prefix}/config/settings.py", "config/settings.py"}): assert AuditWorkspaceTool(root_dir=sim_root).execute(dirty_only=True) == 0
        line_err, hdr_tgts, hdr_err = LineHeaderAuditorMixin.collect_line_and_header_issues(sim_root, [sim_root / "config/settings.py", sim_root / f"{scope_prefix}/big_orphan.py"], 350, 120, 300, 250, 60, 45)
        assert line_err == [] and hdr_err == [] and not any(scope_part in p.relative_to(sim_root).parts for p in hdr_tgts)
        StrayScannerMixin.collect_stray_files(sim_root); assert empty_dir.is_dir() and not any(orphan_fn in item for item in AuditDeadRefsTool(root_dir=sim_root).execute(scope="py")["dead_py"])
        assert PythonAstImpactMixin.resolve_impact_target(sim_root, "settings.py", PythonAstImpactMixin.scan_python_ast_index(sim_root))["canonical"] == "config/settings.py" and CheckQaTool.resolve_impacted_tests(sim_root, [f"{scope_prefix}/config/settings.py", f"{scope_prefix}/bad.yaml"]) == [iso_rel]
        with patch("tools.check_qa.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout="Zero files exceed", stderr="")) as mock_run:
            assert CheckQaTool(root_dir=sim_root)._run_fast_loop(None, f"{scope_prefix}/config/settings.py,config/settings.py", None) == 0 and CheckQaTool(root_dir=sim_root)._run_fast_loop(None, f"{scope_prefix}/config/settings.py", None) == 0
        mypy_cmds = [list(c.args[0]) for c in mock_run.call_args_list if "mypy" in c.args[0]]
        assert len(mypy_cmds) == 1 and "config/settings.py" in mypy_cmds[0] and not any(scope_part in a for a in mypy_cmds[0])

    @staticmethod
    def assert_gitignore_and_mypy_rules(repo_root: Path, *, exp_gitignore: Sequence[str], exp_mypy_tokens: Sequence[str], excluded_paths: Sequence[str]) -> None:
        gi_rules = {ln.strip() for ln in (repo_root / ".gitignore").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")}
        cp = configparser.ConfigParser(); cp.read(repo_root / "mypy.ini", encoding="utf-8"); excl_re = re.compile(mypy_excl := cp["mypy"]["exclude"])
        assert set(exp_gitignore).issubset(gi_rules) and all(tok in mypy_excl for tok in exp_mypy_tokens) and all(excl_re.search(p) is not None for p in excluded_paths) and all(excl_re.search(p) is None for p in ("core/engine.py", "tools/audit_workspace.py", "tests/base_test.py", "main.py"))

    @staticmethod
    def assert_docker_and_dood_isolation(repo_root: Path) -> None:
        svcs = yaml.safe_load((repo_root / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
        def _env(s: Mapping[str, object]) -> List[str]:
            raw = s["environment"] if "environment" in s and s["environment"] else []
            return [f"{k}={v}" for k, v in raw.items()] if isinstance(raw, dict) else ([str(x) for x in raw] if isinstance(raw, list) else [])
        ib = svcs["isfyou-builder"]; ib_v, ib_e, ib_d = [str(v) for v in ib["volumes"]], _env(ib), (ib["depends_on"] if "depends_on" in ib and ib["depends_on"] else [])
        assert "./modules/isfyou-builder:/app" in ib_v and "./data:/app/data:ro" in ib_v and "./:/app" not in ib_v and not any("docker.sock" in v or ".aws" in v for v in ib_v) and not any("AWS_" in e for e in ib_e)
        assert (set(ib_d.keys()) if isinstance(ib_d, dict) else set(ib_d)).isdisjoint({"valhalla", "valhalla-2", "geo-etl"})
        gs = svcs["geo-sandbox"]; gs_v, gs_e = [str(v) for v in gs["volumes"]], _env(gs)
        assert gs["profiles"] == ["sandbox"] and gs["network_mode"] == "none" and {"./:/app:ro", "./data/runs:/app/data/runs:ro", "./data/pins:/app/data/pins:ro"}.issubset(set(gs_v))
        assert not any(tok in v for v in gs_v for tok in ("docker.sock", ".aws", ".ssh", ".gemini")) and not any("AWS_" in e for e in gs_e)
        for vn in ("valhalla", "valhalla-2"): vv, ve = [str(v) for v in svcs[vn]["volumes"]], _env(svcs[vn]); assert "./data/infra/valhalla_tiles/active:/custom_files:ro" in vv and not any("docker.sock" in v or ".aws" in v for v in vv) and not any("AWS_" in e for e in ve)
        dood_src = (repo_root / "core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py").read_text(encoding="utf-8")
        fn_src = ast.get_source_segment(dood_src, next(n for n in ast.walk(ast.parse(dood_src)) if isinstance(n, ast.FunctionDef) and n.name == "run_sandbox_docker")) or ""
        assert all(tok in fn_src for tok in ('"--network"', '"none"', ":/app:ro", ":/app/data/runs:ro", ":/app/data/pins:ro")) and not any(tok in dood_src for tok in ("docker.sock", ".aws", "AWS_"))
        di_rules = {ln.strip() for ln in (repo_root / ".dockerignore").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")}; assert {".aws", "*.pem", "*.key", "*accessKeys*.csv", "*credentials*.csv"}.issubset(di_rules)

    @staticmethod
    def assert_workspace_targets_contract(repo_root: Path) -> None:
        wt = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))["workspace_targets"]; tgts = wt["targets"]
        assert wt["default_target"] == "geo-etl" and set(tgts.keys()) == {"geo-etl", "isfyou-builder", "orchestrator"}
        for name, (r_rel, allow, forbid, cont, etl) in (("geo-etl", (".", [], ["modules/", "orchestrator/"], None, True)), ("isfyou-builder", ("modules/isfyou-builder", ["modules/isfyou-builder/"], [], "isfyou-builder", False)), ("orchestrator", ("orchestrator", ["orchestrator/"], [], None, False))):
            t = tgts[name]; assert t["root_rel"] == r_rel and t["allowed_git_prefixes"] == allow and t["forbidden_git_prefixes"] == forbid and (t["docker_container"] is None if cont is None else t["docker_container"] == cont) and t["supports_etl_replay"] is etl

    @staticmethod
    def assert_makefiles_and_om_decoupling(repo_root: Path) -> None:
        for rel in ("Makefile", "makefiles/01_dag_overture.mk", "makefiles/02_dag_infra.mk", "makefiles/03_dag_iso.mk", "makefiles/04_dag_exports.mk"):
            assert not any(tok in (repo_root / rel).read_text(encoding="utf-8") for tok in ("modules/", "orchestrator/", "--profile module")), f"[GLOBAL-ARC-31] Isolation leak in {rel}"
        helpers_txt = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8")
        assert "modules/" not in helpers_txt and "--profile module" not in helpers_txt
        for ln in helpers_txt.splitlines():
            if "orchestrator/" in ln:
                refs = re.findall(r"orchestrator/[A-Za-z0-9_./-]+", ln)
                assert refs and all(r == "orchestrator/tools/om_manager.py" for r in refs), f"[GLOBAL-ARC-31] Unauthorized orchestrator ref in makefiles/00_helpers.mk: {ln}"
        batch_mk, orch_mk, om_tok = (repo_root / "makefiles/05_batch.mk").read_text(encoding="utf-8"), (repo_root / "orchestrator/Makefile").read_text(encoding="utf-8"), r'om_targets=\"002,004|all\"'
        assert "modules/" not in batch_mk and "--profile module" not in batch_mk and om_tok in batch_mk and om_tok in orch_mk
        om_mixin_re = re.compile(r"orchestrator/tools/mixins/[^/\s`]+/mixin_[a-z0-9_]+\.py")
        for mf in sorted((repo_root / "docs/missions").glob("0[0-4][0-9]_*.md")):
            assert (m := om_mixin_re.search(mf.read_text(encoding="utf-8"))) is None, f"[GLOBAL-ARC-31] Internal orchestrator mixin ref '{m.group(0)}' in {mf.name}"
