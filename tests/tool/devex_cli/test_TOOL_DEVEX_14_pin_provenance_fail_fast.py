# tests/tool/devex_cli/test_TOOL_DEVEX_14_pin_provenance_fail_fast.py

import ast
import json
import os
from pathlib import Path
import tempfile

import pytest

from tests.base_test import BaseGeoETLTest
from tools.manage_pins import ManagePinsTool
from tools.mixins.manage_pins import (
    INVALID_PROVENANCE_TOKENS,
    OVERTURE_RELEASE_MANIFEST_FILENAME,
    PIN_HISTORY_END,
    PIN_HISTORY_START,
    PIN_INDEX_FILENAME,
    PIN_META_DIRNAME,
    PIN_ORIGIN_FILENAME,
    PinProvenanceMixin,
)


class TestToolDevex14PinProvenanceFailFast(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates PinProvenanceMixin, 4-DAG Fail-Fast anti-unknown, and atomic backfill repair."""

    def test_TOOL_DEVEX_14_pin_provenance_and_fail_fast_no_unknown(self) -> None:
        # (a) AST fractal & MRO budget on PinProvenanceMixin
        mix_path = Path("tools/mixins/manage_pins/mixin_pin_provenance.py")
        mix_lines = mix_path.read_text(encoding="utf-8").splitlines()
        assert len(mix_lines) <= 140
        mix_tree = ast.parse("\n".join(mix_lines))
        mix_classes = [n for n in mix_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mix_classes) == 1 and mix_classes[0].bases == []
        mix_funcs = [n for n in ast.walk(mix_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(mix_funcs) == 3
        assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_funcs for c in ast.walk(fn))
        assert issubclass(ManagePinsTool, PinProvenanceMixin)
        assert OVERTURE_RELEASE_MANIFEST_FILENAME == "release_manifest.json"
        assert {"unknown", "external_raw", "n/a", "none", "null", "-"}.issubset(INVALID_PROVENANCE_TOKENS)

        # (b) Token validation unit checks (None, bool, blank, placeholders)
        for bad_val in (None, True, False, "", "   ", "unknown", "UNKNOWN", "external_raw", "N/A", "none", "null", "-"):
            assert PinProvenanceMixin.is_valid_provenance_value(bad_val) is False
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                PinProvenanceMixin.validate_provenance_field("build_id", bad_val, context="unit")
        assert PinProvenanceMixin.validate_provenance_field("build_id", " b650-lot286.2 ") == "b650-lot286.2"

        with tempfile.TemporaryDirectory() as tmp_raw:
            root = Path(tmp_raw)
            data_dir = root / "data"
            ov_root = data_dir / "in" / "overture"
            tool = ManagePinsTool(root_dir=root, config={"global.output_base_dir": (data_dir / "runs").as_posix()})

            # (c) Overture resolution priority: release_manifest > manifests/releases > unanimous dataset_manifest
            rel_prio = ov_root / "2026-11-18.0"
            (rel_prio / "ds_a").mkdir(parents=True)
            (rel_prio / "ds_b").mkdir(parents=True)
            (rel_prio / "ds_a" / "dataset_manifest.json").write_text(json.dumps({"build_id": "b100-lot1.0", "git_commit": "1111111"}), encoding="utf-8")
            (rel_prio / "ds_b" / "dataset_manifest.json").write_text(json.dumps({"build_id": "b200-lot2.0", "git_commit": "2222222"}), encoding="utf-8")
            (rel_prio / OVERTURE_RELEASE_MANIFEST_FILENAME).write_text(
                json.dumps({"release": "2026-11-18.0", "build_id": "b649-lot286.1", "git_commit": "80c8a8ce"}), encoding="utf-8"
            )
            r_prio = tool.pin("overture", "ov_prio", "2026-11-18.0")
            assert r_prio["origin"]["build_id"] == "b649-lot286.1" and r_prio["origin"]["git_commit"] == "80c8a8ce"
            assert "build_id" in r_prio["origin"]

            rel_reg = ov_root / "2026-11-25.0"
            rel_reg.mkdir(parents=True)
            (ov_root / "manifests" / "releases").mkdir(parents=True)
            (ov_root / "manifests" / "releases" / "2026-11-25.0.json").write_text(
                json.dumps({"release": "2026-11-25.0", "build_id": "b640-lot280.0", "git_commit": "aaa1111"}), encoding="utf-8"
            )
            r_reg = tool.pin("overture", "ov_reg", "2026-11-25.0")
            assert r_reg["origin"]["build_id"] == "b640-lot280.0" and r_reg["origin"]["git_commit"] == "aaa1111"

            rel_unan = ov_root / "2026-12-01.0"
            (rel_unan / "brussels").mkdir(parents=True)
            (rel_unan / "brussels" / "dataset_manifest.json").write_text(
                json.dumps({"build_id": "b641-lot281.0", "git_commit": "bbb2222"}), encoding="utf-8"
            )
            r_unan = tool.pin("overture", "ov_unan", "2026-12-01.0")
            assert r_unan["origin"]["build_id"] == "b641-lot281.0" and r_unan["origin"]["git_commit"] == "bbb2222"

            # Corrupt release_manifest.json must NOT silently fall back to dataset_manifest.json
            rel_corrupt = ov_root / "2026-12-02.0"
            (rel_corrupt / "brussels").mkdir(parents=True)
            (rel_corrupt / "brussels" / "dataset_manifest.json").write_text(
                json.dumps({"build_id": "b641-lot281.0", "git_commit": "bbb2222"}), encoding="utf-8"
            )
            (rel_corrupt / OVERTURE_RELEASE_MANIFEST_FILENAME).write_text("{corrupt-json", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.pin("overture", "ov_corrupt", "2026-12-02.0")
            assert not (data_dir / "pins" / "overture" / "ov_corrupt").exists()

            # (d) Fail-Fast anti-unknown across all 4 DAGs on initial pin() -> 0 symlink, 0 .tmp.*
            rel_no_meta = ov_root / "2026-12-05.0"
            rel_no_meta.mkdir(parents=True)
            rev_dir = data_dir / "infra" / "manifests" / "revisions"
            rev_dir.mkdir(parents=True)
            (rev_dir / "REV_BAD.json").write_text(json.dumps({"producer_run_id": "INFRA_BAD", "build_id": "unknown", "git_commit": "abc1234"}), encoding="utf-8")
            iso_bad = data_dir / "runs" / "iso" / "ISO_BAD"
            iso_bad.mkdir(parents=True)
            (iso_bad / "lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_BAD", "build_id": "b600-lot1.0", "git_commit": "n/a"}), encoding="utf-8")
            exp_bad = data_dir / "runs" / "exports" / "EXP_BAD"
            exp_bad.mkdir(parents=True)
            (exp_bad / "lineage_manifest.json").write_text(json.dumps({"run_id": "EXP_BAD", "build_id": "external_raw", "git_commit": "-"}), encoding="utf-8")

            for dag_name, alias_name, target_name in (
                ("overture", "bad_ov", "2026-12-05.0"),
                ("infra", "bad_inf", "REV_BAD"),
                ("iso", "bad_iso", "ISO_BAD"),
                ("exports", "bad_exp", "EXP_BAD"),
            ):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                    tool.pin(dag_name, alias_name, target_name)
                pin_p = data_dir / "pins" / dag_name / alias_name
                assert not pin_p.exists() and not pin_p.is_symlink()
                if pin_p.parent.is_dir():
                    assert list(pin_p.parent.glob(".*.tmp.*")) == []

            # (e) Explicit invalid args rejected even on valid target; force=True preserves existing symlink & origin
            before_link = os.readlink(data_dir / "pins" / "overture" / "ov_prio")
            origin_file = data_dir / "pins" / PIN_META_DIRNAME / "overture" / "ov_prio" / PIN_ORIGIN_FILENAME
            before_origin = origin_file.read_text(encoding="utf-8")
            for bad_kw in ({"build_id": "unknown"}, {"build_id": ""}, {"git_commit": "none"}, {"git_commit": "null"}):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                    tool.pin("overture", "ov_prio", "2026-11-18.0", force=True, **bad_kw)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.pin("overture", "ov_prio", "2026-12-05.0", force=True)
            assert os.readlink(data_dir / "pins" / "overture" / "ov_prio") == before_link
            assert origin_file.read_text(encoding="utf-8") == before_origin
            assert list((data_dir / "pins" / "overture").glob(".*.tmp.*")) == []

            # (f) Atomic backfill repair of legacy "unknown" pin_origin.json + INDEX.md backfill row
            legacy_origin = {
                "alias": "ov_prio", "dag": "overture", "source_run_id": "2026-11-18.0",
                "build_id": "unknown", "git_commit": "unknown",
                "pinned_at": "2026-12-18T10:00:00+01:00", "target_rel": "in/overture/2026-11-18.0",
            }
            origin_file.write_text(json.dumps(legacy_origin, indent=2), encoding="utf-8")
            index_path = data_dir / "pins" / PIN_INDEX_FILENAME
            index_path.write_text(
                "\n".join([
                    "# Data Lake Pins Index", "", "## Current Pins", "",
                    "| DAG | Alias | Status | Source Run | Build ID | Git Commit | Pinned At | Target |",
                    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                    "", "## History", "", PIN_HISTORY_START,
                    "| Timestamp | Action | DAG | Alias | Source Run | Build ID | Git Commit | Previous Target |",
                    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                    "| 2026-12-18T10:00:00+01:00 | backfill | overture | ov_prio | 2026-11-18.0 | unknown | unknown | - |",
                    "| 2026-12-18T10:05:00+01:00 | backfill | overture | ov_reg | 2026-11-25.0 | b640-lot280.0 | aaa1111 | - |",
                    PIN_HISTORY_END, "",
                ]),
                encoding="utf-8",
            )
            dry_rep = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=True)
            assert dry_rep["written_count"] == 1 and dry_rep["skipped_existing"] == 2 and dry_rep["index_updated"] is False
            assert json.loads(origin_file.read_text(encoding="utf-8"))["build_id"] == "unknown"

            rep_res = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
            assert rep_res["written_count"] == 1 and rep_res["skipped_existing"] == 2 and rep_res["index_updated"] is True
            assert os.readlink(data_dir / "pins" / "overture" / "ov_prio") == before_link
            repaired = json.loads(origin_file.read_text(encoding="utf-8"))
            assert repaired["build_id"] == "b649-lot286.1" and repaired["git_commit"] == "80c8a8ce"
            idx_after = index_path.read_text(encoding="utf-8")
            assert "| unknown |" not in idx_after
            hist_block = idx_after.split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0]
            bf_prio = [ln for ln in hist_block.splitlines() if "| backfill | overture | ov_prio |" in ln]
            assert len(bf_prio) == 1 and "b649-lot286.1" in bf_prio[0] and "80c8a8ce" in bf_prio[0]
            assert "| 2026-12-18T10:05:00+01:00 | backfill | overture | ov_reg | 2026-11-25.0 | b640-lot280.0 | aaa1111 | - |" in hist_block

            # 2nd pass is 100% idempotent
            rep_res2 = tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
            assert rep_res2["written_count"] == 0 and rep_res2["skipped_existing"] == 3 and rep_res2["index_updated"] is False

            # (g) Backfill Fail-Fast when a symlink points to a target missing valid provenance
            os.symlink("../../in/overture/2026-12-05.0", data_dir / "pins" / "overture" / "ov_no_meta")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.backfill_pins_metadata(data_dir=data_dir, dry_run=False)
