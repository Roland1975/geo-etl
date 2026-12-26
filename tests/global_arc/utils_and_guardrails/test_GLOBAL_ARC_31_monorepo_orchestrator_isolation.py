# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py
"""[GLOBAL-ARC-31] Bidirectional AST isolation test between geo-etl and orchestrator/ plus root-tool non-descent checks."""

import ast
from pathlib import Path
from typing import FrozenSet, List, Tuple
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.global_arc.utils_and_guardrails.mixin_monorepo_isolation import (
    GEO_ETL_SCAN_ROOTS,
    MonorepoIsolationSuiteMixin,
)
from tools.mixins.audit_workspace import StrayScannerMixin

_BANNED_ORCH_ROOTS: FrozenSet[str] = frozenset({"executors", "geo_etl", "modules", "orchestrator"})
_BANNED_ROOT_HARNESS_SCRIPTS: Tuple[str, ...] = (
    "tools/agy_run.py",
    "tools/batch_scheduler.py",
    "tools/batch_spawn_plan.py",
    "tools/om_manager.py",
    "tools/batch_heal_helpers.py",
)
_BANNED_ROOT_HARNESS_MIXIN_DIRS: Tuple[str, ...] = ("tools/mixins/batch_scheduler", "tools/mixins/om_manager")
_BANNED_ROOT_HARNESS_MODS: FrozenSet[str] = frozenset({"agy_run", "batch_scheduler", "batch_spawn_plan", "om_manager", "batch_heal_helpers"})
_BANNED_ROOT_HARNESS_MIXIN_PKGS: FrozenSet[str] = frozenset({"batch_scheduler", "om_manager"})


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

        # 3. Synthetic negative cases: geo-etl -> orchestrator and orchestrator -> geo-etl / modules / orchestrator.* (+ dynamic imports & sys.path/addsitedir)
        neg_root = self.tmp_path / "sim_neg"
        self.write_synthetic_files(neg_root, {
            "core/leak.py": (
                "import builtins, importlib, site, sys\nfrom importlib import import_module\n"
                "import orchestrator.tools.batch_scheduler\nfrom orchestrator.config import x\n"
                "importlib.import_module('orchestrator.dyn_a')\nimport_module(f'orchestrator.{x}')\n"
                "__import__('orchestrator.dyn_b')\nbuiltins.__import__(name='orchestrator.dyn_c')\n"
                "from sys import path\nfrom site import addsitedir\nsite.addsitedir('/app/orchestrator')\n"
                "sys.path = ['/app/orchestrator']\nsys.path += ['/tmp']\nsys.path.append('orchestrator')\n"
            ),
            "orchestrator/config/__init__.py": "",
            "orchestrator/config/settings.py": "ORCH_NAME = 'demo'\n",
            "orchestrator/app.py": (
                "import builtins, importlib, site, sys\nfrom importlib import import_module\nfrom pathlib import Path\n"
                "import executors.base_executor\nimport geo_etl\n"
                "import modules.isfyou_builder\nfrom modules.isfyou_builder import y\n"
                "import orchestrator.tools.base_tool\nfrom orchestrator.tools.base_tool import z\n"
                "import core.engine\nfrom config.settings import StrictConfig\nfrom .. import secret\n"
                "importlib.import_module('executors.dyn_e')\nimport_module('core.ghost_mod')\n"
                "__import__('modules.dyn_m')\nbuiltins.__import__(name='orchestrator.dyn_o')\n"
                "from sys import path\nfrom site import addsitedir\nsite.addsitedir('/app')\n"
                "sys.path = ['/app']\nsys.path += ['/app']\n"
                "sys.path.insert(0, '/app')\nsys.path.append(str(Path(__file__).resolve().parents[1]))\nsys.path.append('..')\n"
            ),
            "core/leak_alias.py": (
                "import sys as s, site as st, importlib as il, builtins as bi\n"
                "from importlib import import_module as im\nfrom builtins import __import__ as bi_imp, getattr as ga\n"
                "from site import addsitedir as asd\n"
                "il.import_module('orchestrator.dyn_al_a')\nim('orchestrator.dyn_al_b')\n"
                "bi.__import__('orchestrator.dyn_al_c')\nbi_imp('orchestrator.dyn_al_d')\n"
                "st.addsitedir('/app/orchestrator')\nasd('/tmp')\n"
                "s.path = ['/app/orchestrator']\ns.path += ['/tmp']\ns.path.append('orchestrator')\n"
                "getattr(s, 'path')\nsetattr(s, 'path', [])\nga(s, 'path')\nbi.setattr(s, 'path', [])\n"
            ),
            "orchestrator/app_alias.py": (
                "import sys as s, site as st, importlib as il, builtins as bi\n"
                "from importlib import import_module as im\nfrom builtins import __import__ as bi_imp, getattr as ga\n"
                "from site import addsitedir as asd\nfrom pathlib import Path\n"
                "il.import_module('executors.dyn_al_e')\nim('core.ghost_al_mod')\n"
                "bi.__import__('modules.dyn_al_m')\nbi_imp('orchestrator.dyn_al_o')\n"
                "st.addsitedir('/app')\nasd('/app')\n"
                "s.path = ['/app']\ns.path += ['/app']\n"
                "s.path.insert(0, '/app')\ns.path.append(str(Path(__file__).resolve().parents[1]))\n"
                "getattr(s, 'path')\nsetattr(s, 'path', [])\nga(s, 'path')\nbi.setattr(s, 'path', [])\n"
            ),
        })
        neg_errs = self.scan_perimeter_isolation(neg_root, perimeter_name="orchestrator", per_subdir=False, banned_roots=_BANNED_ORCH_ROOTS)
        for tok in (
            "orchestrator.tools.batch_scheduler", "orchestrator.config", "executors.base_executor", "geo_etl", "modules.isfyou_builder",
            "orchestrator.tools.base_tool", "core.engine", "StrictConfig", "relative import level=2", "'/app'", "parent escape", "relative escape '..'",
            "orchestrator.dyn_a", "orchestrator.dyn_b", "orchestrator.dyn_c", "executors.dyn_e", "core.ghost_mod", "modules.dyn_m", "orchestrator.dyn_o",
            "orchestrator.dyn_al_a", "orchestrator.dyn_al_b", "orchestrator.dyn_al_c", "orchestrator.dyn_al_d",
            "executors.dyn_al_e", "core.ghost_al_mod", "modules.dyn_al_m", "orchestrator.dyn_al_o",
            "from sys import path", "from site import addsitedir", "site.addsitedir()", "sys.path assignment bypass",
            "sys.path augmented assignment bypass", "geo-etl sys.path injection targeting 'orchestrator'",
            "core/leak_alias.py:", "orchestrator/app_alias.py:", "sys.path reflection bypass", "forbidden ga(sys, 'path') sys.path reflection bypass",
        ):
            assert any(tok in e for e in neg_errs), f"[GLOBAL-ARC-31] Missed violation '{tok}' in {neg_errs}"
        assert sum("modules.isfyou_builder" in e for e in neg_errs) == 2 and sum("orchestrator.tools.base_tool" in e for e in neg_errs) == 2
        assert sum("from sys import path" in e for e in neg_errs) == 2 and sum("from site import addsitedir" in e for e in neg_errs) == 4
        assert sum("sys.path assignment bypass" in e for e in neg_errs) == 4 and sum("sys.path augmented assignment bypass" in e for e in neg_errs) == 4
        assert sum("geo-etl sys.path injection targeting 'orchestrator'" in e for e in neg_errs) == 2
        assert sum("sys.path reflection bypass" in e for e in neg_errs) == 8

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

        # 6. Disk & AST anti-reintroduction guard for decommissioned root harness scripts/mixins (live + synthetic negative)
        reintro_root = self.tmp_path / "sim_reintro"
        self.write_synthetic_files(reintro_root, {
            "tools/agy_run.py": "# reintro\n",
            "tools/batch_scheduler.py": "# reintro\n",
            "tools/batch_spawn_plan.py": "# reintro\n",
            "tools/om_manager.py": "# reintro\n",
            "tools/batch_heal_helpers.py": "# reintro\n",
            "tools/mixins/batch_scheduler/__init__.py": "",
            "tools/mixins/om_manager/__init__.py": "",
            "main.py": "import tools.agy_run\n",
            "config/leak.py": "from tools.batch_scheduler import BatchSchedulerTool\n",
            "core/leak.py": "from tools import batch_spawn_plan, batch_heal_helpers\n",
            "executors/leak.py": "from tools.mixins.batch_scheduler.mixin_batch_queue import BatchQueueMixin\n",
            "tools/leak.py": "from . import om_manager\nfrom .mixins import om_manager as om_pkg\n",
            "tests/test_leak.py": "import tools.mixins.om_manager\n",
        })
        for scan_root, is_neg in ((repo_root, False), (reintro_root, True)):
            disk_errs: List[str] = (
                [f"disk script reintro: {p}" for p in _BANNED_ROOT_HARNESS_SCRIPTS if (scan_root / p).exists()]
                + [f"disk mixin dir reintro: {d}" for d in _BANNED_ROOT_HARNESS_MIXIN_DIRS if (scan_root / d).exists()]
            )
            ast_errs: List[str] = []
            py_files: List[Path] = [
                p for entry in GEO_ETL_SCAN_ROOTS for tgt in (scan_root / entry,)
                for p in ([tgt] if tgt.is_file() and tgt.suffix == ".py" else ([x for x in sorted(tgt.rglob("*.py")) if "__pycache__" not in x.parts] if tgt.is_dir() else []))
            ]
            for pf in py_files:
                rel_p = pf.relative_to(scan_root)
                rel_str, pkg_parts = rel_p.as_posix(), list(rel_p.parts[:-1])
                for node in ast.walk(ast.parse(pf.read_text(encoding="utf-8"), filename=rel_str)):
                    if isinstance(node, ast.Import):
                        for al in node.names:
                            parts = al.name.split(".")
                            if (len(parts) >= 2 and parts[0] == "tools" and parts[1] in _BANNED_ROOT_HARNESS_MODS) or (
                                len(parts) >= 3 and parts[0] == "tools" and parts[1] == "mixins" and parts[2] in _BANNED_ROOT_HARNESS_MIXIN_PKGS
                            ):
                                ast_errs.append(f"{rel_str}:{node.lineno}: forbidden root harness import '{al.name}'")
                    elif isinstance(node, ast.ImportFrom):
                        if node.level == 0:
                            resolved_mod = node.module or ""
                        else:
                            up = node.level - 1
                            base_parts = pkg_parts[: max(0, len(pkg_parts) - up)] if up > 0 else list(pkg_parts)
                            resolved_mod = ".".join(base_parts + (node.module.split(".") if node.module else []))
                        parts = resolved_mod.split(".") if resolved_mod else []
                        if (len(parts) >= 2 and parts[0] == "tools" and parts[1] in _BANNED_ROOT_HARNESS_MODS) or (
                            len(parts) >= 3 and parts[0] == "tools" and parts[1] == "mixins" and parts[2] in _BANNED_ROOT_HARNESS_MIXIN_PKGS
                        ):
                            ast_errs.append(f"{rel_str}:{node.lineno}: forbidden root harness import from '{resolved_mod}'")
                        elif resolved_mod == "tools":
                            ast_errs.extend(f"{rel_str}:{node.lineno}: forbidden root harness import 'tools.{al.name}'" for al in node.names if al.name in _BANNED_ROOT_HARNESS_MODS)
                        elif resolved_mod == "tools.mixins":
                            ast_errs.extend(f"{rel_str}:{node.lineno}: forbidden root harness import 'tools.mixins.{al.name}'" for al in node.names if al.name in _BANNED_ROOT_HARNESS_MIXIN_PKGS)
            if not is_neg:
                if disk_errs or ast_errs:
                    pytest.fail("[GLOBAL-ARC-31] Root harness reintroduction violation:\n  - " + "\n  - ".join(disk_errs + ast_errs))
            else:
                for p in _BANNED_ROOT_HARNESS_SCRIPTS:
                    assert any(p in e for e in disk_errs), f"[GLOBAL-ARC-31] Missed disk script '{p}' in {disk_errs}"
                for d in _BANNED_ROOT_HARNESS_MIXIN_DIRS:
                    assert any(d in e for e in disk_errs), f"[GLOBAL-ARC-31] Missed disk mixin dir '{d}' in {disk_errs}"
                for leak_file in ("main.py", "config/leak.py", "core/leak.py", "executors/leak.py", "tools/leak.py", "tests/test_leak.py"):
                    assert any(f"{leak_file}:" in e for e in ast_errs), f"[GLOBAL-ARC-31] Missed AST leak in '{leak_file}': {ast_errs}"
                for sym in ("tools.agy_run", "tools.batch_scheduler", "batch_spawn_plan", "batch_heal_helpers", "tools.mixins.batch_scheduler", "om_manager", "tools.mixins.om_manager"):
                    assert any(sym in e for e in ast_errs), f"[GLOBAL-ARC-31] Missed AST symbol '{sym}' in {ast_errs}"
                assert sum("tools/leak.py:" in e for e in ast_errs) == 2

        # 7. config/audit_rules.yaml, StrayScannerMixin & Makefiles/OM decoupling lock
        rules_path = repo_root / "config/audit_rules.yaml"
        rules_doc = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
        decomm_4 = {"tools/agy_run.py", "tools/batch_scheduler.py", "tools/batch_spawn_plan.py", "tools/om_manager.py"}
        assert decomm_4.issubset(set(rules_doc["stray_scanner"]["legacy_files_to_eliminate"]))
        assert set(rules_doc["stray_scanner"]["tool_mixin_subdirs"]).isdisjoint(_BANNED_ROOT_HARNESS_MIXIN_DIRS)
        stray_paths, _ = StrayScannerMixin.collect_stray_files(reintro_root, rules_path=rules_path)
        assert decomm_4.issubset({p.relative_to(reintro_root).as_posix() for p in stray_paths})
        self.assert_makefiles_and_om_decoupling(repo_root)
