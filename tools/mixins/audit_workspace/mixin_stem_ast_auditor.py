# tools/mixins/audit_workspace/mixin_stem_ast_auditor.py
# VERSION ID: 06

import ast
from pathlib import Path
from typing import Dict, List, Set, Tuple

from tools.mixins.audit_workspace.mixin_stray_scanner import EXPECTED_MIXIN_SUBDIRS


class StemAstAuditorMixin:
    """
    [GLOBAL-ARC-31] Audits unique module stems, target mixin subpackages,
    orthogonal micro-mixin AST bounds, and 1..2 def functional micro-modules in core/utils/[cite: 1].
    """

    @staticmethod
    def _audit_single_mixin_ast(
        mf: Path, rel_m: str, sibling_classes: Set[str]
    ) -> List[str]:
        errs: List[str] = []
        if not mf.name.startswith("mixin_"):
            errs.append(f"{rel_m}: filename must start with 'mixin_'")
        tree = ast.parse(mf.read_text(encoding="utf-8"), filename=rel_m)
        cls_nodes = [
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.endswith("Mixin")
        ]
        top_funcs = [
            n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        if len(cls_nodes) != 1 or top_funcs:
            errs.append(
                f"{rel_m}: expected 1 top-level 'class *Mixin' and 0 free functions "
                f"(classes={[c.name for c in cls_nodes]}, free_funcs={top_funcs})"
            )
        elif cls_nodes:
            c_node = cls_nodes[0]
            base_names = [b.id for b in c_node.bases if isinstance(b, ast.Name)]
            if len(base_names) != len(set(base_names)):
                errs.append(f"{rel_m}: duplicate base classes {base_names}")
            sibling_bases = [b for b in base_names if b in sibling_classes and b != c_node.name]
            if sibling_bases:
                errs.append(
                    f"{rel_m}: forbidden sibling mixin inheritance {sibling_bases} "
                    f"(causes C3 MRO conflicts; assemble siblings in __init__.py or host class)"
                )
            if rel_m.startswith("tools/mixins/") and base_names:
                errs.append(f"{rel_m}: tools micro-mixin must have 0 base classes (found {base_names})")
            if rel_m.startswith("tools/mixins/"):
                for stmt in c_node.body:
                    if isinstance(stmt, ast.AnnAssign) and "Callable" in ast.unparse(stmt.annotation):
                        errs.append(
                            f"{rel_m}:{stmt.lineno}: forbidden ': Callable' attribute on tools mixin "
                            f"(shadows method signatures in MRO; use cls: Any)"
                        )
        defs = [
            n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        if not (1 <= len(defs) <= 4):
            errs.append(f"{rel_m}: expected 1 <= count(def) <= 4, found {len(defs)} ({defs})")
        return errs

    @classmethod
    def collect_stem_and_mixin_ast_issues(
        cls, root_dir: Path, prod_py: List[Path]
    ) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], List[str], List[Path], List[str]]:
        stem_map: Dict[str, List[str]] = {}
        for py_f in prod_py:
            if py_f.exists() and py_f.name != "__init__.py":
                stem_map.setdefault(py_f.stem, []).append(py_f.relative_to(root_dir).as_posix())
        dup_stems = {k: v for k, v in stem_map.items() if len(v) > 1}

        missing_subdirs = [
            d for d in EXPECTED_MIXIN_SUBDIRS
            if not ((root_dir / d).is_dir() and (root_dir / d / "__init__.py").exists())
        ]
        mixin_micro_files = [
            p for m_rel in ("core/mixins", "executors/mixins", "tools/mixins")
            if (root_dir / m_rel).exists()
            for p in sorted((root_dir / m_rel).rglob("*.py"))
            if p.name != "__init__.py"
        ]
        pkg_classes: Dict[Path, Set[str]] = {}
        for mf in mixin_micro_files:
            t = ast.parse(mf.read_text(encoding="utf-8"))
            pkg_classes.setdefault(mf.parent, set()).update(
                n.name for n in t.body if isinstance(n, ast.ClassDef)
            )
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
                elif not (1 <= len(u_defs) <= 4):
                    ast_errors.append(f"{rel_u}: core/utils micro-module must have 1..4 def, found {len(u_defs)}")
        sql_root = root_dir / "core/sql"
        if sql_root.exists():
            from config.settings import CONFIG
            valid_dag_ids = {str(e["id"]) if isinstance(e, dict) else str(e) for e in CONFIG["dag.execution_order"]}
            for flat_sql in sorted(sql_root.glob("*.sql")):
                ast_errors.append(f"{flat_sql.relative_to(root_dir).as_posix()}: flat SQL in core/sql/ forbidden")
            for sub_sql in sorted(sql_root.iterdir()):
                if sub_sql.is_dir() and sub_sql.name not in valid_dag_ids:
                    ast_errors.append(f"{sub_sql.relative_to(root_dir).as_posix()}: SQL dir not in dag.execution_order")
        return stem_map, dup_stems, missing_subdirs, mixin_micro_files, ast_errors
