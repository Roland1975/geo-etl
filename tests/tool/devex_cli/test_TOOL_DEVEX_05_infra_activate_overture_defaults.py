# tests/tool/devex_cli/test_TOOL_DEVEX_05_infra_activate_overture_defaults.py

import json
from typing import Any, Dict, List, Tuple

import pytest

from config.settings import load_config
from core.utils.dag.overture_preflight_guard import verify_overture_preflight
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.reproduce_script import ReproduceScriptTool
from tools.toggle_aliases import generate_override_file


class TestToolDevex05InfraActivateOvertureDefaults(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-05], [GLOBAL-ARC-52], [GLOBAL-ARC-14], [GLOBAL-DEF-TOI] & [GLOBAL-ARC-25] Hermetic tests for infra-activate Overture defaults."""

    def test_TOOL_DEVEX_05_infra_activate_overture_defaults(self) -> None:
        runs_dir = self.tmp_path / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        infra_order: List[Dict[str, Any]] = [{"idx": 50, "id": "infra_build_routing_pillars"}]
        iso_order: List[Dict[str, Any]] = [{"idx": 15, "id": "enrich_gtfs_layer_res12"}]

        # 1 & 2. Default infra-activate emission on 5 TOIs (ring + typology + brussels) & exact parity with iso-activate
        expected_pairs: Tuple[Tuple[str, str], ...] = (
            ("brussels_ring2_res6", "benelux_border_corridor"),
            ("westhoek_rural_ring1_res6", "benelux_border_corridor"),
            ("benelux_fr_de", "benelux_border_corridor"),
            ("westhoek_rural", "benelux_border_corridor"),
            ("brussels", "brussels"),
        )
        for toi_slug, exp_ds in expected_pairs:
            ov_inf_dir = self.tmp_path / f"ov_inf_{toi_slug}"
            ov_inf = generate_override_file(
                {"infra_build_routing_pillars"}, infra_order, ini_dir_name="ini",
                override_dir=ov_inf_dir, toi_override=toi_slug, runs_base_dir=runs_dir, dag_name="infra",
            )
            txt_inf = ov_inf.read_text(encoding="utf-8")
            assert ov_inf.name.startswith("INFRA_")
            assert "overture_release = active" in txt_inf
            assert f"overture_source_dataset = {exp_ds}" in txt_inf
            cfg_inf = load_config(ini_dir_name="ini", override_dir_name=ov_inf_dir.as_posix(), apply_override=True, dag_name="infra")
            assert cfg_inf["global.overture_release"] == "active"
            assert cfg_inf["global.overture_source_dataset"] == exp_ds

            ov_iso_dir = self.tmp_path / f"ov_iso_{toi_slug}"
            ov_iso = generate_override_file(
                {"enrich_gtfs_layer_res12"}, iso_order, ini_dir_name="ini",
                override_dir=ov_iso_dir, toi_override=toi_slug, runs_base_dir=runs_dir, dag_name="iso",
            )
            assert ov_iso.name.startswith("ISO_")
            cfg_iso = load_config(ini_dir_name="ini", override_dir_name=ov_iso_dir.as_posix(), apply_override=True, dag_name="iso")
            assert cfg_inf["global.overture_source_dataset"] == cfg_iso["global.overture_source_dataset"] == exp_ds
            assert cfg_inf["global.overture_release"] == cfg_iso["global.overture_release"] == "active"

        # 3. Strict bypass when dags.infra.requires_overture_preflight = false in isolated ini_dir
        ini_bypass, runs_bypass, _, _ = self.setup_mock_ini_environment()
        (ini_bypass / "00_global.ini").write_text(
            "[global]\nactive_toi = brussels\noverture_release = 2026-11-18.0\noverture_source_dataset = uccle_churchill\n"
            f'halo_buffer_km = 0.0\noutput_base_dir = "{runs_bypass.as_posix()}"\nactive_gtfs_profile = "benelux_fr_de__gtfs_peak"\n'
            'osm_release = "2026-12-09"\ntoi_brussels = [4.2200, 50.7000, 4.5200, 50.9300]\n'
            "[dags]\nregistry = [\"iso\", \"infra\"]\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\n"
            'run_id_fields = ["global.overture_release", "global.overture_source_dataset", "global.active_toi"]\n'
            "requires_infra_preflight = true\nrequires_overture_preflight = true\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            "[dags.infra]\nprefix = INFRA\norder_key = infra_dag.execution_order\n"
            'run_id_fields = ["global.osm_release", "global.active_gtfs_profile", "global.active_toi"]\n'
            "requires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n"
            '[infra_dag]\nexecution_order = [{"idx": 50, "id": "infra_build_routing_pillars"}]\n',
            encoding="utf-8",
        )
        (ini_bypass / "infra_build_routing_pillars.ini").write_text("[infra_build_routing_pillars]\nenabled = True\ndepends_on = []\n", encoding="utf-8")
        ov_bypass = generate_override_file(
            {"infra_build_routing_pillars"}, infra_order, ini_dir_name=ini_bypass.as_posix(),
            override_dir=self.tmp_path / "ov_bypass_off", runs_base_dir=runs_bypass, dag_name="infra",
        )
        txt_bypass = ov_bypass.read_text(encoding="utf-8")
        assert "overture_source_dataset" not in txt_bypass and "overture_release" not in txt_bypass

        ov_bypass_cli = generate_override_file(
            {"infra_build_routing_pillars"}, infra_order, ini_dir_name=ini_bypass.as_posix(),
            override_dir=self.tmp_path / "ov_bypass_cli", runs_base_dir=runs_bypass, dag_name="infra",
            dataset_override="brussels", release_override="2026-11-18.0",
        )
        txt_bypass_cli = ov_bypass_cli.read_text(encoding="utf-8")
        assert "overture_source_dataset = brussels" in txt_bypass_cli and "overture_release = 2026-11-18.0" in txt_bypass_cli

        # 4. Precedence of explicit CLI overrides (dataset=, release=) and baseline_run= (via lineage_manifest.json)
        base_name = "ISO_20261221T100000_2026-11-18.0_benelux_border_corridor_brussels"
        base_dir = runs_dir / "iso" / base_name
        base_dir.mkdir(parents=True, exist_ok=True)
        (base_dir / "lineage_manifest.json").write_text(
            json.dumps({
                "schema_version": "lineage_v1", "active_toi": "brussels",
                "overture_dataset": "benelux_border_corridor", "overture_release": "2026-11-18.0",
                "profile": "benelux_fr_de__gtfs_peak", "tiles_hash": "abcdef0123456789",
            }),
            encoding="utf-8",
        )
        ov_base_dir = self.tmp_path / "ov_inf_baseline"
        generate_override_file(
            {"infra_build_routing_pillars"}, infra_order, ini_dir_name="ini", override_dir=ov_base_dir,
            runs_base_dir=runs_dir, dag_name="infra", baseline_run_override=base_name,
        )
        cfg_base = load_config(ini_dir_name="ini", override_dir_name=ov_base_dir.as_posix(), apply_override=True, dag_name="infra")
        assert cfg_base["global.overture_source_dataset"] == "benelux_border_corridor"
        assert cfg_base["global.overture_release"] == "2026-11-18.0"

        ov_cli_dir = self.tmp_path / "ov_inf_cli_prec"
        generate_override_file(
            {"infra_build_routing_pillars"}, infra_order, ini_dir_name="ini", override_dir=ov_cli_dir,
            runs_base_dir=runs_dir, dag_name="infra", baseline_run_override=base_name,
            dataset_override="brussels", release_override="2026-12-01.0",
        )
        cfg_cli = load_config(ini_dir_name="ini", override_dir_name=ov_cli_dir.as_posix(), apply_override=True, dag_name="infra")
        assert cfg_cli["global.overture_source_dataset"] == "brussels"
        assert cfg_cli["global.overture_release"] == "2026-12-01.0"

        # 5. Automatic propagation in ReproduceScriptTool.resolve_forward_context
        for toi_slug, exp_ds in expected_pairs:
            fwd_ctx = ReproduceScriptTool.resolve_forward_context(self.config, self.tmp_path, toi=toi_slug)
            assert fwd_ctx["dataset"] == exp_ds, f"Unexpected forward dataset for {toi_slug}: {fwd_ctx['dataset']}"

        # 6. Fail-Fast preservation (empty overture_release, unknown dataset, BBOX truncation, verify_overture_preflight)
        ini_empty_rel = self.tmp_path / "ini_empty_rel"
        ini_empty_rel.mkdir(parents=True, exist_ok=True)
        (ini_empty_rel / "00_global.ini").write_text(
            (ini_bypass / "00_global.ini").read_text(encoding="utf-8")
            .replace("overture_release = 2026-11-18.0", 'overture_release = ""')
            .replace("requires_overture_preflight = false", "requires_overture_preflight = true"),
            encoding="utf-8",
        )
        (ini_empty_rel / "infra_build_routing_pillars.ini").write_text("[infra_build_routing_pillars]\nenabled = True\ndepends_on = []\n", encoding="utf-8")
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\] \[GLOBAL-CFG-2\]"):
            generate_override_file(
                {"infra_build_routing_pillars"}, infra_order, ini_dir_name=ini_empty_rel.as_posix(),
                override_dir=self.tmp_path / "ov_err_empty_rel", runs_base_dir=runs_bypass, dag_name="infra",
            )

        with pytest.raises(KeyError, match=r"\[GLOBAL-CFG-2\] \[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"infra_build_routing_pillars"}, infra_order, ini_dir_name="ini",
                override_dir=self.tmp_path / "ov_err_unk_ds", toi_override="brussels_ring2_res6",
                dataset_override="unknown_ds", runs_base_dir=runs_dir, dag_name="infra",
            )

        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\] \[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"infra_build_routing_pillars"}, infra_order, ini_dir_name="ini",
                override_dir=self.tmp_path / "ov_err_bbox", toi_override="brussels_ring2_res6",
                dataset_override="brussels", runs_base_dir=runs_dir, dag_name="infra",
            )

        ov_tmp = self.tmp_path / "overture_isolated"
        (ov_tmp / "2026-11-18.0").mkdir(parents=True, exist_ok=True)
        (ov_tmp / "manifests").mkdir(parents=True, exist_ok=True)
        (ov_tmp / "active").symlink_to(ov_tmp / "2026-11-18.0")
        (ov_tmp / "manifests/overture_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v3", "active_release": "2026-11-18.0", "datasets": {}}),
            encoding="utf-8",
        )
        for case_tag, ds_ov, rel_ov in (("datalake_missing", "datalake", None), ("release_missing", None, "2099-01-01.0")):
            ov_pf_dir = self.tmp_path / f"ov_pf_{case_tag}"
            generate_override_file(
                {"infra_build_routing_pillars"}, infra_order, ini_dir_name="ini",
                override_dir=ov_pf_dir, toi_override="brussels_ring2_res6",
                dataset_override=ds_ov, release_override=rel_ov, runs_base_dir=runs_dir, dag_name="infra",
            )
            merged_pf = load_config(ini_dir_name="ini", override_dir_name=ov_pf_dir.as_posix(), apply_override=True, dag_name="infra")
            merged_pf["global.overture_base_dir"] = ov_tmp.as_posix()
            merged_pf["global.overture_manifest_path"] = (ov_tmp / "manifests/overture_manifest.json").as_posix()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\] \[REG-DL-03\]"):
                verify_overture_preflight(merged_pf, ["infra_build_routing_pillars"])
