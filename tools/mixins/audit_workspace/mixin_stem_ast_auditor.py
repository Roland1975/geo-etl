# tools/mixins/audit_workspace/mixin_stem_ast_auditor.py

import ast
import csv
from pathlib import Path
import re
from typing import Dict, List, Set, Tuple
import yaml

from tools.mixins.audit_workspace.mixin_stray_scanner import EXPECTED_MIXIN_SUBDIRS

_TAG_7L_RE = re.compile(r"\[((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_.-]+)\]")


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

        missing_subdirs = [d for d in EXPECTED_MIXIN_SUBDIRS if not ((root_dir / d).is_dir() and (root_dir / d / "__init__.py").exists())]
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
        if not (root_dir / "config/ini/00_global.ini").exists() or not (root_dir / "Makefile").exists():
            return []
        from config.settings import load_config
        from core.parquet_contracts import ParquetContractValidator

        issues: List[str] = []
        cfg = load_config(apply_override=False)
        docs_dir = root_dir / "docs"
        ver_dirs = sorted(d.name for d in docs_dir.glob("v*.*") if d.is_dir()) if docs_dir.exists() else []
        if not ver_dirs:
            return issues
        ver = ver_dirs[-1]
        pipe_dir, specs_dir = docs_dir / ver / "yaml/pipeline", docs_dir / ver / "yaml/specs"
        dag_ids = [str(e["id"]) if isinstance(e, dict) else str(e) for e in cfg["dag.execution_order"]]
        for sid in dag_ids:
            yf = pipe_dir / f"{sid}.yaml"
            y_data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {} if yf.exists() else {}
            y_keys = {str(ko.get("key", "")).strip() for st in y_data.get("steps", []) for ko in st.get("ini_keys", []) if isinstance(ko, dict)}
            has_wc = any("[" in k for k in y_keys)
            for k in cfg.keys():
                if not k.startswith(f"{sid}.") or k == f"{sid}.executor" or (k.startswith(f"{sid}.load_") and k.endswith("_current_run")):
                    continue
                if k not in y_keys and not (has_wc and (sid == "ingest_overture_transit" or k.endswith("_filter_values"))):
                    issues.append(f"{sid}.ini -> key '{k}' missing from {yf.name}")
        req_keys, spec_ids = {"id", "perimeters", "title", "description", "implementation", "test_binding"}, set()
        for sf in sorted(specs_dir.rglob("*.yaml")):
            if sf.name == "00_document.yaml":
                continue
            for sp in (yaml.safe_load(sf.read_text(encoding="utf-8")) or {}).get("specifications", []):
                sp_id = str(sp.get("id", "")).strip()
                spec_ids.add(sp_id)
                if not req_keys.issubset(sp.keys()) or "business_logic" in sp or str(sp.get("test_binding", "N/A")).strip().upper() == "N/A":
                    issues.append(f"{sf.name} [{sp_id}]: invalid spec schema or test_binding=N/A")
        for base in ("config", "core", "executors", "tools", "tests", f"docs/{ver}/yaml", "docs/guides", "docs/missions"):
            bp = root_dir / base
            if bp.exists():
                for f in sorted(bp.rglob("*")):
                    if f.is_file() and f.suffix in (".py", ".sql", ".ini", ".yaml", ".md"):
                        for t in _TAG_7L_RE.findall(f.read_text(encoding="utf-8")):
                            if not t.endswith("-X") and not t.endswith("_X") and t not in spec_ids:
                                issues.append(f"{f.relative_to(root_dir).as_posix()}: unknown/range tag '[{t}]'")
        csv_dir = root_dir / "config/csv"
        if csv_dir.exists():
            csv_rows = {
                cf.name: list(csv.DictReader([ln for ln in cf.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
                for cf in sorted(csv_dir.glob("*.csv"))
            }
            code_blob = "\n".join(
                p.read_text(encoding="utf-8", errors="replace")
                for b in ("core", "executors", "tools/mixins/audit_workspace") if (root_dir / b).exists()
                for p in (root_dir / b).rglob("*") if p.is_file() and p.suffix in (".py", ".sql")
            )
            for cname, rows in csv_rows.items():
                cols = list(rows[0].keys()) if rows else []
                if "contract_ref" not in cols or "code_entrypoint" not in cols:
                    issues.append(f"{cname}: missing contract_ref or code_entrypoint")
                dead_cols = [c for c in cols if c not in code_blob]
                if dead_cols:
                    issues.append(f"{cname}: dead CSV columns {dead_cols}")
            daas_cols = set(ParquetContractValidator.get_super_magnet_index_contract().keys())
            tt_contract = ParquetContractValidator.get_tt_matrix_res12_contract()
            daas_vars = {r["var_name"].strip() for r in csv_rows.get("daas_variables_cfg.csv", [])}
            if not daas_vars.issubset(daas_cols):
                issues.append(f"daas_variables_cfg.csv not subset of super_magnet_index: {sorted(daas_vars - daas_cols)}")
            if [(r["kpi_col_name"].strip(), r["output_dtype"].strip().upper()) for r in csv_rows.get("wide_daas_kpis_cfg.csv", [])] != [(k, v.upper()) for k, v in tt_contract.items()]:
                issues.append("wide_daas_kpis_cfg.csv (kpi_col_name, output_dtype) != res12_tt_matrix contract")
            rt_map = {r["tuple_slug"].strip(): (r["routing_stratum"].strip(), r["quota_group_slug"].strip()) for r in csv_rows.get("routing_tuples_cfg.csv", [])}
            wi_map = {r["tuple_slug"].strip(): (r["routing_stratum"].strip(), r["quota_group_slug"].strip()) for r in csv_rows.get("wide_isochrone_tuples_cfg.csv", [])}
            if rt_map != wi_map:
                issues.append("routing_tuples_cfg.csv != wide_isochrone_tuples_cfg.csv 1:1 bijection mismatch")
            ing_sk = {r["schema_key"].strip() for r in csv_rows.get("ingest_overture_transit_cfg.csv", [])}
            nuis_cols = {r["dist_col_name"].strip() for r in csv_rows.get("local_nuisances_cfg.csv", [])}
            hw_slugs = {r["highway_target_slug"].strip() for r in csv_rows.get("road_magnets_cfg.csv", []) if r["highway_target_slug"].strip() != "NONE"}
            if not nuis_cols.issubset(daas_vars) or not hw_slugs.issubset(rt_map.keys()) or not {r["source_schema"].strip() for r in csv_rows.get("facade_snapping_cfg.csv", [])}.issubset(ing_sk):
                issues.append("Inter-CSV FK graph violation (nuisances/highway_target_slug/source_schema)")
        return issues
