# tests/global_arc/dag_dispatcher/test_GLOBAL_ARC_35_no_legacy_aliases.py
# VERSION ID: 02

from pathlib import Path
import re
import pytest

import main
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.dag_dispatcher.mixin_dag_dispatcher import DagDispatcherSuiteMixin


class TestGlobalArc35NoLegacyAliases(DagDispatcherSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-35] & [PRIMARY_KEY_ID_NOMENCLATURE] Forbids legacy alias_XX__, steps/* and hardcoded idx identifiers."""

    def test_GLOBAL_ARC_35_no_legacy_alias_identifiers(self) -> None:
        assert not Path("steps").exists(), "[GLOBAL-ARC-35] Legacy directory 'steps/' must be physically deleted."
        legacy_pattern = re.compile(r"(alias_\d+__|alias_mapping|ALIAS_[A-Z_]+|assemble_metrics|\bsteps[./])")
        stage_ids = [str(e["id"]) for e in self.config["dag.execution_order"] if isinstance(e, dict)]
        hardcoded_idx_pattern = re.compile(rf"['\"](?:\d{{2}}_(?:{'|'.join(stage_ids)})|stage_\d{{2}})['\"]")
        docstring_re = re.compile(r'(""".*?"""|\'\'\'.*?\'\'\')', flags=re.DOTALL)

        latest_ver = main.get_latest_doc_version()
        target_dirs = [
            Path("core"), Path("executors"), Path("config"),
            Path("tools"), Path("docs/guides"), Path(f"docs/{latest_ver}/yaml"),
        ]
        code_dirs = {Path("core"), Path("executors"), Path("tools")}
        violations = []

        if Path("README.md").exists() and legacy_pattern.search(Path("README.md").read_text(encoding="utf-8")):
            violations.append("Content violation in README.md")

        for d in target_dirs:
            if not d.exists():
                continue
            for fpath in sorted(d.rglob("*")):
                if "__pycache__" in fpath.parts or fpath.is_dir():
                    continue
                if legacy_pattern.search(fpath.name):
                    violations.append(f"Filename violation: {fpath.as_posix()}")
                if fpath.suffix in {".py", ".sql", ".ini", ".yaml", ".j2", ".md"}:
                    content = read_code_without_comments(fpath, strip_sql_comments=(fpath.suffix == ".sql"))
                    if legacy_pattern.search(content):
                        violations.append(f"Content violation in {fpath.as_posix()}")
                    if d in code_dirs and fpath.suffix in {".py", ".sql"}:
                        match = hardcoded_idx_pattern.search(docstring_re.sub("", content))
                        if match:
                            violations.append(f"Hardcoded idx/stage identifier {match.group(0)} in {fpath.as_posix()}")

        for test_file in sorted(Path("tests").rglob("*.py")):
            if legacy_pattern.search(test_file.name):
                violations.append(f"Test filename violation: {test_file.as_posix()}")
            if test_file.name != "test_GLOBAL_ARC_35_no_legacy_aliases.py":
                if legacy_pattern.search(read_code_without_comments(test_file)):
                    violations.append(f"Test content violation in {test_file.as_posix()}")

        if violations:
            pytest.fail("[GLOBAL-ARC-35] Identifier violation detected:\n" + "\n".join(violations))