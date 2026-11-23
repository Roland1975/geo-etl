# tools/audit_workspace.py

import argparse
from pathlib import Path
import sys
from typing import List, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.export_codebase import sync_repo_tree
from tools.mixins.audit_workspace import (
    EXPECTED_MIXIN_SUBDIRS,
    LEGACY_FILES_TO_ELIMINATE,
    CsvSovereigntyAuditorMixin,
    ExceptionAndSignatureAuditorMixin,
    LineHeaderAuditorMixin,
    StemAstAuditorMixin,
    StrayScannerMixin,
)


class AuditWorkspaceTool(
    CsvSovereigntyAuditorMixin,
    ExceptionAndSignatureAuditorMixin,
    LineHeaderAuditorMixin,
    StemAstAuditorMixin,
    StrayScannerMixin,
    BaseCLITool,
):
    """[GLOBAL-ARC-25], [GLOBAL-ARC-27], [GLOBAL-ARC-31] & [TOOL-DEVEX-01] OOP Workspace Integrity Auditor."""

    def execute(self, clean_stray: bool = False) -> int:
        max_prod = int(self.config["global.fractal_max_lines_prod"])
        max_sql = int(self.config["global.fractal_max_lines_sql_and_helpers"])
        max_test = int(self.config["global.fractal_max_lines_test"])
        max_tools = int(self.config["global.fractal_max_lines_tools"])
        max_ini = int(self.config["global.fractal_max_lines_ini"])
        max_conftest = int(self.config["fractal_limits.max_lines_conftest"])
        max_yaml_spec = int(self.config["fractal_limits.max_lines_yaml_spec"])
        stray_f, cleaned_f = self.collect_stray_files(self.root_dir, clean_stray=clean_stray)
        prod_py: List[Path] = (
            ([self.root_dir / "main.py"] if (self.root_dir / "main.py").exists() else [])
            + [
                p for d in ("config", "core", "executors", "tools")
                if (self.root_dir / d).exists()
                for p in sorted((self.root_dir / d).rglob("*.py"))
            ]
        )
        stem_map, dup_stems, miss_sub, mixin_f, ast_err = self.collect_stem_and_mixin_ast_issues(
            self.root_dir, prod_py
        )
        line_err, hdr_targets, hdr_err = self.collect_line_and_header_issues(
            self.root_dir, prod_py, max_prod, max_sql, max_test, max_tools, max_conftest, max_yaml_spec
        )
        tree_err = self.collect_repo_tree_drift_issues(self.root_dir)
        if clean_stray and tree_err and (self.root_dir / "Makefile").exists():
            sync_repo_tree(self.root_dir)
            tree_err = self.collect_repo_tree_drift_issues(self.root_dir)
        ini_err = self.collect_ini_hygiene_issues(self.root_dir, max_ini_lines=max_ini)
        raise_err, sig_err = self.collect_untagged_raises_and_defaults(self.root_dir, prod_py)
        all_py = prod_py + (sorted((self.root_dir / "tests").rglob("*.py")) if (self.root_dir / "tests").exists() else [])
        imp_err = self.collect_ast_unused_imports_issues(self.root_dir, all_py)
        graph_err = self.collect_traceability_graph_issues(self.root_dir)
        ssot7_err = self.collect_ssot_7layers_alignment_issues(self.root_dir)
        csv_sov_err = self.collect_csv_column_coverage_and_fk_issues(self.root_dir)
        csv_fb_err = self.collect_csv_silent_fallback_issues(self.root_dir)
        doc_coh_err = self.collect_doc_coherence_issues(self.root_dir)
        tot_leg, tot_sub = len(LEGACY_FILES_TO_ELIMINATE), len(EXPECTED_MIXIN_SUBDIRS)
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
        print("=" * 95 + f"\n🔍 GEO-ETL WORKSPACE & REFACTORING AUDIT REPORT (Version: {self.get_latest_version()})\n" + "=" * 95)
        if cleaned_f:
            print(f"🧹 Auto-cleaned stray files: {', '.join(cleaned_f)}\n")
        print(format_ascii_table(("Audit Dimension", "Scope / Metric", "Status"), rows))
        issues = (
            [f"[STRAY FILE] {p.relative_to(self.root_dir).as_posix()}" for p in stray_f]
            + [f"[DUPLICATE STEM] {k}: {v}" for k, v in dup_stems.items()]
            + [f"[MISSING SUBDIR] {d}" for d in miss_sub] + [f"[MIXIN AST] {e}" for e in ast_err]
            + [f"[LINE CEILING] {e}" for e in line_err] + [f"[INI HYGIENE] {e}" for e in ini_err]
            + [f"[HEADER] {e}" for e in hdr_err] + [f"[REPO TREE DRIFT] {e}" for e in tree_err]
            + [f"[UNTAGGED RAISE] {e}" for e in raise_err]
            + [f"[SIGNATURE / SQL] {e}" for e in sig_err]
            + [f"[UNUSED IMPORT] {e}" for e in imp_err]
            + [f"[GRAPH DRIFT] {e}" for e in graph_err]
            + [f"[SSOT 7-LAYER] {e}" for e in ssot7_err]
            + [f"[CSV SOVEREIGNTY] {e}" for e in csv_sov_err]
            + [f"[CSV SILENT FALLBACK] {e}" for e in csv_fb_err]
            + [f"[DOC COHERENCE] {e}" for e in doc_coh_err]
        )
        if issues:
            print("\n❌ DETAILED ANOMALIES:\n" + "\n".join(f"  - {i}" for i in issues))
            return 1
        print("\n✅ 100% WORKSPACE INTEGRITY VERIFIED.")
        return 0


def run_workspace_audit(root_dir: Path = Path("."), clean_stray: bool = False) -> int:
    return AuditWorkspaceTool(root_dir=root_dir).execute(clean_stray=clean_stray)


__all__ = ["AuditWorkspaceTool", "LEGACY_FILES_TO_ELIMINATE", "EXPECTED_MIXIN_SUBDIRS", "run_workspace_audit"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Audit workspace headers, directories, and fractal limits.")
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()
    sys.exit(run_workspace_audit(clean_stray=args.clean))