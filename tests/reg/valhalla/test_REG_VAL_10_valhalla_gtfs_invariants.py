# tests/reg/valhalla/test_REG_VAL_10_valhalla_gtfs_invariants.py

from contextlib import nullcontext
import logging
from pathlib import Path
import re, types
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest, yaml

from core.mixins.infra_build_valhalla_graph.mixin_infra_valhalla_docker import InfraValhallaDockerMixin
from core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap import InfraAtomicSwapMixin
from core.utils.dag.dag_dispatcher_runner import execute_dag_stages
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import TransitBaselineTool


class TestRegVal10ValhallaGtfsInvariants(BaseGeoETLTest):
    """[REG-VAL-10] & [REG-VAL-06] Static guardrails for Valhalla 3.5.1 isolated UID 1000:1000 build, workarounds & SSOT specs."""

    def test_REG_VAL_10_valhalla_build_order_workarounds_and_ssot_specs(self) -> None:
        graph_logic = Path("core/logic_infra_build_valhalla_graph.py").read_text(encoding="utf-8")
        graph_mixin = Path(
            "core/mixins/infra_build_valhalla_graph/mixin_infra_valhalla_docker.py"
        ).read_text(encoding="utf-8")
        graph_ini = Path("config/ini/infra_build_valhalla_graph.ini").read_text(encoding="utf-8")

        pos_cfg = graph_logic.find("20.1_config_support")
        pos_tr = graph_logic.find("20.2_ingest_convert_transit")
        pos_tl = graph_logic.find("20.3_build_tiles")
        pos_ex = graph_logic.find("20.4_build_tar")
        assert 0 < pos_cfg < pos_tr < pos_tl < pos_ex, (
            "Canonical Valhalla build order must run config+support -> transit -> tiles -> build_tar"
        )
        assert "/tmp/vbt" in graph_logic and "-4789" in graph_logic, (
            "infra_build_valhalla_graph must retain the TransitBuilder::Build SIGSEGV (-4789 /tmp/vbt) workaround"
        )
        assert "0x4004" in graph_logic and "if any(" not in graph_logic, (
            "infra_build_valhalla_graph must clear kBicycleAccess (0x4004) on ALL Level-3 transit/connection edges without any() short-circuiting"
        )
        assert "valhalla_build_extract" in graph_logic, (
            "infra_build_valhalla_graph must build valhalla_tiles.tar via valhalla_build_extract"
        )
        assert '"--user", uid_gid' in graph_mixin and '1000:1000' in graph_ini
        assert "--thor-clear-reserved-memory True" in graph_logic
        assert "mjolnir_max_cache_size = 536870912" in graph_ini

        mk_all = "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path("makefiles").glob("*.mk")))
        for target in ("infra:", "infra-activate:", "infra-status:", "infra-check:", "valhalla-restart:", "prep-transit:", "build-valhalla:", "check-valhalla:", "start-valhalla:"):
            assert f"\n{target}" in mk_all, f"Missing target {target} in makefiles/*.mk"
        assert "tools/build_transit_baseline.py --infra-check" in mk_all
        assert "tools/build_transit_baseline.py --infra-status" in mk_all
        assert "tools/build_transit_baseline.py --valhalla-restart" in mk_all
        for forbidden in ("clean-valhalla", "59999", "condaforge/miniforge3", "build-extract"):
            assert forbidden not in mk_all, f"Obsolete root/duplicated token '{forbidden}' must be removed from makefiles/*.mk"

        doc_ver = get_latest_doc_version()
        spec_10_path = Path(f"docs/{doc_ver}/yaml/specs/reg/REG_VAL_10.yaml")
        spec_06_path = Path(f"docs/{doc_ver}/yaml/specs/reg/REG_VAL_06.yaml")
        for sp_path, expected_id in ((spec_10_path, "REG-VAL-10"), (spec_06_path, "REG-VAL-06")):
            assert sp_path.is_file(), f"Missing SSOT spec file: {sp_path}"
            raw_lines = sp_path.read_text(encoding="utf-8").splitlines()
            assert len(raw_lines) <= 45, f"SSOT spec {sp_path} exceeds 45L ({len(raw_lines)}L)"
            parsed = yaml.safe_load("\n".join(raw_lines))
            spec_entry = parsed["specifications"][0]
            assert spec_entry["id"] == expected_id
            assert set(spec_entry.keys()) == {"id", "perimeters", "title", "description", "implementation", "test_binding"}

        desc_10 = yaml.safe_load(spec_10_path.read_text(encoding="utf-8"))["specifications"][0]["description"]
        for token in (
            "config+support -> transit -> tiles -> valhalla_build_extract",
            "SIGSEGV",
            "-4789",
            "0x4004",
            "max_matrix_location_pairs = 0",
            "max_contours = 4",
            "thor.clear_reserved_memory",
            "/tmp/valhalla_runtime.json",
            "MALLOC_ARENA_MAX=4",
            "--no-deps",
            "valhalla-restart",
            "20g",
            "dag_dispatcher_runner.py",
            "exec_infra_locks.py",
        ):
            assert token in desc_10, f"REG_VAL_10.yaml description missing invariant token: {token}"

        desc_06 = yaml.safe_load(spec_06_path.read_text(encoding="utf-8"))["specifications"][0]["description"]
        for token in ("--check-valhalla", "/transit_available", "istransit=True", "[REG-VAL-10]"):
            assert token in desc_06, f"REG_VAL_06.yaml description missing invariant token: {token}"

        banned_literals = (
            ("tools/mixins/build_transit_baseline/mixin_gtfs_pruner.py", ("bel_wkt", "20250101", "20301231")),
            ("tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py", ("50.8456", "50.8126")),
            ("core/utils/execution/exec_batch_runner.py", ("(171, 442)",)),
            ("core/utils/execution/exec_valhalla_cache.py", ("_SAMPLE_BYTES = 65536", '"cache_v1"')),
            ("core/sql/infra_build_transit_probes/01_transit_probes_iso60.sql", ("/ 1.33", "/ 6.5", "/ 4.8")),
        )
        for rel_p, tokens in banned_literals:
            txt = Path(rel_p).read_text(encoding="utf-8")
            for tok in tokens:
                assert tok not in txt, f"[REG-VAL-10] Extracted constant '{tok}' must not remain hardcoded in {rel_p}"

        # [REG-VAL-10] Hermetic test of TransitBaselineTool.restart_valhalla_services() & execute(valhalla_restart=True)
        restart_cfg = dict(self.config, **{
            "infra_swap_and_healthcheck.compose_file": "docker-compose.yml",
            "infra_swap_and_healthcheck.valhalla_services": ["valhalla", "valhalla-2"],
            "infra_swap_and_healthcheck.health_wait_max_sec": 30,
            "infra_swap_and_healthcheck.health_retry_interval_sec": 2,
            "infra_swap_and_healthcheck.skip_docker_recreate": False,
        })
        fake_ep = {"http://valhalla:8002": {"istransit": True, "multimodal_time_s": 120}}
        with patch("tools.build_transit_baseline.infra_swap_lock", return_value=nullcontext()) as mock_lock, \
                patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.run_docker_compose_recreate") as mock_rec, \
                patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.InfraAtomicSwapMixin.poll_valhalla_multimodal_health", return_value=fake_ep) as mock_poll:
            res_nom = TransitBaselineTool.restart_valhalla_services(restart_cfg)
            assert res_nom["docker_recreated"] is True and res_nom["services"] == ["valhalla", "valhalla-2"]
            assert mock_lock.call_count == 1 and mock_rec.call_count == 1 and mock_poll.call_count == 1
            res_skip = TransitBaselineTool.restart_valhalla_services(restart_cfg, skip_docker_recreate=True)
            assert res_skip["docker_recreated"] is False and mock_rec.call_count == 1 and mock_poll.call_count == 2
            TransitBaselineTool(config=restart_cfg).execute(valhalla_restart=True)
            assert mock_rec.call_count == 2 and mock_poll.call_count == 3

        # [REG-VAL-10] Static & hermetic DooD --no-deps guard in InfraAtomicSwapMixin.run_docker_compose_recreate
        swap_src = Path("core/mixins/infra_swap_and_healthcheck/mixin_infra_atomic_swap.py").read_text(encoding="utf-8")
        assert '"--no-deps"' in swap_src
        ok_proc = MagicMock(returncode=0, stdout="Recreated", stderr="")
        with patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.subprocess.run", return_value=ok_proc) as mock_sub:
            InfraAtomicSwapMixin.run_docker_compose_recreate("docker-compose.yml", ["valhalla", "valhalla-2"])
        cmd_arg = mock_sub.call_args.args[0]
        assert "--no-deps" in cmd_arg and "--force-recreate" in cmd_arg
        assert cmd_arg.index("--no-deps") < cmd_arg.index("--force-recreate")
        assert cmd_arg[-2:] == ["valhalla", "valhalla-2"]

        # [REG-VAL-10] [GLOBAL-ARC-23] Hermetic DooD --name & guaranteed docker rm -f cleanup in run_valhalla_docker_substep
        vmod = "core.mixins.infra_build_valhalla_graph.mixin_infra_valhalla_docker"
        ok_p = types.SimpleNamespace(stdout=iter(["ok\n"]), wait=lambda: 0, poll=lambda: 0, kill=MagicMock())
        with patch(f"{vmod}.heartbeat_monitor", return_value=nullcontext()), \
                patch(f"{vmod}.subprocess.Popen", return_value=ok_p) as m_pop_ok, \
                patch(f"{vmod}.subprocess.run", return_value=MagicMock(returncode=0)) as m_rm_ok:
            InfraValhallaDockerMixin.run_valhalla_docker_substep("img:v1", "1000:1000", [("/h", "/c", "ro")], "echo ok", "20.1_test", self.tmp_path)
        cmd_ok = m_pop_ok.call_args.args[0]
        assert re.match(r"^valhalla_build_\d+_\d+$", cmd_ok[cmd_ok.index("--name") + 1]) and m_rm_ok.call_count == 0 and ok_p.kill.call_count == 0

        err_stream = ((_ for _ in ()).throw(OSError("stream_fail")) for _ in [1])
        err_p = types.SimpleNamespace(stdout=err_stream, wait=lambda: 0, poll=lambda: None, kill=MagicMock())
        with patch(f"{vmod}.heartbeat_monitor", return_value=nullcontext()), \
                patch(f"{vmod}.subprocess.Popen", return_value=err_p) as m_pop_err, \
                patch(f"{vmod}.subprocess.run", return_value=MagicMock(returncode=0)) as m_rm_err, \
                pytest.raises(OSError, match="stream_fail"):
            InfraValhallaDockerMixin.run_valhalla_docker_substep("img:v1", "1000:1000", [("/h", "/c", "ro")], "echo boom", "20.2_test", self.tmp_path)
        cname_err = m_pop_err.call_args.args[0][m_pop_err.call_args.args[0].index("--name") + 1]
        assert err_p.kill.call_count == 1 and m_rm_err.call_args.args[0] == ["docker", "rm", "-f", cname_err]

        # [REG-VAL-10] [OPS-VALHALLA-MEM] Hermetic auto-restart S40/S45 -> S50 in execute_dag_stages()
        dmod = "core.utils.dag.dag_dispatcher_runner"
        infra_stages = (
            "infra_build_isochrones_res9",
            "infra_build_transit_isochrones",
            "infra_build_routing_pillars",
            "infra_build_transit_probes",
        )
        base_disp_cfg: Dict[str, Any] = {
            **restart_cfg,
            "engine.mode": "disk",
            "infra_swap_and_healthcheck.skip_docker_recreate": False,
        }
        for k in list(base_disp_cfg.keys()):
            if k.endswith(".enabled"):
                base_disp_cfg[k] = False

        def _run_dispatch(dag_n: str, enabled_ids: tuple[str, ...], overrides: Dict[str, Any]) -> tuple[List[str], List[Dict[str, Any]]]:
            cfg_case = {**base_disp_cfg, **overrides}
            for sid in enabled_ids:
                cfg_case[f"{sid}.enabled"] = True
            trace: List[str] = []
            restarts: List[Dict[str, Any]] = []
            fake_mod = types.SimpleNamespace(run=lambda _c, _r, did, _inp: trace.append(f"run:{did}"))
            fake_spec = {"name": dag_n, "execution_order": list(infra_stages if dag_n == "infra" else ("build_h3_grid_res12",))}

            def _fake_restart(c: Dict[str, Any], **kw: Any) -> Dict[str, Any]:
                trace.append(f"restart:{kw.get('action')}")
                restarts.append({"action": kw.get("action"), "log": kw.get("log")})
                return {"action": kw.get("action"), "docker_recreated": True}

            with patch(f"{dmod}.get_dag_spec", return_value=fake_spec), \
                    patch(f"{dmod}.init_telemetry_db"), \
                    patch(f"{dmod}.get_stage_dir_name", side_effect=lambda _c, did, dag_name=None: did), \
                    patch(f"{dmod}.resolve_dependencies", return_value={}), \
                    patch(f"{dmod}.log_step_context"), \
                    patch(f"{dmod}.format_stage_initial_telemetry", return_value="init"), \
                    patch(f"{dmod}.format_stage_summary_telemetry", return_value="sum"), \
                    patch(f"{dmod}.heartbeat_monitor", return_value=nullcontext()), \
                    patch(f"{dmod}.restart_valhalla_services", side_effect=_fake_restart), \
                    patch(f"{dmod}.importlib.import_module", return_value=fake_mod):
                execute_dag_stages(cfg_case, self.tmp_path, logging.getLogger("test.reg_val_10"), dag_name=dag_n)
            return trace, restarts

        tr_both, rs_both = _run_dispatch("infra", infra_stages, {})
        assert tr_both == [
            "run:infra_build_isochrones_res9",
            "run:infra_build_transit_isochrones",
            "restart:recreate",
            "run:infra_build_routing_pillars",
            "run:infra_build_transit_probes",
        ] and len(rs_both) == 1 and rs_both[0]["action"] == "recreate"

        tr_s40, rs_s40 = _run_dispatch("infra", ("infra_build_isochrones_res9", "infra_build_routing_pillars"), {})
        assert tr_s40 == ["run:infra_build_isochrones_res9", "restart:recreate", "run:infra_build_routing_pillars"] and len(rs_s40) == 1

        tr_s45, rs_s45 = _run_dispatch("infra", ("infra_build_transit_isochrones", "infra_build_routing_pillars"), {})
        assert tr_s45 == ["run:infra_build_transit_isochrones", "restart:recreate", "run:infra_build_routing_pillars"] and len(rs_s45) == 1

        _, rs_s50_only = _run_dispatch("infra", ("infra_build_routing_pillars", "infra_build_transit_probes"), {})
        _, rs_mem = _run_dispatch("infra", infra_stages, {"engine.mode": "memory"})
        _, rs_skip = _run_dispatch("infra", infra_stages, {"infra_swap_and_healthcheck.skip_docker_recreate": True})
        _, rs_iso = _run_dispatch("iso", ("build_h3_grid_res12",), {})
        assert not rs_s50_only and not rs_mem and not rs_skip and not rs_iso
