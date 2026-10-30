# tools/audit_workspace.py
# VERSION ID: 02

import argparse
from pathlib import Path
import sys
from typing import List, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import CONFIG
from core.utils.utils_logging_cli import get_latest_doc_version
from core.utils.utils_stats import format_ascii_table
from tools.utils_audit_workspace import (
    EXPECTED_MIXIN_SUBDIRS,
    LEGACY_FILES_TO_ELIMINATE,
    collect_line_and_header_issues,
    collect_stem_and_mixin_ast_issues,
    collect_stray_files,
)

__all__ = [
    "LEGACY_FILES_TO_ELIMINATE",
    "EXPECTED_MIXIN_SUBDIRS",
    "run_workspace_audit",
]


def run_workspace_audit(root_dir: Path = Path("."), clean_stray: bool = False) -> int:
    """
    [GLOBAL-ARC-31] & [TOOL-DEVEX-01] Comprehensive workspace audit verifying:
    1) Elimination of legacy flat files and root-level flat mixins,
    2) Global module stem uniqueness across production packages,
    3) Target mixin subpackages and __init__.py presence,
    4) Micro-mixin AST function count bounds (1 <= def <= 2),
    5) INI-driven fractal line-count ceilings,
    6) Strict 2-line path and VERSION ID headers across all project files.
    """
    max_prod = int(CONFIG["global.fractal_max_lines_prod"])
    max_sql_helper = int(CONFIG["global.fractal_max_lines_sql_and_helpers"])
    max_test = int(CONFIG["global.fractal_max_lines_test"])

    stray_files, cleaned_files = collect_stray_files(root_dir, clean_stray=clean_stray)
    prod_py: List[Path] = (
        ([root_dir / "main.py"] if (root_dir / "main.py").exists() else [])
        + [
            p
            for d in ("config", "core", "executors", "tools")
            if (root_dir / d).exists()
            for p in sorted((root_dir / d).rglob("*.py"))
        ]
    )

    stem_map, dup_stems, missing_subdirs, mixin_micro_files, ast_errors = (
        collect_stem_and_mixin_ast_issues(root_dir, prod_py)
    )
    line_violations, header_targets, header_errors = collect_line_and_header_issues(
        root_dir, prod_py, max_prod, max_sql_helper, max_test
    )

    latest_ver = get_latest_doc_version(root_dir / "docs")
    total_legacy = len(LEGACY_FILES_TO_ELIMINATE)
    total_subdirs = len(EXPECTED_MIXIN_SUBDIRS)

    summary_rows: List[Tuple[str, ...]] = [
        (
            "1. Legacy / Flat Mixins Eliminated",
            f"{total_legacy - len(stray_files)}/{total_legacy} purged",
            "OK" if not stray_files else f"FAIL ({len(stray_files)} left)",
        ),
        (
            "2. Duplicate Module Stems",
            f"{len(stem_map)} unique stems",
            "OK" if not dup_stems else f"FAIL ({len(dup_stems)} dup)",
        ),
        (
            "3. Target Mixin Subpackages & __init__",
            f"{total_subdirs - len(missing_subdirs)}/{total_subdirs} subdirs",
            "OK" if not missing_subdirs else f"FAIL ({len(missing_subdirs)} missing)",
        ),
        (
            "4. Micro-Mixin AST (1 <= def <= 2)",
            f"{len(mixin_micro_files)} micro-mixin files",
            "OK" if not ast_errors else f"FAIL ({len(ast_errors)})",
        ),
        (
            "5. Fractal Line-Count Ceilings",
            f"Prod<={max_prod}, SQL/Hlp<={max_sql_helper}, Test<={max_test}",
            "OK" if not line_violations else f"FAIL ({len(line_violations)})",
        ),
        (
            "6. 2-Line Headers & Path Alignment",
            f"{len(header_targets)} files verified",
            "OK" if not header_errors else f"FAIL ({len(header_errors)})",
        ),
    ]

    print("=" * 95)
    print(f"🔍 GEO-ETL WORKSPACE & REFACTORING AUDIT REPORT (Version: {latest_ver})")
    print("=" * 95)
    if cleaned_files:
        print(f"🧹 Auto-cleaned stray files: {', '.join(cleaned_files)}\n")
    print(format_ascii_table(("Audit Dimension", "Scope / Metric", "Status"), summary_rows))

    all_issues = (
        [f"[STRAY FILE] {p.relative_to(root_dir).as_posix()}" for p in stray_files]
        + [f"[DUPLICATE STEM] {k}: {v}" for k, v in dup_stems.items()]
        + [f"[MISSING SUBDIR] {d}" for d in missing_subdirs]
        + [f"[MIXIN AST] {e}" for e in ast_errors]
        + [f"[LINE CEILING] {e}" for e in line_violations]
        + [f"[HEADER] {e}" for e in header_errors]
    )
    if all_issues:
        print("\n❌ DETAILED ANOMALIES:")
        for issue in all_issues:
            print(f"  - {issue}")
        return 1

    print(
        "\n✅ 100% WORKSPACE INTEGRITY VERIFIED "
        "(Zero stray files, zero duplicates, all headers & limits compliant)."
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Audit workspace headers, directories, duplicates, and fractal limits."
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Automatically delete lingering legacy flat files.",
    )
    args = parser.parse_args()
    sys.exit(run_workspace_audit(clean_stray=args.clean))