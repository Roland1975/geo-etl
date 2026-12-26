# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py
"""[GLOBAL-ARC-31] Bidirectional AST isolation test between geo-etl and modules/* plus root-tool non-descent checks."""

from pathlib import Path
from typing import FrozenSet
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.utils_and_guardrails.mixin_monorepo_isolation import MonorepoIsolationSuiteMixin

_BANNED_MOD_ROOTS: FrozenSet[str] = frozenset({"executors", "geo_etl", "modules", "orchestrator"})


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

        # 3. Synthetic negative cases (i)..(v), dynamic imports, sys.path/addsitedir bypasses & relative escape
        neg_root = self.tmp_path / "sim_neg"
        self.write_synthetic_files(neg_root, {
            "core/leak.py": (
                "import builtins, importlib, site, sys\nfrom importlib import import_module\nfrom pathlib import Path\n"
                "import modules.isfyou_builder\nfrom modules.isfyou_builder import x\n"
                "importlib.import_module('modules.dyn_a')\nimport_module(f'modules.{x}')\n"
                "__import__('modules.dyn_b')\nbuiltins.__import__(name='modules.dyn_c')\n"
                "from sys import path\nfrom site import addsitedir\nsite.addsitedir('/app/modules')\naddsitedir('/tmp')\n"
                "sys.path[:] = ['/app/modules']\nsys.path += ['/tmp']\n"
                "sys.path.insert(0, '/app/modules')\nsys.path.append(str(Path(__file__).resolve().parent / 'modules'))\n"
            ),
            "modules/bad_mod/config/__init__.py": "",
            "modules/bad_mod/config/settings.py": "SITE_NAME = 'demo'\n",
            "modules/bad_mod/app.py": (
                "import builtins, importlib, site, sys\nfrom importlib import import_module\nfrom pathlib import Path\n"
                "import executors.base_executor\nimport geo_etl\n"
                "import modules.other_mod\nfrom modules.other_mod import y\n"
                "import orchestrator.tools.batch_scheduler\nfrom orchestrator.config import x\n"
                "import core.engine\nfrom config.settings import StrictConfig\nfrom .. import secret\n"
                "importlib.import_module('executors.dyn_e')\nimport_module('core.ghost_mod')\n"
                "importlib.import_module('orchestrator.dyn_o')\n"
                "__import__('geo_etl')\nbuiltins.__import__(name='modules.other_dyn')\n"
                "from sys import path\nfrom site import addsitedir\nsite.addsitedir('/app')\naddsitedir('/app')\n"
                "sys.path = ['/app']\nsys.path += ['/app']\n"
                "sys.path.insert(0, '/app')\nsys.path.append(str(Path(__file__).resolve().parents[2]))\n"
            ),
            "core/leak_alias.py": (
                "import sys as s, site as st, importlib as il, builtins as bi\n"
                "from importlib import import_module as im\nfrom builtins import __import__ as bi_imp, getattr as ga\n"
                "from site import addsitedir as asd\nfrom pathlib import Path\n"
                "il.import_module('modules.dyn_al_a')\nim('modules.dyn_al_b')\n"
                "bi.__import__('modules.dyn_al_c')\nbi_imp('modules.dyn_al_d')\n"
                "st.addsitedir('/app/modules')\nasd('/tmp')\n"
                "s.path[:] = ['/app/modules']\ns.path += ['/tmp']\n"
                "s.path.insert(0, '/app/modules')\ns.path.append(str(Path(__file__).resolve().parent / 'modules'))\n"
                "getattr(s, 'path')\nsetattr(s, 'path', [])\nga(s, 'path')\nbi.setattr(s, 'path', [])\n"
            ),
            "modules/bad_mod/app_alias.py": (
                "import sys as s, site as st, importlib as il, builtins as bi\n"
                "from importlib import import_module as im\nfrom builtins import __import__ as bi_imp, getattr as ga\n"
                "from site import addsitedir as asd\nfrom pathlib import Path\n"
                "il.import_module('orchestrator.dyn_al_o')\nim('executors.dyn_al_e')\n"
                "bi.__import__('geo_etl')\nbi_imp('modules.dyn_al_m')\n"
                "st.addsitedir('/app')\nasd('/app')\n"
                "s.path[:] = ['/app']\ns.path += ['/app']\n"
                "s.path.insert(0, '/app')\ns.path.append(str(Path(__file__).resolve().parents[2]))\n"
                "getattr(s, 'path')\nsetattr(s, 'path', [])\nga(s, 'path')\nbi.setattr(s, 'path', [])\n"
            ),
        })
        neg_errs = self.scan_perimeter_isolation(neg_root, perimeter_name="modules", per_subdir=True, banned_roots=_BANNED_MOD_ROOTS)
        for tok in (
            "modules.isfyou_builder", "modules.other_mod", "orchestrator.tools.batch_scheduler", "orchestrator.config", "orchestrator.dyn_o",
            "executors.base_executor", "geo_etl", "core.engine", "StrictConfig", "relative import level=2", "'/app'", "parent escape",
            "modules.dyn_a", "modules.", "modules.dyn_b", "modules.dyn_c", "executors.dyn_e", "core.ghost_mod", "modules.other_dyn",
            "modules.dyn_al_a", "modules.dyn_al_b", "modules.dyn_al_c", "modules.dyn_al_d", "orchestrator.dyn_al_o", "executors.dyn_al_e", "modules.dyn_al_m",
            "from sys import path", "from site import addsitedir", "site.addsitedir()", "sys.path assignment bypass",
            "sys.path augmented assignment bypass", "geo-etl sys.path injection targeting 'modules'",
            "core/leak_alias.py:", "modules/bad_mod/app_alias.py:", "sys.path reflection bypass", "forbidden ga(sys, 'path') sys.path reflection bypass",
        ):
            assert any(tok in e for e in neg_errs), f"[GLOBAL-ARC-31] Missed violation '{tok}' in {neg_errs}"
        assert sum("modules.isfyou_builder" in e for e in neg_errs) == 2 and sum("modules.other_mod" in e for e in neg_errs) == 2
        assert sum("from sys import path" in e for e in neg_errs) == 2 and sum("from site import addsitedir" in e for e in neg_errs) == 4
        assert sum("sys.path assignment bypass" in e for e in neg_errs) == 4 and sum("sys.path augmented assignment bypass" in e for e in neg_errs) == 4
        assert sum("geo-etl sys.path injection targeting 'modules'" in e for e in neg_errs) == 4
        assert sum("sys.path reflection bypass" in e for e in neg_errs) == 8

        # 4. End-to-end root tool non-descent into synthetic modules/synth_mod/
        self.assert_root_tools_non_descent(
            self.tmp_path / "sim_non_descent",
            scope_prefix="modules/synth_mod",
            scope_part="modules",
            iso_rel="tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py",
            orphan_fn="orphan_mod_fn",
        )

        # 5. Gitignore, mypy.ini, Docker/DooD isolation & workspace_targets 3-block contract
        self.assert_gitignore_and_mypy_rules(
            repo_root,
            exp_gitignore=("modules/*/data", "modules/*/tmp/", "modules/*/override/*.ini", "modules/*/docs/missions/_archive/", "modules/*/docs/missions/0[5-9][0-9]_*", "modules/*/docs/missions/[1-9][0-9][0-9]_*"),
            exp_mypy_tokens=("|^modules", "^data", "^qgis_profile", "^tmp"),
            excluded_paths=("modules/isfyou-builder/app.py", "data/x.py", "qgis_profile/x.py", "tmp/x.py"),
        )
        self.assert_docker_and_dood_isolation(repo_root)
        self.assert_workspace_targets_contract(repo_root)
