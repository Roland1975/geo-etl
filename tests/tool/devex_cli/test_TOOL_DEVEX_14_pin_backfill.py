# tests/tool/devex_cli/test_TOOL_DEVEX_14_pin_backfill.py

import ast
import json
import os
from pathlib import Path
import subprocess
from typing import Dict

import pytest

from tests.base_test import BaseGeoETLTest
from tools.make_help import MakeHelpTool
from tools.manage_pins import ManagePinsTool
from tools.mixins.manage_pins import (
    DOWNSTREAM_DAGS,
    ORIGIN_TO_PATCH_MODE,
    PATCH_CASCADE_OWN_DAGS,
    PATCH_ORIGIN_DAGS,
    PATCH_RELEASE_ID_RE,
    PROMOTION_MODES,
    RELEASE_MANIFEST_FILENAME,
    PinReleaseGuardMixin,
)


class TestToolDevex14PinBackfill(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates PinReleaseGuardMixin anti-promotion beta->release, certification, and multi-hop beta chaining."""

    def test_TOOL_DEVEX_14_pin_backfill_and_idempotence(self) -> None:
        # (a) AST fractal & MRO budget on PinReleaseGuardMixin (in-place in mixin_pin_backfill.py)
        mix_path = Path("tools/mixins/manage_pins/mixin_pin_backfill.py")
        mix_tree = ast.parse(mix_path.read_text(encoding="utf-8"))
        mix_classes = [n for n in mix_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mix_classes) == 1 and mix_classes[0].name == "PinReleaseGuardMixin" and mix_classes[0].bases == []
        mix_funcs = [n for n in ast.walk(mix_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(mix_funcs) == 4
        assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_funcs for c in ast.walk(fn))
        assert issubclass(ManagePinsTool, PinReleaseGuardMixin)
        assert PROMOTION_MODES == ("E2E_FULL", "QUASI_E2E_COLD", "PATCH_EXPORTS", "PATCH_ISO", "PATCH_INFRA", "PATCH_OVERTURE")
        assert DOWNSTREAM_DAGS == ("overture", "infra", "iso", "exports") and PATCH_ORIGIN_DAGS == ("exports", "iso", "infra", "overture")
        assert PATCH_CASCADE_OWN_DAGS["PATCH_EXPORTS"] == ("exports",) and PATCH_CASCADE_OWN_DAGS["PATCH_ISO"] == ("iso", "exports")
        assert PATCH_CASCADE_OWN_DAGS["PATCH_INFRA"] == ("infra", "iso", "exports") and PATCH_CASCADE_OWN_DAGS["PATCH_OVERTURE"] == ("overture", "infra", "iso", "exports")
        assert ORIGIN_TO_PATCH_MODE == {"exports": "PATCH_EXPORTS", "iso": "PATCH_ISO", "infra": "PATCH_INFRA", "overture": "PATCH_OVERTURE"}
        assert PATCH_RELEASE_ID_RE.match("v1.03.01") and not PATCH_RELEASE_ID_RE.match("v1.03")

        # (b) Seed isolated 5-DAG workspace under self.tmp_path (0 mutation of repo data/pins/)
        data_dir = self.tmp_path / "data"
        runs_dir = data_dir / "runs"
        ov_raw = data_dir / "in" / "overture" / "2026-11-18.0"
        ov_raw.mkdir(parents=True)
        (ov_raw / "release_manifest.json").write_text(json.dumps({"release": "2026-11-18.0", "build_id": "b699-lot304.0", "git_commit": "d4164342"}), encoding="utf-8")
        ov_cap = runs_dir / "overture" / "OVERTURE_20261223T010000_be"
        ov_cap.mkdir(parents=True)
        (ov_cap / "lineage_manifest.json").write_text(json.dumps({"run_id": ov_cap.name, "build_id": "b719-lot312.7", "git_commit": "aaa1111", "overture_release": "2026-11-18.0"}), encoding="utf-8")
        rev_p = data_dir / "infra" / "manifests" / "revisions" / "REV_20261223_01.json"
        rev_p.parent.mkdir(parents=True, exist_ok=True)
        rev_p.write_text(json.dumps({
            "revision_id": "REV_20261223_01", "producer_run_id": "INFRA_20261223T013000_be",
            "build_id": "b719-lot312.7", "git_commit": "aaa1111", "overture_release": "2026-11-18.0",
            "drop_date": "2026-12-09", "tiles_hash": "t111", "gtfs_bundle_hash": "g111",
        }), encoding="utf-8")
        iso_run = runs_dir / "iso" / "ISO_20261223T084600_be"
        iso_run.mkdir(parents=True)
        (iso_run / "lineage_manifest.json").write_text(json.dumps({
            "run_id": iso_run.name, "build_id": "b719-lot312.7", "git_commit": "aaa1111",
            "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name,
            "drop_date": "2026-12-09", "tiles_hash": "t111", "gtfs_bundle_hash": "g111",
        }), encoding="utf-8")
        exp_run = runs_dir / "exports" / "EXP_20261223T091900_v1.02"
        (exp_run / "40_exp_validate_sandbox_and_publish" / "reports").mkdir(parents=True)
        (exp_run / "lineage_manifest.json").write_text(json.dumps({
            "run_id": exp_run.name, "build_id": "b719-lot312.7", "git_commit": "aaa1111",
            "parent_iso_run_id": iso_run.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name,
        }), encoding="utf-8")
        s40_json = exp_run / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json"
        s40_txt = exp_run / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt"
        s40_json.write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        s40_txt.write_text("CERTIFIED_COMMERCIAL benelux_fr_de\n", encoding="utf-8")

        verdict_go = self.tmp_path / "verdict_go.md"
        verdict_go.write_text("# Mission Audit GO / NO-GO\n## VERDICT EXPLICITE : **`GO`**\n", encoding="utf-8")
        verdict_nogo = self.tmp_path / "verdict_nogo.md"
        verdict_nogo.write_text("# Audit\n## VERDICT EXPLICITE : **`NO-GO`**\n", encoding="utf-8")
        verdict_ambig = self.tmp_path / "verdict_ambig.md"
        verdict_ambig.write_text("# Audit GO / NO-GO\nNo explicit decision line.\n", encoding="utf-8")

        tool = ManagePinsTool(root_dir=self.tmp_path, config={"global.output_base_dir": runs_dir.as_posix()})
        full_targets: Dict[str, str] = {"overture_raw": "2026-11-18.0", "overture": ov_cap.name, "infra": "REV_20261223_01", "iso": iso_run.name, "exports": exp_run.name}

        # (c) Verdict report Fail-Fast checks (missing, NO-GO, ambiguous GO / NO-GO title rejected)
        for bad_v in (None, "", verdict_nogo.as_posix(), verdict_ambig.as_posix()):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.pin(release="v1.02", targets=full_targets, promotion_mode="E2E_FULL", verdict=bad_v)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.02", targets=full_targets, promotion_mode="E2E_FULL", verdict="nonexistent_verdict.md")
        assert not (data_dir / "pins" / "v1.02").exists()

        # (d) Exports Stage 40 certification & inter-DAG coherence Fail-Fast checks
        s40_txt.write_text("BLOCKED_TEST_ONLY uccle_churchill\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.02", targets=full_targets, promotion_mode="E2E_FULL", verdict=verdict_go.as_posix())
        s40_txt.write_text("CERTIFIED_COMMERCIAL benelux_fr_de\n", encoding="utf-8")
        s40_json.write_text(json.dumps({"status": "FAIL", "exit_code": 1}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.02", targets=full_targets, promotion_mode="E2E_FULL", verdict=verdict_go.as_posix())
        s40_json.write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")

        iso_wrong = runs_dir / "iso" / "ISO_WRONG_PARENT"
        iso_wrong.mkdir(parents=True)
        (iso_wrong / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_wrong.name, "build_id": "b719-lot312.7", "git_commit": "aaa1111", "overture_release": "2026-11-18.0", "tiles_hash": "t111", "gtfs_bundle_hash": "g111", "drop_date": "2026-12-09"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*parent_iso_run_id"):
            tool.pin(release="v1.02", targets={**full_targets, "iso": iso_wrong.name}, promotion_mode="E2E_FULL", verdict=verdict_go.as_posix())

        # (e) Official RELEASE v1.02 succeeds; downstream inheritance & E2E_FULL missing overture_raw rejected
        r102 = tool.pin(release="v1.02", targets=full_targets, promotion_mode="E2E_FULL", verdict=verdict_go.as_posix())
        assert r102["status"] == "RELEASE" and r102["manifest"]["inherited"] == {}
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.03", parent="v1.02", targets={k: v for k, v in full_targets.items() if k != "overture_raw"}, promotion_mode="E2E_FULL", verdict=verdict_go.as_posix())
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*forbids downstream inheritance"):
            tool.pin(release="v1.03", parent="v1.02", targets={"iso": iso_run.name, "exports": exp_run.name}, promotion_mode="QUASI_E2E_COLD", verdict=verdict_go.as_posix())

        # (f) Multi-hop betaNNN chaining & absolute beta -> release ban
        iso_b1 = runs_dir / "iso" / "ISO_20261224T100000_b1"
        iso_b1.mkdir(parents=True)
        (iso_b1 / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_b1.name, "build_id": "b720-b1", "git_commit": "bbb1111"}), encoding="utf-8")
        exp_b2 = runs_dir / "exports" / "EXP_20261224T120000_b2"
        exp_b2.mkdir(parents=True)
        (exp_b2 / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_b2.name, "build_id": "b720-b2", "git_commit": "bbb2222", "parent_iso_run_id": iso_b1.name}), encoding="utf-8")

        b1 = tool.pin(release="v1.03_beta001", parent="v1.02", targets={"iso": iso_b1.name})
        b2 = tool.pin(release="v1.03_beta002", parent="v1.03_beta001", targets={"exports": exp_b2.name})
        assert b1["status"] == "BETA" and b1["manifest"]["go_verdict_report"] is None and b1["manifest"]["own"] == ["iso"]
        assert b2["status"] == "BETA" and b2["manifest"]["parent"] == "v1.03_beta001" and b2["manifest"]["own"] == ["exports"]
        assert set(b2["manifest"]["own"]).isdisjoint(b2["manifest"]["inherited"].keys())
        assert b2["manifest"]["inherited"]["iso"] == "v1.03_beta001"
        assert os.readlink(data_dir / "pins" / "latest") == "v1.02"
        assert (data_dir / "pins" / "v1.03_beta002" / RELEASE_MANIFEST_FILENAME).is_file()

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.03_beta002", mode="release", targets=full_targets, promotion_mode="E2E_FULL", verdict=verdict_go.as_posix(), force=True)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*beta->release"):
            tool.pin(release="v1.03", parent="v1.03_beta002", targets=full_targets, promotion_mode="QUASI_E2E_COLD", verdict=verdict_go.as_posix())
        for banned_act in ("backfill", "promote-beta"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.execute(action=banned_act)

        # (f2) Patch releases vX.XX.YY: 4 PATCH_* modes, patch-on-patch chaining, semver 3-tuple, and Fail-Fast rejects
        r103 = tool.pin(release="v1.03", parent="v1.02", targets={k: v for k, v in full_targets.items() if k != "overture_raw"}, promotion_mode="QUASI_E2E_COLD", verdict=verdict_go.as_posix())
        assert r103["latest"] == "v1.03"
        exp_p1 = runs_dir / "exports" / "EXP_20261224T150000_p1"
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "reports").mkdir(parents=True)
        (exp_p1 / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_p1.name, "build_id": "b770-p1", "git_commit": "ccc1111", "parent_iso_run_id": iso_run.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name}), encoding="utf-8")
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt").write_text("CERTIFIED_COMMERCIAL benelux_fr_de\n", encoding="utf-8")

        for bad_kw in (
            {"release": "v1.03.01", "parent": None, "origin_dag": "exports", "targets": {"exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03_beta001", "origin_dag": "exports", "targets": {"exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03", "promotion_mode": "E2E_FULL", "targets": full_targets},
            {"release": "v1.03.01", "parent": "v1.03", "promotion_mode": "QUASI_E2E_COLD", "targets": {k: v for k, v in full_targets.items() if k != "overture_raw"}},
            {"release": "v1.03.01", "parent": "v1.03", "targets": {"exports": exp_p1.name}},
            {"release": "v1.04", "parent": "v1.03", "promotion_mode": "PATCH_EXPORTS", "targets": {"exports": exp_p1.name}},
            {"release": "v1.04", "parent": "v1.03", "origin_dag": "exports", "targets": full_targets},
            {"release": "v1.03.01", "parent": "v1.03", "promotion_mode": "PATCH_ISO", "origin_dag": "exports", "targets": {"iso": iso_run.name, "exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03", "origin_dag": "overture_raw", "targets": {"exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03", "origin_dag": "iso", "targets": {"iso": iso_run.name}},
            {"release": "v1.03.01", "parent": "v1.03", "origin_dag": "infra", "targets": {"infra": "REV_20261223_01", "exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03", "origin_dag": "overture", "targets": {"overture": ov_cap.name, "iso": iso_run.name, "exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03", "origin_dag": "exports", "targets": {"iso": iso_run.name, "exports": exp_p1.name}},
            {"release": "v1.03.01", "parent": "v1.03", "origin_dag": "iso", "targets": {"infra": "REV_20261223_01", "iso": iso_run.name, "exports": exp_p1.name}},
        ):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.pin(verdict=verdict_go.as_posix(), **bad_kw)  # type: ignore[arg-type]
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.03.01", parent="v9.99", origin_dag="exports", targets={"exports": exp_p1.name}, verdict=verdict_go.as_posix())

        # Stage 40 FAIL/BLOCKED_TEST_ONLY & parent_iso_run_id mismatch rejected on PATCH_EXPORTS
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json").write_text(json.dumps({"status": "FAIL", "exit_code": 1}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.03.01", parent="v1.03", origin_dag="exports", targets={"exports": exp_p1.name}, verdict=verdict_go.as_posix())
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt").write_text("BLOCKED_TEST_ONLY\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin(release="v1.03.01", parent="v1.03", origin_dag="exports", targets={"exports": exp_p1.name}, verdict=verdict_go.as_posix())
        (exp_p1 / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt").write_text("CERTIFIED_COMMERCIAL benelux_fr_de\n", encoding="utf-8")
        (exp_p1 / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_p1.name, "build_id": "b770-p1", "git_commit": "ccc1111", "parent_iso_run_id": "ISO_MISMATCH", "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*parent_iso_run_id"):
            tool.pin(release="v1.03.01", parent="v1.03", origin_dag="exports", targets={"exports": exp_p1.name}, verdict=verdict_go.as_posix())
        (exp_p1 / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_p1.name, "build_id": "b770-p1", "git_commit": "ccc1111", "parent_iso_run_id": iso_run.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name}), encoding="utf-8")

        # 4 nominal PATCH_* modes + patch-on-patch chaining + semver 3-tuple latest progression
        p01 = tool.pin(release="v1.03.01", parent="v1.03", origin_dag="exports", change_reason="svg fix", targets={"exports": exp_p1.name}, verdict=verdict_go.as_posix())
        assert p01["latest"] == "v1.03.01" and p01["manifest"]["promotion_mode"] == "PATCH_EXPORTS" and p01["manifest"]["origin_dag"] == "exports"
        assert p01["manifest"]["own"] == ["exports"] and set(p01["manifest"]["inherited"]) == {"overture_raw", "overture", "infra", "iso"}
        p02 = tool.pin(release="v1.03.02", parent="v1.03.01", origin_dag="exports", targets={"exports": exp_p1.name}, verdict=verdict_go.as_posix())
        assert p02["latest"] == "v1.03.02" and p02["manifest"]["parent"] == "v1.03.01" and p02["manifest"]["inherited"]["iso"] == "v1.03.01"
        p03 = tool.pin(release="v1.03.03", parent="v1.03.02", promotion_mode="PATCH_ISO", targets={"iso": iso_run.name, "exports": exp_p1.name}, verdict=verdict_go.as_posix())
        assert p03["latest"] == "v1.03.03" and p03["manifest"]["origin_dag"] == "iso" and p03["manifest"]["own"] == ["iso", "exports"]
        p04 = tool.pin(release="v1.03.04", parent="v1.03.03", origin_dag="infra", targets={"infra": "REV_20261223_01", "iso": iso_run.name, "exports": exp_p1.name}, verdict=verdict_go.as_posix())
        assert p04["latest"] == "v1.03.04" and p04["manifest"]["promotion_mode"] == "PATCH_INFRA" and p04["manifest"]["own"] == ["infra", "iso", "exports"]
        p05 = tool.pin(release="v1.03.05", parent="v1.03.04", origin_dag="overture", targets={"overture": ov_cap.name, "infra": "REV_20261223_01", "iso": iso_run.name, "exports": exp_p1.name}, verdict=verdict_go.as_posix())
        assert p05["latest"] == "v1.03.05" and p05["manifest"]["promotion_mode"] == "PATCH_OVERTURE" and p05["manifest"]["inherited"] == {"overture_raw": "v1.03.04"}
        r104 = tool.pin(release="v1.04", parent="v1.03.05", targets={k: v for k, v in full_targets.items() if k != "overture_raw"}, promotion_mode="QUASI_E2E_COLD", verdict=verdict_go.as_posix())
        assert r104["latest"] == "v1.04" and PinReleaseGuardMixin.resolve_latest_release_id(data_dir) == "v1.04"

        # (g) Removal of make pins-backfill & .PHONY parity (41 targets in 00_helpers.mk)
        repo_root = Path(__file__).resolve().parents[3]
        mk0_lines = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines()
        phony_00 = [t for ln in mk0_lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert "pins-backfill" not in phony_00 and {"pin", "unpin", "pins"}.issubset(set(phony_00)) and len(phony_00) == 41
        mh = MakeHelpTool(root_dir=repo_root)
        assert mh.validate_makefile_docs() == []
        help_ex = mh.render_help(show_examples=True)
        assert "make pins-backfill" not in help_ex and "$ make pin release=" in help_ex
        mk_bad = subprocess.run(["make", "-n", "pins-backfill"], capture_output=True, text=True, check=False)
        assert mk_bad.returncode != 0
