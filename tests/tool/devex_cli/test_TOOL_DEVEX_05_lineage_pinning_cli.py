# tests/tool/devex_cli/test_TOOL_DEVEX_05_lineage_pinning_cli.py

import json
from pathlib import Path

import h3.api.basic_int as h3_int
import pytest

from config.settings import load_config
from core.utils.execution.exec_valhalla_h3_coverage import (
    compute_toi_required_h3_res6,
    parse_pinned_res6_scope,
)
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.make_help import MakeHelpTool
from tools.mixins.toggle_aliases import LineagePinningMixin
from tools.toggle_aliases import ToggleAliasesTool, generate_override_file


class TestToolDevex05LineagePinningCli(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-05], [GLOBAL-CFG-2], [GLOBAL-ARC-14] & [REG-VAL-11] Hermetic CLI lineage pinning & Makefiles tests."""

    def test_TOOL_DEVEX_05_lineage_pinning_cli(self) -> None:
        ini_dir, runs_dir, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text(
            "[global]\n"
            'active_toi = "uccle_churchill"\noverture_release = "2026-10-21.0"\noverture_source_dataset = "uccle_churchill"\n'
            "halo_buffer_km = 0.0\n"
            f'output_base_dir = "{runs_dir.as_posix()}"\n'
            'active_gtfs_profile = "benelux_fr_de__gtfs_peak"\n'
            'gtfs_profiles_cfg_csv = "config/csv/gtfs_profiles_cfg.csv"\n'
            'gtfs_prune_polygons_cfg_csv = "config/csv/gtfs_prune_polygons_cfg.csv"\n'
            'perimeters_toi_cfg_csv = "config/csv/perimeters_toi_cfg.csv"\n'
            'pinned_baseline_run = ""\n'
            'pinned_graph_hash = ""\n'
            'pinned_res6_scope = ""\n'
            "toi_uccle_churchill = [4.3400, 50.8080, 4.3750, 50.8180]\n"
            "toi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n"
            "toi_brussels = [4.2200, 50.7000, 4.5200, 50.9300]\n"
            "[dags]\n"
            'registry = ["iso", "infra"]\n'
            "default_dag = iso\n"
            "[dags.iso]\n"
            "prefix = ISO\n"
            "order_key = dag.execution_order\n"
            'run_id_fields = ["global.overture_release", "global.overture_source_dataset", "global.active_toi"]\nrequires_infra_preflight = true\nrequires_overture_preflight = true\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n'
            "[dags.infra]\n"
            "prefix = INFRA\n"
            "order_key = infra_dag.execution_order\n"
            'run_id_fields = ["global.active_gtfs_profile"]\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n'
            "[infra_dag]\n"
            'execution_order = [{"idx": 5, "id": "infra_prep_gtfs"}]\n',
            encoding="utf-8",
        )
        (ini_dir / "infra_prep_gtfs.ini").write_text("[infra_prep_gtfs]\nenabled = True\ndepends_on = []\n", encoding="utf-8")
        infra_order = [{"idx": 5, "id": "infra_prep_gtfs"}]

        c6_a = h3_int.int_to_str(h3_int.latlng_to_cell(50.8503, 4.3517, 6))
        c6_b = h3_int.int_to_str(h3_int.latlng_to_cell(50.8100, 4.3600, 6))
        c9_bad = h3_int.int_to_str(h3_int.latlng_to_cell(50.8503, 4.3517, 9))
        c11_bad = h3_int.int_to_str(h3_int.latlng_to_cell(50.8503, 4.3517, 11))
        expected_sorted_c6 = sorted({c6_a, c6_b})

        # 1. Unpinned parity: no pinned_* key emitted
        ov_unpinned = generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=self.tmp_path / "ov_unpinned", runs_base_dir=runs_dir,
        )
        txt_unpinned = ov_unpinned.read_text(encoding="utf-8")
        assert "pinned_baseline_run" not in txt_unpinned
        assert "pinned_graph_hash" not in txt_unpinned
        assert "pinned_res6_scope" not in txt_unpinned

        # 2. baseline_run via lineage_manifest.json (by name & direct path; valhalla_graph_hash then tiles_hash fallback)
        base_name = "ISO_20261128T100000_2026-10-21.0_brussels_brussels"
        base_dir = runs_dir / base_name
        base_dir.mkdir(parents=True, exist_ok=True)
        (base_dir / "lineage_manifest.json").write_text(
            json.dumps({
                "schema_version": "lineage_v1", "active_toi": "brussels", "overture_dataset": "brussels",
                "overture_release": "2026-10-21.0", "profile": "benelux_fr_de__gtfs_peak",
                "tiles_hash": "1234567890abcdef", "valhalla_graph_hash": "abcdef0123456789",
                "res6_scope": [c6_b.upper(), c6_a],
            }),
            encoding="utf-8",
        )
        ov_m1_dir = self.tmp_path / "ov_manifest_name"
        generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_m1_dir, runs_base_dir=runs_dir, baseline_run_override=base_name,
        )
        cfg_m1 = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_m1_dir.as_posix(), apply_override=True)
        assert cfg_m1["global.pinned_baseline_run"] == base_name
        assert cfg_m1["global.pinned_graph_hash"] == "abcdef0123456789"
        assert parse_pinned_res6_scope(cfg_m1["global.pinned_res6_scope"]) == expected_sorted_c6
        assert cfg_m1["global.active_toi"] == "brussels"
        assert cfg_m1["global.overture_release"] == "2026-10-21.0"
        assert cfg_m1["global.overture_source_dataset"] == "brussels"
        assert cfg_m1["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"

        direct_dir = self.tmp_path / "direct_baseline_tiles_fallback"
        direct_dir.mkdir(parents=True, exist_ok=True)
        (direct_dir / "lineage_manifest.json").write_text(
            json.dumps({
                "active_toi": "brussels", "overture_dataset": "brussels", "overture_release": "2026-10-21.0",
                "profile": "benelux_fr_de__gtfs_peak", "tiles_hash": "0011223344556677",
                "valhalla_graph_hash": "", "res6_scope": [c6_a],
            }),
            encoding="utf-8",
        )
        ov_m2_dir = self.tmp_path / "ov_manifest_direct"
        generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_m2_dir, runs_base_dir=runs_dir, baseline_run_override=direct_dir.as_posix(),
        )
        cfg_m2 = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_m2_dir.as_posix(), apply_override=True)
        assert cfg_m2["global.pinned_baseline_run"] == direct_dir.as_posix()
        assert cfg_m2["global.pinned_graph_hash"] == "0011223344556677"
        assert parse_pinned_res6_scope(cfg_m2["global.pinned_res6_scope"]) == [c6_a]

        # 3. Explicit CLI overrides take precedence & BBOX guard stays active
        ov_prec_dir = self.tmp_path / "ov_precedence"
        generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_prec_dir, runs_base_dir=runs_dir, baseline_run_override=base_name,
            toi_override="uccle_churchill", dataset_override="brussels", release_override="2026-11-01.0",
            gtfs_profile_override="benelux_fr_de__gtfs_peak", graph_hash_override="DEADBEEF12345678",
            res6_scope_override=f" {c6_a.upper()} ",
        )
        cfg_prec = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_prec_dir.as_posix(), apply_override=True)
        assert cfg_prec["global.active_toi"] == "uccle_churchill"
        assert cfg_prec["global.overture_release"] == "2026-11-01.0"
        assert cfg_prec["global.pinned_graph_hash"] == "deadbeef12345678"
        assert parse_pinned_res6_scope(cfg_prec["global.pinned_res6_scope"]) == [c6_a]

        small_ds_dir = runs_dir / "ISO_small_ds"
        small_ds_dir.mkdir(parents=True, exist_ok=True)
        (small_ds_dir / "lineage_manifest.json").write_text(
            json.dumps({"active_toi": "uccle_churchill", "overture_dataset": "uccle_churchill", "overture_release": "2026-10-21.0"}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_bbox_err", runs_base_dir=runs_dir,
                baseline_run_override="ISO_small_ds", toi_override="brussels",
            )

        # 4. Legacy settings.ini fallback & automatic compute_toi_required_h3_res6 derivation
        legacy_name = "ISO_20261127T204636_2026-10-21.0_brussels_brussels"
        legacy_dir = runs_dir / legacy_name
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "settings.ini").write_text(
            "[global]\nactive_toi = brussels\nactive_gtfs_profile = benelux_fr_de__gtfs_peak\n"
            "[ingest_overture_transit]\noverture_release = 2026-10-21.0\noverture_source_dataset = brussels\n",
            encoding="utf-8",
        )
        ov_leg_dir = self.tmp_path / "ov_legacy"
        generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_leg_dir, runs_base_dir=runs_dir, baseline_run_override=legacy_name,
        )
        cfg_leg = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_leg_dir.as_posix(), apply_override=True)
        exp_bru_tiles = compute_toi_required_h3_res6(cfg_leg, toi_slug="brussels", profile_id_override="benelux_fr_de__gtfs_peak")
        assert cfg_leg["global.active_toi"] == "brussels"
        assert cfg_leg["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
        assert cfg_leg["global.overture_release"] == "2026-10-21.0"
        assert parse_pinned_res6_scope(cfg_leg["global.pinned_res6_scope"]) == exp_bru_tiles

        # 5. Standalone pinning (ISO & INFRA DAGs) with normalization & dedup
        for dag_id, stages_s, order_s in (("iso", {"ingest_overture_transit"}, self.EXECUTION_ORDER), ("infra", {"infra_prep_gtfs"}, infra_order)):
            ov_sa_dir = self.tmp_path / f"ov_standalone_{dag_id}"
            generate_override_file(
                stages_s, order_s, ini_dir_name=ini_dir.as_posix(), override_dir=ov_sa_dir,
                runs_base_dir=runs_dir, dag_name=dag_id, graph_hash_override="  A1B2C3D4E5F60718 ",
                res6_scope_override=f" {c6_b.upper()}, {c6_a} , {c6_b} ",
            )
            cfg_sa = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_sa_dir.as_posix(), apply_override=True, dag_name=dag_id)
            assert cfg_sa["global.pinned_graph_hash"] == "a1b2c3d4e5f60718"
            assert parse_pinned_res6_scope(cfg_sa["global.pinned_res6_scope"]) == expected_sorted_c6

        # 6. Fail-Fast rejections (anti-tautology)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_e1", runs_base_dir=runs_dir, baseline_run_override="ISO_nonexistent")
        empty_run = runs_dir / "ISO_empty_capsule"
        empty_run.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_e2", runs_base_dir=runs_dir, baseline_run_override="ISO_empty_capsule")
        bad_json_run = runs_dir / "ISO_bad_json"
        bad_json_run.mkdir(parents=True, exist_ok=True)
        (bad_json_run / "lineage_manifest.json").write_text("{corrupt_json", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_e3", runs_base_dir=runs_dir, baseline_run_override="ISO_bad_json")
        for bad_scope in ("not_hex", c9_bad, c11_bad, ","):
            with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
                generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_e4", runs_base_dir=runs_dir, res6_scope_override=bad_scope)
        for bad_hash in ("zzzz_bad", "abc"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
                generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_e5", runs_base_dir=runs_dir, graph_hash_override=bad_hash)

        # 7. CLI, Makefiles & MRO wiring
        assert issubclass(ToggleAliasesTool, LineagePinningMixin)
        cli_src = Path("tools/toggle_aliases.py").read_text(encoding="utf-8")
        iso_mk = Path("makefiles/03_dag_iso.mk").read_text(encoding="utf-8")
        infra_mk = Path("makefiles/02_dag_infra.mk").read_text(encoding="utf-8")
        for flag in ("--baseline-run", "--graph-hash", "--res6-scope"):
            assert flag in cli_src and flag in iso_mk and flag in infra_mk
        assert MakeHelpTool(root_dir=Path(".")).validate_makefile_docs() == []
