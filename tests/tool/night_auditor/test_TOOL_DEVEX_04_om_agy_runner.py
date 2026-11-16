# tests/tool/night_auditor/test_TOOL_DEVEX_04_om_agy_runner.py
# VERSION ID: 03

import json
from typing import Any
from unittest.mock import MagicMock, patch
import zipfile
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.mixins.run_patches.mixin_patch_bundle_loader import _BUNDLE_RE
from tools.run_om_agy import OmAgyRunnerTool, parse_om_agent_json
from tools.run_patches import RunPatchesTool


class TestToolDevex04OmAgyRunner(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-27] Validates multi-batch OM-AGY FIFO ZIP generation, PHASE_3_FIX auto-repair, and Fail-Fast JSON validation."""

    @patch("tools.run_om_agy.subprocess.run")
    def test_TOOL_DEVEX_04_om_agy_multi_batch_zip_and_patch(
        self, mock_subproc: MagicMock
    ) -> None:
        exp_dir = self.tmp_path / "tmp"
        exp_dir.mkdir(parents=True, exist_ok=True)
        exp_file = exp_dir / "export_geo-etl_full_v1.47.txt"
        exp_file.write_text("FILE : docs/v1.47/prompt_initio.txt\nOM-AGY brief\n", encoding="utf-8")

        settings_file = self.tmp_path / ".gemini" / "settings.json"
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        settings_file.write_text(
            json.dumps({"oauth": {"refresh_token": "keep_me_secret"}}),
            encoding="utf-8",
        )

        turn_0_1 = (
            "Preamble noise {\"hint\": 1} before fenced JSON.\n```json\n"
            + json.dumps({
                "phase": "PHASE_0_1",
                "batch_index": 0,
                "total_batches_estimated": 2,
                "is_last_batch": False,
                "summary_table_md": "| File | Operation | Justification |",
                "operations": [],
            })
            + "\n```\nTrailing commentary."
        )
        turn_b1 = json.dumps({
            "phase": "PHASE_2",
            "batch_index": 1,
            "total_batches_estimated": 2,
            "is_last_batch": False,
            "summary_table_md": "| demo_om.py | write | Batch 1 |",
            "operations": [
                {
                    "type": "write",
                    "path": "demo_om.py",
                    "content": "CFG = {'nested': {'a': 1}}\nVALUE = 1\n",
                },
            ],
        })
        turn_b2 = json.dumps({
            "phase": "PHASE_2",
            "batch_index": 2,
            "total_batches_estimated": 2,
            "is_last_batch": True,
            "summary_table_md": "| demo_om.py | patch | Batch 2 |",
            "operations": [
                {
                    "type": "patch",
                    "path": "demo_om.py",
                    "old": "VALUE = 1",
                    "new": "VALUE = 2\nEXTRA = {'k': 9}",
                },
            ],
        })

        tool = OmAgyRunnerTool(root_dir=self.tmp_path)

        mock_subproc.side_effect = [
            MagicMock(stdout=turn_0_1),
            MagicMock(stdout=turn_b1),
            MagicMock(stdout=turn_b2),
        ]
        queued_zips = tool.execute(
            session="om_fifo_queue",
            no_patch=True,
            settings_path=settings_file,
        )
        assert mock_subproc.call_count == 3
        assert len(queued_zips) == 2
        bundles_dir = self.tmp_path / "tmp" / "sessions" / "om_fifo_queue" / "bundles"
        for idx, z_path in enumerate(queued_zips, start=1):
            assert z_path.parent == bundles_dir and z_path.exists()
            assert _BUNDLE_RE.match(z_path.name) is not None
            with zipfile.ZipFile(z_path, "r") as zf:
                names = zf.namelist()
                assert len(names) == 1 and names[0].endswith(f"_apply_batch_{idx:02d}.py")
                lines = zf.read(names[0]).decode("utf-8").splitlines()
                assert lines[0] == f"# {names[0]}" and lines[1] == "# VERSION ID: 01"
        assert queued_zips[0].name < queued_zips[1].name

        RunPatchesTool(root_dir=self.tmp_path).execute(
            session_override="om_fifo_queue", run_checks=False
        )
        assert (self.tmp_path / "demo_om.py").read_text(encoding="utf-8") == (
            "CFG = {'nested': {'a': 1}}\nVALUE = 2\nEXTRA = {'k': 9}\n"
        )

        saved_cfg = json.loads(settings_file.read_text(encoding="utf-8"))
        assert saved_cfg["oauth"]["refresh_token"] == "keep_me_secret"

        turn_b1_last = json.dumps({
            "phase": "PHASE_2",
            "is_last_batch": True,
            "operations": [{"type": "write", "path": "fix_me.py", "content": "X = 0\n"}],
        })
        turn_fix_1 = json.dumps({
            "phase": "PHASE_3_FIX",
            "is_last_batch": True,
            "operations": [{"type": "patch", "path": "fix_me.py", "old": "X = 0", "new": "X = 42"}],
        })

        real_execute = RunPatchesTool.execute
        call_counter = {"count": 0}

        def flaky_patch_execute(patcher_self: RunPatchesTool, **kwargs: Any) -> Any:
            call_counter["count"] += 1
            sess = str(kwargs["session_override"])
            real_execute(patcher_self, session_override=sess, run_checks=False)
            if call_counter["count"] == 1:
                err_f = patcher_self.root_dir / "tmp" / "sessions" / sess / "logs" / "last_error_report.txt"
                err_f.write_text("3. MYPY : FAIL on fix_me.py\n", encoding="utf-8")
                raise SystemExit(1)
            return patcher_self.root_dir / "tmp"

        mock_subproc.reset_mock()
        mock_subproc.side_effect = [
            MagicMock(stdout=turn_0_1),
            MagicMock(stdout=turn_b1_last),
            MagicMock(stdout=turn_fix_1),
        ]
        with patch.object(RunPatchesTool, "execute", autospec=True, side_effect=flaky_patch_execute):
            all_zips = tool.execute(
                session="om_phase3_fix",
                no_patch=False,
                max_retries=2,
                settings_path=settings_file,
            )
        assert len(all_zips) == 2 and all(_BUNDLE_RE.match(p.name) for p in all_zips)
        assert "3. MYPY : FAIL on fix_me.py" in str(mock_subproc.call_args_list[2])
        assert (self.tmp_path / "fix_me.py").read_text(encoding="utf-8") == "X = 42\n"

        mock_subproc.reset_mock()
        mock_subproc.side_effect = [
            MagicMock(stdout=turn_0_1),
            MagicMock(stdout=turn_b1_last),
            MagicMock(stdout=turn_fix_1),
        ]
        with patch.object(
            RunPatchesTool, "execute", side_effect=RuntimeError("[GLOBAL-ARC-27] Persistent QA failure")
        ):
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-27\].*auto-fix exhausted"):
                tool.execute(session="om_exhausted", max_retries=1, settings_path=settings_file)

        for bad_payload in (
            "   ",
            "```json\n{\"phase\": \"PHASE_0_1\", BROKEN\n```",
            json.dumps({"is_last_batch": False, "operations": []}),
            json.dumps({"phase": "PHASE_2", "operations": []}),
            json.dumps({"phase": "PHASE_2", "is_last_batch": True, "operations": [{"type": "bad", "path": "a.py"}]}),
        ):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\]"):
                parse_om_agent_json(bad_payload)
