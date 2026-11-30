# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_batch_timeout_ini_param.py

import inspect
import math
import os
from pathlib import Path
import subprocess
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest
import yaml

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.agy_run import (
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_MAX_TIMEOUT,
    build_arg_parser,
    resolve_idle_timeout,
    resolve_max_timeout,
)
from tools.batch_scheduler import BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler import AgySettingsMixin, BatchPtyHealingMixin
from tools.mixins.batch_scheduler.mixin_batch_worker import _STRIP_MAKE_ENV_KEYS


class TestToolDevex04BatchTimeoutIniParam(BaseGeoETLTest):
    """[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-25] Validates INI externalization and CLI/Makefile propagation of batch timeouts."""

    def test_TOOL_DEVEX_04_batch_timeout_ini_param_and_propagation(self) -> None:
        # 1. INI SSOT values, module constants, self-healing default & dynamic CLI help
        assert float(CONFIG["batch.max_timeout_sec"]) == 43200.0
        assert float(CONFIG["batch.idle_timeout_sec"]) == 1800.0
        assert DEFAULT_MAX_TIMEOUT == 43200.0 and DEFAULT_IDLE_TIMEOUT == 1800.0
        heal_sig = inspect.signature(BatchPtyHealingMixin.run_phase_with_self_healing)
        assert heal_sig.parameters["max_timeout"].default == DEFAULT_MAX_TIMEOUT == 43200.0
        help_txt = build_arg_parser().format_help()
        assert "43200.0" in help_txt and "1800.0" in help_txt and "config/ini/global_dags.ini" in help_txt and "14400.0" not in help_txt

        # 2. Strict precedence CLI > env > INI, blank env fallback & ignore_env immunity
        custom_cfg: Dict[str, Any] = {"batch.max_timeout_sec": 28800.0, "batch.idle_timeout_sec": 900.0}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_TIMEOUT", None)
            os.environ.pop("AGY_IDLE_TIMEOUT", None)
            assert AgySettingsMixin.resolve_batch_timeout("max", config=custom_cfg) == 28800.0
            assert AgySettingsMixin.resolve_batch_timeout("idle", config=custom_cfg) == 900.0
            assert resolve_max_timeout() == 43200.0 and resolve_idle_timeout() == 1800.0
        with patch.dict(os.environ, {"AGY_TIMEOUT": "   ", "AGY_IDLE_TIMEOUT": "\t\n"}, clear=False):
            assert AgySettingsMixin.resolve_batch_timeout("max", config=custom_cfg) == 28800.0
            assert AgySettingsMixin.resolve_batch_timeout("idle", config=custom_cfg) == 900.0
        with patch.dict(os.environ, {"AGY_TIMEOUT": "10800", "AGY_IDLE_TIMEOUT": "600"}, clear=False):
            assert AgySettingsMixin.resolve_batch_timeout("max", config=custom_cfg) == 10800.0
            assert AgySettingsMixin.resolve_batch_timeout("max", override=7200.0, config=custom_cfg) == 7200.0
            assert AgySettingsMixin.resolve_batch_timeout("max", config=custom_cfg, ignore_env=True) == 28800.0
            assert AgySettingsMixin.resolve_batch_timeout("idle", config=custom_cfg) == 600.0
            assert AgySettingsMixin.resolve_batch_timeout("idle", override=300.0, config=custom_cfg) == 300.0
            assert AgySettingsMixin.resolve_batch_timeout("idle", config=custom_cfg, ignore_env=True) == 900.0

        # 3. Fail-Fast rejections (unknown kind, missing INI key, invalid CLI/env/INI values)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\] Unknown batch timeout kind"):
            AgySettingsMixin.resolve_batch_timeout("bogus")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGY_TIMEOUT", None)
            with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\] \[TOOL-DEVEX-04\] Missing required configuration key 'batch\.max_timeout_sec'"):
                AgySettingsMixin.resolve_batch_timeout("max", config={})
        bad_vals: List[Any] = [0, -5.0, float("nan"), float("inf"), float("-inf"), True, False, "abc"]
        for bad in bad_vals:
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                AgySettingsMixin.resolve_batch_timeout("max", override=bad)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                AgySettingsMixin.resolve_batch_timeout("max", config={"batch.max_timeout_sec": bad}, ignore_env=True)
        for bad_env in ("0", "-10", "nan", "inf", "-inf", "abc"):
            with patch.dict(os.environ, {"AGY_TIMEOUT": bad_env, "AGY_IDLE_TIMEOUT": bad_env}, clear=False):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                    resolve_max_timeout()
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                    resolve_idle_timeout()
        assert math.isfinite(DEFAULT_MAX_TIMEOUT) and math.isfinite(DEFAULT_IDLE_TIMEOUT)

        # 4. End-to-end propagation: plan_batch, batch_main, run_batch.sh, replay, resume_batch, worker & Makefile
        sim_root = self.tmp_path / "sim_timeout_repo"
        (sim_root / "docs/missions").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/prompts").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/v1.62").mkdir(parents=True, exist_ok=True)
        (sim_root / "docs/missions/001_alpha_test.md").write_text("# docs/missions/001_alpha_test.md\n# Mission 001\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n", encoding="utf-8")
        (sim_root / "docs/prompts/inv.txt").write_text("INV {OM_SLUG}\n", encoding="utf-8")
        (sim_root / "docs/prompts/run.txt").write_text("RUN {OM_SLUG}\n", encoding="utf-8")
        (sim_root / "docs/v1.62/prompt_initio.txt").write_text("# docs/v1.62/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\ndocument:\n  title: test\n", encoding="utf-8")
        tool = BatchSchedulerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                tool.plan_batch("1", lot_override=1, auto_start=False, timeout=-1.0)
            lot1_dir = tool.plan_batch("1", lot_override=1, auto_start=False)
            with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool):
                assert batch_main(["plan", "--ids", "1", "--lot", "2", "--no-start", "--timeout", "21600", "--idle-timeout", "900"]) == 0
        lot2_dir = next((sim_root / "data/batches").glob("ISO_*_lot2.0"))
        plan1 = yaml.safe_load((lot1_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        plan2 = yaml.safe_load((lot2_dir / "batch_plan.yaml").read_text(encoding="utf-8"))
        assert plan1["timeout"] is None and plan1["idle_timeout"] is None
        assert plan2["timeout"] == 21600.0 and plan2["idle_timeout"] == 900.0
        cmd1 = (lot1_dir / "batch_plan_command.txt").read_text(encoding="utf-8").strip()
        cmd2 = (lot2_dir / "batch_plan_command.txt").read_text(encoding="utf-8").strip()
        assert "timeout=" not in cmd1 and "idle_timeout=" not in cmd1
        assert 'timeout="21600.0"' in cmd2 and 'idle_timeout="900.0"' in cmd2
        (lot2_dir / "batch_plan_command.txt").unlink()
        replayed2 = tool.format_batch_replay_command(lot2_dir)
        assert 'timeout="21600.0"' in replayed2 and 'idle_timeout="900.0"' in replayed2
        for sh_p in (lot1_dir / "run_batch.sh", lot2_dir / "run_batch.sh"):
            subprocess.run(["bash", "-n", sh_p.as_posix()], check=True)
        sh1_txt = (lot1_dir / "run_batch.sh").read_text(encoding="utf-8")
        sh2_txt = (lot2_dir / "run_batch.sh").read_text(encoding="utf-8")
        assert "unset MAKEFLAGS MFLAGS MAKEOVERRIDES MAKELEVEL lot ids timeout idle_timeout" in sh1_txt
        assert 'BATCH_TIMEOUT="${BATCH_TIMEOUT:-}" ; BATCH_IDLE_TIMEOUT="${BATCH_IDLE_TIMEOUT:-}"' in sh1_txt
        assert 'BATCH_TIMEOUT="${BATCH_TIMEOUT:-21600.0}" ; BATCH_IDLE_TIMEOUT="${BATCH_IDLE_TIMEOUT:-900.0}"' in sh2_txt
        assert '${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} ${TIMEOUT_ARGS[@]+"${TIMEOUT_ARGS[@]}"}' in sh1_txt
        assert '${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} ${TIMEOUT_ARGS[@]+"${TIMEOUT_ARGS[@]}"}' in sh1_txt

        # Worker isolation: resume_batch timeout applies ONLY to 1st lot, not leaked to 2nd QUEUED lot
        for d in (lot1_dir, lot2_dir):
            (d / "run_batch.sh").write_text("#!/usr/bin/env bash\necho \"TO=${BATCH_TIMEOUT:-NONE} ITO=${BATCH_IDLE_TIMEOUT:-NONE}\"\n", encoding="utf-8")
            os.chmod(d / "run_batch.sh", 0o755)
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            assert tool.resume_batch(lot1_dir.name, bg=False, timeout=18000.0, idle_timeout=600.0) == 0
        assert "TO=18000.0 ITO=600.0" in (lot1_dir / "batch_master.log").read_text(encoding="utf-8")
        assert "TO=NONE ITO=NONE" in (lot2_dir / "batch_master.log").read_text(encoding="utf-8")

        # spawn_detached_worker propagates --timeout/--idle-timeout and strips leaked Make env vars
        assert "timeout" in _STRIP_MAKE_ENV_KEYS and "idle_timeout" in _STRIP_MAKE_ENV_KEYS
        captured_popen: Dict[str, Any] = {}
        fake_proc = MagicMock(pid=99999)
        with patch.dict(os.environ, {"timeout": "999", "idle_timeout": "888"}, clear=False), patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", return_value=fake_proc) as m_popen:
            pid = tool.spawn_detached_worker(start_batch_id=lot1_dir.name, resume=True, timeout=36000.0, idle_timeout=1200.0)
            captured_popen["cmd"] = m_popen.call_args.args[0]
            captured_popen["env"] = m_popen.call_args.kwargs["env"]
        assert pid == 99999
        assert "--timeout" in captured_popen["cmd"] and "36000.0" in captured_popen["cmd"]
        assert "--idle-timeout" in captured_popen["cmd"] and "1200.0" in captured_popen["cmd"]
        assert "timeout" not in captured_popen["env"] and "idle_timeout" not in captured_popen["env"]

        # Makefile dry-run: CLI origin passes flags, non-CLI env vars are ignored
        repo_root = Path(__file__).resolve().parents[3]
        iso_env = _isolated_batch_env(sim_root)
        mk_plan = subprocess.run(["make", "-n", "batch-plan", "ids=001", "timeout=43200", "idle_timeout=1800"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert '--timeout "43200"' in mk_plan.stdout and '--idle-timeout "1800"' in mk_plan.stdout
        mk_res = subprocess.run(["make", "-n", "batch-plan", "resume=1", "lot=1", "timeout=21600", "idle_timeout=900"], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True)
        assert '--timeout "21600"' in mk_res.stdout and '--idle-timeout "900"' in mk_res.stdout
        leak_env = _isolated_batch_env(sim_root)
        leak_env["timeout"] = "12345"
        leak_env["idle_timeout"] = "678"
        mk_leak = subprocess.run(["make", "-n", "batch-plan", "ids=001"], cwd=str(repo_root), env=leak_env, capture_output=True, text=True, check=True)
        assert "--timeout" not in mk_leak.stdout and "--idle-timeout" not in mk_leak.stdout

        # 5. Static guard: zero residual hardcoded 14400.0 literal in tools/**/*.py
        offenders = [p.relative_to(repo_root).as_posix() for p in sorted((repo_root / "tools").rglob("*.py")) if "14400.0" in p.read_text(encoding="utf-8")]
        assert offenders == [], f"Hardcoded 14400.0 literal still present in tools/: {offenders}"
