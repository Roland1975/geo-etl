# tests/global_arc/dag_dispatcher/test_GLOBAL_ARC_52_exports_dag_registry.py

import ast
import json
from pathlib import Path
from typing import Any, Dict

import pytest

from config.settings import get_latest_override_file, load_config, resolve_ini_file_path
from core.utils.dag.dag_run_paths import get_dag_run_dir, infer_run_dag
from core.utils.utils_dag_routing import get_all_dag_stage_ids, get_dag_spec, list_registered_dags
from core.utils.utils_time_capsule import build_lineage_manifest
from tests.base_test import BaseGeoETLTest
from tools.toggle_aliases import ToggleAliasesTool


class TestGlobalArc52ExportsDagRegistry(BaseGeoETLTest):
    """[GLOBAL-ARC-52] [GLOBAL-ARC-25] [GLOBAL-ARC-30] [GLOBAL-ARC-31] Validates 4th EXPORTS DAG registry, preflight flag & INI routing."""

    def test_GLOBAL_ARC_52_exports_dag_registry(self) -> None:
        # 1) Real SSOT registry & declarative preflight flags across all 4 registered DAGs
        cfg = self.get_prod_config()
        assert list_registered_dags(cfg) == ["iso", "infra", "overture", "exports"]

        exp_spec = get_dag_spec(cfg, "exports")
        assert exp_spec["name"] == "exports"
        assert exp_spec["prefix"] == "EXP"
        assert exp_spec["order_key"] == "exports_dag.execution_order"
        assert exp_spec["execution_order"] == [
            {"idx": 10, "id": "exp_build_canonical_packs"},
            {"idx": 20, "id": "exp_build_rollups_and_gis"},
            {"idx": 30, "id": "exp_assemble_portal_kits_and_map"},
            {"idx": 40, "id": "exp_validate_sandbox_and_publish"},
        ]
        assert exp_spec["run_id_fields"] == [
            "global.overture_release",
            "global.overture_source_dataset",
            "global.active_toi",
            "exp_build_canonical_packs.catalog_version",
        ]
        assert exp_spec["requires_infra_preflight"] is False
        assert exp_spec["requires_overture_preflight"] is False
        assert exp_spec["requires_footprint_preflight"] is False
        assert exp_spec["requires_iso_parent_preflight"] is True

        for parent_dag in ("iso", "infra", "overture"):
            assert get_dag_spec(cfg, parent_dag)["requires_iso_parent_preflight"] is False
        assert len(get_all_dag_stage_ids(cfg)) == 29

        # 2) Fail-Fast guards in core/utils/dag/dag_registry.py
        base_cfg: Dict[str, Any] = dict(cfg)
        for target_dag in ("exports", "iso"):
            missing_flag_cfg = {
                k: v for k, v in base_cfg.items() if k != f"dags.{target_dag}.requires_iso_parent_preflight"
            }
            with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\] \[GLOBAL-ARC-25\]"):
                get_dag_spec(missing_flag_cfg, target_dag)

        for bad_bool in ("true", 1, None):
            bad_bool_cfg = {**base_cfg, "dags.exports.requires_iso_parent_preflight": bad_bool}
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\]"):
                get_dag_spec(bad_bool_cfg, "exports")

        missing_order_cfg = {k: v for k, v in base_cfg.items() if k != "exports_dag.execution_order"}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\] \[GLOBAL-ARC-25\]"):
            get_dag_spec(missing_order_cfg, "exports")

        bad_orders: tuple[Any, ...] = ("not_a_list", {})
        for bad_order in bad_orders:
            bad_order_cfg = {**base_cfg, "exports_dag.execution_order": bad_order}
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\]"):
                get_dag_spec(bad_order_cfg, "exports")

        # 3) config/settings.py:resolve_ini_file_path & EXP_*_override.ini namespacing isolation
        ini_dir = self.tmp_path / "exp_ini"
        ov_dir = self.tmp_path / "exp_override"
        ini_dir.mkdir(parents=True)
        ov_dir.mkdir(parents=True)
        (ini_dir / "global_dags.ini").write_text(
            "; global_dags.ini\n"
            "[dag]\nexecution_order = [{'idx': 15, 'id': 'enrich_gtfs_layer_res12'}]\n"
            "[dags]\nregistry = ['iso', 'exports']\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = ['global.active_toi']\n"
            "requires_infra_preflight = true\nrequires_overture_preflight = true\n"
            "requires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[dags.exports]\nprefix = EXP\norder_key = exports_dag.execution_order\n"
            "run_id_fields = ['global.overture_release', 'global.overture_source_dataset', 'global.active_toi', 'exp_build_canonical_packs.catalog_version']\n"
            "requires_infra_preflight = false\nrequires_overture_preflight = false\n"
            "requires_footprint_preflight = false\nrequires_iso_parent_preflight = true\n"
            "[global]\noutput_base_dir = data/runs\nactive_toi = brussels\ntoi_brussels = [4.22, 50.70, 4.52, 50.93]\n"
            "[enrich_gtfs_layer_res12]\nenabled = true\ndepends_on = []\n",
            encoding="utf-8",
        )
        (ini_dir / "exports_dag.ini").write_text(
            "; exports_dag.ini\n[exports_dag]\nexecution_order = []\n",
            encoding="utf-8",
        )
        (ini_dir / "exp_build_canonical_packs.ini").write_text(
            "; exp_build_canonical_packs.ini\n[exp_build_canonical_packs]\nenabled = true\ncatalog_version = v1.0\n",
            encoding="utf-8",
        )

        assert resolve_ini_file_path(ini_dir, "exp_build_canonical_packs", dag_name="exports") == (
            ini_dir / "exp_build_canonical_packs.ini"
        )
        assert resolve_ini_file_path(ini_dir, "exp_build_canonical_packs", dag_name=None) == (
            ini_dir / "exp_build_canonical_packs.ini"
        )
        assert resolve_ini_file_path(ini_dir, "exp_future_stage", dag_name="exports") == (
            ini_dir / "exp_future_stage.ini"
        )
        assert resolve_ini_file_path(ini_dir, "exp_future_stage", dag_name=None) == (
            ini_dir / "exp_future_stage.ini"
        )
        assert resolve_ini_file_path(ini_dir, "exports_dag", dag_name=None) == (ini_dir / "exports_dag.ini")
        assert resolve_ini_file_path(ini_dir, "custom_stage", dag_name="exports") == (
            ini_dir / "exports_custom_stage.ini"
        )

        ov_iso = ov_dir / "ISO_20261213080000_override.ini"
        ov_exp = ov_dir / "EXP_20261213090000_override.ini"
        ov_iso.write_text("; iso override\n[enrich_gtfs_layer_res12]\nenabled = false\n", encoding="utf-8")
        ov_exp.write_text(
            "; exp override\n[exp_build_canonical_packs]\nenabled = false\ncatalog_version = v1.1\n",
            encoding="utf-8",
        )
        assert get_latest_override_file(ov_dir, dag_prefix="EXP") == ov_exp
        assert get_latest_override_file(ov_dir, dag_prefix="ISO") == ov_iso

        loaded_exp = load_config(ini_dir.as_posix(), override_dir_name=ov_dir.as_posix(), dag_name="exports")
        assert loaded_exp["exp_build_canonical_packs.enabled"] is False
        assert loaded_exp["exp_build_canonical_packs.catalog_version"] == "v1.1"
        assert loaded_exp["enrich_gtfs_layer_res12.enabled"] is True

        loaded_iso = load_config(ini_dir.as_posix(), override_dir_name=ov_dir.as_posix(), dag_name="iso")
        assert loaded_iso["enrich_gtfs_layer_res12.enabled"] is False
        assert loaded_iso["exp_build_canonical_packs.enabled"] is True
        assert loaded_iso["exp_build_canonical_packs.catalog_version"] == "v1.0"

        # 4) dag_run_paths.py inference & partitioning for EXPORTS runs
        exp_run_id = "EXP_20261213T090000_2026-11-18.0_benelux_fr_de_v1.0"
        runs_base = self.tmp_path / "runs"
        assert infer_run_dag(cfg, exp_run_id) == "exports"
        assert get_dag_run_dir(cfg, "exports", exp_run_id, runs_base_dir=runs_base) == (
            runs_base / "exports" / exp_run_id
        )

        # 5) AST / Fractal & INI hygiene guardrails
        reg_tree = ast.parse(Path("core/utils/dag/dag_registry.py").read_text(encoding="utf-8"))
        top_defs = [n for n in reg_tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        all_defs = [n for n in ast.walk(reg_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(top_defs) == 4 and len(all_defs) == 4

        global_dags_lines = Path("config/ini/global_dags.ini").read_text(encoding="utf-8").splitlines()
        assert len(global_dags_lines) <= 118

        exports_ini_path = Path("config/ini/exports_dag.ini")
        assert exports_ini_path.is_file()
        exports_ini_lines = exports_ini_path.read_text(encoding="utf-8").splitlines()
        assert exports_ini_lines[0] == "; config/ini/exports_dag.ini"
        assert any("[GLOBAL-ARC-52]" in ln for ln in exports_ini_lines)
        for ln in exports_ini_lines:
            stripped = ln.strip()
            if stripped and not stripped.startswith((";", "#", "[")):
                assert ";" not in stripped and "#" not in stripped

        # 6) Parent ISO lineage inheritance in ToggleAliasesTool & build_lineage_manifest (0 uccle_churchill leak)
        p_iso_id = "ISO_20261213T155142_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        p_iso_dir = runs_base / "iso" / p_iso_id
        p_iso_dir.mkdir(parents=True, exist_ok=True)
        (p_iso_dir / "lineage_manifest.json").write_text(json.dumps({
            "schema_version": "lineage_v1", "dag_name": "iso", "run_id": p_iso_id,
            "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor",
            "overture_run_id": "OVERTURE_20261213T100000_2026-11-18.0_benelux_border_corridor",
            "active_toi": "benelux_fr_de", "profile": "benelux_fr_de__gtfs_peak",
            "osm_bundle_id": "benelux_fr_de__osm", "drop_date": "2026-12-04",
            "tiles_hash": "t" * 16, "gtfs_bundle_hash": "g" * 16, "osm_graph_hash": "o" * 16,
            "overture_origins_hash": "1" * 16, "overture_targets_hash": "2" * 16, "routing_cfg_hash": "3" * 16,
            "res6_scope": ["861fa4407ffffff"],
        }), encoding="utf-8")
        ov_exp_auto = self.tmp_path / "ov_exp_auto"
        ToggleAliasesTool.generate_override_file(
            {"exp_build_canonical_packs"}, exp_spec["execution_order"], override_dir=ov_exp_auto,
            runs_base_dir=runs_base, dag_name="exports", parent_run_override=p_iso_id,
        )
        cfg_auto = load_config(override_dir_name=ov_exp_auto.as_posix(), dag_name="exports")
        assert cfg_auto["global.overture_source_dataset"] == "benelux_border_corridor" and cfg_auto["global.active_toi"] == "benelux_fr_de"
        assert cfg_auto["global.overture_release"] == "2026-11-18.0" and cfg_auto["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
        assert cfg_auto["global.active_osm_bundle"] == "benelux_fr_de__osm" and cfg_auto["global.active_infra_drop"] == "2026-12-04"
        assert cfg_auto["exp_build_canonical_packs.parent_iso_run"] == p_iso_id
        ov_exp_cli = self.tmp_path / "ov_exp_cli"
        ToggleAliasesTool.generate_override_file(
            {"exp_build_canonical_packs"}, exp_spec["execution_order"], override_dir=ov_exp_cli,
            runs_base_dir=runs_base, dag_name="exports", parent_run_override=p_iso_id, release_override="2026-12-01.0",
        )
        cfg_cli = load_config(override_dir_name=ov_exp_cli.as_posix(), dag_name="exports")
        assert cfg_cli["global.overture_release"] == "2026-12-01.0" and cfg_cli["global.overture_source_dataset"] == "benelux_border_corridor"
        leak_cfg = {**cfg, "global.output_base_dir": runs_base.as_posix(), "global.overture_source_dataset": "uccle_churchill", "global.active_toi": "uccle_churchill", "exp_build_canonical_packs.parent_iso_run": p_iso_id,
                    "global.valhalla_cache_dir": (self.tmp_path / "vc").as_posix(), "global.valhalla_tiles_base_dir": (self.tmp_path / "vt").as_posix(),
                    "global.infra_manifest_path": (self.tmp_path / "im.json").as_posix(), "global.infra_prepared_dir": (self.tmp_path / "ip").as_posix(), "global.gtfs_root_dir": (self.tmp_path / "gtfs").as_posix()}
        exp_lin = build_lineage_manifest(runs_base / "exports/EXP_TEST", leak_cfg, dag_name="exports")
        assert len(exp_lin) == 33 and exp_lin["overture_dataset"] == "benelux_border_corridor" and exp_lin["active_toi"] == "benelux_fr_de"
        assert exp_lin["overture_run_id"] == "OVERTURE_20261213T100000_2026-11-18.0_benelux_border_corridor"
        assert exp_lin["tiles_hash"] == "t" * 16 and exp_lin["gtfs_bundle_hash"] == "g" * 16 and exp_lin["overture_origins_hash"] == "1" * 16 and exp_lin["res6_scope"] == ["861fa4407ffffff"]
