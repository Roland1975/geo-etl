# tools/mixins/audit_workspace/mixin_stem_ast_auditor.py

import ast
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple
import yaml

from tools.mixins.audit_workspace.mixin_stray_scanner import StrayScannerMixin

_TAG_7L_RE = re.compile(r"\[((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_.-]+)\]")
_FUTURE_MISSION_RE = re.compile(r"^(?:0[5-9][0-9]|[1-9][0-9]{2})_.*\.md$")


class StemAstAuditorMixin:
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-30] Audits unique module stems, target mixin subpackages, AST bounds, unused imports, and 7-layer SSOT alignment."""

    @staticmethod
    def _audit_single_mixin_ast(mf: Path, rel_m: str, sibling_classes: Set[str]) -> List[str]:
        errs: List[str] = []
        if not mf.name.startswith("mixin_"):
            errs.append(f"{rel_m}: filename must start with 'mixin_'")
        tree = ast.parse(mf.read_text(encoding="utf-8"), filename=rel_m)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.endswith("Mixin")]
        top_funcs = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        if len(cls_nodes) != 1 or top_funcs:
            errs.append(f"{rel_m}: expected 1 top-level 'class *Mixin' and 0 free functions (classes={[c.name for c in cls_nodes]}, free_funcs={top_funcs})")
        elif cls_nodes:
            c_node = cls_nodes[0]
            base_names = [b.id for b in c_node.bases if isinstance(b, ast.Name)]
            if len(base_names) != len(set(base_names)):
                errs.append(f"{rel_m}: duplicate base classes {base_names}")
            sibling_bases = [b for b in base_names if b in sibling_classes and b != c_node.name]
            if sibling_bases:
                errs.append(f"{rel_m}: forbidden sibling mixin inheritance {sibling_bases} (causes C3 MRO conflicts; assemble siblings in __init__.py or host class)")
            if rel_m.startswith("tools/mixins/") and base_names:
                errs.append(f"{rel_m}: tools micro-mixin must have 0 base classes (found {base_names})")
            if rel_m.startswith("tools/mixins/"):
                for stmt in c_node.body:
                    if isinstance(stmt, ast.AnnAssign) and "Callable" in ast.unparse(stmt.annotation):
                        errs.append(f"{rel_m}:{stmt.lineno}: forbidden ': Callable' attribute on tools mixin (shadows method signatures in MRO; use cls: Any)")
        defs = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        if not (1 <= len(defs) <= 4):
            errs.append(f"{rel_m}: expected 1 <= count(def) <= 4, found {len(defs)} ({defs})")
        nested = sorted({(c.lineno, c.name) for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))})
        if nested:
            errs.append(f"{rel_m}: forbidden nested def/async def ({[f'{n}:{ln}' for ln, n in nested]})")
        return errs

    @classmethod
    def collect_stem_and_mixin_ast_issues(
        cls, root_dir: Path, prod_py: List[Path], rules_path: Optional[Path] = None
    ) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], List[str], List[Path], List[str]]:
        stem_map: Dict[str, List[str]] = {}
        for py_f in prod_py:
            if py_f.exists() and py_f.name != "__init__.py":
                stem_map.setdefault(py_f.stem, []).append(py_f.relative_to(root_dir).as_posix())
        dup_stems = {k: v for k, v in stem_map.items() if len(v) > 1}

        has_local_ini = any((root_dir / "config/ini" / n).exists() for n in ("global_dags.ini", "00_global.ini"))
        from config.settings import CONFIG, load_config
        from core.utils.utils_dag_routing import get_all_dag_stage_ids

        local_cfg = (
            load_config(ini_dir_name=(root_dir.resolve() / "config/ini").as_posix(), apply_override=False)
            if has_local_ini
            else CONFIG
        )
        expected_subdirs = StrayScannerMixin.resolve_expected_mixin_subdirs(
            local_cfg, root_dir=root_dir, rules_path=rules_path
        )
        missing_subdirs = [d for d in expected_subdirs if not ((root_dir / d).is_dir() and (root_dir / d / "__init__.py").exists())]
        mixin_micro_files = [
            p for m_rel in ("core/mixins", "executors/mixins", "tools/mixins")
            if (root_dir / m_rel).exists()
            for p in sorted((root_dir / m_rel).rglob("*.py")) if p.name != "__init__.py"
        ]
        pkg_classes: Dict[Path, Set[str]] = {}
        for mf in mixin_micro_files:
            t = ast.parse(mf.read_text(encoding="utf-8"))
            pkg_classes.setdefault(mf.parent, set()).update(n.name for n in t.body if isinstance(n, ast.ClassDef))
        ast_errors: List[str] = []
        for mf in mixin_micro_files:
            rel_m = mf.relative_to(root_dir).as_posix()
            ast_errors.extend(cls._audit_single_mixin_ast(mf, rel_m, pkg_classes.get(mf.parent, set())))

        utils_root = root_dir / "core/utils"
        if utils_root.exists():
            for uf in sorted(utils_root.rglob("*.py")):
                if uf.name == "__init__.py":
                    continue
                rel_u = uf.relative_to(root_dir).as_posix()
                u_tree = ast.parse(uf.read_text(encoding="utf-8"), filename=rel_u)
                u_defs = [n.name for n in ast.walk(u_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                if uf.parent == utils_root:
                    if u_defs:
                        ast_errors.append(f"{rel_u}: facade must have 0 def, found {u_defs}")
                else:
                    if not (1 <= len(u_defs) <= 4):
                        ast_errors.append(f"{rel_u}: core/utils micro-module must have 1..4 def, found {len(u_defs)}")
                    u_nested = sorted({(c.lineno, c.name) for fn in ast.walk(u_tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))})
                    if u_nested:
                        ast_errors.append(f"{rel_u}: forbidden nested def/async def ({[f'{n}:{ln}' for ln, n in u_nested]})")
        sql_root = root_dir / "core/sql"
        if sql_root.exists():
            valid_dag_ids = get_all_dag_stage_ids(local_cfg)
            for flat_sql in sorted(sql_root.glob("*.sql")):
                ast_errors.append(f"{flat_sql.relative_to(root_dir).as_posix()}: flat SQL in core/sql/ forbidden")
            for sub_sql in sorted(sql_root.iterdir()):
                if sub_sql.is_dir() and sub_sql.name not in valid_dag_ids:
                    ast_errors.append(f"{sub_sql.relative_to(root_dir).as_posix()}: SQL dir not in registered DAGs")
        return stem_map, dup_stems, missing_subdirs, mixin_micro_files, ast_errors

    @staticmethod
    def collect_ast_unused_imports_issues(root_dir: Path, py_files: List[Path]) -> List[str]:
        issues: List[str] = []
        for py_f in py_files:
            if not py_f.exists() or py_f.name == "__init__.py":
                continue
            rel = py_f.relative_to(root_dir).as_posix()
            if rel.startswith("core/utils/utils_"):
                continue
            tree = ast.parse(py_f.read_text(encoding="utf-8"), filename=rel)
            imported: Dict[str, int] = {}
            used: Set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imported.setdefault(alias.asname or alias.name.split(".")[0], node.lineno)
                elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
                    for alias in node.names:
                        if alias.name != "*":
                            imported.setdefault(alias.asname or alias.name, node.lineno)
                elif isinstance(node, ast.Name):
                    used.add(node.id)
                elif isinstance(node, ast.Attribute):
                    used.add(node.attr)
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                            for elt in node.value.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    used.add(elt.value)
            for name, lineno in imported.items():
                if name not in used:
                    issues.append(f"{rel}:{lineno}: unused import '{name}'")
        return issues

    @staticmethod
    def collect_ssot_7layers_alignment_issues(root_dir: Path) -> List[str]:
        if not any((root_dir / "config/ini" / n).exists() for n in ("global_dags.ini", "00_global.ini")) or not (root_dir / "Makefile").exists():
            return []
        from config.settings import load_config
        from core.utils.utils_dag_routing import get_all_dag_stage_ids, get_dag_spec, list_registered_dags, resolve_stage_ini_path
        from core.utils.utils_logging_cli import resolve_ssot_dir

        issues: List[str] = []
        cfg = load_config(ini_dir_name=(root_dir.resolve() / "config/ini").as_posix(), apply_override=False)
        ssot_dir = resolve_ssot_dir(root_dir)
        if not ssot_dir.is_dir():
            return issues
        ssot_rel = ssot_dir.relative_to(root_dir).as_posix()
        pipe_dir, specs_dir = ssot_dir / "yaml/pipeline", ssot_dir / "yaml/specs"
        dag_ids = sorted(get_all_dag_stage_ids(cfg))
        valid_perims = set(dag_ids) | {"GLOBAL", "CONFIG", "TESTS", "DEVEX", "INFRA"}
        pf_y = yaml.safe_load((pipe_dir / "pre_flight.yaml").read_text(encoding="utf-8")) or {} if (pipe_dir / "pre_flight.yaml").exists() else {}
        pf_keys = {str(ko.get("key", "")).strip() for st in pf_y.get("steps", []) for ko in st.get("ini_keys", []) if isinstance(ko, dict)}
        for d_name in list_registered_dags(cfg):
            if (ok := str(get_dag_spec(cfg, d_name)["order_key"])) not in pf_keys:
                issues.append(f"dags.{d_name} -> key '{ok}' missing from pre_flight.yaml")
        for sid in dag_ids:
            sid_ini = resolve_stage_ini_path(cfg, sid, root_dir / "config/ini").name
            yf = pipe_dir / f"{sid}.yaml"
            y_data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {} if yf.exists() else {}
            y_keys = {str(ko.get("key", "")).strip() for st in y_data.get("steps", []) for ko in st.get("ini_keys", []) if isinstance(ko, dict)}
            if f"{sid}.depends_on" in cfg and bool(cfg[f"{sid}.depends_on"]):
                if f"{sid}.load_[dep]_current_run" not in y_keys:
                    issues.append(f"{sid_ini} -> key '{sid}.load_[dep]_current_run' missing from {yf.name}")
            for k in cfg.keys():
                if not k.startswith(f"{sid}.") or k == f"{sid}.executor" or (k.startswith(f"{sid}.load_") and k.endswith("_current_run")):
                    continue
                if k not in y_keys:
                    issues.append(f"{sid_ini} -> key '{k}' missing from {yf.name}")
            issues.extend(f"{yf.name} -> ghost key '{yk}' missing from INI" for yk in sorted(y_keys) if "[" not in yk and "]" not in yk and yk not in cfg and not any(ck.startswith(f"{yk}.") for ck in cfg.keys()))
        req_keys, spec_ids = {"id", "perimeters", "title", "description", "implementation", "test_binding"}, set()
        for sf in sorted(specs_dir.rglob("*.yaml")):
            if sf.name == "00_document.yaml":
                continue
            for sp in (yaml.safe_load(sf.read_text(encoding="utf-8")) or {}).get("specifications", []):
                sp_id = str(sp.get("id", "")).strip()
                spec_ids.add(sp_id)
                if not req_keys.issubset(sp.keys()) or "business_logic" in sp or str(sp.get("test_binding", "N/A")).strip().upper() == "N/A":
                    issues.append(f"{sf.name} [{sp_id}]: invalid spec schema or test_binding=N/A")
                bad_p = sorted({str(p).strip() for p in sp.get("perimeters", [])} - valid_perims)
                if bad_p:
                    issues.append(f"{sf.name} [{sp_id}]: invalid perimeters {bad_p}")
        for base in ("config", "core", "executors", "tools", "tests", f"{ssot_rel}/yaml", "docs/guides", "docs/architecture", "docs/missions"):
            bp = root_dir / base
            if bp.exists():
                for f in sorted(bp.rglob("*")):
                    if base == "docs/missions" and ("_archive" in f.parts or _FUTURE_MISSION_RE.match(f.name)):
                        continue
                    if f.is_file() and f.suffix in (".py", ".sql", ".ini", ".yaml", ".md"):
                        for t in _TAG_7L_RE.findall(f.read_text(encoding="utf-8")):
                            if not t.endswith("-X") and not t.endswith("_X") and t not in spec_ids:
                                issues.append(f"{f.relative_to(root_dir).as_posix()}: unknown/range tag '[{t}]'")
        return issues
