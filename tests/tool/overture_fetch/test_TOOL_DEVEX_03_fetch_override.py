# tests/tool/overture_fetch/test_TOOL_DEVEX_03_fetch_override.py

import json
from pathlib import Path
import subprocess
from typing import Any
from unittest.mock import MagicMock, patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from config.settings import OVERTURE_SCHEMAS, StrictConfig
from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.fetch_overture import FetchOvertureTool, fetch_overture


class TestToolDevex03FetchOverride(BaseGeoETLTest):
    """[TOOL-DEVEX-03] Validates OOP FetchOvertureTool, Data Lake/Lean modes, overrides, and typed Fail-Fast."""

    @patch("core.utils.time_capsule.capsule_traceability.resolve_git_commit_sha", return_value="abc1234")
    @patch("core.mixins.overture_fetch_raw.mixin_overture_downloader.subprocess.run")
    @patch("tools.fetch_overture.load_config")
    def test_TOOL_DEVEX_03_fetch_overture_override(
        self, mock_load_config: MagicMock, mock_subprocess: MagicMock, _mock_git_sha: MagicMock
    ) -> None:
        assert issubclass(FetchOvertureTool, BaseCLITool)
        tool_src = Path("tools/fetch_overture.py").read_text(encoding="utf-8")
        assert "sys.exit" not in tool_src

        ov_base = self.tmp_path / "overture"
        config = StrictConfig()
        config["global.overture_base_dir"] = ov_base.as_posix()
        config["global.metric_crs"] = "EPSG:3035"
        config["global.halo_buffer_km"] = 0.0
        config["global.active_toi"] = "uccle_churchill"
        config["global.toi_uccle_churchill"] = [4.34, 50.80, 4.37, 50.81]
        config["global.toi_colfontaine_commune"] = [3.81, 50.38, 3.88, 50.42]
        config["global.overture_release"] = "2026-10-21.0"
        config["global.places_place"] = True
        config["global.overture_source_dataset"] = "uccle_churchill"
        config["overture_fetch_raw.candidate_release"] = "2026-10-21.0"
        config["overture_fetch_raw.candidate_dataset"] = "uccle_churchill"
        config["overture_fetch_raw.lean_mode"] = False
        config["overture_fetch_raw.force_refetch"] = False
        config["overture_fetch_raw.connect_timeout_sec"] = 30
        config["overture_fetch_raw.request_timeout_sec"] = 300
        config["overture_fetch_raw.use_stac"] = True
        config["overture_fetch_raw.export_ascii_reports"] = False
        mock_load_config.return_value = config

        def _fake_download(cmd: list[str], **_kwargs: Any) -> MagicMock:
            out_file = Path(cmd[9])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({"id": ["e1"]}), out_file, compression="SNAPPY")
            return MagicMock(returncode=0)

        mock_subprocess.side_effect = _fake_download

        expected_all_count = len([s for s in OVERTURE_SCHEMAS if not s.startswith("transit_")])
        res_all = fetch_overture(dataset_override=None)
        assert mock_subprocess.call_count == expected_all_count
        assert res_all["status"] == "downloaded" and res_all["schemas_downloaded"] == expected_all_count
        rel_man_10 = ov_base / "2026-10-21.0" / "release_manifest.json"
        assert rel_man_10.is_file()
        rm10 = json.loads(rel_man_10.read_text(encoding="utf-8"))
        assert rm10["producer_action"] == "fetch_raw" and "uccle_churchill" in rm10["datasets"]
        assert rm10["build_id"] and rm10["build_id"].lower() != "unknown"
        assert rm10["git_commit"] and rm10["git_commit"].lower() != "unknown"
        mock_subprocess.reset_mock()

        # Idempotent skip when already fetched, then force_refetch=True re-runs lean schema
        res_skip = fetch_overture(dataset_override=None, fetch_all=False)
        assert mock_subprocess.call_count == 0 and res_skip["status"] == "skipped_idempotent"

        fetch_overture(dataset_override=None, fetch_all=False, force_refetch=True)
        assert mock_subprocess.call_count == 1
        args1 = mock_subprocess.call_args[0][0]
        assert "4.34,50.8,4.37,50.81" in args1
        assert "uccle_churchill" in args1[9] and ".staging" in args1[9]
        mock_subprocess.reset_mock()

        # Dataset & release overrides
        res_ov = fetch_overture(
            dataset_override="colfontaine_commune",
            fetch_all=False,
            release_override="2026-11-18.0",
        )
        assert mock_subprocess.call_count == 1 and res_ov["candidate_release"] == "2026-11-18.0"
        args2 = mock_subprocess.call_args[0][0]
        assert "3.81,50.38,3.88,50.42" in args2 and "colfontaine_commune" in args2[9]
        assert "--release" in args2 and "2026-11-18.0" in args2
        rel_man_11 = ov_base / "2026-11-18.0" / "release_manifest.json"
        assert rel_man_11.is_file()
        rm11 = json.loads(rel_man_11.read_text(encoding="utf-8"))
        assert rm11["release"] == "2026-11-18.0" and "colfontaine_commune" in rm11["datasets"]
        mock_subprocess.reset_mock()
        res_merge = fetch_overture(dataset_override="colfontaine_commune", fetch_all=False, release_override="2026-10-21.0")
        assert res_merge["status"] == "downloaded"
        rm10_merged = json.loads(rel_man_10.read_text(encoding="utf-8"))
        assert {"uccle_churchill", "colfontaine_commune"}.issubset(set(rm10_merged["datasets"].keys()))
        mock_subprocess.reset_mock()

        # Blank dataset override falls back to config, and release_override="active" resolves via active manifest
        with patch("tools.fetch_overture.resolve_active_overture_release", return_value="2026-12-01.0") as mock_res:
            res_act = fetch_overture(dataset_override="   ", fetch_all=False, release_override="active")
            assert mock_res.call_count == 1
            assert res_act["candidate_release"] == "2026-12-01.0"
            assert res_act["candidate_dataset"] == "uccle_churchill"
        mock_subprocess.reset_mock()

        # Typed Fail-Fast exceptions (no SystemExit)
        with pytest.raises(KeyError, match=r"\[GLOBAL-CFG-2\]"):
            fetch_overture(dataset_override="unknown_toi", fetch_all=False)

        mock_subprocess.side_effect = subprocess.CalledProcessError(1, ["overturemaps"])
        with pytest.raises(RuntimeError, match=r"\[REG-DL-03\]"):
            fetch_overture(dataset_override="uccle_churchill", fetch_all=False, force_refetch=True)
