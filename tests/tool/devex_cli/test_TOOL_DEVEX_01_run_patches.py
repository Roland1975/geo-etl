# tests/tool/devex_cli/test_TOOL_DEVEX_01_run_patches.py
# VERSION ID: 04

import zipfile
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.run_patches import RunPatchesTool


class TestToolDevex01RunPatches(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates session isolation, FIFO multi-bundle apply, Dry-Run fail-fast & rollback."""

    def test_TOOL_DEVEX_01_run_patches_dry_run_apply_and_rollback(self) -> None:
        ws = self.tmp_path / "repo"
        (ws / "tmp").mkdir(parents=True)
        (ws / "docs/v1.58").mkdir(parents=True)
        (ws / "docs/v1.58/dummy.yaml").write_text("# docs/v1.58/dummy.yaml\n# VERSION ID: 01\n", encoding="utf-8")
        existing_f = ws / "core_mod.py"
        delete_f = ws / "obsolete_mod.py"
        existing_f.write_text("# core_mod.py\n# VERSION ID: 01\nx = 10\n", encoding="utf-8")
        delete_f.write_text("# obsolete_mod.py\n# VERSION ID: 01\ny = 20\n", encoding="utf-8")

        tool = RunPatchesTool(root_dir=ws)
        tool.execute(set_session="sess_unit_01", run_checks=False)
        assert (ws / "tmp/.active_session").read_text(encoding="utf-8").strip() == "sess_unit_01"

        bad_ops = [{"type": "patch", "path": "core_mod.py", "old": "x = 999", "new": "x = 42"}]
        bad_zip = ws / "tmp" / "20261106T120000_patches_bundle.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("20261106T120000_apply_batch_01.py", f"OPERATIONS = {repr(bad_ops)}\n")

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Patch Dry-Run Failed"):
            tool.execute(run_checks=False)
        assert "x = 10" in existing_f.read_text(encoding="utf-8")
        for f in (ws / "tmp/sessions/sess_unit_01/bundles").glob("*.zip"):
            f.unlink()

        ops_a = [{"type": "patch", "path": "core_mod.py", "old": "# VERSION ID: 01\nx = 10", "new": "# VERSION ID: 02\nx = 42"}]
        ops_b = [
            {"type": "write", "path": "new_pkg/created.py", "content": "# new_pkg/created.py\n# VERSION ID: 01\nz = 1\n"},
            {"type": "delete_file", "path": "obsolete_mod.py"},
        ]
        zip_a = ws / "tmp" / "20261106T120100_patches_bundle.zip"
        zip_b = ws / "tmp" / "20261106T120200_patches_bundle.zip"
        with zipfile.ZipFile(zip_a, "w") as zf:
            zf.writestr("20261106T120100_apply_batch_01.py", f"OPERATIONS = {repr(ops_a)}\n")
        with zipfile.ZipFile(zip_b, "w") as zf:
            zf.writestr("20261106T120200_apply_batch_01.py", f"OPERATIONS = {repr(ops_b)}\n")

        backup_zip = tool.execute(run_checks=False)
        assert backup_zip.exists()
        assert "x = 42" in existing_f.read_text(encoding="utf-8")
        assert (ws / "new_pkg/created.py").exists() and not delete_f.exists()
        assert (ws / "tmp/sessions/sess_unit_01/applied/20261106T120100_patches_bundle.zip").exists()
        assert (ws / "tmp/sessions/sess_unit_01/applied/20261106T120200_patches_bundle.zip").exists()

        delta_path = tool.execute(export_delta=True, run_checks=False)
        assert delta_path.exists() and "docs/v1.58/dummy.yaml" in delta_path.read_text(encoding="utf-8")

        tool.execute(rollback=True, run_checks=False)
        assert delete_f.exists() and not (ws / "new_pkg/created.py").exists()
        tool.execute(rollback=True, run_checks=False)
        assert "x = 10" in existing_f.read_text(encoding="utf-8")
