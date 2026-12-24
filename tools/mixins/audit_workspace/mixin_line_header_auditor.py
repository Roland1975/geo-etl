# tools/mixins/audit_workspace/mixin_line_header_auditor.py

import os
from pathlib import Path
from typing import Dict, List, Tuple

from tools.base_tool import resolve_ssot_dir
from tools.export_codebase import EXCLUDED_DIRS, EXCLUDED_EXTS, EXCLUDED_FILES, ExportCodebaseTool
from tools.mixins.audit_fractal import WorkspaceScannerMixin
from tools.sync_headers import validate_file_header


class LineHeaderAuditorMixin:
    """[GLOBAL-ARC-31] Verifies fractal line-count ceilings (including recursive core/sql/**/*.sql), 1-line headers, and AST repo tree sync."""

    @staticmethod
    def collect_repo_tree_drift_issues(root_dir: Path) -> List[str]:
        tree_file = root_dir / "tmp/repo_tree.txt"
        has_makefile = (root_dir / "Makefile").exists()
        if not tree_file.exists() and not has_makefile:
            return []
        if not tree_file.exists():
            return ["tmp/repo_tree.txt: missing AST repository tree file (run 'make tree')"]
        raw = tree_file.read_text(encoding="utf-8", errors="replace")
        if "[PROJECT DIRECTORY TREE]" not in raw:
            return ["tmp/repo_tree.txt: missing '[PROJECT DIRECTORY TREE]' section header"]
        body = raw.split("[PROJECT DIRECTORY TREE]", 1)[1]
        top_lines = [
            ln.rstrip()
            for ln in body.splitlines()
            if ln.strip() and not ln.startswith((" ", "="))
        ]
        bad_fmt = [ln for ln in top_lines if not (" [" in ln and "/" in ln)]
        if bad_fmt:
            return [
                f"tmp/repo_tree.txt: missing AST '[NL / MAXL]' counter format on {len(bad_fmt)} line(s) (e.g. {bad_fmt[0]!r})"
            ]
        tree_files = [ln.split(" [", 1)[0].strip() for ln in top_lines]
        if root_dir.resolve() == Path(".").resolve():
            ssot_sub = resolve_ssot_dir(root_dir).name
            expected_files = ExportCodebaseTool.get_physical_files(ssot_sub)
        else:
            expected_files = []
            for r, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
                rel_r = "" if os.path.relpath(r, root_dir) == "." else os.path.relpath(r, root_dir)
                for f in files:
                    if f in EXCLUDED_FILES or any(f.endswith(ext) for ext in EXCLUDED_EXTS):
                        continue
                    expected_files.append(os.path.join(rel_r, f).replace("\\", "/").lstrip("/"))
            expected_files.sort()
        missing = sorted(set(expected_files) - set(tree_files))
        extra = sorted(set(tree_files) - set(expected_files))
        if missing or extra or tree_files != sorted(tree_files):
            return [
                f"tmp/repo_tree.txt out of sync with disk (missing={missing[:5]}, extra={extra[:5]}, sorted={tree_files == sorted(tree_files)})"
            ]
        return []

    @staticmethod
    def collect_line_and_header_issues(
        root_dir: Path,
        prod_py: List[Path],
        max_prod: int,
        max_sql_helper: int,
        max_test: int,
        max_tools: int,
        max_conftest: int,
        max_yaml_spec: int,
    ) -> Tuple[List[str], List[Path], List[str]]:
        prod_py = [p for p in prod_py if not ({"modules", "orchestrator"} & set(p.relative_to(root_dir).parts))]
        sql_files = (
            sorted((root_dir / "core/sql").rglob("*.sql"))
            if (root_dir / "core/sql").exists() else []
        )
        all_test_py = (
            sorted((root_dir / "tests").rglob("*.py"))
            if (root_dir / "tests").exists() else []
        )
        tools_root = (root_dir / "tools").resolve()
        ssot_dir = resolve_ssot_dir(root_dir)
        conftest_p = root_dir / "tests/conftest.py"
        spec_yamls = (
            sorted((ssot_dir / "yaml/specs").rglob("*.yaml"))
            if (ssot_dir / "yaml/specs").exists() else []
        )

        line_violations: List[str] = []
        for fpath, lim in (
            *[
                (p, max_tools if p.resolve().is_relative_to(tools_root) else max_prod)
                for p in prod_py
            ],
            *[(p, max_sql_helper) for p in sql_files],
            *[(p, max_test) for p in all_test_py],
            *([(conftest_p, max_conftest)] if conftest_p.exists() else []),
            *[(p, max_yaml_spec) for p in spec_yamls],
        ):
            if fpath.exists():
                cnt = len(fpath.read_text(encoding="utf-8").splitlines())
                if cnt > lim:
                    line_violations.append(
                        f"{fpath.relative_to(root_dir).as_posix()} ({cnt} > {lim})"
                    )

        header_targets = (
            prod_py + all_test_py + sql_files
            + (sorted((root_dir / "makefiles").glob("*.mk")) if (root_dir / "makefiles").exists() else [])
            + (sorted((root_dir / "config").rglob("*.yaml")) if (root_dir / "config").exists() else [])
            + (sorted((root_dir / "config/ini").glob("*.ini")) if (root_dir / "config/ini").exists() else [])
            + (sorted((root_dir / "config/csv").glob("*.csv")) if (root_dir / "config/csv").exists() else [])
            + (sorted((root_dir / "override").glob("*.ini")) if (root_dir / "override").exists() else [])
            + (sorted((root_dir / "tools/templates").glob("*.j2")) if (root_dir / "tools/templates").exists() else [])
            + (sorted((root_dir / "tools").glob("*.sh")) if (root_dir / "tools").exists() else [])
            + (sorted((root_dir / "docs/guides").rglob("*.md")) if (root_dir / "docs/guides").exists() else [])
            + (sorted((root_dir / "docs/architecture").rglob("*.md")) if (root_dir / "docs/architecture").exists() else [])
            + (sorted((root_dir / "docs/missions").glob("*.md")) if (root_dir / "docs/missions").exists() else [])
            + [
                root_dir / r
                for r in ("Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml")
                if (root_dir / r).exists()
            ]
        )
        if (ssot_dir / "prompt_initio.txt").exists():
            header_targets.append(ssot_dir / "prompt_initio.txt")
        if (ssot_dir / "yaml").exists():
            header_targets.extend(sorted((ssot_dir / "yaml").rglob("*.yaml")))
        header_targets = [p for p in header_targets if not ({"modules", "orchestrator"} & set(p.relative_to(root_dir).parts))]

        header_errors: List[str] = []
        for fpath in header_targets:
            if fpath.exists():
                rel_h = fpath.relative_to(root_dir).as_posix()
                try:
                    validate_file_header(rel_h, fpath.read_text(encoding="utf-8"))
                except ValueError as e:
                    header_errors.append(str(e))
        return line_violations, header_targets, header_errors

    @staticmethod
    def collect_targeted_line_and_header_issues(
        root_dir: Path,
        target_paths: List[Path],
        ceilings: Dict[str, int],
    ) -> Tuple[List[str], List[str]]:
        line_violations: List[str] = []
        header_errors: List[str] = []
        root_governed = {"Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml"}
        for fpath in target_paths:
            if not fpath.is_file():
                continue
            rel_parts = fpath.relative_to(root_dir).parts
            if any(part in EXCLUDED_DIRS for part in rel_parts):
                continue
            rel = fpath.relative_to(root_dir).as_posix()
            content = fpath.read_text(encoding="utf-8", errors="replace")
            cat = WorkspaceScannerMixin.classify_fractal_category(rel)
            if cat is not None and cat in ceilings:
                cnt = len(content.splitlines())
                if cnt > ceilings[cat]:
                    line_violations.append(f"{rel} ({cnt} > {ceilings[cat]})")
            is_governed = (
                rel == "main.py"
                or (rel.endswith(".py") and rel.startswith(("config/", "core/", "executors/", "tools/", "tests/")))
                or (rel.startswith("core/sql/") and rel.endswith(".sql"))
                or (rel.startswith("makefiles/") and rel.endswith(".mk") and rel.count("/") == 1)
                or (rel.startswith("config/") and rel.endswith(".yaml"))
                or (rel.startswith("config/ini/") and rel.endswith(".ini") and rel.count("/") == 2)
                or (rel.startswith("config/csv/") and rel.endswith(".csv") and rel.count("/") == 2)
                or (rel.startswith("override/") and rel.endswith(".ini") and rel.count("/") == 1)
                or (rel.startswith("tools/templates/") and rel.endswith(".j2") and rel.count("/") == 2)
                or (rel.startswith("tools/") and rel.endswith(".sh") and rel.count("/") == 1)
                or (rel.startswith(("docs/guides/", "docs/architecture/")) and rel.endswith(".md"))
                or (rel.startswith("docs/missions/") and rel.endswith(".md") and rel.count("/") == 2)
                or rel in root_governed
                or (
                    rel.startswith(("docs/ssot/", "docs/v"))
                    and (
                        (rel.endswith("/prompt_initio.txt") and rel.count("/") == 2)
                        or ("/yaml/" in rel and rel.endswith(".yaml"))
                    )
                )
            )
            if is_governed:
                try:
                    validate_file_header(rel, content)
                except ValueError as e:
                    header_errors.append(str(e))
        return line_violations, header_errors
