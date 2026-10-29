# tests/global_arc/test_GLOBAL_ARC_31_guardrails.py
# VERSION ID: 03

from pathlib import Path
import pytest

from core.utils_logging_cli import get_latest_doc_version
from tools.sync_headers import validate_file_header


def test_GLOBAL_ARC_31_fractal_and_header_guardrails() -> None:
    """
    [GLOBAL-ARC-31], [DECOUPLED_MICRO_VERSIONING] & [FRACTAL_ARCHITECTURE] Static Guardrails:
    1. Enforces unified fractal file length bounds (<= 210 lines) across 100% of production Python modules
       (config/, core/, executors/, steps/, tools/, main.py), 100% of SQL files (core/sql/*.sql),
       AND 100% of test Python modules (tests/**/*.py).
    2. Enforces 2-line header compliance (<prefix> <path> + <prefix> VERSION ID: XX) and forbids duplicate
       in-body VERSION ID markers across all exportable files.
    """
    prod_py_files = [Path("main.py")]
    for folder in (Path("config"), Path("core"), Path("executors"), Path("steps"), Path("tools")):
        if folder.exists():
            prod_py_files.extend(sorted(folder.glob("*.py")))

    sql_files = sorted(Path("core/sql").glob("*.sql"))
    test_py_files = sorted(Path("tests").rglob("*.py"))
    all_fractal_files = prod_py_files + sql_files + test_py_files

    fractal_violations = []
    max_lines = 210
    for fpath in all_fractal_files:
        if not fpath.exists():
            continue
        lines = fpath.read_text(encoding="utf-8").splitlines()
        if len(lines) > max_lines:
            fractal_violations.append(f"{fpath.as_posix()}: {len(lines)} lines (exceeds ceiling of {max_lines})")

    latest_ver = get_latest_doc_version()
    header_targets = list(prod_py_files + test_py_files)
    header_targets.extend(sorted(Path("config").rglob("*.yaml")))
    header_targets.extend(sorted(Path("config/ini").glob("*.ini")))
    header_targets.extend(sorted(Path("override").glob("*.ini")))
    header_targets.extend(sql_files)
    header_targets.extend(sorted(Path("tools/templates").glob("*.j2")))
    header_targets.extend(sorted(Path("tools").glob("*.sh")))
    header_targets.extend(sorted(Path("docs/guides").glob("*.md")))
    for root_file in ("Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml"):
        if Path(root_file).exists():
            header_targets.append(Path(root_file))

    prompt_initio = Path(f"docs/{latest_ver}/prompt_initio.txt")
    if prompt_initio.exists():
        header_targets.append(prompt_initio)

    docs_yaml_dir = Path(f"docs/{latest_ver}/yaml")
    if docs_yaml_dir.exists():
        header_targets.extend(sorted(docs_yaml_dir.rglob("*.yaml")))

    header_violations = []
    for fpath in header_targets:
        if not fpath.exists():
            continue
        rel_path = fpath.as_posix()
        try:
            validate_file_header(rel_path, fpath.read_text(encoding="utf-8"))
        except ValueError as e:
            header_violations.append(str(e))

    if header_violations or fractal_violations:
        msgs = []
        if header_violations:
            msgs.append("Header violations:\n  - " + "\n  - ".join(header_violations))
        if fractal_violations:
            msgs.append("Fractal size violations:\n  - " + "\n  - ".join(fractal_violations))
        pytest.fail("[GLOBAL-ARC-31] Codebase header or fractal hygiene violation:\n" + "\n".join(msgs))