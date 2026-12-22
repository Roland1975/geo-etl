# tests/global_arc/dag_dispatcher/test_GLOBAL_ARC_52_overture_dag_registry.py

import json
from pathlib import Path
import re
from unittest.mock import MagicMock, patch
import pytest

from config.settings import load_config
from core.utils.utils_dag_routing import get_dag_spec, list_registered_dags
from core.utils.utils_execution import (
    overture_swap_lock,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
    resolve_overture_swap_lock_path,
)
import main
from tests.base_test import BaseGeoETLTest
from tests.global_arc.dag_dispatcher.mixin_dag_dispatcher import DagDispatcherSuiteMixin
from tools.toggle_aliases import generate_override_file


class TestGlobalArc52OvertureDagRegistry(DagDispatcherSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-52] & [REG-DL-03] Validates 3rd OVERTURE DAG registry, swap lock, active resolution & toggle_aliases."""

    def test_GLOBAL_ARC_52_overture_dag_registry_locks_and_active_resolution(self) -> None:
        # 1) Real SSOT registration & manifest/lock path resolution
        ssot_cfg = self.get_prod_config()
        assert "overture" in list_registered_dags(ssot_cfg)
        ov_spec = get_dag_spec(ssot_cfg, "overture")
        assert ov_spec["prefix"] == "OVERTURE"
        assert ov_spec["order_key"] == "overture_dag.execution_order"
        assert ov_spec["run_id_fields"] == [
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
        ]
        assert ov_spec["requires_infra_preflight"] is False
        assert ov_spec["requires_overture_preflight"] is False
        assert get_dag_spec(ssot_cfg, "iso")["requires_overture_preflight"] is True
        assert get_dag_spec(ssot_cfg, "infra")["requires_overture_preflight"] is True
        assert resolve_overture_manifest_path(ssot_cfg).name == "overture_manifest.json"
        assert resolve_overture_swap_lock_path(ssot_cfg).name == ".overture_swap.lock"

        # 2) resolve_active_overture_release(): explicit, manifest, symlink fallback & Fail-Fast
        ov_base = self.tmp_path / "ov_sanctuary"
        man_path = ov_base / "manifests" / "overture_manifest.json"
        cfg_rel = {
            "global.overture_base_dir": ov_base.as_posix(),
            "global.overture_manifest_path": man_path.as_posix(),
            "global.overture_release": "2026-11-18.0",
        }
        assert resolve_active_overture_release(cfg_rel) == "2026-11-18.0"

        cfg_rel["global.overture_release"] = "active"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            resolve_active_overture_release(cfg_rel)

        # Dangling symlink rejected in Fail-Fast
        ov_base.mkdir(parents=True, exist_ok=True)
        active_link = ov_base / "active"
        active_link.symlink_to(ov_base / "2026-09-01.0")
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            resolve_active_overture_release(cfg_rel)

        # Valid symlink fallback when manifest absent
        (ov_base / "2026-09-01.0").mkdir()
        assert resolve_active_overture_release(cfg_rel) == "2026-09-01.0"

        # Valid manifest takes precedence over symlink (case-insensitive ACTIVE)
        man_path.parent.mkdir(parents=True, exist_ok=True)
        man_path.write_text(json.dumps({"active_release": "2026-12-01.0"}), encoding="utf-8")
        cfg_rel["global.overture_release"] = "ACTIVE"
        assert resolve_active_overture_release(cfg_rel) == "2026-12-01.0"

        # Invalid JSON manifest rejected in Fail-Fast
        man_path.write_text("{broken json", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-DL-03\]"):
            resolve_active_overture_release(cfg_rel)
        man_path.write_text(json.dumps({"active_release": "2026-12-01.0"}), encoding="utf-8")

        # 3) overture_swap_lock(): LOCK_SH concurrent, LOCK_EX blocking with TimeoutError
        with overture_swap_lock(cfg_rel, exclusive=False, timeout_sec=0.1) as lp1:
            assert lp1.exists() and lp1.name == ".overture_swap.lock"
            with overture_swap_lock(lp1, exclusive=False, timeout_sec=0.1) as lp2:
                assert lp2 == lp1
        with overture_swap_lock(cfg_rel, exclusive=True, timeout_sec=0.1) as lp_ex:
            with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\]"):
                with overture_swap_lock(lp_ex, exclusive=False, timeout_sec=0.1):
                    pass
            with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\]"):
                with overture_swap_lock(lp_ex, exclusive=True, timeout_sec=0.1):
                    pass

        # 4) main.main(dag_name="iso") resolves "active" to concrete release in run_id
        iso_cfg = dict(self.prepare_in_memory_dag_config())
        iso_cfg.update({
            "global.overture_base_dir": ov_base.as_posix(),
            "global.overture_manifest_path": man_path.as_posix(),
            "global.overture_release": "active",
            "global.overture_source_dataset": "brussels",
            "global.active_toi": "brussels",
            "dags.iso.run_id_fields": ["global.overture_release", "global.overture_source_dataset", "global.active_toi"],
            "dag.execution_order": [{"idx": 15, "id": "enrich_gtfs_layer_res12"}],
            "enrich_gtfs_layer_res12.enabled": True,
            "enrich_gtfs_layer_res12.depends_on": [],
        })
        mock_exec = MagicMock()
        with (
            patch("main.freeze_run_artifacts") as mock_freeze,
            patch("main.clean_temp_spill"),
            self.patch_dag_executor_import(mock_exec),
        ):
            main.main(dag_name="iso", config=iso_cfg)
            forged_run_dir = mock_freeze.call_args[0][0]
            assert re.match(r"^ISO_\d{8}T\d{6}_2026-12-01\.0_brussels_brussels$", forged_run_dir.name)
            assert "active" not in forged_run_dir.name.lower()

        # 5) toggle_aliases decoupled OVERTURE activation (full & partial without duplicate sections)
        ini_dir = self.tmp_path / "ov_ini"
        ov_dir_full = self.tmp_path / "ov_out_full"
        ov_dir_part = self.tmp_path / "ov_out_part"
        ini_dir.mkdir()
        ov_order = [
            {"idx": 0, "id": "overture_fetch_raw"},
            {"idx": 10, "id": "overture_validate_contracts"},
            {"idx": 20, "id": "overture_diff_and_audit"},
        ]
        fb_raw = self.tmp_path / "fb_staging" / "2026-12-01.0" / "brussels"
        fb_raw.mkdir(parents=True)
        (ini_dir / "00_global.ini").write_text(
            "; 00_global.ini\n"
            "[dag]\nexecution_order = [{'idx': 0, 'id': 'ingest_overture_transit'}]\n"
            "[dags]\nregistry = ['iso', 'overture']\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\n"
            "run_id_fields = ['global.overture_release', 'global.overture_source_dataset', 'global.active_toi']\nrequires_infra_preflight = true\nrequires_overture_preflight = true\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[dags.overture]\nprefix = OVERTURE\norder_key = overture_dag.execution_order\n"
            "run_id_fields = ['overture_fetch_raw.candidate_release', 'overture_fetch_raw.candidate_dataset']\n"
            "requires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n"
            "[overture_dag]\n"
            "execution_order = [{'idx': 0, 'id': 'overture_fetch_raw'}, {'idx': 10, 'id': 'overture_validate_contracts'}, {'idx': 20, 'id': 'overture_diff_and_audit'}]\n"
            "[global]\noutput_base_dir = data/runs\nactive_toi = brussels\n"
            "toi_brussels = [4.22, 50.70, 4.52, 50.93]\n"
            f"overture_base_dir = {ov_base.as_posix()}\noverture_manifest_path = {man_path.as_posix()}\noverture_release = active\n"
            "[ingest_overture_transit]\nenabled = true\ndepends_on = []\n"
            "[overture_fetch_raw]\nenabled = true\ndepends_on = []\n"
            f"persistent_fallback_dir = {(self.tmp_path / 'fb_staging').as_posix()}/{{overture_fetch_raw.candidate_release}}/{{overture_fetch_raw.candidate_dataset}}\n"
            "[overture_validate_contracts]\nenabled = true\ndepends_on = ['overture_fetch_raw']\n"
            "[overture_diff_and_audit]\nenabled = true\ndepends_on = ['overture_fetch_raw']\n",
            encoding="utf-8",
        )

        ov_full = generate_override_file(
            {"overture_fetch_raw", "overture_validate_contracts", "overture_diff_and_audit"},
            ov_order,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_dir_full,
            dag_name="overture",
            release_override="2026-12-01.0",
            dataset_override="brussels",
            lean_mode=True,
        )
        full_txt = ov_full.read_text(encoding="utf-8")
        assert ov_full.name.startswith("OVERTURE_") and ov_full.name.endswith("_override.ini")
        assert "[overture_fetch_raw]" in full_txt and "[ingest_overture_transit]" not in full_txt
        assert "candidate_release = 2026-12-01.0" in full_txt and "candidate_dataset = brussels" in full_txt
        assert "lean_mode = True" in full_txt
        loaded_full = load_config(ini_dir.as_posix(), override_dir_name=ov_dir_full.as_posix(), dag_name="overture")
        assert loaded_full["overture_fetch_raw.candidate_release"] == "2026-12-01.0"
        assert loaded_full["overture_fetch_raw.lean_mode"] is True

        ov_part = generate_override_file(
            {"overture_validate_contracts", "overture_diff_and_audit"},
            ov_order,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_dir_part,
            dag_name="overture",
            release_override="2026-12-01.0",
            dataset_override="brussels",
            lean_mode=True,
        )
        part_txt = ov_part.read_text(encoding="utf-8")
        assert part_txt.count("[overture_fetch_raw]") == 1 and "[ingest_overture_transit]" not in part_txt
        loaded_part = load_config(ini_dir.as_posix(), override_dir_name=ov_dir_part.as_posix(), dag_name="overture")
        assert loaded_part["overture_fetch_raw.enabled"] is False
        assert loaded_part["overture_fetch_raw.candidate_release"] == "2026-12-01.0"
        assert loaded_part["overture_validate_contracts.enabled"] is True

        with pytest.raises(KeyError, match=r"\[GLOBAL-CFG-2\]"):
            generate_override_file(
                {"overture_fetch_raw"},
                ov_order,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=ov_dir_full,
                dag_name="overture",
                dataset_override="unknown_dataset_xyz",
            )
        cli_src = Path("tools/mixins/toggle_aliases/mixin_cli_actions.py").read_text(encoding="utf-8")
        assert "2026-10-21.0" not in cli_src
        prod_cfg = self.get_prod_config()
        iso_sp, inf_sp, ov_sp = get_dag_spec(prod_cfg, "iso"), get_dag_spec(prod_cfg, "infra"), get_dag_spec(prod_cfg, "overture")
        iso_ids = [s["id"] for s in prod_cfg[iso_sp["order_key"]]]
        inf_ids = [s["id"] for s in prod_cfg[inf_sp["order_key"]]]
        ov_ids = [s["id"] for s in prod_cfg[ov_sp["order_key"]]]
        retired_iso = {"ingest_overture_transit", "build_entity_store", "build_entity_clipped_store", "filter_entity_store", "build_road_magnets_res12", "snap_facade_entities_res12", "compute_local_nuisances_res12", "build_division_store", "prep_origins_res11", "prep_targets_1d_line", "prep_targets_2d_single_street", "prep_targets_2d_multi_street", "route_valhalla_sparse_res11", "probe_regional_macro_routes"}
        assert len(iso_ids) == 7 and "enrich_gtfs_layer_res12" in iso_ids and not (retired_iso & set(iso_ids)) and len(inf_ids) >= 7 and "infra_build_routing_pillars" in inf_ids and len(ov_ids) >= 8 and "overture_build_road_network" in ov_ids and "overture_build_morphology_store" in ov_ids and "overture_build_routing_targets" in ov_ids
        assert iso_sp["run_id_fields"] == ["global.overture_release", "global.overture_source_dataset", "global.active_toi"]
        assert iso_sp["requires_overture_preflight"] is True and iso_sp["requires_footprint_preflight"] is True and iso_sp["requires_iso_parent_preflight"] is False
        assert inf_sp["requires_overture_preflight"] is True and inf_sp["requires_footprint_preflight"] is True and inf_sp["requires_iso_parent_preflight"] is False
        assert ov_sp["requires_overture_preflight"] is False and ov_sp["requires_footprint_preflight"] is False and ov_sp["requires_iso_parent_preflight"] is False
        for sid in (
            "overture_build_division_store",
            "overture_profile_territory_rules",
            "overture_build_road_network",
            "overture_build_morphology_store",
            "overture_build_habitable_origins",
            "overture_build_routing_targets",
        ):
            assert f"{sid}.persistent_fallback_dir" not in prod_cfg
        for sid in ("overture_fetch_raw", "overture_validate_contracts", "overture_diff_and_audit"):
            assert f"{sid}.persistent_fallback_dir" in prod_cfg
        assert "active_dag in (" not in Path("main.py").read_text(encoding="utf-8")
