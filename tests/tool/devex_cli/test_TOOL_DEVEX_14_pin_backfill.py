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
from tools.manage_pins import ManagePinsTool, main as manage_pins_main
from tools.mixins.manage_pins import (
    PIN_HISTORY_END,
    PIN_HISTORY_START,
    PIN_INDEX_FILENAME,
    PIN_META_DIRNAME,
    PIN_ORIGIN_FILENAME,
    PinBackfillMixin,
)


class TestToolDevex14PinBackfill(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates PinBackfillMixin disk provenance, dry-run, symlink invariance, and idempotence."""

    def test_TOOL_DEVEX_14_pin_backfill_and_idempotence(self, capsys: pytest.CaptureFixture[str]) -> None:
        # (a) AST fractal & MRO budget on PinBackfillMixin
        mix_path = Path("tools/mixins/manage_pins/mixin_pin_backfill.py")
        mix_tree = ast.parse(mix_path.read_text(encoding="utf-8"))
        mix_classes = [n for n in mix_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mix_classes) == 1 and mix_classes[0].bases == []
        mix_funcs = [n for n in ast.walk(mix_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert 1 <= len(mix_funcs) <= 4
        assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_funcs for c in ast.walk(fn))
        assert issubclass(ManagePinsTool, PinBackfillMixin)

        # Isolated workspace under self.tmp_path (0 mutation of repo data/pins/)
        data_dir = self.tmp_path / "data"
        ov_rel = data_dir / "in" / "overture" / "2026-11-18.0"
        (ov_rel / "benelux_border_corridor").mkdir(parents=True)
        (ov_rel / "brussels").mkdir(parents=True)
        (ov_rel / "benelux_border_corridor" / "dataset_manifest.json").write_text(
            json.dumps({"build_id": "b385-lot199.2", "git_commit": "ef73fc33"}), encoding="utf-8"
        )
        (ov_rel / "brussels" / "dataset_manifest.json").write_text(
            json.dumps({"build_id": "b346-lot188.3", "git_commit": "b05f5594"}), encoding="utf-8"
        )
        (ov_rel / "release_manifest.json").write_text(
            json.dumps({"release": "2026-11-18.0", "build_id": "b385-lot199.2", "git_commit": "ef73fc33"}), encoding="utf-8"
        )
        ov_single = data_dir / "in" / "overture" / "2026-12-01.0"
        (ov_single / "brussels").mkdir(parents=True)
        (ov_single / "brussels" / "dataset_manifest.json").write_text(
            json.dumps({"build_id": "b400-lot205.0", "git_commit": "1111aaaa"}), encoding="utf-8"
        )

        rev_dir = data_dir / "infra" / "manifests" / "revisions"
        rev_dir.mkdir(parents=True)
        rev_file = rev_dir / "REV_20261210T004317_be.json"
        rev_file.write_text(
            json.dumps({
                "revision_id": "REV_20261210T004317_be",
                "producer_run_id": "INFRA_20261210T003134_be",
                "build_id": "b378-lot197.1",
                "git_commit": "4cefe835",
            }),
            encoding="utf-8",
        )

        iso_run = data_dir / "runs" / "iso" / "ISO_20261213T155142_be"
        iso_run.mkdir(parents=True)
        (iso_run / "lineage_manifest.json").write_text(
            json.dumps({"run_id": iso_run.name, "build_id": "b433-lot218.10", "git_commit": "ed17cc1b"}),
            encoding="utf-8",
        )
        exp_run = data_dir / "runs" / "exports" / "EXP_20261217T173427_v1.0"
        exp_run.mkdir(parents=True)
        (exp_run / "lineage_manifest.json").write_text(
            json.dumps({"run_id": exp_run.name, "build_id": "b550-lot252.3", "git_commit": "e5c79abf"}),
            encoding="utf-8",
        )

        for d in ("overture", "infra", "iso", "exports"):
            (data_dir / "pins" / d).mkdir(parents=True, exist_ok=True)
        symlinks: Dict[Path, str] = {
            data_dir / "pins" / "overture" / "baseline_multi": "../../in/overture/2026-11-18.0",
            data_dir / "pins" / "overture" / "baseline_single": "../../in/overture/2026-12-01.0",
            data_dir / "pins" / "infra" / "baseline_be": "../../infra/manifests/revisions/REV_20261210T004317_be.json",
            data_dir / "pins" / "iso" / "baseline_be": f"../../runs/iso/{iso_run.name}",
            data_dir / "pins" / "exports" / "commercial_v1_0": f"../../runs/exports/{exp_run.name}",
            data_dir / "pins" / "iso" / "broken_pin": "../../runs/iso/ISO_DOES_NOT_EXIST",
        }
        for sp, rel in symlinks.items():
            os.symlink(rel, sp)
        before_readlinks = {sp: os.readlink(sp) for sp in symlinks}

        tool = ManagePinsTool(root_dir=self.tmp_path, config={"global.output_base_dir": (data_dir / "runs").as_posix()})

        # (b) dry_run=True writes neither _meta/ nor INDEX.md
        dry_res = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=True)
        assert dry_res["action"] == "backfill" and dry_res["dry_run"] is True
        assert dry_res["written_count"] == 5 and dry_res["skipped_broken"] == 1 and dry_res["index_updated"] is False
        assert not (data_dir / "pins" / PIN_META_DIRNAME).exists()
        assert not (data_dir / "pins" / PIN_INDEX_FILENAME).exists()

        # (c) Real backfill extracts exact on-disk provenance & skips BROKEN pin
        res1 = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
        assert res1["dry_run"] is False and res1["written_count"] == 5 and res1["skipped_existing"] == 0
        assert res1["skipped_broken"] == 1 and res1["index_updated"] is True

        m_ov_multi = json.loads((data_dir / "pins" / PIN_META_DIRNAME / "overture" / "baseline_multi" / PIN_ORIGIN_FILENAME).read_text(encoding="utf-8"))
        assert m_ov_multi["source_run_id"] == "2026-11-18.0" and m_ov_multi["build_id"] == "b385-lot199.2" and m_ov_multi["git_commit"] == "ef73fc33"

        m_ov_single = json.loads((data_dir / "pins" / PIN_META_DIRNAME / "overture" / "baseline_single" / PIN_ORIGIN_FILENAME).read_text(encoding="utf-8"))
        assert m_ov_single["source_run_id"] == "2026-12-01.0" and m_ov_single["build_id"] == "b400-lot205.0" and m_ov_single["git_commit"] == "1111aaaa"

        m_inf = json.loads((data_dir / "pins" / PIN_META_DIRNAME / "infra" / "baseline_be" / PIN_ORIGIN_FILENAME).read_text(encoding="utf-8"))
        assert m_inf["source_run_id"] == "INFRA_20261210T003134_be" and m_inf["build_id"] == "b378-lot197.1" and m_inf["git_commit"] == "4cefe835"

        m_iso = json.loads((data_dir / "pins" / PIN_META_DIRNAME / "iso" / "baseline_be" / PIN_ORIGIN_FILENAME).read_text(encoding="utf-8"))
        assert m_iso["source_run_id"] == iso_run.name and m_iso["build_id"] == "b433-lot218.10" and m_iso["git_commit"] == "ed17cc1b"

        m_exp = json.loads((data_dir / "pins" / PIN_META_DIRNAME / "exports" / "commercial_v1_0" / PIN_ORIGIN_FILENAME).read_text(encoding="utf-8"))
        assert m_exp["source_run_id"] == exp_run.name and m_exp["build_id"] == "b550-lot252.3" and m_exp["git_commit"] == "e5c79abf"
        assert not (data_dir / "pins" / PIN_META_DIRNAME / "iso" / "broken_pin").exists()

        # (d) Absolute readlink invariance before/after backfill
        assert {sp: os.readlink(sp) for sp in symlinks} == before_readlinks

        # (e) Second run is 100% idempotent with 0 duplicate history rows
        index_path = data_dir / "pins" / PIN_INDEX_FILENAME
        idx1 = index_path.read_text(encoding="utf-8")
        hist1 = [ln for ln in idx1.split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0].splitlines() if ln.startswith("| ") and not ln.startswith("| Timestamp ") and not ln.startswith("| :---")]
        assert len(hist1) == 5 and all("| backfill |" in ln for ln in hist1)

        res2 = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
        assert res2["written_count"] == 0 and res2["skipped_existing"] == 5 and res2["skipped_broken"] == 1 and res2["index_updated"] is False
        assert index_path.read_text(encoding="utf-8") == idx1

        # (e2) Repair legacy "unknown" pin_origin.json idempotently & Fail-Fast on target without valid manifest
        ov_meta_p = data_dir / "pins" / PIN_META_DIRNAME / "overture" / "baseline_multi" / PIN_ORIGIN_FILENAME
        ov_meta_p.write_text(json.dumps({**m_ov_multi, "build_id": "unknown", "git_commit": "unknown"}), encoding="utf-8")
        rep = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
        assert rep["written_count"] == 1 and rep["skipped_existing"] == 4 and rep["index_updated"] is True
        assert json.loads(ov_meta_p.read_text(encoding="utf-8"))["build_id"] == "b385-lot199.2"
        assert tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)["written_count"] == 0
        ov_no_meta = data_dir / "in" / "overture" / "2026-12-09.0"
        ov_no_meta.mkdir(parents=True)
        bad_pin = data_dir / "pins" / "overture" / "missing_manifest"
        os.symlink("../../in/overture/2026-12-09.0", bad_pin)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
        bad_pin.unlink()

        # (f) CLI main(["backfill", ...]) ASCII & JSON + make -n pins-backfill
        assert manage_pins_main(["backfill", "--data-dir", data_dir.as_posix(), "--dry-run"]) == 0
        assert "BACKFILL (DRY-RUN)" in capsys.readouterr().out
        assert manage_pins_main(["backfill", "--data-dir", data_dir.as_posix(), "--json"]) == 0
        cli_json = json.loads(capsys.readouterr().out)
        assert cli_json["action"] == "backfill" and cli_json["written_count"] == 0 and cli_json["skipped_existing"] == 5

        mk_res = subprocess.run(["make", "-n", "pins-backfill", "dag=iso", "dry_run=1", "json=1"], capture_output=True, text=True, check=False)
        assert mk_res.returncode == 0 and "manage_pins.py backfill" in mk_res.stdout and "--dry-run" in mk_res.stdout and "--json" in mk_res.stdout
        repo_root = Path(__file__).resolve().parents[3]
        mk0_lines = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines()
        phony_00 = [t for ln in mk0_lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert "pins-backfill" in phony_00 and len(phony_00) == 39
        mh = MakeHelpTool(root_dir=repo_root)
        assert mh.validate_makefile_docs() == []
        help_ex = mh.render_help(show_examples=True)
        assert "make pins-backfill" in help_ex and "$ make pins-backfill" in help_ex
