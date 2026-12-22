# tests/global_arc/dag_dispatcher/test_GLOBAL_ARC_52_multi_dag_registry.py

import logging
import re
from unittest.mock import MagicMock, patch
import pytest

from config.settings import get_latest_override_file, load_config
import core.telemetry_docker as td
from core.utils.utils_dag_routing import (
    get_all_dag_stage_ids,
    get_dag_spec,
    list_registered_dags,
    resolve_stage_dag,
)
from core.utils.utils_time_capsule import freeze_run_artifacts
import main
from tests.base_test import BaseGeoETLTest
from tests.global_arc.dag_dispatcher.mixin_dag_dispatcher import DagDispatcherSuiteMixin
from tools.batch_scheduler import BatchSchedulerTool
from tools.export_validate import resolve_validation_run_dir
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.audit_workspace.mixin_exception_sig_auditor import ExceptionAndSignatureAuditorMixin
from tools.toggle_aliases import _resolve_stage_fallback, generate_override_file


class TestGlobalArc52MultiDagRegistry(DagDispatcherSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-52] Validates N-DAG registry helpers, override namespacing, dynamic dispatch, DevEx CLI & SSOT governance."""

    def test_GLOBAL_ARC_52_multi_dag_registry_namespacing_and_ssot_governance(self) -> None:
        # 1) Registry helpers & Fail-Fast guards on synthetic 2-DAG config
        cfg2 = dict(self.prepare_in_memory_dag_config())
        cfg2.update({
            "dags.registry": ["iso", "infra"], "dags.default_dag": "iso",
            "dags.infra.prefix": "INFRA", "dags.infra.order_key": "infra_dag.execution_order",
            "dags.infra.run_id_fields": ["infra.osm_tag", "infra.gtfs_tag", "global.active_toi"], "dags.infra.requires_infra_preflight": False, "dags.infra.requires_overture_preflight": False, "dags.infra.requires_footprint_preflight": True, "dags.infra.requires_iso_parent_preflight": False,
            "infra_dag.execution_order": [{"idx": 1, "id": "infra_prep_osm"}, {"idx": 2, "id": "infra_build_tiles"}],
            "infra.osm_tag": "osm2026", "infra.gtfs_tag": "gtfs2026",
            "infra_prep_osm.enabled": True, "infra_prep_osm.depends_on": [],
            "infra_build_tiles.enabled": True, "infra_build_tiles.depends_on": ["infra_prep_osm"],
            "infra_build_tiles.load_infra_prep_osm_current_run": True,
        })

        assert list_registered_dags(cfg2) == ["iso", "infra"]
        infra_spec = get_dag_spec(cfg2, "infra")
        assert infra_spec["prefix"] == "INFRA" and infra_spec["order_key"] == "infra_dag.execution_order"
        assert infra_spec["requires_infra_preflight"] is False
        assert get_dag_spec(cfg2)["name"] == "iso" and get_dag_spec(cfg2)["requires_infra_preflight"] is True
        cfg3 = dict(cfg2, **{"dags.registry": ["iso", "infra", "overture"], "dags.overture.prefix": "OVERTURE", "dags.overture.order_key": "overture_dag.execution_order", "dags.overture.run_id_fields": [], "dags.overture.requires_infra_preflight": False, "dags.overture.requires_overture_preflight": False, "dags.overture.requires_footprint_preflight": False, "dags.overture.requires_iso_parent_preflight": False, "overture_dag.execution_order": [{"idx": 1, "id": "ov_fetch_raw"}], "overture.release_tag": "2026-10-21.0", "ov_fetch_raw.persistent_fallback_dir": (self.tmp_path / "ov_cache/{overture.release_tag}").as_posix()})
        assert get_dag_spec(cfg3, "overture")["requires_infra_preflight"] is False
        ov_fb_dir = self.tmp_path / "ov_cache" / "2026-10-21.0"
        ov_fb_dir.mkdir(parents=True, exist_ok=True)
        assert _resolve_stage_fallback("ov_fetch_raw", cfg3, self.tmp_path / "empty_runs", "OVERTURE_*", {}) == ov_fb_dir
        bs_root = self.tmp_path / "bs_ndag"
        (bs_root / "data/batches/OVERTURE_20261125_120000_lot99").mkdir(parents=True, exist_ok=True)
        (bs_root / "data/runs/OVERTURE_20261125T120000_2026-10-21.0_brussels_brussels").mkdir(parents=True, exist_ok=True)
        bs_tool = BatchSchedulerTool(root_dir=bs_root, config=cfg3)
        assert [r["batch_id"] for r in bs_tool.bootstrap_queue_from_batches()] == ["OVERTURE_20261125_120000_lot99"]
        ov_targets = bs_tool.resolve_target_runs("OVERTURE_20261125T120000_2026-10-21.0_brussels_brussels")
        assert len(ov_targets) == 1 and ov_targets[0]["release"] == "2026-10-21.0" and ov_targets[0]["toi"] == "brussels"
        assert bs_tool.resolve_target_runs()[0]["run_id"] == "OVERTURE_20261125T120000_2026-10-21.0_brussels_brussels"
        all_ids = get_all_dag_stage_ids(cfg2)
        assert "enrich_gtfs_layer_res12" in all_ids and "infra_prep_osm" in all_ids and "infra_build_tiles" in all_ids
        assert resolve_stage_dag(cfg2, "infra_build_tiles") == "infra"
        assert resolve_stage_dag(cfg2, "enrich_gtfs_layer_res12") == "iso"

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"): get_dag_spec(cfg2, "nonexistent_dag")
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"): resolve_stage_dag(cfg2, "ghost_stage_id")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*collision"): get_all_dag_stage_ids({**cfg2, "infra_dag.execution_order": [{"idx": 1, "id": "enrich_gtfs_layer_res12"}]})
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\] \[GLOBAL-ARC-25\]"): list_registered_dags({"dag.execution_order": []})
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\] \[GLOBAL-ARC-25\]"): get_dag_spec({k: v for k, v in cfg2.items() if k != "dags.default_dag"})
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\] \[GLOBAL-ARC-25\]"): get_dag_spec({k: v for k, v in cfg2.items() if not k.startswith("dags.iso.")}, "iso")
        for req_pf in ("requires_infra_preflight", "requires_overture_preflight", "requires_footprint_preflight", "requires_iso_parent_preflight"):
            with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\] \[GLOBAL-ARC-25\]"): get_dag_spec({k: v for k, v in cfg2.items() if k != f"dags.infra.{req_pf}"}, "infra")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\]"): get_dag_spec({**cfg2, "dags.infra.requires_infra_preflight": "false"}, "infra")

        # 2) Anti-collision override/<PREFIX>_<TS>_override.ini & non-Overture toggle_aliases
        ini_dir, ov_dir = self.tmp_path / "mini_ini", self.tmp_path / "mini_override"
        ini_dir.mkdir(); ov_dir.mkdir()
        (ini_dir / "00_global.ini").write_text(
            "; 00_global.ini\n"
            "[dag]\nexecution_order = [{'idx': 0, 'id': 'iso_stage_a'}]\n"
            "[dags]\nregistry = ['iso', 'infra']\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\n"
            "run_id_fields = ['global.overture_release', 'global.overture_source_dataset', 'global.active_toi']\nrequires_infra_preflight = true\nrequires_overture_preflight = true\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[dags.infra]\nprefix = INFRA\norder_key = infra_dag.execution_order\n"
            "run_id_fields = ['infra.osm_tag', 'infra.gtfs_tag', 'global.active_toi']\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[infra_dag]\nexecution_order = [{'idx': 1, 'id': 'infra_prep_osm'}]\n"
            "[infra]\nosm_tag = osm2026\ngtfs_tag = gtfs2026\n"
            "[global]\noutput_base_dir = data/runs\nactive_toi = uccle_churchill\n"
            "valhalla_osm_pbf_path = data/in/osm/2026-09-09/belgium.osm.pbf\ngtfs_release = 20261002\n"
            "toi_uccle_churchill = [4.34, 50.80, 4.38, 50.82]\n"
            "[iso_stage_a]\nenabled = true\ndepends_on = []\n"
            "[infra_prep_osm]\nenabled = true\ndepends_on = []\n",
            encoding="utf-8",
        )
        ov_iso = ov_dir / "ISO_20261123000000_override.ini"
        ov_infra = ov_dir / "INFRA_20261124000000_override.ini"
        ov_iso.write_text("; iso ov\n[iso_stage_a]\nenabled = false\n", encoding="utf-8")
        ov_infra.write_text("; infra ov\n[infra_prep_osm]\nenabled = false\n", encoding="utf-8")

        assert get_latest_override_file(ov_dir, dag_prefix="INFRA") == ov_infra
        assert get_latest_override_file(ov_dir, dag_prefix="ISO") == ov_iso
        loaded_infra = load_config(ini_dir.as_posix(), override_dir_name=ov_dir.as_posix(), dag_name="infra")
        assert loaded_infra["infra_prep_osm.enabled"] is False and loaded_infra["iso_stage_a.enabled"] is True
        loaded_iso = load_config(ini_dir.as_posix(), override_dir_name=ov_dir.as_posix(), dag_name="iso")
        loaded_def = load_config(ini_dir.as_posix(), override_dir_name=ov_dir.as_posix())
        assert loaded_iso["iso_stage_a.enabled"] is False and loaded_iso["infra_prep_osm.enabled"] is True
        assert loaded_def["iso_stage_a.enabled"] is False and loaded_def["infra_prep_osm.enabled"] is True

        gen_ov_dir = self.tmp_path / "gen_ov"
        gen_ov = generate_override_file(
            {"infra_prep_osm"},
            [{"idx": 1, "id": "infra_prep_osm"}],
            ini_dir_name=ini_dir.as_posix(),
            override_dir=gen_ov_dir,
            dag_name="infra",
            osm_release_override="2026-11-01",
            gtfs_release_override="20261115",
        )
        gen_txt = gen_ov.read_text(encoding="utf-8")
        assert gen_ov.name.startswith("INFRA_") and gen_ov.name.endswith("_override.ini")
        assert "[ingest_overture_transit]" not in gen_txt and "overture_source_dataset" not in gen_txt
        assert 'valhalla_osm_pbf_path = "data/in/osm/2026-11-01/belgium.osm.pbf"' in gen_txt
        assert 'gtfs_release = "20261115"' in gen_txt and "gtfs_base_dir" not in gen_txt

        # 3) Multi-DAG dispatch, dynamic Run ID, capsule freezer & telemetry prefix discovery
        dispatched = []
        mock_exec = MagicMock()
        mock_exec.run.side_effect = lambda c, rd, sid, inp: dispatched.append(sid)
        with patch("main.freeze_run_artifacts") as mock_freeze, \
             patch("main.clean_temp_spill"), \
             self.patch_dag_executor_import(mock_exec):
            main.main(dag_name="infra", config=cfg2)
            infra_run_dir = mock_freeze.call_args[0][0]
            assert re.match(r"^INFRA_\d{8}T\d{6}_osm2026_gtfs2026_test_toi$", infra_run_dir.name)
            assert mock_freeze.call_args.kwargs["dag_name"] == "infra"
        assert dispatched == ["infra_prep_osm", "infra_build_tiles"]

        cap_dir = self.tmp_path / "INFRA_20261124T120000_osm2026_gtfs2026_test_toi"
        cap_dir.mkdir()
        with patch("main.build_consolidated_yaml", side_effect=[{"steps": []}, {"specifications": []}]), \
             patch("main.ParquetContractValidator._load_yaml", return_value={"contracts": []}):
            freeze_run_artifacts(cap_dir, cfg2, "v1.61", dag_name="infra")
        audit_txt = (cap_dir / "dag_routing_audit.txt").read_text(encoding="utf-8")
        assert "[INFRA_PREP_OSM]" in audit_txt and "[INGEST_OVERTURE_TRANSIT]" not in audit_txt and not (cap_dir / "html").exists()

        fh = logging.FileHandler(str(cap_dir / "execution_infra.log"), mode="w", encoding="utf-8")
        root_log = logging.getLogger()
        prev_active = td._ACTIVE_RUN_DIR
        try:
            td._ACTIVE_RUN_DIR = None
            root_log.addHandler(fh)
            with patch("config.settings.CONFIG", cfg2):
                assert td._resolve_active_run_dir() == cap_dir
        finally:
            root_log.removeHandler(fh)
            fh.close()
            td._ACTIVE_RUN_DIR = prev_active

        # 4) DevEx CLI chronological multi-DAG resolution & --dag filter
        runs_root = self.tmp_path / "multi_runs"
        r_iso = runs_root / "ISO_20261123T100000_2026-10-21.0_brussels_brussels"
        r_inf = runs_root / "INFRA_20261124T100000_osm2026_gtfs2026_brussels"
        r_iso.mkdir(parents=True)
        r_inf.mkdir(parents=True)
        insp = InspectCapsuleTool(root_dir=self.tmp_path, config=cfg2)
        assert insp.resolve_run_dir(None, runs_base_dir=runs_root) == r_inf
        assert insp.resolve_run_dir(None, runs_base_dir=runs_root, dag_name="iso") == r_iso
        assert insp.resolve_run_dir(None, runs_base_dir=runs_root, dag_name="infra") == r_inf
        assert resolve_validation_run_dir(None, runs_base_dir=runs_root, config=cfg2) == r_inf
        assert resolve_validation_run_dir(None, runs_base_dir=runs_root, dag_name="iso", config=cfg2) == r_iso
        assert resolve_validation_run_dir(None, runs_base_dir=runs_root, dag_name="infra", config=cfg2) == r_inf
        (r_inf / "logs").mkdir(parents=True, exist_ok=True)
        (r_inf / "logs" / "telemetry_events.parquet").write_bytes(b"PAR1")
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            _resolve_stage_fallback("infra_prep_osm", cfg2, runs_root, "INFRA_*_osm2026_gtfs2026_brussels", {})

        # 5) Multi-DAG SSOT governance: global union accepted, cross-DAG depends_on rejected
        ws = self.tmp_path / "mini_ws"
        for d in ("config/ini", "config/contracts", "core", "executors"):
            (ws / d).mkdir(parents=True)
        (ws / "Makefile").write_text("# Makefile\n", encoding="utf-8")
        (ws / "config/ini/00_global.ini").write_text(
            "; 00_global.ini\n"
            "[dag]\nexecution_order = [{'idx': 0, 'id': 'iso_a'}]\n"
            "[dags]\nregistry = ['iso', 'infra']\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = []\nrequires_infra_preflight = true\nrequires_overture_preflight = true\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[dags.infra]\nprefix = INFRA\norder_key = infra_dag.execution_order\nrun_id_fields = []\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[infra_dag]\nexecution_order = [{'idx': 1, 'id': 'infra_b'}]\n",
            encoding="utf-8",
        )
        (ws / "config/ini/iso_a.ini").write_text("; iso_a\n[iso_a]\nenabled = true\ndepends_on = []\n", encoding="utf-8")
        (ws / "config/ini/infra_b.ini").write_text("; infra_b\n[infra_b]\nenabled = true\ndepends_on = []\n", encoding="utf-8")
        for sid in ("iso_a", "infra_b"):
            (ws / f"core/logic_{sid}.py").write_text(f"# core/logic_{sid}.py\n", encoding="utf-8")
            (ws / f"executors/exec_{sid}.py").write_text(f"# executors/exec_{sid}.py\n", encoding="utf-8")
            (ws / f"config/contracts/contract_{sid}.yaml").write_text(
                f"contracts:\n  - contract_id: c_{sid}\n    executor: exec_{sid}\n    file_pattern: {sid}.parquet\n",
                encoding="utf-8",
            )
        assert ExceptionAndSignatureAuditorMixin.collect_traceability_graph_issues(ws) == []

        (ws / "config/ini/iso_a.ini").write_text(
            "; iso_a\n[iso_a]\nenabled = true\ndepends_on = ['infra_b']\nload_infra_b_current_run = true\n",
            encoding="utf-8",
        )
        cross_errs = ExceptionAndSignatureAuditorMixin.collect_traceability_graph_issues(ws)
        assert any("outside DAG 'iso'" in e and "infra_b" in e for e in cross_errs)
        p_cfg1 = self.get_prod_config(); p_cfg1["dags.registry"].append("mut"); p_cfg2 = self.get_prod_config()
        assert type(p_cfg2).__name__ == "StrictConfig" and list_registered_dags(p_cfg2) == ["iso", "infra", "overture", "exports"]
        ov_cap_runs = self.tmp_path / "ov_cap_runs"
        ov_cap = ov_cap_runs / "OVERTURE_20261222T120000_2026-11-18.0_brussels"
        for sub, man_fn in (("morphology", "road_network_manifest.json"), ("morphology", "morphology_manifest.json"), ("routing", "origins_manifest.json"), ("routing", "routing_manifest.json")):
            (ov_cap / "derived" / sub).mkdir(parents=True, exist_ok=True)
            (ov_cap / "derived" / sub / man_fn).write_text("{}", encoding="utf-8")
        for sid, exp_sub in (
            ("overture_build_road_network", "morphology"), ("overture_build_morphology_store", "morphology"),
            ("overture_build_habitable_origins", "routing"), ("overture_build_routing_targets", "routing"),
        ):
            assert _resolve_stage_fallback(sid, p_cfg2, ov_cap_runs, "OVERTURE_*_2026-11-18.0_brussels", {}) == ov_cap / "derived" / exp_sub
