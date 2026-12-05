# tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py

from pathlib import Path
import tempfile
from typing import Any, List
from unittest.mock import MagicMock, patch
import zipfile
import pytest
import yaml

from core.engine import get_duckdb_connection
from core.mixins.infra_build_routing_pillars import InfraProbesAndManifestMixin
from core.utils.utils_execution import call_valhalla_matrix_batch, get_thread_valhalla_session
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from tools.build_transit_baseline import TransitBaselineTool


class TestGlobalArc42AsymmetricWorkerRam(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-42] & [GLOBAL-ARC-23] Validates asymmetric RAM/thread PRAGMAs, spill cleanup, and HTTP session closure."""

    def test_GLOBAL_ARC_42_asymmetric_worker_ram_and_threads(self) -> None:
        self.config["engine.mode"] = "disk"
        self.config["engine.temp_dir"] = (self.tmp_path / "spill").as_posix()
        self.config["global.cpu_max_workers"] = 28
        self.config["engine.max_memory_per_thread"] = "12GB"
        self.config["engine.max_memory_global"] = "64GB"

        conn_worker = get_duckdb_connection(self.config, context_id="polyfill_worker_0")
        worker_spill_dir = self.tmp_path / "spill" / "polyfill_worker_0"
        assert worker_spill_dir.exists()

        threads_w = conn_worker.execute("SELECT current_setting('threads')").fetchone()
        mem_w = conn_worker.execute("SELECT current_setting('memory_limit')").fetchone()
        assert threads_w is not None and int(threads_w[0]) == 1
        assert mem_w is not None and any(tok in str(mem_w[0]) for tok in ("2.1 GiB", "2.2 GiB", "2340"))

        conn_worker.close()
        assert not worker_spill_dir.exists()
        va_cfg = dict(self.config, **{"global.cpu_max_workers": 30, "engine.max_memory_per_thread": "3GB", "engine.max_memory_global": "72GB"})
        with get_duckdb_connection(va_cfg, context_id="very_agg_worker_0") as conn_va:
            mem_va = conn_va.execute("SELECT current_setting('memory_limit')").fetchone()
            assert mem_va is not None and any(tok in str(mem_va[0]) for tok in ("2.2 GiB", "2.3 GiB", "2457"))

        conn_master = get_duckdb_connection(self.config, context_id="exec_polyfill_master")
        threads_m = conn_master.execute("SELECT current_setting('threads')").fetchone()
        max_tmp_m = conn_master.execute("SELECT current_setting('max_temp_directory_size')").fetchone()
        assert self.config["engine.max_temp_directory_size"] == "100GB"
        assert threads_m is not None and int(threads_m[0]) == 28
        assert max_tmp_m is not None and any(tok in str(max_tmp_m[0]) for tok in ("93.1 GiB", "100"))
        conn_master.close()

        bad_tmp_cfg = dict(self.config, **{"engine.max_temp_directory_size": "invalid_cap"})
        with pytest.raises(ValueError, match="GLOBAL-ARC-23"):
            get_duckdb_connection(bad_tmp_cfg, context_id="bad_tmp_cap")
        missing_tmp_cfg = {k: v for k, v in self.config.items() if k != "engine.max_temp_directory_size"}
        with pytest.raises(KeyError, match="GLOBAL-ARC-25"):
            get_duckdb_connection(missing_tmp_cfg, context_id="missing_tmp_cap")

        # [GLOBAL-ARC-23] Verify gtfs_qcheck_ TemporaryDirectory is routed to NVMe config["engine.temp_dir"]
        nvme_dir = self.tmp_path / "nvme_gtfs_spill"
        gtfs_root = self.tmp_path / "gtfs_root"
        op_rel_dir = gtfs_root / "2026-11-26"
        op_rel_dir.mkdir(parents=True, exist_ok=True)
        gtfs_zip = op_rel_dir / "stib.zip"
        with zipfile.ZipFile(gtfs_zip, "w") as zf:
            zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nS1,A,50.84,4.35\nS2,B,50.85,4.36\n")
            zf.writestr("routes.txt", "route_id,route_short_name,route_type\nR1,1,1\n")
            zf.writestr("trips.txt", "route_id,service_id,trip_id\nR1,SVC1,T1\n")
            zf.writestr("stop_times.txt", "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,08:00:00,08:00:00,S1,1\nT1,08:05:00,08:05:00,S2,2\n")
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nSVC1,1,1,1,1,1,1,1,20260101,20261231\n")
        gtfs_cfg = dict(self.config, **{"engine.temp_dir": nvme_dir.as_posix(), "global.gtfs_root_dir": gtfs_root.as_posix(), "global.active_infra_drop": "NONE"})
        op_row = {
            "operator_name": "STIB", "country_iso2": "BE", "folder_name": "stib", "id_prefix": "stib_",
            "default_stop_label": "Stop", "default_route_label": "Line", "rail_fallback_mode": "NONE",
            "rail_fallback_exclude_subclasses_pipe": "", "operator_release_tag": "2026-11-26",
            "fallback_release_tag": "NONE", "valid_from": "2026-01-01", "valid_to": "2026-12-31", "prune_polygon_scope": "INHERIT",
        }
        profile = {"prune_polygon_scope": "BE", "polygon_wkt": "POLYGON((4.0 50.5, 4.8 50.5, 4.8 51.1, 4.0 51.1, 4.0 50.5))", "transit_reference_date": "2026-11-26", "gtfs_min_stops_per_trip": 2, "stop_times_window": "ALL_DAY"}
        seen_tmp_dirs: List[Any] = []
        orig_tmpdir = tempfile.TemporaryDirectory

        def _spy_tmpdir(*args: Any, **kwargs: Any) -> Any:
            seen_tmp_dirs.append(kwargs.get("dir"))
            return orig_tmpdir(*args, **kwargs)

        with patch("tools.mixins.build_transit_baseline.mixin_gtfs_catalog.tempfile.TemporaryDirectory", side_effect=_spy_tmpdir):
            resolved = TransitBaselineTool.resolve_operator_gtfs_source(op_row, profile, gtfs_cfg, conn=self.db)
        assert resolved["valid_trips_probe"] == 1 and seen_tmp_dirs == [nvme_dir.as_posix()]

        # [GLOBAL-ARC-42] [REG-VAL-10] Verify Dual-Valhalla memory calibration in docker-compose.yml
        compose_doc = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
        for svc_name in ("valhalla", "valhalla-2"):
            svc = compose_doc["services"][svc_name]
            assert "mem_limit" in svc and "16g" in str(svc["mem_limit"])
            ep_str = " ".join(svc["entrypoint"])
            assert "jq" in ep_str and "/tmp/valhalla_runtime.json" in ep_str and "clear_reserved_memory" in ep_str
            assert "VALHALLA_CONCURRENCY:-12" in ep_str
            assert any("VALHALLA_CONCURRENCY" in str(e) and "12" in str(e) for e in svc["environment"])
            assert any("MALLOC_ARENA_MAX" in str(e) and "4" in str(e) for e in svc["environment"])
            assert "VALHALLA_MAX_CACHE_SIZE:-2147483648" in ep_str
            assert any("VALHALLA_MAX_CACHE_SIZE" in str(e) and "2147483648" in str(e) for e in svc["environment"])
            assert any(str(v).endswith(":/custom_files:ro") for v in svc["volumes"])

        s1 = get_thread_valhalla_session(pool_size=4)
        assert getattr(s1, "_closed", False) is False
        get_thread_valhalla_session(close_all=True)
        assert getattr(s1, "_closed", False) is True
        s2 = get_thread_valhalla_session(pool_size=4)
        assert s2 is not s1 and getattr(s2, "_closed", False) is False
        get_thread_valhalla_session(close_all=True)

        sub_cfg = dict(self.config)
        sub_cfg["engine.max_memory_global"] = "4GB"
        sub_cfg["engine.max_memory_per_thread"] = "2GB"
        sub_cfg["global.cpu_max_workers"] = 8
        with get_duckdb_connection(sub_cfg, context_id="sub1gb_worker_0") as conn_sub:
            mem_sub = conn_sub.execute("SELECT current_setting('memory_limit')").fetchone()
            assert mem_sub is not None and "MiB" in str(mem_sub[0])
            assert float(str(mem_sub[0]).split()[0]) <= 512.1

        bad_json_resp = MagicMock(status_code=200)
        bad_json_resp.json.side_effect = ValueError("corrupted json")
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {"sources_to_targets": [[{"to_index": 0, "time": 42, "distance": 0.5}]]}
        seen_calls = []

        def _fake_mat_post(url: str, json: object = None, timeout: object = None) -> MagicMock:
            seen_calls.append((url, timeout))
            return bad_json_resp if len(seen_calls) == 1 else ok_resp

        with patch("requests.Session.post", side_effect=_fake_mat_post):
            rows = call_valhalla_matrix_batch(
                [" http://v1:8002/ ", "http://v2:8002/"], "pedestrian",
                [(1001, 4.35, 50.81)], [(1002, 4.36, 50.82)], 12, 10, 10,
            )
        get_thread_valhalla_session(close_all=True)
        assert rows == [(1001, 1002, "pedestrian", 42, 500)]
        assert seen_calls == [
            ("http://v1:8002/sources_to_targets", (5, 12)),
            ("http://v2:8002/sources_to_targets", (5, 12)),
        ]

        bad_probe_resp = MagicMock(status_code=200)
        bad_probe_resp.json.side_effect = ValueError("bad probe json")
        with patch("requests.Session.post", return_value=bad_probe_resp), \
                patch("core.mixins.infra_build_routing_pillars.mixin_infra_probes_and_manifest.logger.warning") as mock_warn:
            probe_res = InfraProbesAndManifestMixin._probe_single_route_http(
                [" http://v1:8002/ ", "http://v2:8002/"], "2026-05-12T08:00",
                (9001, 4.35, 50.81), (9002, 4.36, 50.84), True, True, 10, 8.0, 500, 0,
            )
        get_thread_valhalla_session(close_all=True)
        assert probe_res == (9001, 9002, 0, 0, 0)
        assert any("exhausted all 2 instance(s)" in str(c.args[0]) for c in mock_warn.call_args_list)