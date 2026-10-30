# tools/utils_audit_workspace.py
# VERSION ID: 01

import ast
from pathlib import Path
from typing import Dict, List, Tuple

from core.utils.utils_logging_cli import get_latest_doc_version
from tools.sync_headers import validate_file_header

LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...] = (
    "core/mixins/mixin_batch_spill.py",
    "core/mixins/mixin_clip_worker.py",
    "core/mixins/mixin_concurrency.py",
    "core/mixins/mixin_context_res10.py",
    "core/mixins/mixin_cube_mappers.py",
    "core/mixins/mixin_cube_super_wide.py",
    "core/mixins/mixin_cube_thematic.py",
    "core/mixins/mixin_introspection.py",
    "core/mixins/mixin_reduce_analytical.py",
    "core/mixins/mixin_reduce_renderers.py",
    "core/mixins/mixin_semantic_filter.py",
    "core/mixins/mixin_super_master.py",
    "core/mixins/mixin_valhalla_worker.py",
    "core/mixins/mixin_wide_lookups.py",
    "core/mixins/mixin_wide_res11.py",
    "executors/mixins/mixin_discovery.py",
    "executors/mixins/mixin_export_audit.py",
    "tools/mixins/gtfs_extract_queries.py",
    "tools/mixins/header_validator.py",
    "tools/mixins/night_cli_runner.py",
    "tools/mixins/night_contract.py",
    "tools/mixins/night_payload.py",
    "tools/mixins/night_settings.py",
    "tools/mixins/toggle_override_builder.py",
    "config/night_missions.yaml",
)

EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "core/mixins/base_processor",
    "core/mixins/base_mapreduce",
    "core/mixins/build_entity_clipped_store",
    "core/mixins/build_feature_store",
    "core/mixins/build_isochrones",
    "core/mixins/build_super_entity_store",
    "core/mixins/base_wide_context",
    "core/mixins/build_context_store_res10",
    "core/mixins/build_wide_feature_table_res11",
    "core/mixins/map_res8_cube",
    "core/mixins/reduce_res8_reports",
    "executors/mixins/base_executor",
    "tools/mixins/build_transit_baseline",
    "tools/mixins/sync_headers",
    "tools/mixins/toggle_aliases",
    "tools/mixins/night_auditor",
)


def collect_stray_files(root_dir: Path, clean_stray: bool = False) -> Tuple[List[Path], List[str]]:
    """[GLOBAL-ARC-31] Detects and optionally deletes lingering legacy or root-level flat mixin files."""
    stray: List[Path] = [root_dir / p for p in LEGACY_FILES_TO_ELIMINATE if (root_dir / p).exists()]
    for m_rel in ("core/mixins", "executors/mixins", "tools/mixins"):
        m_root = root_dir / m_rel
        if m_root.exists():
            for flat_f in sorted(m_root.glob("*.py")):
                if flat_f.name != "__init__.py" and flat_f not in stray:
                    stray.append(flat_f)

    cleaned: List[str] = []
    if clean_stray and stray:
        for sf in list(stray):
            rel_s = sf.relative_to(root_dir).as_posix()
            sf.unlink(missing_ok=True)
            cleaned.append(rel_s)
        stray = [p for p in stray if p.exists()]
    return stray, cleaned


def collect_stem_and_mixin_ast_issues(
    root_dir: Path, prod_py: List[Path]
) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], List[str], List[Path], List[str]]:
    """[GLOBAL-ARC-31] Audits unique module stems, target mixin subpackages, and 1..2 def AST bounds."""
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
    ast_errors: List[str] = []
    for mf in mixin_micro_files:
        rel_m = mf.relative_to(root_dir).as_posix()
        tree = ast.parse(mf.read_text(encoding="utf-8"), filename=rel_m)
        defs = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        if not (1 <= len(defs) <= 2):
            ast_errors.append(f"{rel_m} ({len(defs)} defs: {defs})")
    return stem_map, dup_stems, missing_subdirs, mixin_micro_files, ast_errors


def collect_line_and_header_issues(
    root_dir: Path, prod_py: List[Path], max_prod: int, max_sql_helper: int, max_test: int
) -> Tuple[List[str], List[Path], List[str]]:
    """[GLOBAL-ARC-31] Verifies fractal line-count ceilings and 2-line VERSION ID headers."""
    sql_files = sorted((root_dir / "core/sql").glob("*.sql")) if (root_dir / "core/sql").exists() else []
    all_test_py = sorted((root_dir / "tests").rglob("*.py")) if (root_dir / "tests").exists() else []
    test_files = [p for p in all_test_py if p.name.startswith("test_")]

    line_violations: List[str] = []
    for fpath, lim in (
        *[(p, max_prod) for p in prod_py],
        *[(p, max_sql_helper) for p in sql_files + [t for t in all_test_py if not t.name.startswith("test_")]],
        *[(p, max_test) for p in test_files],
    ):
        if fpath.exists():
            cnt = len(fpath.read_text(encoding="utf-8").splitlines())
            if cnt > lim:
                line_violations.append(f"{fpath.relative_to(root_dir).as_posix()} ({cnt} > {lim})")

    latest_ver = get_latest_doc_version(root_dir / "docs")
    header_targets = (
        prod_py + all_test_py + sql_files
        + (sorted((root_dir / "makefiles").glob("*.mk")) if (root_dir / "makefiles").exists() else [])
        + (sorted((root_dir / "config").rglob("*.yaml")) if (root_dir / "config").exists() else [])
        + (sorted((root_dir / "config/ini").glob("*.ini")) if (root_dir / "config/ini").exists() else [])
        + (sorted((root_dir / "override").glob("*.ini")) if (root_dir / "override").exists() else [])
        + (sorted((root_dir / "tools/templates").glob("*.j2")) if (root_dir / "tools/templates").exists() else [])
        + (sorted((root_dir / "tools").glob("*.sh")) if (root_dir / "tools").exists() else [])
        + (sorted((root_dir / "docs/guides").glob("*.md")) if (root_dir / "docs/guides").exists() else [])
        + [root_dir / r for r in ("Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml") if (root_dir / r).exists()]
    )
    if (root_dir / f"docs/{latest_ver}/prompt_initio.txt").exists():
        header_targets.append(root_dir / f"docs/{latest_ver}/prompt_initio.txt")
    if (root_dir / f"docs/{latest_ver}/yaml").exists():
        header_targets.extend(sorted((root_dir / f"docs/{latest_ver}/yaml").rglob("*.yaml")))

    header_errors: List[str] = []
    for fpath in header_targets:
        if fpath.exists():
            rel_h = fpath.relative_to(root_dir).as_posix()
            try:
                validate_file_header(rel_h, fpath.read_text(encoding="utf-8"))
            except ValueError as e:
                header_errors.append(str(e))
    return line_violations, header_targets, header_errors