# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py
"""[GLOBAL-ARC-31] Bidirectional AST isolation test between geo-etl and modules/* plus root-tool non-descent checks."""

import ast
import configparser
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple
from unittest.mock import patch
import pytest

from tests.base_test import BaseGeoETLTest
from tools.audit_dead_refs import AuditDeadRefsTool
from tools.audit_workspace import AuditWorkspaceTool
from tools.check_qa import CheckQaTool
from tools.export_codebase import ExportCodebaseTool, sync_repo_tree
from tools.mixins.audit_fractal import WorkspaceScannerMixin
from tools.mixins.audit_workspace import LineHeaderAuditorMixin, StrayScannerMixin
from tools.mixins.impact_graph import PythonAstImpactMixin
from tools.sync_headers import sync_all_headers

_GEO_ETL_SCAN_ROOTS: Tuple[str, ...] = ("main.py", "config", "core", "executors", "tools", "tests")
_MOD_SKIP_DIRS: FrozenSet[str] = frozenset({"__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache"})
_BANNED_MOD_ROOTS: FrozenSet[str] = frozenset({"executors", "geo_etl", "modules"})
_HOMONYM_ROOTS: FrozenSet[str] = frozenset({"core", "config", "tools", "main"})
_SYS_PATH_MUTATORS: FrozenSet[str] = frozenset({"insert", "append", "extend"})


def _resolve_local_module(mod_dir: Path, dotted: str) -> Optional[Tuple[Path, bool]]:
    parts = [p for p in dotted.split(".") if p]
    if not parts: return None
    pkg_init = mod_dir.joinpath(*parts, "__init__.py")
    if pkg_init.is_file(): return pkg_init, True
    mod_py = mod_dir.joinpath(*parts[:-1], f"{parts[-1]}.py")
    return (mod_py, False) if mod_py.is_file() else None


def _collect_exported_symbols(py_path: Path, cache: Dict[Path, Set[str]]) -> Set[str]:
    if py_path in cache: return cache[py_path]
    syms: Set[str] = set()
    try: tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=py_path.as_posix())
    except SyntaxError:
        cache[py_path] = syms
        return syms

    def _visit(stmts: Sequence[ast.stmt]) -> None:
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): syms.add(st.name)
            elif isinstance(st, ast.Assign):
                names = [n.id for t in st.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
                syms.update(names)
                if "__all__" in names: syms.update(c.value for c in ast.walk(st.value) if isinstance(c, ast.Constant) and isinstance(c.value, str))
            elif isinstance(st, (ast.AnnAssign, ast.AugAssign)) and isinstance(st.target, ast.Name):
                if isinstance(st, ast.AnnAssign): syms.add(st.target.id)
                if st.target.id == "__all__" and st.value is not None: syms.update(c.value for c in ast.walk(st.value) if isinstance(c, ast.Constant) and isinstance(c.value, str))
            elif isinstance(st, ast.Import): syms.update(al.asname or al.name.split(".", 1)[0] for al in st.names)
            elif isinstance(st, ast.ImportFrom): syms.update(al.asname or al.name for al in st.names if al.name != "*")
            elif isinstance(st, ast.If): _visit(st.body); _visit(st.orelse)
            elif isinstance(st, ast.Try):
                _visit(st.body); _visit(st.orelse); _visit(st.finalbody)
                for h in st.handlers: _visit(h.body)
            elif isinstance(st, (ast.With, ast.AsyncWith)): _visit(st.body)

    _visit(tree.body)
    cache[py_path] = syms
    return syms


def _parent_hops(expr: ast.AST) -> Optional[int]:
    hops, cur = 0, expr
    while isinstance(cur, ast.Attribute) and cur.attr == "parent":
        hops += 1; cur = cur.value
    if isinstance(cur, ast.Subscript) and isinstance(cur.value, ast.Attribute) and cur.value.attr == "parents":
        sl = cur.slice
        if isinstance(sl, ast.Constant) and isinstance(sl.value, int) and not isinstance(sl.value, bool): idx: Optional[int] = sl.value
        elif isinstance(sl, ast.UnaryOp) and isinstance(sl.op, ast.USub) and isinstance(sl.operand, ast.Constant) and isinstance(sl.operand.value, int): idx = -sl.operand.value
        else: idx = None
        return None if idx is None else (-1 if idx < 0 else hops + idx + 1)
    return hops if hops > 0 else None


def _check_sys_path_escape(call: ast.Call, py_file: Path, mod_dir: Path, rel_mod: Path, rel_repo: str) -> Optional[str]:
    if not (isinstance(call.func, ast.Attribute) and call.func.attr in _SYS_PATH_MUTATORS and isinstance(call.func.value, ast.Attribute) and call.func.value.attr == "path" and isinstance(call.func.value.value, ast.Name) and call.func.value.value.id == "sys"):
        return None
    file_depth, dir_depth, mod_resolved, up_hops = len(rel_mod.parts), len(rel_mod.parts) - 1, mod_dir.resolve(), 0
    for arg in list(call.args) + [kw.value for kw in call.keywords]:
        for sub in ast.walk(arg):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                if "/app" in sub.value: return f"{rel_repo}:{call.lineno}: forbidden sys.path escape to '{sub.value}'"
                s_parts = Path(sub.value).parts
                if ".." in s_parts:
                    up_hops += s_parts.count("..")
                    if not (py_file.parent / sub.value).resolve().is_relative_to(mod_resolved):
                        return f"{rel_repo}:{call.lineno}: forbidden sys.path relative escape '{sub.value}'"
            elif (hops := _parent_hops(sub)) is not None and (hops < 0 or hops > file_depth):
                return f"{rel_repo}:{call.lineno}: forbidden sys.path parent escape (hops={hops} > depth={file_depth})"
    return f"{rel_repo}:{call.lineno}: forbidden sys.path '..' escape (up={up_hops} > depth={dir_depth})" if up_hops > dir_depth else None


def _scan_monorepo_isolation(root_dir: Path) -> List[str]:
    violations: List[str] = []
    geo_py: List[Path] = [
        p for entry in _GEO_ETL_SCAN_ROOTS for tgt in (root_dir / entry,)
        for p in ([tgt] if tgt.is_file() and tgt.suffix == ".py" else ([x for x in sorted(tgt.rglob("*.py")) if "__pycache__" not in x.parts] if tgt.is_dir() else []))
    ]
    for pf in geo_py:
        rel = pf.relative_to(root_dir).as_posix()
        for node in ast.walk(ast.parse(pf.read_text(encoding="utf-8"), filename=rel)):
            if isinstance(node, ast.Import):
                violations.extend(f"{rel}:{node.lineno}: geo-etl must not import '{al.name}'" for al in node.names if al.name == "modules" or al.name.startswith("modules."))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and (node.module == "modules" or node.module.startswith("modules.")):
                violations.append(f"{rel}:{node.lineno}: geo-etl must not import from '{node.module}'")

    modules_root = root_dir / "modules"
    if not modules_root.is_dir(): return violations
    sym_cache: Dict[Path, Set[str]] = {}
    for mod_dir in sorted(d for d in modules_root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))):
        for pf in sorted(mod_dir.rglob("*.py")):
            rel_mod = pf.relative_to(mod_dir)
            if _MOD_SKIP_DIRS & set(rel_mod.parts): continue
            rel_repo, rel_pkg_parts = pf.relative_to(root_dir).as_posix(), rel_mod.parts[:-1]
            for node in ast.walk(ast.parse(pf.read_text(encoding="utf-8"), filename=rel_repo)):
                if isinstance(node, ast.Import):
                    for al in node.names:
                        root_pkg = al.name.split(".", 1)[0]
                        if root_pkg in _BANNED_MOD_ROOTS: violations.append(f"{rel_repo}:{node.lineno}: banned geo-etl import '{al.name}'")
                        elif root_pkg in _HOMONYM_ROOTS and _resolve_local_module(mod_dir, al.name) is None: violations.append(f"{rel_repo}:{node.lineno}: cross-perimeter import '{al.name}' absent from {mod_dir.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        if node.level > len(rel_pkg_parts): violations.append(f"{rel_repo}:{node.lineno}: relative import level={node.level} escapes {mod_dir.name}")
                        continue
                    if not node.module: continue
                    root_pkg = node.module.split(".", 1)[0]
                    if root_pkg in _BANNED_MOD_ROOTS: violations.append(f"{rel_repo}:{node.lineno}: banned geo-etl import from '{node.module}'")
                    elif root_pkg in _HOMONYM_ROOTS:
                        resolved = _resolve_local_module(mod_dir, node.module)
                        if resolved is None: violations.append(f"{rel_repo}:{node.lineno}: cross-perimeter import from '{node.module}' absent from {mod_dir.name}"); continue
                        tgt_path, is_pkg = resolved
                        exported = _collect_exported_symbols(tgt_path, sym_cache)
                        for al in node.names:
                            if al.name != "*" and not (is_pkg and _resolve_local_module(mod_dir, f"{node.module}.{al.name}") is not None) and al.name not in exported: violations.append(f"{rel_repo}:{node.lineno}: symbol leak '{al.name}' not in local '{node.module}'")
                elif isinstance(node, ast.Call) and (esc := _check_sys_path_escape(node, pf, mod_dir, rel_mod, rel_repo)) is not None: violations.append(esc)
    return violations


def _write_files(base: Path, files: Dict[str, str]) -> None:
    for rel, content in files.items():
        p = base / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(content, encoding="utf-8")


class TestGlobalArc31MonorepoModulesIsolation(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Locks bidirectional AST isolation geo-etl <-> modules/* and end-to-end root tool non-descent."""

    def test_GLOBAL_ARC_31_monorepo_modules_isolation(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        if (live_violations := _scan_monorepo_isolation(repo_root)):
            pytest.fail("[GLOBAL-ARC-31] Live repository monorepo isolation violation:\n  - " + "\n  - ".join(live_violations))

        # 2. Synthetic positive case: modules/isfyou-builder with local homonym packages
        pos_root = self.tmp_path / "sim_pos"
        _write_files(pos_root, {
            "core/__init__.py": "",
            "modules/isfyou-builder/config/__init__.py": "",
            "modules/isfyou-builder/config/settings.py": "SITE_NAME = 'isfyou'\n",
            "modules/isfyou-builder/core/__init__.py": "",
            "modules/isfyou-builder/core/base_builder.py": "from config.settings import SITE_NAME\nclass BaseBuilder:\n    site = SITE_NAME\n",
            "modules/isfyou-builder/core/logic_build_portal.py": "from core.base_builder import BaseBuilder\nclass PortalBuilder(BaseBuilder):\n    pass\n",
            "modules/isfyou-builder/tools/__init__.py": "",
            "modules/isfyou-builder/tools/base_tool.py": "class ModTool:\n    pass\n",
            "modules/isfyou-builder/tools/publish_public.py": "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent.parent))\nfrom core.logic_build_portal import PortalBuilder\nfrom tools.base_tool import ModTool\n",
        })
        assert _scan_monorepo_isolation(pos_root) == []

        # 3. Synthetic negative cases (i)..(v) + relative import escape
        neg_root = self.tmp_path / "sim_neg"
        _write_files(neg_root, {
            "core/leak.py": "import modules.isfyou_builder\nfrom modules.isfyou_builder import x\n",
            "modules/bad_mod/config/__init__.py": "",
            "modules/bad_mod/config/settings.py": "SITE_NAME = 'demo'\n",
            "modules/bad_mod/app.py": (
                "import sys\nfrom pathlib import Path\nimport executors.base_executor\nimport geo_etl\n"
                "import modules.other_mod\nfrom modules.other_mod import y\n"
                "import core.engine\nfrom config.settings import StrictConfig\nfrom .. import secret\n"
                "sys.path.insert(0, '/app')\nsys.path.append(str(Path(__file__).resolve().parents[2]))\n"
            ),
        })
        neg_errs = _scan_monorepo_isolation(neg_root)
        for tok in ("modules.isfyou_builder", "modules.other_mod", "executors.base_executor", "geo_etl", "core.engine", "StrictConfig", "relative import level=2", "'/app'", "parent escape"):
            assert any(tok in e for e in neg_errs), f"[GLOBAL-ARC-31] Missed violation '{tok}' in {neg_errs}"
        assert sum("modules.isfyou_builder" in e for e in neg_errs) == 2 and sum("modules.other_mod" in e for e in neg_errs) == 2

        # 4. End-to-end root tool non-descent into synthetic modules/synth_mod/
        sim_root = self.tmp_path / "sim_non_descent"
        big_src = "# wrong/hdr.py\ndef orphan_mod_fn() -> int:\n    return 1\n" + ("x = 1\n" * 355)
        iso_rel = "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py"
        _write_files(sim_root, {
            "Makefile": "# Makefile\nall:\n\t@true\n",
            "docs/ssot/prompt_initio.txt": "# docs/ssot/prompt_initio.txt\n",
            "config/settings.py": "# config/settings.py\nVAL = 1\n",
            "tests/test_settings.py": "# tests/test_settings.py\n",
            iso_rel: f"# {iso_rel}\n",
            "modules/synth_mod/big_orphan.py": big_src,
            "modules/synth_mod/config/settings.py": "# wrong/settings.py\nLOCAL = 2\n",
            "modules/synth_mod/bad.yaml": "broken: [unclosed\n",
        })
        empty_mod_dir = sim_root / "modules/synth_mod/empty_dir"; empty_mod_dir.mkdir(parents=True, exist_ok=True)

        phys = ExportCodebaseTool.get_physical_files("ssot", root_dir=sim_root)
        assert "config/settings.py" in phys and not any("modules" in Path(p).parts for p in phys)
        tree_txt = sync_repo_tree(sim_root).read_text(encoding="utf-8")
        assert "config/settings.py" in tree_txt and "modules/" not in tree_txt and AuditWorkspaceTool.collect_repo_tree_drift_issues(sim_root) == []
        sync_all_headers(root_dir=sim_root)
        assert (sim_root / "modules/synth_mod/big_orphan.py").read_text(encoding="utf-8") == big_src

        ceilings: Dict[str, int] = {"PROD": 350, "SQL": 120, "TEST": 300, "TOOL": 250, "INI": 140, "CONFTEST": 60, "YAML_SPEC": 45}
        rows_all = WorkspaceScannerMixin.scan_workspace_metrics(sim_root, ceilings, ceilings, include_all=True)
        rows_flt = WorkspaceScannerMixin.scan_workspace_metrics(sim_root, ceilings, ceilings, files_filter=["modules/synth_mod/big_orphan.py"])
        assert not any("modules" in Path(r[1]).parts for r in rows_all + rows_flt)

        assert AuditWorkspaceTool(root_dir=sim_root).execute(files_filter=["modules/synth_mod/bad.yaml", "modules/synth_mod/config/settings.py"]) == 0
        with patch.object(WorkspaceScannerMixin, "resolve_dirty_files", return_value={"modules/synth_mod/bad.yaml", "modules/synth_mod/config/settings.py", "config/settings.py"}):
            assert AuditWorkspaceTool(root_dir=sim_root).execute(dirty_only=True) == 0
        line_err, hdr_tgts, hdr_err = LineHeaderAuditorMixin.collect_line_and_header_issues(sim_root, [sim_root / "config/settings.py", sim_root / "modules/synth_mod/big_orphan.py"], 350, 120, 300, 250, 60, 45)
        assert line_err == [] and hdr_err == [] and not any("modules" in p.relative_to(sim_root).parts for p in hdr_tgts)
        StrayScannerMixin.collect_stray_files(sim_root)
        assert empty_mod_dir.is_dir()

        dead_res = AuditDeadRefsTool(root_dir=sim_root).execute(scope="py")
        assert not any("orphan_mod_fn" in item for item in dead_res["dead_py"])
        ast_idx = PythonAstImpactMixin.scan_python_ast_index(sim_root)
        assert PythonAstImpactMixin.resolve_impact_target(sim_root, "settings.py", ast_idx)["canonical"] == "config/settings.py"
        assert CheckQaTool.resolve_impacted_tests(sim_root, ["modules/synth_mod/config/settings.py", "modules/synth_mod/bad.yaml"]) == [iso_rel]
        with patch("tools.check_qa.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout="Zero files exceed", stderr="")) as mock_run:
            assert CheckQaTool(root_dir=sim_root)._run_fast_loop(None, "modules/synth_mod/config/settings.py,config/settings.py", None) == 0 and CheckQaTool(root_dir=sim_root)._run_fast_loop(None, "modules/synth_mod/config/settings.py", None) == 0
        mypy_cmds = [list(c.args[0]) for c in mock_run.call_args_list if "mypy" in c.args[0]]
        assert len(mypy_cmds) == 1 and "config/settings.py" in mypy_cmds[0] and not any("modules" in a for a in mypy_cmds[0])

        # 5. Gitignore & mypy.ini monorepo isolation rules
        gi_rules: Set[str] = {ln.strip() for ln in (repo_root / ".gitignore").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")}
        exp_gi: Tuple[str, ...] = ("modules/*/data", "modules/*/tmp/", "modules/*/override/*.ini", "modules/*/docs/missions/_archive/", "modules/*/docs/missions/0[5-9][0-9]_*", "modules/*/docs/missions/[1-9][0-9][0-9]_*")
        assert set(exp_gi).issubset(gi_rules), f"[GLOBAL-ARC-31] Missing .gitignore rules: {set(exp_gi) - gi_rules}"
        cp = configparser.ConfigParser(); cp.read(repo_root / "mypy.ini", encoding="utf-8")
        mypy_excl = cp["mypy"]["exclude"]
        assert "|^modules" in mypy_excl and all(tok in mypy_excl for tok in ("^data", "^qgis_profile", "^tmp"))
        excl_re = re.compile(mypy_excl)
        assert all(excl_re.search(p) is not None for p in ("modules/isfyou-builder/app.py", "data/x.py", "qgis_profile/x.py", "tmp/x.py"))
        assert all(excl_re.search(p) is None for p in ("core/engine.py", "tools/audit_workspace.py", "tests/base_test.py", "main.py"))
