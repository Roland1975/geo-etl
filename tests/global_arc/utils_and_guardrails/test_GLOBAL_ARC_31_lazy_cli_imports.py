# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_lazy_cli_imports.py

import os, shutil, subprocess, sys, tempfile
from pathlib import Path

from config.settings import StrictConfig
from tests.base_test import BaseGeoETLTest
from tools.audit_dead_refs import AuditDeadRefsTool
from tools.batch_scheduler import BatchSchedulerTool
from tools.make_help import MakeHelpTool


class TestGlobalArc31LazyCliImports(BaseGeoETLTest):
    """[GLOBAL-ARC-31] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [TOOL-DEVEX-01] [TOOL-DEVEX-11] Verifies lazy CONFIG/YAML imports in CLI tools."""

    def test_GLOBAL_ARC_31_lazy_cli_imports(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)

            # Prepare minimal workspaces for subprocess #1 (no CSV vs with CSV)
            mini_no_csv = tmp_root / "mini_no_csv"
            (mini_no_csv / "tools").mkdir(parents=True, exist_ok=True)
            (mini_no_csv / "tools/sample.py").write_text("# tools/sample.py\nVAL = 1\n", encoding="utf-8")

            mini_with_csv = tmp_root / "mini_with_csv"
            (mini_with_csv / "config/csv").mkdir(parents=True, exist_ok=True)
            (mini_with_csv / "config/ini").mkdir(parents=True, exist_ok=True)
            (mini_with_csv / "config/ini/global_dags.ini").write_text(
                "; config/ini/global_dags.ini\n; [GLOBAL-ARC-52]\n"
                "[dags]\nregistry = [\"iso\"]\ndefault_dag = iso\n"
                "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = [\"toi\"]\n"
                "requires_infra_preflight = false\nrequires_overture_preflight = false\n"
                "requires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n"
                "[dag]\nexecution_order = []\n",
                encoding="utf-8",
            )
            (mini_with_csv / "config/csv/demo_cfg.csv").write_text("id,enabled\nA,true\n", encoding="utf-8")

            # 1. Subprocess #1: fresh Python on /app with sys.addaudithook before imports
            probe_repo_script = f"""
import contextlib, io, sys
from pathlib import Path

opened = []
def _hook(event, args):
    if event == "open" and args:
        opened.append(str(args[0]))

sys.addaudithook(_hook)
sys.path.insert(0, {repo_root.as_posix()!r})

import tools.base_tool as bt, tools.audit_dead_refs as adr, tools.make_help as mh
import tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor as m_csv, tools.mixins.audit_workspace.mixin_exception_sig_auditor as m_exc, tools.mixins.audit_workspace.mixin_stray_scanner as m_stray
import tools.mixins.audit_workspace as aw_pkg, tools.audit_workspace as aw_mod
mini_no_csv, mini_with_csv = Path({mini_no_csv.as_posix()!r}), Path({mini_with_csv.as_posix()!r})
t_default, t_custom = bt.BaseCLITool(root_dir=mini_no_csv), bt.BaseCLITool(root_dir=mini_no_csv, config={{"k": "v"}})
t_dead, t_help, t_ws = adr.AuditDeadRefsTool(root_dir=mini_no_csv), mh.MakeHelpTool(root_dir=mini_no_csv), aw_mod.AuditWorkspaceTool(root_dir=mini_no_csv)
assert "config.settings" not in sys.modules and "config" not in sys.modules and "core.utils.utils_dag_routing" not in sys.modules
assert not any("audit_rules.yaml" in p or p.endswith(".ini") for p in opened), f"Eager file reads: {{opened}}"

# Lazy load on demand: scope="py" reads audit_rules.yaml without loading config.settings or utils_dag_routing
with contextlib.redirect_stdout(io.StringIO()):
    res_py = t_dead.execute(scope="py")
assert res_py["exit_code"] == 0
assert any("audit_rules.yaml" in p for p in opened), "audit_rules.yaml was not loaded lazily on scope=py"
assert "config.settings" not in sys.modules
assert "core.utils.utils_dag_routing" not in sys.modules

# Lazy PEP 562 exports on tools.make_help, tools.mixins.audit_workspace & tools.audit_workspace + __dir__ + tagged AttributeError
for sym in ("MAKEFILE_SECTIONS", "DEPRECATED_WRAPPERS", "UNDERSCORE_ALIASES", "EXCLUDED_DEPRECATED_AND_ALIASES"):
    assert sym in dir(mh)
    val = getattr(mh, sym)
    assert isinstance(val, tuple) and len(val) > 0, f"Invalid lazy export {{sym}}"
try:
    getattr(mh, "UNKNOWN_CONST")
    raise AssertionError("Expected AttributeError for UNKNOWN_CONST")
except AttributeError as exc:
    assert "[TOOL-DEVEX-01]" in str(exc) and "[GLOBAL-ARC-31]" in str(exc), str(exc)
for facade in (aw_pkg, aw_mod):
    for sym in ("LEGACY_FILES_TO_ELIMINATE", "TOOL_MIXIN_SUBDIRS", "EXPECTED_MIXIN_SUBDIRS", "FORBIDDEN_DEFAULT_SIGNATURES"):
        assert sym in dir(facade), f"{{sym}} missing from dir({{facade.__name__}})"
    assert isinstance(getattr(facade, "LEGACY_FILES_TO_ELIMINATE"), tuple) and len(getattr(facade, "LEGACY_FILES_TO_ELIMINATE")) > 0
    assert isinstance(getattr(facade, "TOOL_MIXIN_SUBDIRS"), tuple) and len(getattr(facade, "TOOL_MIXIN_SUBDIRS")) > 0
    assert isinstance(getattr(facade, "FORBIDDEN_DEFAULT_SIGNATURES"), dict) and len(getattr(facade, "FORBIDDEN_DEFAULT_SIGNATURES")) > 0
    try:
        getattr(facade, "UNKNOWN_WS_CONST")
        raise AssertionError("Expected AttributeError for UNKNOWN_WS_CONST")
    except AttributeError as exc:
        assert "[GLOBAL-ARC-31]" in str(exc), str(exc)
assert m_csv.CsvSovereigntyAuditorMixin._load_csv_sovereignty_rules() is m_csv.CsvSovereigntyAuditorMixin._load_csv_sovereignty_rules()
assert m_exc.ExceptionAndSignatureAuditorMixin._load_exception_sig_rules() is m_exc.ExceptionAndSignatureAuditorMixin._load_exception_sig_rules()
assert m_stray.StrayScannerMixin._load_stray_rules() is m_stray.StrayScannerMixin._load_stray_rules()
assert "config.settings" not in sys.modules and "core.utils.utils_dag_routing" not in sys.modules
assert isinstance(t_ws, aw_mod.AuditWorkspaceTool)

# Lazy BaseCLITool.config property + StrictConfig caching + setter
cfg_default = t_default.config
assert "config.settings" in sys.modules
from config.settings import CONFIG, StrictConfig
assert isinstance(cfg_default, StrictConfig)
assert t_default.config is cfg_default
try:
    cfg_default.get("dags")
    raise AssertionError("StrictConfig.get should be forbidden")
except AttributeError as exc:
    assert "[GLOBAL-ARC-25]" in str(exc), str(exc)

cfg_custom = t_custom.config
assert isinstance(cfg_custom, StrictConfig) and cfg_custom["k"] == "v"
t_custom.config = {{"x": 1}}
cfg_updated = t_custom.config
assert isinstance(cfg_updated, StrictConfig) and cfg_updated["x"] == 1
t_custom.config = None
cfg_reset = t_custom.config
assert isinstance(cfg_reset, StrictConfig) and cfg_reset is CONFIG

# Lazy load on demand: scope="csv" loads core.utils.utils_dag_routing
assert "core.utils.utils_dag_routing" not in sys.modules
with contextlib.redirect_stdout(io.StringIO()):
    adr.AuditDeadRefsTool(root_dir=mini_with_csv).execute(scope="csv")
assert "core.utils.utils_dag_routing" in sys.modules
assert isinstance(t_help, mh.MakeHelpTool)
"""
            p1 = subprocess.run([sys.executable, "-c", probe_repo_script], cwd=tmp_str, env=clean_env, capture_output=True, text=True)
            assert p1.returncode == 0, f"Subprocess #1 failed:\nSTDOUT:\n{p1.stdout}\nSTDERR:\n{p1.stderr}"

            # 1b. Fresh checks proving scope="csv" & EXPECTED_MIXIN_SUBDIRS load config.settings/utils_dag_routing on demand
            probe_csv_script = f"""
import contextlib, io, sys
from pathlib import Path
sys.path.insert(0, {repo_root.as_posix()!r})
from tools.audit_dead_refs import AuditDeadRefsTool
assert "config.settings" not in sys.modules and "core.utils.utils_dag_routing" not in sys.modules
with contextlib.redirect_stdout(io.StringIO()):
    AuditDeadRefsTool(root_dir=Path({mini_with_csv.as_posix()!r})).execute(scope="csv")
assert "config.settings" in sys.modules and "core.utils.utils_dag_routing" in sys.modules
"""
            p1b = subprocess.run([sys.executable, "-c", probe_csv_script], cwd=tmp_str, env=clean_env, capture_output=True, text=True)
            assert p1b.returncode == 0, f"Subprocess #1b failed:\nSTDOUT:\n{p1b.stdout}\nSTDERR:\n{p1b.stderr}"

            probe_exp_script = f"""
import sys
sys.path.insert(0, {repo_root.as_posix()!r})
import tools.mixins.audit_workspace as aw_pkg, tools.audit_workspace as aw_mod
assert "config.settings" not in sys.modules and "core.utils.utils_dag_routing" not in sys.modules
exp1, exp2 = aw_pkg.EXPECTED_MIXIN_SUBDIRS, aw_mod.EXPECTED_MIXIN_SUBDIRS
assert "config.settings" in sys.modules and "core.utils.utils_dag_routing" in sys.modules
assert exp1 == exp2 and "tools/mixins/audit_workspace" in exp1
"""
            p1c = subprocess.run([sys.executable, "-c", probe_exp_script], cwd=tmp_str, env=clean_env, capture_output=True, text=True)
            assert p1c.returncode == 0, f"Subprocess #1c failed:\nSTDOUT:\n{p1c.stdout}\nSTDERR:\n{p1c.stderr}"

            # 2. Subprocess #2: isolated TemporaryDirectory mirror WITHOUT config/
            ext_pkg = tmp_root / "ext_pkg"
            for rel_f in (
                "tools/__init__.py", "tools/base_tool.py", "tools/audit_dead_refs.py", "tools/make_help.py",
                "tools/audit_workspace.py", "tools/export_codebase.py", "tools/sync_headers.py", "tools/om_manager.py",
                "tools/mixins/__init__.py", "core/__init__.py", "core/utils/__init__.py", "core/utils/utils_config.py",
            ):
                dst = ext_pkg / rel_f
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(repo_root / rel_f, dst)
            for rel_d in (
                "tools/mixins/impact_graph", "tools/mixins/audit_workspace", "tools/mixins/audit_fractal",
                "tools/mixins/export_codebase", "tools/mixins/sync_headers", "tools/mixins/om_manager", "core/utils/config",
            ):
                shutil.copytree(repo_root / rel_d, ext_pkg / rel_d)
            assert not (ext_pkg / "config").exists()

            ext_ws = tmp_root / "ext_ws"
            (ext_ws / "makefiles").mkdir(parents=True, exist_ok=True)
            (ext_ws / "tools").mkdir(parents=True, exist_ok=True)
            (ext_ws / "Makefile").write_text("# Makefile\ninclude makefiles/00_demo.mk\n", encoding="utf-8")
            (ext_ws / "makefiles/00_demo.mk").write_text(
                "# makefiles/00_demo.mk\n.PHONY: demo-ok\n"
                "# Purpose: Run isolated demo target.\n"
                "# Examples:\n#   make demo-ok\n#   make demo-ok flag=1\n"
                "demo-ok:\n\t@echo ok\n",
                encoding="utf-8",
            )
            (ext_ws / "tools/demo.py").write_text("# tools/demo.py\ndef main() -> int:\n    return 0\n", encoding="utf-8")
            custom_rules = tmp_root / "custom_rules.yaml"
            custom_rules.write_text(
                "dead_refs:\n  tests_only_contract_mods: []\n  tests_only_contract_defs: []\n"
                "make_help:\n  makefile_sections:\n    - {file: 'makefiles/00_demo.mk', title: 'DEMO'}\n"
                "  deprecated_wrappers: []\n  underscore_aliases: []\n  extra_excluded_aliases: []\n"
                "stray_scanner:\n  legacy_files_to_eliminate: []\n  tool_mixin_subdirs: []\n"
                "exception_sig:\n  forbidden_default_signatures: []\n  extra_contract_stems: []\n  extra_contract_executors: []\n"
                "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files: {}\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n",
                encoding="utf-8",
            )

            probe_ext_script = f"""
import contextlib, io, sys
from pathlib import Path
from tools.base_tool import BaseCLITool
from tools.audit_dead_refs import AuditDeadRefsTool
import tools.make_help as mh
import tools.mixins.audit_workspace as aw_pkg
import tools.audit_workspace as aw_mod
from tools.mixins.audit_workspace import CsvSovereigntyAuditorMixin, ExceptionAndSignatureAuditorMixin, StrayScannerMixin

ext_ws = Path({ext_ws.as_posix()!r})
custom_rules = Path({custom_rules.as_posix()!r})
assert not (Path.cwd() / "config").exists() and not (ext_ws / "config").exists()

bt = BaseCLITool(root_dir=ext_ws)
assert bt.root_dir == ext_ws
with contextlib.redirect_stdout(io.StringIO()):
    rc_help = mh.MakeHelpTool(root_dir=ext_ws, rules_path=custom_rules).execute(check=True)
    res_dead = AuditDeadRefsTool(root_dir=ext_ws, rules_path=custom_rules).execute(scope="py")
assert rc_help == 0 and res_dead["exit_code"] == 0
assert StrayScannerMixin.collect_stray_files(ext_ws, rules_path=custom_rules) == ([], [])
assert ExceptionAndSignatureAuditorMixin.collect_untagged_raises_and_defaults(ext_ws, [], rules_path=custom_rules) == ([], [])
assert CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_ws, rules_path=custom_rules) == []

for label, fn, tag in (
    ("MakeHelpTool.execute", lambda: mh.MakeHelpTool(root_dir=ext_ws).execute(check=True), "[TOOL-DEVEX-01]"),
    ("make_help.__getattr__", lambda: getattr(mh, "MAKEFILE_SECTIONS"), "[TOOL-DEVEX-01]"),
    ("AuditDeadRefsTool.execute", lambda: AuditDeadRefsTool(root_dir=ext_ws).execute(scope="py"), "[TOOL-DEVEX-11]"),
    ("StrayScannerMixin.collect_stray_files", lambda: StrayScannerMixin.collect_stray_files(ext_ws), "[GLOBAL-ARC-31]"),
    ("ExceptionAndSignatureAuditorMixin.collect_untagged", lambda: ExceptionAndSignatureAuditorMixin.collect_untagged_raises_and_defaults(ext_ws, []), "[GLOBAL-ARC-31]"),
    ("CsvSovereigntyAuditorMixin.collect_csv", lambda: CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_ws), "[GLOBAL-ARC-30]"),
    ("audit_workspace_pkg.__getattr__", lambda: getattr(aw_pkg, "LEGACY_FILES_TO_ELIMINATE"), "[GLOBAL-ARC-31]"),
    ("audit_workspace_mod.__getattr__", lambda: getattr(aw_mod, "FORBIDDEN_DEFAULT_SIGNATURES"), "[GLOBAL-ARC-31]"),
):
    try:
        fn()
        raise AssertionError(f"{{label}} should fail fast with FileNotFoundError")
    except FileNotFoundError as exc:
        assert tag in str(exc) and "[GLOBAL-ARC-27]" in str(exc), f"{{label}}: {{exc}}"
"""
            ext_env = {**clean_env, "PYTHONPATH": ext_pkg.as_posix()}
            p2 = subprocess.run([sys.executable, "-c", probe_ext_script], cwd=ext_pkg.as_posix(), env=ext_env, capture_output=True, text=True)
            assert p2.returncode == 0, f"Subprocess #2 failed:\nSTDOUT:\n{p2.stdout}\nSTDERR:\n{p2.stderr}"

            # 3. In-process non-regression for BaseCLITool subclasses & standalone CLI --help without PYTHONPATH
            for tool_inst in (BatchSchedulerTool(root_dir=repo_root), MakeHelpTool(root_dir=repo_root), AuditDeadRefsTool(root_dir=repo_root)):
                assert isinstance(tool_inst.config, StrictConfig) and "dags.registry" in tool_inst.config

            for script_rel in ("tools/audit_dead_refs.py", "tools/make_help.py", "tools/audit_workspace.py"):
                cli_help = subprocess.run([sys.executable, (repo_root / script_rel).as_posix(), "--help"], cwd=tmp_str, env=clean_env, capture_output=True, text=True)
                assert cli_help.returncode == 0, f"{script_rel} --help failed: {cli_help.stderr}"
