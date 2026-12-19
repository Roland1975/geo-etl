# tests/tool/devex_cli/test_TOOL_DEVEX_01_check_fast_mixin_targeting.py

import contextlib
import io
from pathlib import Path
import time
from typing import List
from unittest.mock import MagicMock, patch

from tests.base_test import BaseGeoETLTest
from tools.check_qa import CheckQaTool


class TestToolDevex01CheckFastMixinTargeting(BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates tier1b mixin test targeting precision and velocity in make check-fast."""

    def test_TOOL_DEVEX_01_check_fast_mixin_targeting(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1. Real repository precision & latency on batch_telemetry mixin (2 targeted tests vs 30 via tier2)
        t0 = time.perf_counter()
        tel_tests = CheckQaTool.resolve_impacted_tests(repo_root, ["tools/mixins/batch_scheduler/mixin_batch_telemetry.py"])
        dt = time.perf_counter() - t0
        exp_tel = {
            "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_kv_telemetry.py",
            "tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_status_telemetry.py",
        }
        assert set(tel_tests) == exp_tel
        assert len(tel_tests) <= 5 and dt < 0.5
        assert all("no_psutil_telemetry" not in t for t in tel_tests)
        assert all("batch_archive_and_3digit_om" not in t for t in tel_tests)

        # 2. Real repository: core mixin zero cross-domain leak + tier2 fallback, and class-name tier1b hit
        tt_tests = CheckQaTool.resolve_impacted_tests(repo_root, ["core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py"])
        assert tt_tests and any("REG_VAL_05" in t for t in tt_tests)
        assert all("test_REG_DL_03_overture_v3_origins_targets_nms.py" not in t for t in tt_tests)

        ast_tests = CheckQaTool.resolve_impacted_tests(repo_root, ["tools/mixins/export_codebase/mixin_ast_summarizer.py"])
        assert any(t.endswith("test_TOOL_DEVEX_04_export_codebase_modes.py") for t in ast_tests)

        # 3. _run_fast_loop integration with mocked subprocess.run: pytest receives only the 2 targeted tests
        fast_cmds: List[List[str]] = []
        mk = lambda out: MagicMock(returncode=0, stdout=out, stderr="")
        fast_res = iter([
            mk("OK\n"),
            mk("Zero files exceed fractal ceilings.\n"),
            mk("TARGETED WORKSPACE AUDIT OK\n"),
            mk("Success: no issues found\n"),
            mk("2 passed in 0.42s\n"),
        ])

        def _spy_run(cmd: List[str], *a: object, **kw: object) -> MagicMock:
            fast_cmds.append(list(cmd))
            return next(fast_res)

        buf = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=_spy_run), contextlib.redirect_stdout(buf):
            rc = CheckQaTool(root_dir=repo_root).execute(fast=True, files="tools/mixins/batch_scheduler/mixin_batch_telemetry.py")
        assert rc == 0 and len(fast_cmds) == 5
        pytest_cmd = fast_cmds[-1]
        assert "pytest" in pytest_cmd
        selected_args = [arg for arg in pytest_cmd if arg.startswith("tests/")]
        assert set(selected_args) == exp_tel and len(selected_args) == 2

        # 4. Synthetic workspace: isolate tier1b rules (patch ref, *Mixin class ref, scoped token, stopwords, substring, tier2, tier1)
        ws = self.tmp_path / "synth_repo"
        (ws / "tools/mixins/pkg").mkdir(parents=True)
        (ws / "tools/mixins/orphan").mkdir(parents=True)
        (ws / "tests/pkg").mkdir(parents=True)
        (ws / "tests/other").mkdir(parents=True)
        (ws / "tools/pkg.py").write_text("# tools/pkg.py\nclass PkgTool: pass\n", encoding="utf-8")

        # (i) tier1b via dotted module reference in patch("tools.mixins.pkg.mixin_foo_bar.fn")
        (ws / "tools/mixins/pkg/mixin_foo_bar.py").write_text("# m\nclass FooBarMixin: pass\n", encoding="utf-8")
        (ws / "tests/pkg/test_pkg_patch_ref.py").write_text(
            "# t\nfrom tools.pkg import PkgTool\nTARGET = 'tools.mixins.pkg.mixin_foo_bar.fn'\n", encoding="utf-8"
        )
        (ws / "tests/pkg/test_pkg_general.py").write_text("# t\nfrom tools.pkg import PkgTool\n", encoding="utf-8")
        assert CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/pkg/mixin_foo_bar.py"]) == ["tests/pkg/test_pkg_patch_ref.py"]

        # (ii) tier1b via *Mixin class name imported from package re-export
        (ws / "tools/mixins/pkg/mixin_alpha_beta.py").write_text("# m\nclass AlphaBetaMixin: pass\n", encoding="utf-8")
        (ws / "tests/other/test_reexport_cls.py").write_text("# t\nfrom tools.mixins.pkg import AlphaBetaMixin\n", encoding="utf-8")
        assert CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/pkg/mixin_alpha_beta.py"]) == ["tests/other/test_reexport_cls.py"]

        # (iii) tier1b via exact '_'-delimited significant token scoped to parent_tests + stopword/substring/cross-domain rejection
        (ws / "tools/mixins/pkg/mixin_batch_line_audit.py").write_text("# m\nclass BatchLineAuditMixin: pass\n", encoding="utf-8")
        (ws / "tests/pkg/test_pkg_line_check.py").write_text("# t\nfrom tools.pkg import PkgTool\n", encoding="utf-8")
        (ws / "tests/pkg/test_pkg_lineage_check.py").write_text("# t\nfrom tools.pkg import PkgTool\n", encoding="utf-8")
        (ws / "tests/pkg/test_pkg_batch_audit.py").write_text("# t\nfrom tools.pkg import PkgTool\n", encoding="utf-8")
        (ws / "tests/other/test_other_line_domain.py").write_text("# t\nassert True\n", encoding="utf-8")
        res_tok = CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/pkg/mixin_batch_line_audit.py"])
        assert res_tok == ["tests/pkg/test_pkg_line_check.py"]

        # Unscoped token fallback when mixin has no parent module
        (ws / "tools/mixins/orphan/mixin_orphan_radar.py").write_text("# m\nclass OrphanRadarMixin: pass\n", encoding="utf-8")
        (ws / "tests/other/test_radar_probe.py").write_text("# t\nassert True\n", encoding="utf-8")
        assert CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/orphan/mixin_orphan_radar.py"]) == ["tests/other/test_radar_probe.py"]

        # (iv) tier2 fallback when tier1b is empty
        (ws / "tools/mixins/pkg/mixin_unmatched_xyz.py").write_text("# m\nclass UnmatchedXyzMixin: pass\n", encoding="utf-8")
        res_t2 = CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/pkg/mixin_unmatched_xyz.py"])
        assert "tests/pkg/test_pkg_general.py" in res_t2 and "tests/other/test_other_line_domain.py" not in res_t2

        # (v) tier1 priority unchanged (direct stem/import wins over tier1b & tier2)
        (ws / "tools/mixins/pkg/mixin_direct_hit.py").write_text("# m\nclass DirectHitMixin: pass\n", encoding="utf-8")
        (ws / "tests/pkg/test_direct_hit.py").write_text("# t\nassert True\n", encoding="utf-8")
        (ws / "tests/pkg/test_pkg_direct_ref.py").write_text("# t\nfrom tools.pkg import PkgTool\nX = 'DirectHitMixin'\n", encoding="utf-8")
        assert CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/pkg/mixin_direct_hit.py"]) == ["tests/pkg/test_direct_hit.py"]
