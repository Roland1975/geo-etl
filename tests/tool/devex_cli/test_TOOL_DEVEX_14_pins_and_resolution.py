# tests/tool/devex_cli/test_TOOL_DEVEX_14_pins_and_resolution.py

import ast
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict

import pytest

from config.settings import load_config
from core.utils.dag import (
    collect_pinned_cascade_whitelist as pkg_collect_wl,
    list_all_pins as pkg_list_pins,
    resolve_pin_path as pkg_resolve_pin,
    validate_pin_alias as pkg_validate_alias,
)
from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.dag.pin_resolver import (
    collect_pinned_cascade_whitelist,
    list_all_pins,
    resolve_pin_path,
    validate_pin_alias,
)
from core.utils.utils_dag_routing import (
    collect_pinned_cascade_whitelist as fac_collect_wl,
    list_all_pins as fac_list_pins,
    resolve_pin_path as fac_resolve_pin,
    validate_pin_alias as fac_validate_alias,
)
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.inspect_capsule import InspectCapsuleTool
from tools.make_help import MakeHelpTool
from tools.manage_pins import ManagePinsTool
from tools.mixins.toggle_aliases import ParentPinResolverMixin
from tools.toggle_aliases import ToggleAliasesTool, generate_override_file


class TestToolDevex14PinsAndResolution(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-14] [TOOL-DEVEX-05] [GLOBAL-ARC-52] Pins socle, manage_pins CLI, transparent pin:{alias} & cascade whitelist."""

    def test_TOOL_DEVEX_14_pins_and_resolution(self, caplog: pytest.LogCaptureFixture) -> None:
        # 1. Re-export identity & AST fractal def budgets
        assert validate_pin_alias is pkg_validate_alias is fac_validate_alias
        assert resolve_pin_path is pkg_resolve_pin is fac_resolve_pin
        assert list_all_pins is pkg_list_pins is fac_list_pins
        assert collect_pinned_cascade_whitelist is pkg_collect_wl is fac_collect_wl
        for rel_p, exp_defs in (
            ("core/utils/dag/pin_resolver.py", 4),
            ("core/utils/dag/dag_run_paths.py", 4),
            ("core/utils/utils_dag_routing.py", 0),
        ):
            t = ast.parse(Path(rel_p).read_text(encoding="utf-8"))
            assert sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(t)) == exp_defs
        mix_t = ast.parse(Path("tools/mixins/toggle_aliases/mixin_parent_pin_resolver.py").read_text(encoding="utf-8"))
        mix_cls = [n for n in mix_t.body if isinstance(n, ast.ClassDef)]
        assert len(mix_cls) == 1 and mix_cls[0].bases == []
        mix_fns = [n for n in ast.walk(mix_t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(mix_fns) == 3 and not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in mix_fns for c in ast.walk(fn))

        # 2. validate_pin_alias: valid + Fail-Fast rejects
        assert validate_pin_alias("prod_v1.0-be", dag_name="iso") == "prod_v1.0-be"
        for bad_a in ("", "BadUpper", "a/b", "a\\b", "a..b", "with space", ".lead", "-lead", "a" * 65):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                validate_pin_alias(bad_a)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            validate_pin_alias("ok_alias", dag_name="unknown_dag")

        # 3. ManagePinsTool: relative atomic symlink, force, confinement, active deref, list, unpin, CLI --help
        data_dir = self.tmp_path / "data"
        ov_rel_dir = data_dir / "in" / "overture" / "2026-11-18.0"
        ov_rel_dir.mkdir(parents=True)
        (ov_rel_dir / "stub.bin").write_bytes(b"0" * 128)
        (ov_rel_dir / "release_manifest.json").write_text(
            json.dumps({"release": "2026-11-18.0", "build_id": "b649-lot286.1", "git_commit": "80c8a8ce"}), encoding="utf-8"
        )
        os.symlink("2026-11-18.0", data_dir / "in" / "overture" / "active")
        rev_dir = data_dir / "infra" / "manifests" / "revisions"
        rev_dir.mkdir(parents=True)
        rev_file = rev_dir / "REV_20261212_01.json"
        rev_file.write_text(json.dumps({
            "revision_id": "REV_20261212_01", "producer_run_id": "INFRA_20261212T010000_be",
            "build_id": "b550-lot252.1", "git_commit": "1111aaaa",
            "overture_release": "2026-11-18.0", "drop_date": "2026-12-01",
            "tiles_hash": "aaaa1111bbbb2222", "osm_bundle_id": "benelux_fr_de",
            "osm_graph_hash": "cccc3333dddd4444", "gtfs_bundle_hash": "eeee5555ffff6666",
            "active_artifacts": {"valhalla_tiles": "/x/tiles_art", "gtfs_patched": "/x/gtfs_art", "valhalla_v3_cache": "/x/v3_cache_art"},
        }), encoding="utf-8")
        iso_run = data_dir / "runs" / "iso" / "ISO_20261212T120000_2026-11-18.0_brussels_brussels"
        iso_run.mkdir(parents=True)
        (iso_run / "lineage_manifest.json").write_text(json.dumps({
            "run_id": iso_run.name, "build_id": "b551-lot253.0", "git_commit": "2222bbbb",
            "active_toi": "brussels", "overture_dataset": "brussels", "overture_release": "2026-11-18.0",
            "profile": "benelux_fr_de__gtfs_peak", "drop_date": "2026-12-01", "tiles_hash": "aaaa1111bbbb2222",
            "valhalla_graph_hash": "aaaa1111bbbb2222", "osm_bundle_id": "benelux_fr_de",
            "osm_graph_hash": "cccc3333dddd4444", "gtfs_bundle_hash": "eeee5555ffff6666",
        }), encoding="utf-8")
        exp_run = data_dir / "runs" / "exports" / "EXP_20261212T150000_v1"
        exp_run.mkdir(parents=True)
        (exp_run / "lineage_manifest.json").write_text(
            json.dumps({"run_id": exp_run.name, "build_id": "b552-lot254.0", "git_commit": "3333cccc", "parent_iso_run_id": iso_run.name}),
            encoding="utf-8",
        )
        outside = self.tmp_path / "outside_target"
        outside.mkdir()

        tool = ManagePinsTool(root_dir=self.tmp_path, config={"global.output_base_dir": (data_dir / "runs").as_posix()})
        r_ov = tool.pin("overture", "rel_active", "active")
        assert not Path(r_ov["raw_target"]).is_absolute() and Path(r_ov["resolved_path"]) == ov_rel_dir.resolve()
        with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin("overture", "rel_active", "active", force=False)
        assert tool.pin("overture", "rel_active", "2026-11-18.0", force=True)["target_rel"] == "in/overture/2026-11-18.0"
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin("iso", "missing_t", "ISO_NONEXISTENT")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            tool.pin("iso", "escape_t", outside.as_posix())

        tool.pin("iso", "prod_v1", iso_run.name)
        tool.pin("infra", "rev_v1", "REV_20261212_01")
        tool.pin("exports", "kit_v1", exp_run.name)
        broken_link = data_dir / "pins" / "iso" / "broken_v1"
        os.symlink("../../runs/iso/ISO_GONE", broken_link)
        listed = tool.execute(action="list")
        by_alias = {(r["dag"], r["alias"]): r for r in listed}
        assert by_alias[("iso", "prod_v1")]["status"] == "OK" and "rel=2026-11-18.0" in by_alias[("iso", "prod_v1")]["lineage_chain"]
        assert by_alias[("iso", "broken_v1")]["status"] == "BROKEN" and by_alias[("infra", "rev_v1")]["status"] == "OK"

        # 4. Transparent resolution via resolve_run_dir & InspectCapsuleTool.resolve_run_dir
        cfg: Dict[str, Any] = dict(self.config)
        runs_dir = data_dir / "runs"
        assert resolve_run_dir(cfg, run_override="pin:prod_v1", runs_base_dir=runs_dir) == iso_run.resolve()
        assert resolve_run_dir(cfg, run_override="pin:iso/prod_v1", runs_base_dir=runs_dir) == iso_run.resolve()
        assert resolve_run_dir(cfg, run_override="prod_v1", runs_base_dir=runs_dir) == iso_run.resolve()
        inspector = InspectCapsuleTool(root_dir=self.tmp_path, config=cfg)
        assert inspector.resolve_run_dir(run_override="pin:prod_v1", runs_base_dir=runs_dir) == iso_run.resolve()
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_run_dir(cfg, run_override="pin:does_not_exist", runs_base_dir=runs_dir)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_run_dir(cfg, run_override="pin:broken_v1", runs_base_dir=runs_dir)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_run_dir(cfg, run_override="pin:infra/rev_v1", runs_base_dir=runs_dir)
        abs_link = data_dir / "pins" / "iso" / "abs_bad"
        os.symlink(outside.as_posix(), abs_link)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_run_dir(cfg, run_override="pin:abs_bad", runs_base_dir=runs_dir)
        abs_link.unlink()
        tool.pin("overture", "dup_alias", "2026-11-18.0")
        tool.pin("iso", "dup_alias", iso_run.name)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*Ambiguous"):
            resolve_run_dir(cfg, run_override="pin:dup_alias", runs_base_dir=runs_dir)
        tool.unpin("overture", "dup_alias")
        tool.unpin("iso", "dup_alias")

        # 5. ParentPinResolverMixin & ToggleAliasesTool (--baseline-run & --parent-run)
        ini_dir, _mock_runs, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text(
            "[global]\nactive_toi = \"brussels\"\noverture_release = \"2026-11-18.0\"\noverture_source_dataset = \"brussels\"\n"
            f"halo_buffer_km = 0.0\noutput_base_dir = \"{runs_dir.as_posix()}\"\n"
            "active_gtfs_profile = \"benelux_fr_de__gtfs_peak\"\ngtfs_profiles_cfg_csv = \"config/csv/gtfs_profiles_cfg.csv\"\n"
            "gtfs_prune_polygons_cfg_csv = \"config/csv/gtfs_prune_polygons_cfg.csv\"\nperimeters_toi_cfg_csv = \"config/csv/perimeters_toi_cfg.csv\"\n"
            "toi_brussels = [4.2200, 50.7000, 4.5200, 50.9300]\n",
            encoding="utf-8",
        )
        ov_dir = self.tmp_path / "ov_pins"
        ov_path = generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_dir, runs_base_dir=runs_dir,
            baseline_run_override="pin:prod_v1", parent_run_override="pin:iso/prod_v1",
        )
        ov_cfg = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_dir.as_posix(), apply_override=True)
        assert ov_cfg["global.pinned_baseline_run"] == iso_run.name and ov_cfg["global.parent_iso_run"] == iso_run.name
        assert issubclass(ToggleAliasesTool, ParentPinResolverMixin)
        assert "--parent-run" in Path("tools/toggle_aliases.py").read_text(encoding="utf-8")
        ParentPinResolverMixin.inject_parent_run_into_override(ov_path, iso_run, execution_order=[{"id": "exp_build_canonical_packs"}])
        assert "[exp_build_canonical_packs]" in ov_path.read_text(encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            generate_override_file(
                {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_bad", runs_base_dir=runs_dir, parent_run_override="pin:ghost_pin",
            )

        # 6. collect_pinned_cascade_whitelist & unpin broken/valid
        with caplog.at_level(logging.WARNING):
            casc = collect_pinned_cascade_whitelist(data_dir)
        wl = casc["whitelist"]
        assert exp_run.name in wl["runs"] and iso_run.name in wl["runs"] and "INFRA_20261212T010000_be" in wl["runs"]
        assert "2026-11-18.0" in wl["overture_releases"] and "REV_20261212_01" in wl["infra_revisions"]
        assert "aaaa1111bbbb2222" in wl["infra_valhalla_tiles"] and "tiles_art" in wl["infra_valhalla_tiles"]
        assert "benelux_fr_de__cccc3333dddd4444" in wl["infra_valhalla_cache"] and "v3_cache_art" in wl["infra_valhalla_cache"]
        assert "eeee5555ffff6666" in wl["infra_gtfs"] and "gtfs_art" in wl["infra_gtfs"] and "2026-12-01" in wl["drops"]
        assert len(casc["broken_pins"]) == 1 and any("WARN [BROKEN_PIN]" in r.message for r in caplog.records)
        assert tool.unpin("iso", "broken_v1")["alias"] == "broken_v1" and not broken_link.is_symlink()
        assert tool.unpin("iso", "prod_v1")["alias"] == "prod_v1"

        # 6b. Option B coexistence (commercial_v1_0 intact + commercial_v1_01 parallel) & dual transitive protection
        tool.unpin("infra", "rev_v1")
        tool.unpin("exports", "kit_v1")
        rev_v101 = rev_dir / "REV_20261220_02.json"
        rev_v101.write_text(json.dumps({
            "revision_id": "REV_20261220_02", "producer_run_id": "INFRA_20261220T164242_be",
            "build_id": "b668-lot294.1", "git_commit": "c9cbdeba",
            "overture_release": "2026-11-18.0", "drop_date": "2026-12-09",
            "tiles_hash": "1111aaaa2222bbbb", "osm_bundle_id": "benelux_fr_de",
            "osm_graph_hash": "3333cccc4444dddd", "gtfs_bundle_hash": "5555eeee6666ffff",
        }), encoding="utf-8")
        iso_run_v101 = data_dir / "runs" / "iso" / "ISO_20261220T232422_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        iso_run_v101.mkdir(parents=True)
        (iso_run_v101 / "lineage_manifest.json").write_text(json.dumps({
            "run_id": iso_run_v101.name, "build_id": "b668-lot294.1", "git_commit": "c9cbdeba",
            "active_toi": "benelux_fr_de", "overture_dataset": "benelux_border_corridor",
            "overture_release": "2026-11-18.0", "profile": "benelux_fr_de__gtfs_peak",
            "drop_date": "2026-12-09", "tiles_hash": "1111aaaa2222bbbb", "valhalla_graph_hash": "1111aaaa2222bbbb",
            "osm_bundle_id": "benelux_fr_de", "osm_graph_hash": "3333cccc4444dddd", "gtfs_bundle_hash": "5555eeee6666ffff",
        }), encoding="utf-8")
        exp_run_v101 = data_dir / "runs" / "exports" / "EXP_20261221T000011_v1.01"
        exp_run_v101.mkdir(parents=True)
        (exp_run_v101 / "lineage_manifest.json").write_text(
            json.dumps({"run_id": exp_run_v101.name, "build_id": "b668-lot294.1", "git_commit": "c9cbdeba", "parent_iso_run_id": iso_run_v101.name}),
            encoding="utf-8",
        )
        assert validate_pin_alias("commercial_v1_01", dag_name="exports") == "commercial_v1_01"
        tool.pin("exports", "commercial_v1_0", exp_run.name)
        v10_link = data_dir / "pins" / "exports" / "commercial_v1_0"
        v10_origin_p = data_dir / "pins" / "_meta" / "exports" / "commercial_v1_0" / "pin_origin.json"
        v10_raw_before, v10_origin_before = os.readlink(v10_link), v10_origin_p.read_text(encoding="utf-8")
        tool.pin("exports", "commercial_v1_01", exp_run_v101.name)
        assert os.readlink(v10_link) == v10_raw_before and v10_origin_p.read_text(encoding="utf-8") == v10_origin_before
        assert resolve_run_dir(cfg, run_override="pin:commercial_v1_0", runs_base_dir=runs_dir, dag_name="exports") == exp_run.resolve()
        assert resolve_run_dir(cfg, run_override="pin:exports/commercial_v1_01", runs_base_dir=runs_dir, dag_name="exports") == exp_run_v101.resolve()
        casc_dual = collect_pinned_cascade_whitelist(data_dir)
        wl_dual = casc_dual["whitelist"]
        assert casc_dual["broken_pins"] == []
        assert {exp_run.name, exp_run_v101.name, iso_run.name, iso_run_v101.name, "INFRA_20261212T010000_be", "INFRA_20261220T164242_be"} <= wl_dual["runs"]
        assert {"REV_20261212_01", "REV_20261220_02"} <= wl_dual["infra_revisions"]
        assert {"aaaa1111bbbb2222", "1111aaaa2222bbbb"} <= wl_dual["infra_valhalla_tiles"]
        assert {"benelux_fr_de__cccc3333dddd4444", "benelux_fr_de__3333cccc4444dddd"} <= wl_dual["infra_valhalla_cache"]
        assert {"eeee5555ffff6666", "5555eeee6666ffff"} <= wl_dual["infra_gtfs"]
        assert {"2026-12-01", "2026-12-09"} <= wl_dual["drops"]

        # 7. Autonomous CLI without PYTHONPATH & Makefile surface
        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        cli_h = subprocess.run([sys.executable, "tools/manage_pins.py", "--help"], env=no_pypath, capture_output=True, text=True)
        assert cli_h.returncode == 0
        for mk_cmd in (["make", "-n", "pin", "dag=iso", "alias=a", "target=b"], ["make", "-n", "unpin", "dag=iso", "alias=a"], ["make", "-n", "pins"]):
            res_mk = subprocess.run(mk_cmd, capture_output=True, text=True)
            assert res_mk.returncode == 0 and "tools/manage_pins.py" in res_mk.stdout
        assert MakeHelpTool(root_dir=Path(".")).validate_makefile_docs() == []
