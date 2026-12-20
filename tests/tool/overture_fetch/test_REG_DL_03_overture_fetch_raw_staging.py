# tests/tool/overture_fetch/test_REG_DL_03_overture_fetch_raw_staging.py

import json
from pathlib import Path
import subprocess
from typing import Any
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from config.settings import StrictConfig, load_config
from core.logic_overture_fetch_raw import OvertureFetchRawLogic
from core.utils.utils_dag_routing import get_stage_run_dir
from executors import exec_overture_fetch_raw
from tests.base_test import BaseGeoETLTest


class TestRegDl03OvertureFetchRawStaging(BaseGeoETLTest):
    """[REG-DL-03] Validates atomic staging, SNAPPY/NONE Bronze codecs, idempotence, cleanup & Fail-Fast."""

    @patch("core.utils.time_capsule.capsule_traceability.resolve_git_commit_sha", return_value="abc1234")
    @patch("core.mixins.overture_fetch_raw.mixin_overture_downloader.subprocess.run")
    def test_REG_DL_03_overture_fetch_raw_staging_idempotence_and_cleanup(
        self, mock_subprocess: MagicMock, _mock_git_sha: MagicMock
    ) -> None:
        base_ssot = load_config(apply_override=False)
        ov_base = self.tmp_path / "overture_lake"
        cfg = StrictConfig(base_ssot)
        cfg["global.overture_base_dir"] = ov_base.as_posix()
        cfg["global.overture_manifest_path"] = (ov_base / "manifests" / "overture_manifest.json").as_posix()
        cfg["overture_fetch_raw.candidate_release"] = "2026-10-21.0"
        cfg["overture_fetch_raw.candidate_dataset"] = "uccle_churchill"
        cfg["overture_fetch_raw.lean_mode"] = False
        cfg["overture_fetch_raw.force_refetch"] = False
        cfg["overture_fetch_raw.export_ascii_reports"] = True

        def _write_mock_parquet(cmd: list[str], **_kwargs: Any) -> MagicMock:
            out_file = Path(cmd[9])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            if "raw_base_bathymetry_" in out_file.name:
                empty_tbl = pa.table({"id": pa.array([], type=pa.string())})
                pq.write_table(empty_tbl, out_file, compression="NONE")
            else:
                tbl = pa.table({"id": ["o1", "o2"], "theme": ["mock", "mock"]})
                pq.write_table(tbl, out_file, compression="SNAPPY")
            Path(f"{out_file}.state").write_text("etag-ok\n", encoding="utf-8")
            return MagicMock(returncode=0)

        mock_subprocess.side_effect = _write_mock_parquet

        # 1) Full Data Lake mode (15 schemas) via OvertureFetchRawExecutor
        run_dir = self.tmp_path / "OVERTURE_20261125T120000_2026-10-21.0_uccle_churchill"
        run_dir.mkdir(parents=True, exist_ok=True)
        exec_overture_fetch_raw.run(cfg, run_dir, "overture_fetch_raw", {})
        assert mock_subprocess.call_count == 15

        target_dir = ov_base / "2026-10-21.0" / "uccle_churchill"
        manifest_path = target_dir / "dataset_manifest.json"
        assert manifest_path.is_file()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["schema_version"] == "overture_v1"
        assert len(manifest["schemas_present"]) == 15
        assert manifest["files"]["base_bathymetry"]["rows"] == 0
        assert manifest["files"]["base_bathymetry"]["codec"] == "NONE"
        assert manifest["files"]["places_place"]["rows"] == 2
        assert manifest["files"]["places_place"]["codec"] == "SNAPPY"
        assert len(manifest["files"]["places_place"]["sha256"]) == 64
        assert len(manifest["files"]["places_place"]["schema_hash"]) == 64
        assert (target_dir / "raw_places_place_uccle_churchill.parquet.state").is_file()
        for tk in ("build_id", "git_commit", "lot_id", "batch_id"):
            assert str(manifest[tk]).strip() and str(manifest[tk]).strip().lower() != "unknown"
        rel_man_path = ov_base / "2026-10-21.0" / "release_manifest.json"
        assert rel_man_path.is_file()
        rel_man = json.loads(rel_man_path.read_text(encoding="utf-8"))
        assert rel_man["release"] == "2026-10-21.0" and rel_man["producer_action"] == "fetch_raw"
        assert "uccle_churchill" in rel_man["datasets"]
        for tk in ("build_id", "git_commit", "lot_id", "batch_id"):
            assert str(rel_man[tk]).strip() and str(rel_man[tk]).strip().lower() != "unknown"

        stage_out_dir = get_stage_run_dir(cfg, run_dir, "overture_fetch_raw")
        report_path = stage_out_dir / "reports" / "01_report_overture_fetch_raw.txt"
        assert report_path.is_file() and "base_bathymetry" in report_path.read_text(encoding="utf-8")
        staging_root = ov_base / ".staging" / "2026-10-21.0"
        assert not staging_root.exists() or not list(staging_root.iterdir())
        mock_subprocess.reset_mock()

        # 2) Idempotence: 2nd call with force_refetch=False skips 100% + regenerates missing release_manifest.json
        rel_man_path.unlink()
        proc = OvertureFetchRawLogic(conn=None, config=cfg)
        res_skip = proc.process_fetch_raw(run_dir=run_dir, out_dir=stage_out_dir)
        assert mock_subprocess.call_count == 0
        assert res_skip["status"] == "skipped_idempotent"
        assert res_skip["schemas_skipped"] == 15 and res_skip["schemas_downloaded"] == 0
        assert res_skip["release_manifest_path"] == rel_man_path.as_posix() and rel_man_path.is_file()

        # 2b) Non-destructive merge of sibling dataset in release_manifest.json
        seeded = json.loads(rel_man_path.read_text(encoding="utf-8"))
        seeded["datasets"]["sibling_ds"] = {"schema_version": "overture_v1", "total_rows": 99}
        rel_man_path.write_text(json.dumps(seeded), encoding="utf-8")

        # 3) Lean mode (6 active Stage 00 Overture schemas on SSOT INI) with force_refetch=True
        cfg_lean = StrictConfig(cfg)
        cfg_lean["overture_fetch_raw.lean_mode"] = True
        cfg_lean["overture_fetch_raw.force_refetch"] = True
        res_lean = OvertureFetchRawLogic(conn=None, config=cfg_lean).process_fetch_raw(
            run_dir=run_dir, out_dir=stage_out_dir
        )
        assert mock_subprocess.call_count == 6
        assert res_lean["status"] == "downloaded" and res_lean["schemas_downloaded"] == 6
        merged_rel = json.loads(rel_man_path.read_text(encoding="utf-8"))
        assert "sibling_ds" in merged_rel["datasets"] and "uccle_churchill" in merged_rel["datasets"]
        mock_subprocess.reset_mock()

        # 4) Guaranteed .staging/ cleanup on CalledProcessError without corrupting target_dir
        cfg_fail = StrictConfig(cfg)
        cfg_fail["overture_fetch_raw.candidate_dataset"] = "brussels"
        cfg_fail["overture_fetch_raw.lean_mode"] = True
        mock_subprocess.side_effect = subprocess.CalledProcessError(1, ["overturemaps"])
        with pytest.raises(RuntimeError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
            OvertureFetchRawLogic(conn=None, config=cfg_fail).process_fetch_raw(run_dir=run_dir)
        assert not (ov_base / "2026-10-21.0" / "brussels").exists()
        assert not staging_root.exists() or not list(staging_root.iterdir())

        # 5) Guaranteed .staging/ cleanup on corrupted Parquet bytes
        def _write_corrupt(cmd: list[str], **_kwargs: Any) -> MagicMock:
            out_file = Path(cmd[9])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(b"not_parquet")
            return MagicMock(returncode=0)

        mock_subprocess.side_effect = _write_corrupt
        with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
            OvertureFetchRawLogic(conn=None, config=cfg_fail).process_fetch_raw(run_dir=run_dir)
        assert not (ov_base / "2026-10-21.0" / "brussels").exists()
        assert not staging_root.exists() or not list(staging_root.iterdir())

        # 6) Fail-Fast KeyError on unknown dataset TOI
        cfg_bad_toi = StrictConfig(cfg)
        cfg_bad_toi["overture_fetch_raw.candidate_dataset"] = "unknown_dataset_404"
        with pytest.raises(KeyError, match=r"\[GLOBAL-CFG-2\].*\[REG-DL-03\]"):
            OvertureFetchRawLogic(conn=None, config=cfg_bad_toi).process_fetch_raw(run_dir=run_dir)

        # 7) Fail-Fast ValueError on empty build_id or unknown git_commit
        for bad_trace in (
            {"build_id": "", "git_commit": "abc1234", "lot_id": "lot1.0", "batch_id": "manual"},
            {"build_id": "b649-lot286.1", "git_commit": "unknown", "lot_id": "lot286.1", "batch_id": "manual"},
        ):
            with patch("core.logic_overture_fetch_raw.resolve_run_traceability", return_value=bad_trace):
                with pytest.raises(ValueError, match=r"\[REG-DL-03\].*\[GLOBAL-ARC-27\]"):
                    OvertureFetchRawLogic(conn=None, config=cfg).process_fetch_raw(run_dir=run_dir)
