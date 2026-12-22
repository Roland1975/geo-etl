# tests/tool/devex_cli/test_TOOL_DEVEX_14_pin_provenance_fail_fast.py

import ast
import json
from pathlib import Path
import tempfile

import pytest

from tests.base_test import BaseGeoETLTest
from tools.manage_pins import ManagePinsTool
from tools.mixins.manage_pins import (
    INVALID_PROVENANCE_TOKENS,
    OVERTURE_RELEASE_MANIFEST_FILENAME,
    RELEASE_MANIFEST_FILENAME,
    PinProvenanceMixin,
)


class TestToolDevex14PinProvenanceFailFast(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates 5-DAG PinProvenanceMixin and Fail-Fast anti-unknown before disk writes."""

    def test_TOOL_DEVEX_14_pin_provenance_and_fail_fast_no_unknown(self) -> None:
        # (a) AST fractal & MRO budget on PinProvenanceMixin (4/4 defs, 0 base, 0 nested, <= 180L)
        mix_path = Path("tools/mixins/manage_pins/mixin_pin_provenance.py")
        mix_lines = mix_path.read_text(encoding="utf-8").splitlines()
        assert len(mix_lines) <= 180
        mix_tree = ast.parse("\n".join(mix_lines))
        mix_classes = [n for n in mix_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mix_classes) == 1 and mix_classes[0].bases == []
        mix_funcs = [n for n in ast.walk(mix_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(mix_funcs) == 4
        assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_funcs for c in ast.walk(fn))
        assert issubclass(ManagePinsTool, PinProvenanceMixin)
        assert OVERTURE_RELEASE_MANIFEST_FILENAME == "release_manifest.json"
        assert {"unknown", "external_raw", "n/a", "none", "null", "-"}.issubset(INVALID_PROVENANCE_TOKENS)

        # (b) Token validation unit checks (None, bool, blank, placeholders)
        for bad_val in (None, True, False, "", "   ", "unknown", "UNKNOWN", "external_raw", "N/A", "none", "null", "-"):
            assert PinProvenanceMixin.is_valid_provenance_value(bad_val) is False
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                PinProvenanceMixin.validate_provenance_field("build_id", bad_val, context="unit")
        assert PinProvenanceMixin.validate_provenance_field("build_id", " b719-lot312.7 ") == "b719-lot312.7"

        with tempfile.TemporaryDirectory() as tmp_raw:
            root = Path(tmp_raw)
            data_dir = root / "data"
            ov_root = data_dir / "in" / "overture"
            runs_dir = data_dir / "runs"
            tool = ManagePinsTool(root_dir=root, config={"global.output_base_dir": runs_dir.as_posix()})

            # (c) overture_raw resolution priority: release_manifest > manifests/releases > unanimous dataset_manifest
            rel_prio = ov_root / "2026-11-18.0"
            (rel_prio / "ds_a").mkdir(parents=True)
            (rel_prio / "ds_b").mkdir(parents=True)
            (rel_prio / "ds_a" / "dataset_manifest.json").write_text(json.dumps({"build_id": "b100-lot1.0", "git_commit": "1111111"}), encoding="utf-8")
            (rel_prio / "ds_b" / "dataset_manifest.json").write_text(json.dumps({"build_id": "b200-lot2.0", "git_commit": "2222222"}), encoding="utf-8")
            (rel_prio / OVERTURE_RELEASE_MANIFEST_FILENAME).write_text(
                json.dumps({"release": "2026-11-18.0", "build_id": "b649-lot286.1", "git_commit": "80c8a8ce"}), encoding="utf-8"
            )
            p_prio = PinProvenanceMixin.resolve_pointer_entry("overture_raw", rel_prio, data_dir)
            assert p_prio["build_id"] == "b649-lot286.1" and p_prio["git_commit"] == "80c8a8ce" and p_prio["symlink"] == "overture_raw"

            rel_reg = ov_root / "2026-11-25.0"
            rel_reg.mkdir(parents=True)
            (ov_root / "manifests" / "releases").mkdir(parents=True)
            (ov_root / "manifests" / "releases" / "2026-11-25.0.json").write_text(
                json.dumps({"release": "2026-11-25.0", "build_id": "b640-lot280.0", "git_commit": "aaa1111"}), encoding="utf-8"
            )
            p_reg = PinProvenanceMixin.resolve_pointer_entry("overture_raw", rel_reg, data_dir)
            assert p_reg["build_id"] == "b640-lot280.0" and p_reg["git_commit"] == "aaa1111"

            rel_unan = ov_root / "2026-12-01.0"
            (rel_unan / "brussels").mkdir(parents=True)
            (rel_unan / "brussels" / "dataset_manifest.json").write_text(
                json.dumps({"build_id": "b641-lot281.0", "git_commit": "bbb2222"}), encoding="utf-8"
            )
            p_unan = PinProvenanceMixin.resolve_pointer_entry("overture_raw", rel_unan, data_dir)
            assert p_unan["build_id"] == "b641-lot281.0" and p_unan["git_commit"] == "bbb2222"

            # Corrupt release_manifest.json must NOT silently fall back to dataset_manifest.json
            rel_corrupt = ov_root / "2026-12-02.0"
            (rel_corrupt / "brussels").mkdir(parents=True)
            (rel_corrupt / "brussels" / "dataset_manifest.json").write_text(json.dumps({"build_id": "b641-lot281.0", "git_commit": "bbb2222"}), encoding="utf-8")
            (rel_corrupt / OVERTURE_RELEASE_MANIFEST_FILENAME).write_text("{corrupt-json", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.pin(release="v1.04_beta001", targets={"overture_raw": "2026-12-02.0"})
            assert not (data_dir / "pins" / "v1.04_beta001").exists()

            # (d) Valid provenance across remaining 4 DAGs (overture capsule, infra rev, iso, exports)
            ov_cap = runs_dir / "overture" / "OVERTURE_20261223T010000_ok"
            ov_cap.mkdir(parents=True)
            (ov_cap / "lineage_manifest.json").write_text(json.dumps({"run_id": ov_cap.name, "build_id": "b719-ov", "git_commit": "ccc3333"}), encoding="utf-8")
            p_ov = PinProvenanceMixin.resolve_pointer_entry("overture", ov_cap, data_dir)
            assert p_ov["source_run_id"] == ov_cap.name and p_ov["build_id"] == "b719-ov"

            rev_dir = data_dir / "infra" / "manifests" / "revisions"
            rev_dir.mkdir(parents=True)
            rev_ok = rev_dir / "REV_OK.json"
            rev_ok.write_text(json.dumps({"revision_id": "REV_OK", "producer_run_id": "INFRA_OK", "build_id": "b719-inf", "git_commit": "ddd4444"}), encoding="utf-8")
            p_inf = PinProvenanceMixin.resolve_pointer_entry("infra", rev_ok, data_dir)
            assert p_inf["source_run_id"] == "INFRA_OK" and p_inf["revision_id"] == "REV_OK"

            # (e) Fail-Fast anti-unknown across all 5 DAGs BEFORE any disk write (0 partial dir, 0 .tmp.*)
            rel_no_meta = ov_root / "2026-12-05.0"
            rel_no_meta.mkdir(parents=True)
            ov_bad = runs_dir / "overture" / "OVERTURE_BAD"
            ov_bad.mkdir(parents=True)
            (ov_bad / "lineage_manifest.json").write_text(json.dumps({"run_id": "OVERTURE_BAD", "build_id": "unknown", "git_commit": "abc1234"}), encoding="utf-8")
            (rev_dir / "REV_BAD.json").write_text(json.dumps({"producer_run_id": "INFRA_BAD", "build_id": "unknown", "git_commit": "abc1234"}), encoding="utf-8")
            iso_bad = runs_dir / "iso" / "ISO_BAD"
            iso_bad.mkdir(parents=True)
            (iso_bad / "lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_BAD", "build_id": "b600-lot1.0", "git_commit": "n/a"}), encoding="utf-8")
            exp_bad = runs_dir / "exports" / "EXP_BAD"
            exp_bad.mkdir(parents=True)
            (exp_bad / "lineage_manifest.json").write_text(json.dumps({"run_id": "EXP_BAD", "build_id": "external_raw", "git_commit": "-"}), encoding="utf-8")

            for idx, (dag_k, target_v) in enumerate((
                ("overture_raw", "2026-12-05.0"),
                ("overture", "OVERTURE_BAD"),
                ("infra", "REV_BAD"),
                ("iso", "ISO_BAD"),
                ("exports", "EXP_BAD"),
            ), start=1):
                bid = f"v1.04_beta00{idx}"
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                    tool.pin(release=bid, targets={dag_k: target_v})
                bdir = data_dir / "pins" / bid
                assert not bdir.exists() and not bdir.is_symlink()
                if (data_dir / "pins").is_dir():
                    assert list((data_dir / "pins").rglob(".*.tmp.*")) == []

            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                tool.pin(sentinel="bad_sent", target="ISO_BAD")
            assert not (data_dir / "pins" / "sentinels" / "bad_sent").exists()

            # (f) Explicit invalid args rejected even on valid target; force=True preserves existing release.json
            tool.pin(release="v1.04_beta010", targets={"overture": ov_cap.name})
            rel_json_p = data_dir / "pins" / "v1.04_beta010" / RELEASE_MANIFEST_FILENAME
            before_json = rel_json_p.read_text(encoding="utf-8")
            for bad_kw in ({"build_id": "unknown"}, {"build_id": ""}, {"git_commit": "none"}, {"git_commit": "null"}):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                    tool.pin(release="v1.04_beta010", targets={"overture": ov_cap.name}, force=True, **bad_kw)
            assert rel_json_p.read_text(encoding="utf-8") == before_json
            assert not (data_dir / "pins" / "_meta").exists()
