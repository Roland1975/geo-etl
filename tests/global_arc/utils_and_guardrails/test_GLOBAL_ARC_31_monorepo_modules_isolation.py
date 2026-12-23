# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py
"""[GLOBAL-ARC-31] Bidirectional AST isolation test between geo-etl and modules/* plus root-tool non-descent checks."""

from pathlib import Path
from typing import FrozenSet
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.utils_and_guardrails.mixin_monorepo_isolation import MonorepoIsolationSuiteMixin

_BANNED_MOD_ROOTS: FrozenSet[str] = frozenset({"executors", "geo_etl", "modules"})


class TestGlobalArc31MonorepoModulesIsolation(MonorepoIsolationSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-31] Locks bidirectional AST isolation geo-etl <-> modules/* and end-to-end root tool non-descent."""

    def test_GLOBAL_ARC_31_monorepo_modules_isolation(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        if (live_violations := self.scan_perimeter_isolation(repo_root, perimeter_name="modules", per_subdir=True, banned_roots=_BANNED_MOD_ROOTS)):
            pytest.fail("[GLOBAL-ARC-31] Live repository monorepo isolation violation:\n  - " + "\n  - ".join(live_violations))

        # 2. Synthetic positive case: modules/isfyou-builder with local homonym packages
        pos_root = self.tmp_path / "sim_pos"
        self.write_synthetic_files(pos_root, {
            "core/__init__.py": "",
            "modules/isfyou-builder/config/__init__.py": "",
            "modules/isfyou-builder/config/settings.py": "SITE_NAME = 'isfyou'\n",
            "modules/isfyou-builder/core/__init__.py": "",
            "modules/isfyou-builder/core/base_builder.py": "from config.settings import SITE_NAME\nclass BaseBuilder:\n    site = SITE_NAME\n",
            "modules/isfyou-builder/core/logic_build_portal.py": "from core.base_builder import BaseBuilder\nclass PortalBuilder(BaseBuilder):\n    pass\n",
            "modules/isfyou-builder/tools/__init__.py": "",
            "modules/isfyou-builder/tools/base_tool.py": "class ModTool:\n    pass\n",
            "modules/isfyou-builder/tools/publish_public.py": "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent.parent))\nfrom core.logic_build_portal import PortalBuilder\nfrom tools.base_tool import ModTool\n",
        })
        assert self.scan_perimeter_isolation(pos_root, perimeter_name="modules", per_subdir=True, banned_roots=_BANNED_MOD_ROOTS) == []

        # 3. Synthetic negative cases (i)..(v) + relative import escape
        neg_root = self.tmp_path / "sim_neg"
        self.write_synthetic_files(neg_root, {
            "core/leak.py": "import modules.isfyou_builder\nfrom modules.isfyou_builder import x\n",
            "modules/bad_mod/config/__init__.py": "",
            "modules/bad_mod/config/settings.py": "SITE_NAME = 'demo'\n",
            "modules/bad_mod/app.py": (
                "import sys\nfrom pathlib import Path\nimport executors.base_executor\nimport geo_etl\n"
                "import modules.other_mod\nfrom modules.other_mod import y\n"
                "import core.engine\nfrom config.settings import StrictConfig\nfrom .. import secret\n"
                "sys.path.insert(0, '/app')\nsys.path.append(str(Path(__file__).resolve().parents[2]))\n"
            ),
        })
        neg_errs = self.scan_perimeter_isolation(neg_root, perimeter_name="modules", per_subdir=True, banned_roots=_BANNED_MOD_ROOTS)
        for tok in ("modules.isfyou_builder", "modules.other_mod", "executors.base_executor", "geo_etl", "core.engine", "StrictConfig", "relative import level=2", "'/app'", "parent escape"):
            assert any(tok in e for e in neg_errs), f"[GLOBAL-ARC-31] Missed violation '{tok}' in {neg_errs}"
        assert sum("modules.isfyou_builder" in e for e in neg_errs) == 2 and sum("modules.other_mod" in e for e in neg_errs) == 2

        # 4. End-to-end root tool non-descent into synthetic modules/synth_mod/
        self.assert_root_tools_non_descent(
            self.tmp_path / "sim_non_descent",
            scope_prefix="modules/synth_mod",
            scope_part="modules",
            iso_rel="tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py",
            orphan_fn="orphan_mod_fn",
        )

        # 5. Gitignore & mypy.ini monorepo isolation rules
        self.assert_gitignore_and_mypy_rules(
            repo_root,
            exp_gitignore=("modules/*/data", "modules/*/tmp/", "modules/*/override/*.ini", "modules/*/docs/missions/_archive/", "modules/*/docs/missions/0[5-9][0-9]_*", "modules/*/docs/missions/[1-9][0-9][0-9]_*"),
            exp_mypy_tokens=("|^modules", "^data", "^qgis_profile", "^tmp"),
            excluded_paths=("modules/isfyou-builder/app.py", "data/x.py", "qgis_profile/x.py", "tmp/x.py"),
        )
