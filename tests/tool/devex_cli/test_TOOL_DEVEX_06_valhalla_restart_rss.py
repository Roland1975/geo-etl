# tests/tool/devex_cli/test_TOOL_DEVEX_06_valhalla_restart_rss.py

from contextlib import nullcontext
import json
import logging
import os
from pathlib import Path
import subprocess
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest
import yaml

from core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap import InfraAtomicSwapMixin
import core.telemetry_docker as td
from core.utils.dag.infra_preflight_guard import verify_infra_preflight
from core.utils.logging.docker_cgroup_stats import sample_valhalla_cgroup_rss
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.build_transit_baseline import TransitBaselineTool
from tools.make_help import MakeHelpTool


class TestToolDevex06ValhallaRestartRss(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-06] [GLOBAL-ARC-46] [REG-VAL-10] Hermetic tests for cgroup v2/v1 RSS telemetry, valhalla-stop/start & stopped-Valhalla compat."""

    def test_TOOL_DEVEX_06_valhalla_restart_cgroup_rss_telemetry(self, caplog: pytest.LogCaptureFixture) -> None:
        mib = 1048576
        v2_before: Dict[str, Dict[str, Any]] = {"valhalla": {"memory_stats": {"usage": 6000 * mib, "stats": {"anon": 4800 * mib, "file": 1200 * mib, "inactive_file": 400 * mib}}, "pids_stats": {"current": 18}}, "valhalla-2": {"memory_stats": {"usage": 5750 * mib, "stats": {"anon": 4600 * mib, "file": 1150 * mib, "inactive_file": 350 * mib}}, "pids_stats": {"current": 16}}}
        v2_after: Dict[str, Dict[str, Any]] = {"valhalla": {"memory_stats": {"usage": 1410 * mib, "stats": {"anon": 960 * mib, "file": 450 * mib, "inactive_file": 150 * mib}}, "pids_stats": {"current": 14}}, "valhalla-2": {"memory_stats": {"usage": 1390 * mib, "stats": {"anon": 950 * mib, "file": 440 * mib, "inactive_file": 140 * mib}}, "pids_stats": {"current": 14}}}
        v2_stopped: Dict[str, Dict[str, Any]] = {"valhalla": {"memory_stats": {}, "pids_stats": {}}, "valhalla-2": {"memory_stats": {}, "pids_stats": {}}}
        v1_payload: Dict[str, Dict[str, Any]] = {"valhalla": {"memory_stats": {"usage": 1500 * mib, "stats": {"rss": 900 * mib, "cache": 600 * mib}}, "pids_stats": {"current": 12}}, "valhalla-2": {"memory_stats": {"usage": 1400 * mib, "stats": {"rss": 850 * mib, "cache": 550 * mib}}, "pids_stats": {"current": 11}}}

        # 1) Snapshot mode (cgroup v2 + cgroup v1 fallback)
        snap_v2 = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), stats_fetcher=lambda svc: v2_before[svc])
        assert snap_v2["containers"]["valhalla"] == {"ram_mb": 5600.0, "ram_anon_mb": 4800.0, "ram_cache_mb": 1200.0, "pids": 18.0, "available": True}
        assert snap_v2["containers"]["valhalla-2"] == {"ram_mb": 5400.0, "ram_anon_mb": 4600.0, "ram_cache_mb": 1150.0, "pids": 16.0, "available": True}
        assert snap_v2["summary"] == "V1_Anon=4800.0MB V1_Cache=1200.0MB | V2_Anon=4600.0MB V2_Cache=1150.0MB"
        snap_v1 = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), stats_fetcher=lambda svc: v1_payload[svc])
        assert snap_v1["containers"]["valhalla"] == {"ram_mb": 900.0, "ram_anon_mb": 900.0, "ram_cache_mb": 600.0, "pids": 12.0, "available": True}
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

        # 4) DoOD InfraAtomicSwapMixin.run_docker_compose_recreate (recreate / start / stop / invalid / rc=1)
        ok_proc = MagicMock(returncode=0, stdout="ok", stderr="")
        fail_proc = MagicMock(returncode=1, stdout="", stderr="compose boom")
        with patch.dict(os.environ, {"HOST_PWD": "/host/geo-etl"}):
            with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.subprocess.run", return_value=ok_proc) as m_sub:
                InfraAtomicSwapMixin.run_docker_compose_recreate("docker-compose.yml", ["valhalla", "valhalla-2"], action="recreate")
                cmd_rec = m_sub.call_args.args[0]
                assert cmd_rec[:4] == ["docker", "compose", "--project-directory", "/host/geo-etl"]
                assert ["--no-deps", "--force-recreate", "valhalla", "valhalla-2"] == cmd_rec[-4:]
                InfraAtomicSwapMixin.run_docker_compose_recreate("docker-compose.yml", ["valhalla", "valhalla-2"], action="start")
                cmd_st = m_sub.call_args.args[0]
                assert "up" in cmd_st and "--no-deps" in cmd_st and "--force-recreate" not in cmd_st and cmd_st[-2:] == ["valhalla", "valhalla-2"]
                InfraAtomicSwapMixin.run_docker_compose_recreate("docker-compose.yml", ["valhalla", "valhalla-2"], action="stop")
                cmd_sp = m_sub.call_args.args[0]
                assert "stop" in cmd_sp and "up" not in cmd_sp and cmd_sp[-2:] == ["valhalla", "valhalla-2"]
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*\[GLOBAL-ARC-27\]"):
                InfraAtomicSwapMixin.run_docker_compose_recreate("docker-compose.yml", ["valhalla"], action="invalid")
            with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.subprocess.run", return_value=fail_proc):
                with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-52\].*\[GLOBAL-ARC-27\]"):
                    InfraAtomicSwapMixin.run_docker_compose_recreate("docker-compose.yml", ["valhalla"], action="stop")

        # 5) Orchestration TransitBaselineTool.restart_valhalla_services (recreate / stop / start / skip / execute)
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
        fetch_queue: List[Dict[str, Any]] = [v2_before["valhalla"], v2_before["valhalla-2"], v2_after["valhalla"], v2_after["valhalla-2"]]
        with patch("tools.build_transit_baseline.infra_swap_lock", return_value=nullcontext()), \
                patch.object(td, "_DOCKER_SOCK", fake_sock), \
                patch.object(td, "_fetch_raw_container_stats", side_effect=lambda svc: (trace.__iadd__([f"sample:{svc}"]), fetch_queue.pop(0))[1]), \
                patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.run_docker_compose_recreate", side_effect=lambda _cf, _sv, action="recreate": trace.append(f"compose:{action}")) as mock_rec, \
                patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", side_effect=lambda *_a, **_k: (trace.__iadd__(["healthcheck"]), fake_ep)[1]) as mock_poll:
            with caplog.at_level(logging.INFO, logger="tools.build_transit_baseline"):
                res_nom = TransitBaselineTool.restart_valhalla_services(restart_cfg)
            assert trace == ["sample:valhalla", "sample:valhalla-2", "compose:recreate", "healthcheck", "sample:valhalla", "sample:valhalla-2"]
            assert res_nom["action"] == "recreate" and res_nom["services"] == ["valhalla", "valhalla-2"] and res_nom["compose_file"] == "docker-compose.yml"
            assert res_nom["docker_recreated"] is True and res_nom["endpoints"] == fake_ep and res_nom["cgroup_rss"]["summary"] == diff_res["summary"]
            log_txt = "\n".join(r.getMessage() for r in caplog.records)
            for tok in ("[TOOL-DEVEX-06]", "[GLOBAL-ARC-46]", "V1_Anon", "V1_Cache", "V2_Anon", "V2_Cache", "-3840.0MB", "-750.0MB", "-3650.0MB", "-710.0MB"):
                assert tok in log_txt, f"Missing RSS telemetry log token: {tok}"

            fetch_queue.extend([v2_after["valhalla"], v2_after["valhalla-2"], v2_after["valhalla"], v2_after["valhalla-2"]])
            res_skip = TransitBaselineTool.restart_valhalla_services(restart_cfg, skip_docker_recreate=True)
            assert res_skip["docker_recreated"] is False and mock_rec.call_count == 1 and mock_poll.call_count == 2
            assert res_skip["cgroup_rss"]["total_anon_delta_mb"] == 0.0 and res_skip["cgroup_rss"]["total_cache_delta_mb"] == 0.0

            trace.clear()
            fetch_queue.extend([v2_before["valhalla"], v2_before["valhalla-2"], v2_stopped["valhalla"], v2_stopped["valhalla-2"]])
            res_stop = TransitBaselineTool.restart_valhalla_services(restart_cfg, action="stop")
            assert trace == ["sample:valhalla", "sample:valhalla-2", "compose:stop", "sample:valhalla", "sample:valhalla-2"]
            assert res_stop["action"] == "stop" and res_stop["endpoints"] == {} and mock_poll.call_count == 2
            assert "V1_Anon=4800.0->0.0MB (-4800.0MB)" in res_stop["cgroup_rss"]["summary"]
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*\[GLOBAL-ARC-27\]"):
                TransitBaselineTool.restart_valhalla_services(restart_cfg, skip_docker_recreate=True, action="invalid")

            trace.clear()
            fetch_queue.extend([v2_stopped["valhalla"], v2_stopped["valhalla-2"], v2_after["valhalla"], v2_after["valhalla-2"]])
            res_start = TransitBaselineTool.restart_valhalla_services(restart_cfg, action="start")
            assert trace == ["sample:valhalla", "sample:valhalla-2", "compose:start", "healthcheck", "sample:valhalla", "sample:valhalla-2"]
            assert res_start["action"] == "start" and res_start["endpoints"] == fake_ep and mock_poll.call_count == 3
            assert "V1_Anon=0.0->960.0MB (+960.0MB)" in res_start["cgroup_rss"]["summary"]

            tool = TransitBaselineTool(config=restart_cfg)
            fetch_queue.extend([v2_before["valhalla"], v2_before["valhalla-2"], v2_after["valhalla"], v2_after["valhalla-2"]] * 3)
            tool.execute(valhalla_restart=True)
            assert mock_poll.call_count == 4
            tool.execute(valhalla_stop=True)
            assert mock_poll.call_count == 4
            tool.execute(valhalla_start=True)
            assert mock_poll.call_count == 5

        # 6) Makefile surface, MakeHelpTool & V3 CLI synchronization (01_dag_overture.mk, 02_dag_infra.mk, docker-compose.yml)
        mk_stop = subprocess.run(["make", "-n", "valhalla-stop"], capture_output=True, text=True, check=True).stdout
        mk_start = subprocess.run(["make", "-n", "valhalla-start"], capture_output=True, text=True, check=True).stdout
        mk_off1 = subprocess.run(["make", "-n", "infra-check", "offline=1"], capture_output=True, text=True, check=True).stdout
        mk_off0 = subprocess.run(["make", "-n", "infra-check", "offline=0"], capture_output=True, text=True, check=True).stdout
        assert "--valhalla-stop" in mk_stop and "--valhalla-start" in mk_start and "--infra-check --offline" in mk_off1 and "--offline" not in mk_off0
        mh = MakeHelpTool(root_dir=Path("."))
        assert mh.validate_makefile_docs() == [] and "valhalla-stop" in mh.render_help() and "valhalla-start" in mh.render_help()
        ov_mk, inf_mk, dc_txt = Path("makefiles/01_dag_overture.mk").read_text(encoding="utf-8"), Path("makefiles/02_dag_infra.mk").read_text(encoding="utf-8"), Path("docker-compose.yml").read_text(encoding="utf-8")
        assert 'stages="0-60"' in ov_mk and "overture_v3" in ov_mk and not any("sync_ini=1" in ln for ln in ov_mk.splitlines() if ln.lstrip().startswith("#"))
        assert 'stages="0-55"' in inf_mk and "offline=1" in inf_mk and "infra_v2" not in inf_mk
        assert "infra_v3" in dc_txt and "infra_v2" not in dc_txt

        # 7) Stopped Dual-Valhalla compatibility (preflight v3, silent infra-status v3, telemetry_docker)
        pf_cfg = dict(self.config, **{"global.transit_stop": False, "global.transit_route": False, "build_wide_feature_table_res12.use_isochrones_res9_mask": True})
        fake_manifest = {"active_artifacts": {"transit_baseline": str(self.tmp_path)}}
        fake_ci = {"tiles_hash": "th0", "gtfs_bundle_hash": "bh0", "profile_id": "p0", "cache_dir": self.tmp_path, "profile_cache_dir": self.tmp_path}
        fake_v3 = {"v3_pillars_verified": True, "osm_graph_hash": "og0", "overture_origins_hash": "oo0", "overture_targets_hash": "ot0", "routing_cfg_hash": "rc0"}
        with patch("core.utils.dag.infra_preflight_guard._load_and_verify_infra_manifest", return_value=(fake_manifest, fake_ci)), \
                patch("core.utils.dag.infra_preflight_guard.verify_toi_infra_coverage"), \
                patch("core.utils.dag.infra_preflight_guard.verify_infra_v3_pillars_preflight", return_value=fake_v3), \
                patch.object(TransitBaselineTool, "check_valhalla_multimodal_health") as mock_hc:
            pf_res = verify_infra_preflight(pf_cfg, ["enrich_gtfs_layer_res12", "build_wide_feature_table_res12"])
            assert pf_res["v3_pillars_verified"] is True and pf_res["valhalla_http_checked"] is False and mock_hc.call_count == 0

        st_pbf, st_gtfs, st_man = self.tmp_path / "dummy.osm.pbf", self.tmp_path / "gtfs_st", self.tmp_path / "infra_manifest_v3.json"
        st_pbf.write_bytes(b"PBF"); st_gtfs.mkdir(parents=True, exist_ok=True)
        st_man.write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": "th0", "gtfs_bundle_hash": "bh0", "active_gtfs_profile": "p0", "cache_layout": "h3_res6_v3", "v3_tables_complete": {"shared_isochrones": {"complete": 2, "total": 2, "is_complete_n_of_n": True}}}), encoding="utf-8")
        st_cfg = dict(self.config, **{"global.infra_manifest_path": st_man.as_posix(), "global.valhalla_tiles_base_dir": self.tmp_path.as_posix(), "global.transit_baseline_dir": self.tmp_path.as_posix(), "global.valhalla_osm_pbf_path": st_pbf.as_posix(), "global.gtfs_root_dir": st_gtfs.as_posix(), "global.infra_prepared_dir": (self.tmp_path / "no_prep").as_posix()})
        caplog.clear()
        with caplog.at_level(logging.ERROR), patch("tools.mixins.build_transit_baseline.mixin_infra_lifecycle.resolve_valhalla_cache_paths", return_value=fake_ci), \
                patch("tools.mixins.build_transit_baseline.mixin_infra_lifecycle.resolve_valhalla_v3_cache_paths", return_value={"osm_graph_hash": "og0"}), \
                patch("requests.Session.post", side_effect=OSError("refused")):
            st_res = TransitBaselineTool.render_infra_status(st_cfg)
        assert st_res["live_osm_graph_hash"] == "og0" and st_res["v3_tables_complete"] == "OK (shared_isochrones=2/2)"
        assert st_res["health_status"].startswith("UNHEALTHY (") and not [r for r in caplog.records if r.levelno >= logging.ERROR]

        snap_zero = {c: dict(td._DEFAULT_STAT) for c in td._CONTAINERS}
        with patch.object(td, "_DOCKER_SOCK", fake_sock), patch.object(td, "_SHM_CACHE_PATH", self.tmp_path / "shm.json"), \
                patch.object(td, "_MEM_SNAPSHOT", snap_zero), patch.object(td, "_DAEMON_STARTED", True), patch.object(td, "_DAEMON_PID", os.getpid()), \
                patch.object(td, "_fetch_raw_container_stats", side_effect=ValueError("[GLOBAL-ARC-46] Docker API non-200")):
            assert td._sample_single_container("valhalla") is None
            td._refresh_all_containers_once()
            v1_st = td.get_docker_stats("valhalla")
            assert v1_st["ram_mb"] == 0.0 and v1_st["cpu_percent"] == 0.0

        # 8) SSOT guardrails (TOOL_DEVEX_06, REG_VAL_06, REG_VAL_10, REG_VAL_11 <= 45L & meta_prompt.yaml)
        for sp_rel in ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_06.yaml", "docs/ssot/yaml/specs/reg/REG_VAL_10.yaml"):
            sp_lines = Path(sp_rel).read_text(encoding="utf-8").splitlines()
            assert len(sp_lines) <= 45 and "valhalla-stop" in yaml.safe_load("\n".join(sp_lines))["specifications"][0]["description"]
        for sp_rel in ("docs/ssot/yaml/specs/reg/REG_VAL_06.yaml", "docs/ssot/yaml/specs/reg/REG_VAL_11.yaml", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_06.yaml"):
            sp_lines = Path(sp_rel).read_text(encoding="utf-8").splitlines()
            sp_desc = yaml.safe_load("\n".join(sp_lines))["specifications"][0]["description"]
            assert len(sp_lines) <= 45 and "offline=1" in sp_desc and "quiet_errors" in sp_desc
        spec_entry = yaml.safe_load(Path("docs/ssot/yaml/specs/tool/TOOL_DEVEX_06.yaml").read_text(encoding="utf-8"))["specifications"][0]
        assert "sample_valhalla_cgroup_rss" in spec_entry["description"] and "tools/build_transit_baseline.py" in spec_entry["implementation"] and "test_TOOL_DEVEX_06_valhalla_restart_rss.py" in spec_entry["test_binding"]
        meta_txt = Path("meta_prompt.yaml").read_text(encoding="utf-8")
        assert all(tok in meta_txt for tok in ("valhalla-restart", "sample_valhalla_cgroup_rss", "offline=1", "quiet_errors"))
