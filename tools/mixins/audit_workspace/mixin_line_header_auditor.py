# tools/mixins/audit_workspace/mixin_line_header_auditor.py
# VERSION ID: 01

from pathlib import Path
from typing import List, Tuple

from core.utils.utils_logging_cli import get_latest_doc_version
from tools.sync_headers import validate_file_header


class LineHeaderAuditorMixin:
    """[GLOBAL-ARC-31] Verifies fractal line-count ceilings (including tools/ <= 100) and 2-line VERSION ID headers."""

    @staticmethod
    def collect_line_and_header_issues(
        root_dir: Path,
        prod_py: List[Path],
        max_prod: int,
        max_sql_helper: int,
        max_test: int,
        max_tools: int = 100,
    ) -> Tuple[List[str], List[Path], List[str]]:
        sql_files = (
            sorted((root_dir / "core/sql").glob("*.sql"))
            if (root_dir / "core/sql").exists() else []
        )
        all_test_py = (
            sorted((root_dir / "tests").rglob("*.py"))
            if (root_dir / "tests").exists() else []
        )
        test_files = [p for p in all_test_py if p.name.startswith("test_")]
        tools_root = (root_dir / "tools").resolve()

        line_violations: List[str] = []
        for fpath, lim in (
            *[
                (p, max_tools if p.resolve().is_relative_to(tools_root) else max_prod)
                for p in prod_py
            ],
            *[
                (p, max_sql_helper)
                for p in sql_files + [t for t in all_test_py if not t.name.startswith("test_")]
            ],
            *[(p, max_test) for p in test_files],
        ):
            if fpath.exists():
                cnt = len(fpath.read_text(encoding="utf-8").splitlines())
                if cnt > lim:
                    line_violations.append(
                        f"{fpath.relative_to(root_dir).as_posix()} ({cnt} > {lim})"
                    )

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
            + [
                root_dir / r
                for r in ("Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml")
                if (root_dir / r).exists()
            ]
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