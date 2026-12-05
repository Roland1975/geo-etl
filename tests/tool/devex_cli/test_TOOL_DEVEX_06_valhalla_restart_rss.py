# tests/tool/devex_cli/test_TOOL_DEVEX_06_valhalla_restart_rss.py

from contextlib import nullcontext
import logging
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import pytest
import yaml

import core.telemetry_docker as td
from core.utils.logging.docker_cgroup_stats import sample_valhalla_cgroup_rss
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.build_transit_baseline import TransitBaselineTool


class TestToolDevex06ValhallaRestartRss(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-06] [GLOBAL-ARC-46] [REG-VAL-10] Hermetic tests for cgroup v2/v1 RSS telemetry on make valhalla-restart."""

    def test_TOOL_DEVEX_06_valhalla_restart_cgroup_rss_telemetry(self, caplog: pytest.LogCaptureFixture) -> None:
        mib = 1048576
        v2_before: Dict[str, Dict[str, Any]] = {
            "valhalla": {
                "memory_stats": {"usage": 6000 * mib, "stats": {"anon": 4800 * mib, "file": 1200 * mib, "inactive_file": 400 * mib}},
                "pids_stats": {"current": 18},
            },
            "valhalla-2": {
                "memory_stats": {"usage": 5750 * mib, "stats": {"anon": 4600 * mib, "file": 1150 * mib, "inactive_file": 350 * mib}},
                "pids_stats": {"current": 16},
            },
        }
        v2_after: Dict[str, Dict[str, Any]] = {
            "valhalla": {
                "memory_stats": {"usage": 1410 * mib, "stats": {"anon": 960 * mib, "file": 450 * mib, "inactive_file": 150 * mib}},
                "pids_stats": {"current": 14},
            },
            "valhalla-2": {
                "memory_stats": {"usage": 1390 * mib, "stats": {"anon": 950 * mib, "file": 440 * mib, "inactive_file": 140 * mib}},
                "pids_stats": {"current": 14},
            },
        }
        v1_payload: Dict[str, Dict[str, Any]] = {
            "valhalla": {"memory_stats": {"usage": 1500 * mib, "stats": {"rss": 900 * mib, "cache": 600 * mib}}, "pids_stats": {"current": 12}},
            "valhalla-2": {"memory_stats": {"usage": 1400 * mib, "stats": {"rss": 850 * mib, "cache": 550 * mib}}, "pids_stats": {"current": 11}},
        }

        # 1) Snapshot mode (cgroup v2 + cgroup v1 fallback)
        snap_v2 = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), stats_fetcher=lambda svc: v2_before[svc])
        assert snap_v2["containers"]["valhalla"] == {
            "ram_mb": 5600.0, "ram_anon_mb": 4800.0, "ram_cache_mb": 1200.0, "pids": 18.0, "available": True,
        }
        assert snap_v2["containers"]["valhalla-2"] == {
            "ram_mb": 5400.0, "ram_anon_mb": 4600.0, "ram_cache_mb": 1150.0, "pids": 16.0, "available": True,
        }
        assert snap_v2["summary"] == "V1_Anon=4800.0MB V1_Cache=1200.0MB | V2_Anon=4600.0MB V2_Cache=1150.0MB"

        snap_v1 = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), stats_fetcher=lambda svc: v1_payload[svc])
        assert snap_v1["containers"]["valhalla"] == {
            "ram_mb": 900.0, "ram_anon_mb": 900.0, "ram_cache_mb": 600.0, "pids": 12.0, "available": True,
        }
        assert snap_v1["summary"] == "V1_Anon=900.0MB V1_Cache=600.0MB | V2_Anon=850.0MB V2_Cache=550.0MB"

        # 2) Differential mode (before -> after C++ cold restart drop + raw mapping support)
        diff_res = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), before=snap_v2, stats_fetcher=lambda svc: v2_after[svc])
        assert diff_res["before"]["valhalla"]["ram_anon_mb"] == 4800.0 and diff_res["after"]["valhalla"]["ram_anon_mb"] == 960.0
        assert diff_res["deltas"]["valhalla"] == {"delta_ram_mb": -4340.0, "delta_anon_mb": -3840.0, "delta_cache_mb": -750.0, "delta_pids": -4}
        assert diff_res["deltas"]["valhalla-2"] == {"delta_ram_mb": -4150.0, "delta_anon_mb": -3650.0, "delta_cache_mb": -710.0, "delta_pids": -2}
        assert diff_res["total_anon_before_mb"] == 9400.0 and diff_res["total_anon_after_mb"] == 1910.0 and diff_res["total_anon_delta_mb"] == -7490.0
        assert diff_res["total_cache_before_mb"] == 2350.0 and diff_res["total_cache_after_mb"] == 890.0 and diff_res["total_cache_delta_mb"] == -1460.0
        assert diff_res["summary"] == (
            "V1_Anon=4800.0->960.0MB (-3840.0MB) V1_Cache=1200.0->450.0MB (-750.0MB) | "
            "V2_Anon=4600.0->950.0MB (-3650.0MB) V2_Cache=1150.0->440.0MB (-710.0MB)"
        )
        diff_raw = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), before=snap_v2["containers"], stats_fetcher=lambda svc: v2_after[svc])
        assert diff_raw["summary"] == diff_res["summary"] and diff_raw["total_anon_delta_mb"] == -7490.0

        # 3) Non-blocking resilience: missing Docker socket & (OSError, ValueError) per container
        with patch.object(td, "_DOCKER_SOCK", self.tmp_path / "missing.sock"):
            snap_missing = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"))
            assert all(snap_missing["containers"][s]["available"] is False and snap_missing["containers"][s]["ram_anon_mb"] == 0.0 for s in ("valhalla", "valhalla-2"))
            assert snap_missing["summary"] == "V1_Anon=n/a V1_Cache=n/a | V2_Anon=n/a V2_Cache=n/a"
            diff_missing = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), before=snap_missing)
            assert diff_missing["summary"] == "V1_Anon=n/a V1_Cache=n/a | V2_Anon=n/a V2_Cache=n/a"
            assert diff_missing["total_anon_before_mb"] == 0.0 and diff_missing["total_anon_after_mb"] == 0.0

        err_seq: List[Any] = [OSError("socket timeout"), ValueError("[GLOBAL-ARC-46] non-200")]
        snap_err = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), stats_fetcher=lambda _s: (_ for _ in ()).throw(err_seq.pop(0)))
        assert all(snap_err["containers"][s]["available"] is False and snap_err["containers"][s]["ram_mb"] == 0.0 for s in ("valhalla", "valhalla-2"))
        assert snap_err["summary"] == "V1_Anon=n/a V1_Cache=n/a | V2_Anon=n/a V2_Cache=n/a"

        # 4) Orchestration TransitBaselineTool.restart_valhalla_services() chronological order, logs, skip & execute()
        fake_sock = self.tmp_path / "docker.sock"
        fake_sock.write_text("", encoding="utf-8")
        restart_cfg = dict(self.config, **{
            "infra_swap_and_healthcheck.compose_file": "docker-compose.yml",
            "infra_swap_and_healthcheck.valhalla_services": ["valhalla", "valhalla-2"],
            "infra_swap_and_healthcheck.health_wait_max_sec": 30,
            "infra_swap_and_healthcheck.health_retry_interval_sec": 2,
            "infra_swap_and_healthcheck.skip_docker_recreate": False,
        })
        fake_ep = {"http://valhalla:8002": {"istransit": True, "multimodal_time_s": 120}}
        trace: List[str] = []
        fetch_queue: List[Dict[str, Any]] = [
            v2_before["valhalla"], v2_before["valhalla-2"],
            v2_after["valhalla"], v2_after["valhalla-2"],
        ]

        with patch("tools.build_transit_baseline.infra_swap_lock", return_value=nullcontext()), \
                patch.object(td, "_DOCKER_SOCK", fake_sock), \
                patch.object(td, "_fetch_raw_container_stats", side_effect=lambda svc: (trace.__iadd__([f"sample:{svc}"]), fetch_queue.pop(0))[1]), \
                patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.run_docker_compose_recreate", side_effect=lambda *_a, **_k: trace.append("recreate")) as mock_rec, \
                patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", side_effect=lambda *_a, **_k: (trace.__iadd__(["healthcheck"]), fake_ep)[1]) as mock_poll:
            with caplog.at_level(logging.INFO, logger="tools.build_transit_baseline"):
                res_nom = TransitBaselineTool.restart_valhalla_services(restart_cfg)
            assert trace == ["sample:valhalla", "sample:valhalla-2", "recreate", "healthcheck", "sample:valhalla", "sample:valhalla-2"]
            assert res_nom["services"] == ["valhalla", "valhalla-2"] and res_nom["compose_file"] == "docker-compose.yml"
            assert res_nom["docker_recreated"] is True and res_nom["endpoints"] == fake_ep
            assert res_nom["cgroup_rss"]["summary"] == diff_res["summary"]
            assert res_nom["cgroup_rss"]["deltas"] == diff_res["deltas"]
            log_txt = "\n".join(r.getMessage() for r in caplog.records)
            for tok in ("[TOOL-DEVEX-06]", "[GLOBAL-ARC-46]", "V1_Anon", "V1_Cache", "V2_Anon", "V2_Cache", "-3840.0MB", "-750.0MB", "-3650.0MB", "-710.0MB"):
                assert tok in log_txt, f"Missing RSS telemetry log token: {tok}"

            fetch_queue.extend([v2_after["valhalla"], v2_after["valhalla-2"], v2_after["valhalla"], v2_after["valhalla-2"]])
            res_skip = TransitBaselineTool.restart_valhalla_services(restart_cfg, skip_docker_recreate=True)
            assert res_skip["docker_recreated"] is False and mock_rec.call_count == 1 and mock_poll.call_count == 2
            assert res_skip["cgroup_rss"]["total_anon_delta_mb"] == 0.0 and res_skip["cgroup_rss"]["total_cache_delta_mb"] == 0.0

            fetch_queue.extend([v2_before["valhalla"], v2_before["valhalla-2"], v2_after["valhalla"], v2_after["valhalla-2"]])
            TransitBaselineTool(config=restart_cfg).execute(valhalla_restart=True)
            assert mock_rec.call_count == 2 and mock_poll.call_count == 3

        # 5) SSOT guardrails (TOOL_DEVEX_06.yaml <= 45L & meta_prompt.yaml)
        spec_path = Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_06.yaml")
        spec_lines = spec_path.read_text(encoding="utf-8").splitlines()
        assert len(spec_lines) <= 45
        spec_entry = yaml.safe_load("\n".join(spec_lines))["specifications"][0]
        assert "sample_valhalla_cgroup_rss" in spec_entry["description"]
        assert "tools/build_transit_baseline.py" in spec_entry["implementation"]
        assert "test_TOOL_DEVEX_06_valhalla_restart_rss.py" in spec_entry["test_binding"]
        meta_txt = Path("meta_prompt.yaml").read_text(encoding="utf-8")
        assert "valhalla-restart" in meta_txt and "sample_valhalla_cgroup_rss" in meta_txt
