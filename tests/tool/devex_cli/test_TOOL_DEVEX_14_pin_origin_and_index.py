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
    RELEASE_MANIFEST_FILENAME,
    RELEASE_SCHEMA_VERSION,
    PinOriginIndexMixin,
)


class TestToolDevex14PinOriginAndIndex(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates release.json, latest symlink, 4-section INDEX.md, and ASCII Stop-Loss."""

    def test_TOOL_DEVEX_14_pin_origin_metadata_and_index(self, capsys: pytest.CaptureFixture[str]) -> None:
        # (a) AST fractal & MRO budget on PinOriginIndexMixin
        mix_path = Path("tools/mixins/manage_pins/mixin_pin_origin_index.py")
        mix_tree = ast.parse(mix_path.read_text(encoding="utf-8"))
        mix_classes = [n for n in mix_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mix_classes) == 1 and mix_classes[0].bases == []
        mix_funcs = [n for n in ast.walk(mix_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(mix_funcs) == 4
        assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_funcs for c in ast.walk(fn))
        assert issubclass(ManagePinsTool, PinOriginIndexMixin)

        # Isolated workspace under self.tmp_path (0 mutation of repo data/pins/)
        data_dir = self.tmp_path / "data"
        runs_dir = data_dir / "runs"
        ov_raw = data_dir / "in" / "overture" / "2026-11-18.0"
        ov_raw.mkdir(parents=True)
        (ov_raw / "release_manifest.json").write_text(json.dumps({"release": "2026-11-18.0", "build_id": "b699-lot304.0", "git_commit": "d4164342"}), encoding="utf-8")

        def_targets: Dict[str, Dict[str, str]] = {}
        for tag, bid, gsha in (("v102", "b705-lot308.0", "1111aaaa"), ("v103", "b719-lot312.7", "2222bbbb")):
            ov_c = runs_dir / "overture" / f"OVERTURE_20261223T010000_{tag}"
            ov_c.mkdir(parents=True)
            (ov_c / "lineage_manifest.json").write_text(json.dumps({"run_id": ov_c.name, "build_id": bid, "git_commit": gsha, "overture_release": "2026-11-18.0"}), encoding="utf-8")
            rev_p = data_dir / "infra" / "manifests" / "revisions" / f"REV_{tag}.json"
            rev_p.parent.mkdir(parents=True, exist_ok=True)
            rev_p.write_text(json.dumps({"revision_id": f"REV_{tag}", "producer_run_id": f"INFRA_{tag}", "build_id": bid, "git_commit": gsha, "overture_release": "2026-11-18.0", "tiles_hash": f"t_{tag}"}), encoding="utf-8")
            iso_c = runs_dir / "iso" / f"ISO_20261223T020000_{tag}"
            iso_c.mkdir(parents=True)
            (iso_c / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_c.name, "build_id": bid, "git_commit": gsha, "overture_release": "2026-11-18.0", "overture_run_id": ov_c.name, "tiles_hash": f"t_{tag}"}), encoding="utf-8")
            exp_c = runs_dir / "exports" / f"EXP_20261223T030000_{tag}"
            (exp_c / "40_exp_validate_sandbox_and_publish" / "reports").mkdir(parents=True)
            (exp_c / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_c.name, "build_id": bid, "git_commit": gsha, "parent_iso_run_id": iso_c.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_c.name}), encoding="utf-8")
            (exp_c / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
            (exp_c / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt").write_text("CERTIFIED_COMMERCIAL benelux_fr_de\n", encoding="utf-8")
            def_targets[tag] = {"overture_raw": "2026-11-18.0", "overture": ov_c.name, "infra": f"REV_{tag}", "iso": iso_c.name, "exports": exp_c.name}

        verdict_ok = self.tmp_path / "go_report.md"
        verdict_ok.write_text("# Audit\nVERDICT: GO\n", encoding="utf-8")
        iso_beta = runs_dir / "iso" / "ISO_20261225T050000_beta1"
        iso_beta.mkdir(parents=True)
        (iso_beta / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_beta.name, "build_id": "b720-beta", "git_commit": "3333cccc"}), encoding="utf-8")
        iso_sent = runs_dir / "iso" / "ISO_20261222T090000_sent"
        iso_sent.mkdir(parents=True)
        (iso_sent / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_sent.name, "build_id": "b710-sent", "git_commit": "4444dddd"}), encoding="utf-8")

        tool = ManagePinsTool(root_dir=self.tmp_path, config={"global.output_base_dir": runs_dir.as_posix()})

        # (b) Pin v1.02 then v1.03 -> release.json (0 _meta/), latest advances strictly on RELEASE
        r102 = tool.pin(release="v1.02", targets=def_targets["v102"], promotion_mode="E2E_FULL", verdict=verdict_ok.as_posix())
        latest_link = data_dir / "pins" / "latest"
        assert os.readlink(latest_link) == "v1.02" and not (data_dir / "pins" / "_meta").exists()
        m102 = PinOriginIndexMixin.read_release_manifest(data_dir, "v1.02")
        assert m102 is not None and m102["schema_version"] == RELEASE_SCHEMA_VERSION and m102["infra"]["revision_id"] == "REV_v102"
        assert r102["manifest_path"] == (data_dir / "pins" / "v1.02" / RELEASE_MANIFEST_FILENAME).as_posix()

        r103 = tool.pin(
            release="v1.03", parent="v1.02",
            targets={k: v for k, v in def_targets["v103"].items() if k != "overture_raw"},
            promotion_mode="QUASI_E2E_COLD", verdict=verdict_ok.as_posix(),
        )
        assert os.readlink(latest_link) == "v1.03" and r103["manifest"]["inherited"] == {"overture_raw": "v1.02"}

        # (c) Patch releases v1.03.01 (via CLI --origin/--reason) & v1.03.02 + BETA & sentinel NEVER move latest
        assert manage_pins_main([
            "pin", "--release", "v1.03.01", "--parent", "v1.03", "--origin", "exports", "--reason", "svg basemap patch",
            "--exports", def_targets["v103"]["exports"], "--verdict", verdict_ok.as_posix(), "--data-dir", data_dir.as_posix(),
        ]) == 0
        assert "release=v1.03.01" in capsys.readouterr().out and os.readlink(latest_link) == "v1.03.01"
        r10302 = tool.pin(
            release="v1.03.02", parent="v1.03.01", origin_dag="iso", change_reason="iso hotfix",
            targets={"iso": def_targets["v103"]["iso"], "exports": def_targets["v103"]["exports"]}, verdict=verdict_ok.as_posix(),
        )
        assert r10302["latest"] == "v1.03.02" and os.readlink(latest_link) == "v1.03.02"
        tool.pin(release="v1.04_beta001", parent="v1.03", targets={"iso": iso_beta.name})
        tool.pin(sentinel="sentinel_westhoek_rural", target=iso_sent.name)
        assert os.readlink(latest_link) == "v1.03.02" and not (data_dir / "pins" / "_meta").exists()

        index_path = data_dir / "pins" / PIN_INDEX_FILENAME
        idx_1 = index_path.read_text(encoding="utf-8")
        for sec in ("## Official Releases", "## Active Betas", "## Sentinels", "## History", PIN_HISTORY_START, PIN_HISTORY_END):
            assert sec in idx_1
        assert "| Release | Latest | Parent | Mode | Origin | Build ID | Git Commit | Created At | Pointers |" in idx_1
        assert "| v1.03.02 | YES | v1.03.01 | PATCH_ISO | iso |" in idx_1
        assert "| v1.03.01 | NO | v1.03 | PATCH_EXPORTS | exports |" in idx_1
        assert "| v1.03 | NO | v1.02 | QUASI_E2E_COLD | - |" in idx_1
        rel_sec = idx_1.split("## Official Releases", 1)[1].split("## Active Betas", 1)[0]
        assert rel_sec.index("| v1.03.02 |") < rel_sec.index("| v1.03.01 |") < rel_sec.index("| v1.03 |") < rel_sec.index("| v1.02 |")
        assert "| v1.04_beta001 | v1.03 | iso |" in idx_1
        assert "| sentinel_westhoek_rural | OK |" in idx_1

        tool.pin(release="v1.04_beta001", parent="v1.03", targets={"iso": iso_beta.name}, force=True)
        hist_before = [ln for ln in index_path.read_text(encoding="utf-8").split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0].splitlines() if ln.startswith("| 20")]
        tool.pin(release="v1.04_beta001", parent="v1.03", targets={"iso": iso_beta.name}, force=True)
        hist_after = [ln for ln in index_path.read_text(encoding="utf-8").split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0].splitlines() if ln.startswith("| 20")]
        assert len(hist_after) == len(hist_before)

        # (d) CLI list Origin column (compact <=4096 B, --full, --json) before unpinning patches
        assert manage_pins_main(["list", "--release", "v1.03.01", "--data-dir", data_dir.as_posix()]) == 0
        out_p_ascii = capsys.readouterr().out
        assert len(out_p_ascii.encode("utf-8")) <= 4096 and "Origin" in out_p_ascii and "exports" in out_p_ascii
        assert manage_pins_main(["list", "--release", "v1.03.01", "--data-dir", data_dir.as_posix(), "--full"]) == 0
        out_p_full = capsys.readouterr().out
        assert "Origin" in out_p_full and "exports" in out_p_full and "Lineage Chain" in out_p_full
        assert manage_pins_main(["list", "--release", "v1.03.01", "--data-dir", data_dir.as_posix(), "--json"]) == 0
        out_p_json: List[Dict[str, Any]] = json.loads(capsys.readouterr().out)
        assert len(out_p_json) == 5 and all(r["origin_dag"] == "exports" and r["change_reason"] == "svg basemap patch" for r in out_p_json)

        # (d2) Unpin v1.03.02 -> v1.03.01 -> v1.03 -> v1.02 recalculates latest monotonically
        assert tool.unpin(release="v1.03.02")["latest"] == "v1.03.01" and os.readlink(latest_link) == "v1.03.01"
        assert tool.unpin(release="v1.03.01")["latest"] == "v1.03" and os.readlink(latest_link) == "v1.03"
        u103 = tool.unpin(release="v1.03")
        assert u103["latest"] == "v1.02" and os.readlink(latest_link) == "v1.02"
        u_beta = tool.unpin(release="v1.04_beta001")
        assert u_beta["latest"] == "v1.02" and not (data_dir / "pins" / "v1.04_beta001").exists()
        u_sent = tool.unpin(sentinel="sentinel_westhoek_rural")
        assert u_sent["sentinel"] == "sentinel_westhoek_rural"

        # (e) Corrupt release.json read returns None safely
        bad_rel = data_dir / "pins" / "v9.99"
        bad_rel.mkdir(parents=True)
        (bad_rel / RELEASE_MANIFEST_FILENAME).write_text("{corrupt", encoding="utf-8")
        assert PinOriginIndexMixin.read_release_manifest(data_dir, "v9.99") is None
        (bad_rel / RELEASE_MANIFEST_FILENAME).unlink()
        bad_rel.rmdir()

        # (f) CLI list compact Stop-Loss (<=4096 B), --full, --json + stress test + make -n
        assert manage_pins_main(["list", "--data-dir", data_dir.as_posix()]) == 0
        out_ascii = capsys.readouterr().out
        assert len(out_ascii.encode("utf-8")) <= 4096 and "v1.02*" in out_ascii and "| Lineage Chain |" not in out_ascii
        assert manage_pins_main(["list", "--data-dir", data_dir.as_posix(), "--full"]) == 0
        out_full = capsys.readouterr().out
        assert "Target" in out_full and "Lineage Chain" in out_full and "v1.02*" in out_full
        assert manage_pins_main(["list", "--data-dir", data_dir.as_posix(), "--json"]) == 0
        out_json: List[Dict[str, Any]] = json.loads(capsys.readouterr().out)
        assert len(out_json) == 5 and all(r["release_id"] == "v1.02" and r["is_latest"] is True for r in out_json)

        stress_rows: List[Dict[str, Any]] = [
            {
                "release_id": f"v1.{i:02d}", "is_latest": i == 0, "ownership": "OWN", "dag": "iso", "alias": f"v1.{i:02d}/iso",
                "target_rel": f"runs/iso/ISO_20261219T064312_2026-11-18.0_benelux_border_corridor_pin_{i:02d}",
                "status": "OK", "source_run_id": f"ISO_20261219T064312_2026-11-18.0_benelux_border_corridor_pin_{i:02d}",
                "build_id": f"b700-lot300.{i}", "git_commit": "8f879dad", "pinned_at": "2026-12-22T10:00:00+01:00",
                "lineage_chain": f"rel=2026-11-18.0 | pin={i:02d}", "size_gib": 12.3456,
            }
            for i in range(40)
        ]
        compact_30 = ManagePinsTool.format_pins_ascii_table(stress_rows, full=False)
        full_30 = ManagePinsTool.format_pins_ascii_table(stress_rows, full=True)
        assert len(compact_30.encode("utf-8")) <= 4096 and "Truncated +" in compact_30 and ".." in compact_30
        assert len(full_30.encode("utf-8")) > 4096 and "Lineage Chain" in full_30

        u102 = tool.unpin(release="v1.02")
        assert u102["latest"] is None and not latest_link.is_symlink()
        mk_pins = subprocess.run(["make", "-n", "pins", "release=v1.02", "beta=0", "full=1", "json=1"], capture_output=True, text=True, check=False)
        assert mk_pins.returncode == 0 and "--release" in mk_pins.stdout and "--no-betas" in mk_pins.stdout and "--full" in mk_pins.stdout and "--json" in mk_pins.stdout
