# tests/tool/devex_cli/test_TOOL_DEVEX_14_pin_origin_and_index.py

import ast
import json
import os
from pathlib import Path
import subprocess
from typing import Any, Dict, List

import pytest

from tests.base_test import BaseGeoETLTest
from tools.manage_pins import ManagePinsTool, main as manage_pins_main
from tools.mixins.manage_pins import (
    PIN_HISTORY_END,
    PIN_HISTORY_START,
    PIN_INDEX_FILENAME,
    PIN_META_DIRNAME,
    PIN_ORIGIN_FILENAME,
    PinOriginIndexMixin,
)


class TestToolDevex14PinOriginAndIndex(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates pin_origin.json metadata, INDEX.md history, and enriched CLI output."""

    def test_TOOL_DEVEX_14_pin_origin_metadata_and_index(self, capsys: pytest.CaptureFixture[str]) -> None:
        # (a) AST fractal & MRO budget on PinOriginIndexMixin
        mix_path = Path("tools/mixins/manage_pins/mixin_pin_origin_index.py")
        mix_tree = ast.parse(mix_path.read_text(encoding="utf-8"))
        mix_classes = [n for n in mix_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mix_classes) == 1 and mix_classes[0].bases == []
        mix_funcs = [n for n in ast.walk(mix_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert 1 <= len(mix_funcs) <= 4
        assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_funcs for c in ast.walk(fn))
        assert issubclass(ManagePinsTool, PinOriginIndexMixin)

        # Isolated workspace under self.tmp_path (non-Git dir, 0 mutation of repo data/pins/)
        data_dir = self.tmp_path / "data"
        iso_run_1 = data_dir / "runs" / "iso" / "ISO_20261217T100000_2026-11-18.0_brussels_brussels"
        iso_run_2 = data_dir / "runs" / "iso" / "ISO_20261217T120000_2026-11-18.0_brussels_brussels"
        exp_run = data_dir / "runs" / "exports" / "EXP_20261217T150000_v1"
        for d in (iso_run_1, iso_run_2, exp_run):
            d.mkdir(parents=True)
        rev_dir = data_dir / "infra" / "manifests" / "revisions"
        rev_dir.mkdir(parents=True)
        rev_file = rev_dir / "REV_20261217_01.json"
        rev_file.write_text(
            json.dumps({"revision_id": "REV_20261217_01", "producer_run_id": "INFRA_20261217T080000_be"}),
            encoding="utf-8",
        )
        legacy_run = data_dir / "runs" / "iso" / "ISO_20261210T090000_legacy"
        legacy_run.mkdir(parents=True)
        (data_dir / "pins" / "iso").mkdir(parents=True)
        os.symlink("../../runs/iso/ISO_20261210T090000_legacy", data_dir / "pins" / "iso" / "legacy_pin")

        tool = ManagePinsTool(root_dir=self.tmp_path, config={"global.output_base_dir": (data_dir / "runs").as_posix()})

        # (b) Initial pin() on iso dir, exports dir, and infra .json file -> pin_origin.json + INDEX.md
        r_iso = tool.pin("iso", "prod_v1", iso_run_1.name, build_id="b568-lot259.0", git_commit="abc1234")
        iso_meta_path = data_dir / "pins" / PIN_META_DIRNAME / "iso" / "prod_v1" / PIN_ORIGIN_FILENAME
        index_path = data_dir / "pins" / PIN_INDEX_FILENAME
        assert iso_meta_path.is_file() and index_path.is_file()
        assert not (iso_run_1 / PIN_ORIGIN_FILENAME).exists()
        assert r_iso["origin_path"] == iso_meta_path.as_posix() and r_iso["index_path"] == index_path.as_posix()
        iso_meta = json.loads(iso_meta_path.read_text(encoding="utf-8"))
        assert iso_meta["dag"] == "iso" and iso_meta["alias"] == "prod_v1"
        assert iso_meta["source_run_id"] == iso_run_1.name
        assert iso_meta["build_id"] == "b568-lot259.0" and iso_meta["git_commit"] == "abc1234"
        assert iso_meta["target_rel"] == f"runs/iso/{iso_run_1.name}" and "T" in iso_meta["pinned_at"]

        r_exp = tool.pin("exports", "kit_v1", exp_run.name, build_id="b568-lot259.0", git_commit="abc1234")
        assert r_exp["origin"]["source_run_id"] == exp_run.name
        # Missing git_commit in REV_*.json must Fail-Fast before creating any symlink
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin("infra", "rev_v1", "REV_20261217_01", build_id="b568-lot259.0")
        assert not (data_dir / "pins" / "infra" / "rev_v1").exists()
        rev_file.write_text(
            json.dumps({
                "revision_id": "REV_20261217_01",
                "producer_run_id": "INFRA_20261217T080000_be",
                "build_id": "b568-lot259.0",
                "git_commit": "777beef",
            }),
            encoding="utf-8",
        )
        r_inf = tool.pin("infra", "rev_v1", "REV_20261217_01")
        assert r_inf["origin"]["source_run_id"] == "INFRA_20261217T080000_be"
        assert r_inf["origin"]["build_id"] == "b568-lot259.0" and r_inf["origin"]["git_commit"] == "777beef"
        assert (data_dir / "pins" / PIN_META_DIRNAME / "infra" / "rev_v1" / PIN_ORIGIN_FILENAME).is_file()

        # (c) Re-pin force=True updates pin_origin.json, preserves history, and is idempotent on identical re-pin
        r_repin = tool.pin("iso", "prod_v1", iso_run_2.name, force=True, build_id="b569-lot260.0", git_commit="def5678")
        assert r_repin["origin"]["source_run_id"] == iso_run_2.name
        updated_meta = json.loads(iso_meta_path.read_text(encoding="utf-8"))
        assert updated_meta["source_run_id"] == iso_run_2.name and updated_meta["build_id"] == "b569-lot260.0"

        idx_before_noop = index_path.read_text(encoding="utf-8")
        hist_block_1 = idx_before_noop.split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0]
        hist_lines_1 = [ln for ln in hist_block_1.splitlines() if ln.startswith("| ") and not ln.startswith("| Timestamp ")]
        assert any("| pin | iso | prod_v1 |" in ln for ln in hist_lines_1)
        assert any(f"| re-pin | iso | prod_v1 | {iso_run_2.name} | b569-lot260.0 | def5678 | runs/iso/{iso_run_1.name} |" in ln for ln in hist_lines_1)

        # Identical no-op re-pin must NOT duplicate the history row
        tool.pin("iso", "prod_v1", iso_run_2.name, force=True, build_id="b569-lot260.0", git_commit="def5678")
        idx_after_noop = index_path.read_text(encoding="utf-8")
        hist_block_2 = idx_after_noop.split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0]
        hist_lines_2 = [ln for ln in hist_block_2.splitlines() if ln.startswith("| ") and not ln.startswith("| Timestamp ")]
        assert len(hist_lines_2) == len(hist_lines_1)

        # (d) unpin() cleans pin_origin.json + empty alias dir and logs unpin event in INDEX.md
        r_unpin = tool.unpin("exports", "kit_v1")
        assert r_unpin["action"] == "unpin" and r_unpin["index_path"] == index_path.as_posix()
        exp_meta_dir = data_dir / "pins" / PIN_META_DIRNAME / "exports" / "kit_v1"
        assert not (exp_meta_dir / PIN_ORIGIN_FILENAME).exists() and not exp_meta_dir.exists()
        idx_after_unpin = index_path.read_text(encoding="utf-8")
        assert f"| unpin | exports | kit_v1 | {exp_run.name} | b568-lot259.0 | abc1234 | runs/exports/{exp_run.name} |" in idx_after_unpin

        # (e) Backwards compatibility: legacy symlink without pin_origin.json & corrupted JSON
        listed: List[Dict[str, Any]] = tool.execute(action="list")
        by_key = {(r["dag"], r["alias"]): r for r in listed}
        assert by_key[("iso", "legacy_pin")]["source_run_id"] is None
        assert by_key[("iso", "legacy_pin")]["build_id"] is None
        assert by_key[("iso", "legacy_pin")]["git_commit"] is None
        assert by_key[("iso", "legacy_pin")]["pinned_at"] is None
        assert by_key[("iso", "prod_v1")]["source_run_id"] == iso_run_2.name
        assert "| iso | legacy_pin | OK | - | - | - | - |" in idx_after_unpin

        bad_meta_dir = data_dir / "pins" / PIN_META_DIRNAME / "iso" / "legacy_pin"
        bad_meta_dir.mkdir(parents=True, exist_ok=True)
        (bad_meta_dir / PIN_ORIGIN_FILENAME).write_text("{corrupt-json", encoding="utf-8")
        assert PinOriginIndexMixin.read_pin_origin_metadata(data_dir, "iso", "legacy_pin") is None
        (bad_meta_dir / PIN_ORIGIN_FILENAME).unlink()
        bad_meta_dir.rmdir()

        # (f) CLI main(["list"]) compact Stop-Loss (<=4096 B), --full, --json + main(["pin"]) + Makefile dry-run
        assert manage_pins_main(["list", "--data-dir", data_dir.as_posix()]) == 0
        out_ascii = capsys.readouterr().out
        assert len(out_ascii.encode("utf-8")) <= 4096 and "make pins full=1" in out_ascii and "| Lineage Chain |" not in out_ascii and "| Target |" not in out_ascii
        for col in ("DAG", "Alias", "Status", "Source Run", "Build ID", "Git Commit", "Pinned At", "Size GiB", "b569-lot260.0", "def5678", "legacy_pin"):
            assert col in out_ascii
        assert manage_pins_main(["list", "--data-dir", data_dir.as_posix(), "--full"]) == 0
        out_full = capsys.readouterr().out
        assert "Target" in out_full and "Lineage Chain" in out_full and iso_run_2.name in out_full
        stress_rows: List[Dict[str, Any]] = [
            {
                "dag": "iso", "alias": f"sentinel_pin_{i:02d}", "target_rel": f"runs/iso/ISO_20261219T064312_2026-11-18.0_benelux_border_corridor_pin_{i:02d}",
                "status": "OK", "source_run_id": f"ISO_20261219T064312_2026-11-18.0_benelux_border_corridor_pin_{i:02d}",
                "build_id": f"b600-lot269.{i}", "git_commit": "8f879dad", "pinned_at": "2026-12-19T10:00:00+01:00",
                "lineage_chain": f"rel=2026-11-18.0 -> ds=benelux_border_corridor -> toi=benelux_fr_de -> pin={i:02d}", "size_gib": 12.3456,
            }
            for i in range(30)
        ]
        compact_30 = ManagePinsTool.format_pins_ascii_table(stress_rows, full=False)
        full_30 = ManagePinsTool.format_pins_ascii_table(stress_rows, full=True)
        assert len(compact_30.encode("utf-8")) <= 4096 and "Truncated +" in compact_30 and ".." in compact_30
        assert len(full_30.encode("utf-8")) > 4096 and "Lineage Chain" in full_30

        assert manage_pins_main(["list", "--data-dir", data_dir.as_posix(), "--json"]) == 0
        out_json = json.loads(capsys.readouterr().out)
        json_by_key = {(r["dag"], r["alias"]): r for r in out_json}
        assert json_by_key[("iso", "prod_v1")]["build_id"] == "b569-lot260.0"
        assert json_by_key[("iso", "prod_v1")]["git_commit"] == "def5678"
        assert json_by_key[("iso", "legacy_pin")]["source_run_id"] is None

        assert manage_pins_main([
            "pin", "--dag", "exports", "--alias", "kit_cli", "--target", exp_run.name,
            "--build-id", "b568-cli", "--git-commit", "999aaaa", "--data-dir", data_dir.as_posix(),
        ]) == 0
        capsys.readouterr()
        cli_meta = PinOriginIndexMixin.read_pin_origin_metadata(data_dir, "exports", "kit_cli")
        assert cli_meta is not None and cli_meta["build_id"] == "b568-cli" and cli_meta["git_commit"] == "999aaaa"

        mk_res = subprocess.run(
            ["make", "-n", "pin", "dag=iso", "alias=a", "target=b", "build_id=b568", "git_commit=abc1234"],
            capture_output=True, text=True, check=False,
        )
        assert mk_res.returncode == 0 and "--build-id" in mk_res.stdout and "--git-commit" in mk_res.stdout
        mk_pins_full = subprocess.run(["make", "-n", "pins", "full=1"], capture_output=True, text=True, check=False)
        assert mk_pins_full.returncode == 0 and "--full" in mk_pins_full.stdout
