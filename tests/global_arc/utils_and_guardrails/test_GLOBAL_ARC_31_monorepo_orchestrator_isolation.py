# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py
"""[GLOBAL-ARC-31] Bidirectional AST isolation test between geo-etl and orchestrator/ plus root-tool non-descent checks."""

from pathlib import Path
from typing import FrozenSet
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.utils_and_guardrails.mixin_monorepo_isolation import MonorepoIsolationSuiteMixin

_BANNED_ORCH_ROOTS: FrozenSet[str] = frozenset({"executors", "geo_etl", "modules", "orchestrator"})


class TestGlobalArc31MonorepoOrchestratorIsolation(MonorepoIsolationSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-31] Locks bidirectional AST isolation geo-etl <-> orchestrator/ and end-to-end root tool non-descent."""

    def test_GLOBAL_ARC_31_monorepo_orchestrator_isolation(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        if (live_violations := self.scan_perimeter_isolation(repo_root, perimeter_name="orchestrator", per_subdir=False, banned_roots=_BANNED_ORCH_ROOTS)):
            pytest.fail("[GLOBAL-ARC-31] Live repository orchestrator isolation violation:\n  - " + "\n  - ".join(live_violations))

        # 2. Synthetic positive case: orchestrator/ with local homonym packages and valid sys.path bootstrap
        pos_root = self.tmp_path / "sim_pos"
        self.write_synthetic_files(pos_root, {
            "core/__init__.py": "",
            "orchestrator/config/__init__.py": "",
            "orchestrator/config/settings.py": "ORCH_NAME = 'geo-orchestrator'\n",
            "orchestrator/tools/__init__.py": "",
            "orchestrator/tools/base_tool.py": "from config.settings import ORCH_NAME\nclass OrchTool:\n    name = ORCH_NAME\n",
            "orchestrator/tools/batch_scheduler.py": "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent.parent))\nfrom config.settings import ORCH_NAME\nfrom tools.base_tool import OrchTool\n",
        })
        assert self.scan_perimeter_isolation(pos_root, perimeter_name="orchestrator", per_subdir=False, banned_roots=_BANNED_ORCH_ROOTS) == []

        # 3. Synthetic negative cases: geo-etl -> orchestrator and orchestrator -> geo-etl / modules / orchestrator.*
        neg_root = self.tmp_path / "sim_neg"
        self.write_synthetic_files(neg_root, {
            "core/leak.py": "import orchestrator.tools.batch_scheduler\nfrom orchestrator.config import x\n",
            "orchestrator/config/__init__.py": "",
            "orchestrator/config/settings.py": "ORCH_NAME = 'demo'\n",
            "orchestrator/app.py": (
                "import sys\nfrom pathlib import Path\nimport executors.base_executor\nimport geo_etl\n"
                "import modules.isfyou_builder\nfrom modules.isfyou_builder import y\n"
                "import orchestrator.tools.base_tool\nfrom orchestrator.tools.base_tool import z\n"
                "import core.engine\nfrom config.settings import StrictConfig\nfrom .. import secret\n"
                "sys.path.insert(0, '/app')\nsys.path.append(str(Path(__file__).resolve().parents[1]))\nsys.path.append('..')\n"
            ),
        })
        neg_errs = self.scan_perimeter_isolation(neg_root, perimeter_name="orchestrator", per_subdir=False, banned_roots=_BANNED_ORCH_ROOTS)
        for tok in ("orchestrator.tools.batch_scheduler", "orchestrator.config", "executors.base_executor", "geo_etl", "modules.isfyou_builder", "orchestrator.tools.base_tool", "core.engine", "StrictConfig", "relative import level=2", "'/app'", "parent escape", "relative escape '..'"):
            assert any(tok in e for e in neg_errs), f"[GLOBAL-ARC-31] Missed violation '{tok}' in {neg_errs}"
        assert sum("core/leak.py:" in e for e in neg_errs) == 2 and sum("modules.isfyou_builder" in e for e in neg_errs) == 2 and sum("orchestrator.tools.base_tool" in e for e in neg_errs) == 2

        # 4. End-to-end root tool non-descent into synthetic orchestrator/
        self.assert_root_tools_non_descent(
            self.tmp_path / "sim_non_descent",
            scope_prefix="orchestrator",
            scope_part="orchestrator",
            iso_rel="tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py",
            orphan_fn="orphan_orch_fn",
        )

        # 5. Gitignore & mypy.ini orchestrator isolation rules
        self.assert_gitignore_and_mypy_rules(
            repo_root,
            exp_gitignore=("orchestrator/data", "orchestrator/tmp/", "orchestrator/override/*.ini", "orchestrator/docs/missions/_archive/", "orchestrator/docs/missions/0[5-9][0-9]_*", "orchestrator/docs/missions/[1-9][0-9][0-9]_*"),
            exp_mypy_tokens=("|^orchestrator", "|^modules", "^data", "^qgis_profile", "^tmp"),
            excluded_paths=("orchestrator/tools/batch_scheduler.py", "modules/isfyou-builder/app.py", "data/x.py", "qgis_profile/x.py", "tmp/x.py"),
        )
