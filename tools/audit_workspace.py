# tools/audit_workspace.py

import argparse, ast, re, sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set, Tuple
import yaml

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool, format_ascii_table
from tools.export_codebase import sync_repo_tree
from tools.mixins.audit_fractal import WorkspaceScannerMixin
from tools.mixins.audit_workspace import (
    CsvFootprintAuditorMixin, CsvSovereigntyAuditorMixin, DocCoherenceAuditorMixin,
    ExceptionAndSignatureAuditorMixin, LineHeaderAuditorMixin, StemAstAuditorMixin, StrayScannerMixin,
)

if TYPE_CHECKING:
    LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...]
    TOOL_MIXIN_SUBDIRS: Tuple[str, ...]
    EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...]
    FORBIDDEN_DEFAULT_SIGNATURES: Dict[Tuple[str, str], Tuple[str, ...]]

_LAZY_EXPORTS = frozenset({"LEGACY_FILES_TO_ELIMINATE", "TOOL_MIXIN_SUBDIRS", "EXPECTED_MIXIN_SUBDIRS", "FORBIDDEN_DEFAULT_SIGNATURES"})


class AuditWorkspaceTool(
    CsvFootprintAuditorMixin, CsvSovereigntyAuditorMixin, DocCoherenceAuditorMixin, ExceptionAndSignatureAuditorMixin,
    LineHeaderAuditorMixin, StemAstAuditorMixin, StrayScannerMixin, BaseCLITool,
):
    """[GLOBAL-ARC-25], [GLOBAL-ARC-27], [GLOBAL-ARC-31] & [TOOL-DEVEX-01] OOP Workspace Integrity Auditor."""

    def _execute_targeted(
        self, ceilings: Dict[str, int], dirty_only: bool, files_filter: Optional[List[str]], rules_path: Optional[Path] = None
    ) -> int:
        if files_filter:
            rel_targets = list(dict.fromkeys(f.strip().replace("\\", "/").lstrip("./") for f in files_filter if f.strip()))
        elif dirty_only:
            rel_targets = sorted(WorkspaceScannerMixin.resolve_dirty_files(self.root_dir))
        else:
            rel_targets = []
        target_paths = [self.root_dir / r for r in rel_targets if not ({"modules", "orchestrator"} & set(Path(r).parts)) and (self.root_dir / r).is_file()]
        target_rels = [(p, p.relative_to(self.root_dir).as_posix()) for p in target_paths]
        line_err, hdr_err = self.collect_targeted_line_and_header_issues(self.root_dir, target_paths, ceilings)
        ast_err: List[str] = []
        yaml_err: List[str] = []
        utils_root, sql_root = self.root_dir / "core/utils", self.root_dir / "core/sql"
        for p, rel in target_rels:
            if p.suffix == ".py" and p.name != "__init__.py" and rel.startswith(("core/mixins/", "executors/mixins/", "tools/mixins/")):
                sibling_classes: Set[str] = set()
                for sib in sorted(p.parent.glob("*.py")):
                    if sib.name != "__init__.py":
                        s_tree = ast.parse(sib.read_text(encoding="utf-8"), filename=sib.name)
                        sibling_classes.update(n.name for n in s_tree.body if isinstance(n, ast.ClassDef))
                ast_err.extend(self._audit_single_mixin_ast(p, rel, sibling_classes))
            elif p.suffix == ".py" and p.name != "__init__.py" and rel.startswith("core/utils/"):
                u_tree = ast.parse(p.read_text(encoding="utf-8"), filename=rel)
                u_defs = [n.name for n in ast.walk(u_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                if p.parent == utils_root:
                    if u_defs:
                        ast_err.append(f"{rel}: facade must have 0 def, found {u_defs}")
                else:
                    if not (1 <= len(u_defs) <= 4):
                        ast_err.append(f"{rel}: core/utils micro-module must have 1..4 def, found {len(u_defs)}")
                    u_nested = sorted({(c.lineno, c.name) for fn in ast.walk(u_tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))})
                    if u_nested:
                        ast_err.append(f"{rel}: forbidden nested def/async def ({[f'{n}:{ln}' for ln, n in u_nested]})")
            elif p.suffix == ".sql" and p.parent == sql_root:
                ast_err.append(f"{rel}: flat SQL in core/sql/ forbidden")
            elif p.suffix in (".yaml", ".yml"):
                try:
                    yaml.safe_load(p.read_text(encoding="utf-8"))
                except yaml.YAMLError as exc:
                    yaml_err.append(f"{rel}: invalid YAML syntax ({exc})")
        target_prod_py = [p for p, rel in target_rels if p.suffix == ".py" and (rel == "main.py" or rel.startswith(("config/", "core/", "executors/", "tools/")))]
        target_all_py = target_prod_py + [p for p, rel in target_rels if p.suffix == ".py" and rel.startswith("tests/")]
        target_inis = {rel for p, rel in target_rels if p.suffix == ".ini" and rel.startswith("config/ini/")}
        ini_err = [e for e in self.collect_ini_hygiene_issues(self.root_dir, ceilings["INI"]) if e.split(":", 1)[0] in target_inis] if target_inis else []
        raise_err, sig_err = self.collect_untagged_raises_and_defaults(self.root_dir, target_prod_py, rules_path=rules_path)
        imp_err = self.collect_ast_unused_imports_issues(self.root_dir, target_all_py)
        issues = (
            [f"[MIXIN AST] {e}" for e in ast_err] + [f"[LINE CEILING] {e}" for e in line_err]
            + [f"[HEADER] {e}" for e in hdr_err] + [f"[INI HYGIENE] {e}" for e in ini_err]
            + [f"[YAML SYNTAX] {e}" for e in yaml_err] + [f"[UNTAGGED RAISE] {e}" for e in raise_err]
            + [f"[SIGNATURE / SQL] {e}" for e in sig_err] + [f"[UNUSED IMPORT] {e}" for e in imp_err]
        )
        if issues:
            print("❌ DETAILED TARGETED ANOMALIES:\n" + "\n".join(f"  - {i}" for i in issues))
            return 1
        print(f"✅ TARGETED WORKSPACE AUDIT OK ({len(target_paths)} file(s) verified).")
        return 0

    def execute(
        self, clean_stray: bool = False, dirty_only: bool = False, files_filter: Optional[List[str]] = None, rules_path: Optional[Path] = None
    ) -> int:
        max_prod = int(self.config["global.fractal_max_lines_prod"])
        max_sql = int(self.config["global.fractal_max_lines_sql_and_helpers"])
        max_test = int(self.config["global.fractal_max_lines_test"])
        max_tools = int(self.config["global.fractal_max_lines_tools"])
        max_ini = int(self.config["global.fractal_max_lines_ini"])
        max_conftest = int(self.config["fractal_limits.max_lines_conftest"])
        max_yaml_spec = int(self.config["fractal_limits.max_lines_yaml_spec"])
        ceilings: Dict[str, int] = {
            "PROD": max_prod, "SQL": max_sql, "TEST": max_test, "TOOL": max_tools,
            "INI": max_ini, "CONFTEST": max_conftest, "YAML_SPEC": max_yaml_spec,
        }
        if dirty_only or files_filter is not None:
            return self._execute_targeted(ceilings, dirty_only=dirty_only, files_filter=files_filter, rules_path=rules_path)
        stray_f, cleaned_f = self.collect_stray_files(self.root_dir, clean_stray=clean_stray, rules_path=rules_path)
        prod_py: List[Path] = (
            ([self.root_dir / "main.py"] if (self.root_dir / "main.py").exists() else [])
            + [
                p for d in ("config", "core", "executors", "tools")
                if (self.root_dir / d).exists()
                for p in sorted((self.root_dir / d).rglob("*.py"))
            ]
        )
        stem_map, dup_stems, miss_sub, mixin_f, ast_err = self.collect_stem_and_mixin_ast_issues(
            self.root_dir, prod_py, rules_path=rules_path
        )
        line_err, hdr_targets, hdr_err = self.collect_line_and_header_issues(
            self.root_dir, prod_py, max_prod, max_sql, max_test, max_tools, max_conftest, max_yaml_spec
        )
        tree_err = self.collect_repo_tree_drift_issues(self.root_dir)
        if clean_stray and tree_err and (self.root_dir / "Makefile").exists():
            sync_repo_tree(self.root_dir)
            tree_err = self.collect_repo_tree_drift_issues(self.root_dir)
        ini_err = self.collect_ini_hygiene_issues(self.root_dir, max_ini_lines=max_ini)
        raise_err, sig_err = self.collect_untagged_raises_and_defaults(self.root_dir, prod_py, rules_path=rules_path)
        all_py = prod_py + (sorted((self.root_dir / "tests").rglob("*.py")) if (self.root_dir / "tests").exists() else [])
        imp_err = self.collect_ast_unused_imports_issues(self.root_dir, all_py)
        graph_err = self.collect_traceability_graph_issues(self.root_dir, rules_path=rules_path)
        ssot7_err = self.collect_ssot_7layers_alignment_issues(self.root_dir)
        csv_sov_err = self.collect_csv_column_coverage_and_fk_issues(self.root_dir, rules_path=rules_path)
        csv_fb_err = self.collect_csv_silent_fallback_issues(self.root_dir)
        doc_coh_err = self.collect_doc_coherence_issues(self.root_dir)
        from config.settings import load_config
        has_local_ini = any((self.root_dir / "config/ini" / n).exists() for n in ("global_dags.ini", "00_global.ini"))
        sub_cfg = load_config(ini_dir_name=(self.root_dir.resolve() / "config/ini").as_posix(), apply_override=False) if has_local_ini else self.config
        tot_leg = len(self._load_stray_rules(self.root_dir, rules_path=rules_path)[0])
        tot_sub = len(self.resolve_expected_mixin_subdirs(sub_cfg, root_dir=self.root_dir, rules_path=rules_path))
        rows: List[Tuple[str, ...]] = [
            ("1. Legacy / Flat Mixins Eliminated", f"{tot_leg - len(stray_f)}/{tot_leg} purged", "OK" if not stray_f else f"FAIL ({len(stray_f)})"),
            ("2. Duplicate Module Stems", f"{len(stem_map)} unique stems", "OK" if not dup_stems else f"FAIL ({len(dup_stems)})"),
            ("3. Target Mixin Subpackages & __init__", f"{tot_sub - len(miss_sub)}/{tot_sub} subdirs", "OK" if not miss_sub else f"FAIL ({len(miss_sub)})"),
            ("4. Orthogonal Mixin & core/utils AST", f"{len(mixin_f)} micro-mixins audited", "OK" if not ast_err else f"FAIL ({len(ast_err)})"),
            ("5. Fractal Line-Count & INI Hygiene", f"Prod<={max_prod}, SQL<={max_sql}, Tools<={max_tools}", "OK" if not (line_err or ini_err) else f"FAIL ({len(line_err) + len(ini_err)})"),
            ("6. 1-Line Headers & AST Repo Tree Sync", f"{len(hdr_targets)} files verified", "OK" if not (hdr_err or tree_err) else f"FAIL ({len(hdr_err) + len(tree_err)})"),
            ("7. Tagged Raises, Signatures & AST Imports", f"{len(all_py)} py files audited", "OK" if not (raise_err or sig_err or imp_err) else f"FAIL ({len(raise_err) + len(sig_err) + len(imp_err)})"),
            ("8. End-to-End 7-Layer SSOT Graph", "INI/CSV/Contracts/Specs/Tags/SQL", "OK" if not (graph_err or ssot7_err) else f"FAIL ({len(graph_err) + len(ssot7_err)})"),
            ("9. CSV Sovereignty & Doc Coherence", "Scoped CSV/FK/AST/SQL/Docs", "OK" if not (csv_sov_err or csv_fb_err or doc_coh_err) else f"FAIL ({len(csv_sov_err) + len(csv_fb_err) + len(doc_coh_err)})"),
        ]
        print("=" * 95 + f"\n🔍 GEO-ETL WORKSPACE & REFACTORING AUDIT REPORT (Build: {self.get_current_build_id()})\n" + "=" * 95)
        if cleaned_f:
            print(f"🧹 Auto-cleaned stray files: {', '.join(cleaned_f)}\n")
        print(format_ascii_table(("Audit Dimension", "Scope / Metric", "Status"), rows))
        issues = (
            [f"[STRAY FILE] {p.relative_to(self.root_dir).as_posix()}" for p in stray_f]
            + [f"[DUPLICATE STEM] {k}: {v}" for k, v in dup_stems.items()]
            + [f"[MISSING SUBDIR] {d}" for d in miss_sub] + [f"[MIXIN AST] {e}" for e in ast_err]
            + [f"[LINE CEILING] {e}" for e in line_err] + [f"[INI HYGIENE] {e}" for e in ini_err]
            + [f"[HEADER] {e}" for e in hdr_err] + [f"[REPO TREE DRIFT] {e}" for e in tree_err]
            + [f"[UNTAGGED RAISE] {e}" for e in raise_err] + [f"[SIGNATURE / SQL] {e}" for e in sig_err]
            + [f"[UNUSED IMPORT] {e}" for e in imp_err] + [f"[GRAPH DRIFT] {e}" for e in graph_err]
            + [f"[SSOT 7-LAYER] {e}" for e in ssot7_err] + [f"[CSV SOVEREIGNTY] {e}" for e in csv_sov_err]
            + [f"[CSV SILENT FALLBACK] {e}" for e in csv_fb_err] + [f"[DOC COHERENCE] {e}" for e in doc_coh_err]
        )
        if issues:
            print("\n❌ DETAILED ANOMALIES:\n" + "\n".join(f"  - {i}" for i in issues))
            return 1
        print("\n✅ 100% WORKSPACE INTEGRITY VERIFIED.")
        return 0


def run_workspace_audit(
    root_dir: Path = Path("."), clean_stray: bool = False, dirty_only: bool = False,
    files_filter: Optional[List[str]] = None, rules_path: Optional[Path] = None,
) -> int:
    return AuditWorkspaceTool(root_dir=root_dir).execute(clean_stray=clean_stray, dirty_only=dirty_only, files_filter=files_filter, rules_path=rules_path)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit workspace headers, directories, and fractal limits.")
    for flg in ("--clean", "--dirty"):
        parser.add_argument(flg, action="store_true")
    for flg in ("--files", "--root-dir", "--rules-path"):
        parser.add_argument(flg, type=str, default=None)
    args = parser.parse_args(argv)
    files_list = [f.strip() for f in re.split(r"[\s,]+", str(args.files).strip()) if f.strip()] if args.files else None
    return run_workspace_audit(
        root_dir=Path(args.root_dir) if args.root_dir else Path("."), clean_stray=bool(args.clean),
        dirty_only=bool(args.dirty), files_filter=files_list, rules_path=Path(args.rules_path) if args.rules_path else None,
    )


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        import tools.mixins.audit_workspace as audit_workspace_pkg
        return getattr(audit_workspace_pkg, name)
    raise AttributeError(f"[GLOBAL-ARC-31] module '{__name__}' has no attribute '{name}'")


def __dir__() -> List[str]:
    return sorted(set(globals().keys()) | set(_LAZY_EXPORTS))


__all__ = ["AuditWorkspaceTool", "LEGACY_FILES_TO_ELIMINATE", "TOOL_MIXIN_SUBDIRS", "EXPECTED_MIXIN_SUBDIRS", "FORBIDDEN_DEFAULT_SIGNATURES", "run_workspace_audit", "main"]


if __name__ == "__main__":
    sys.exit(main())