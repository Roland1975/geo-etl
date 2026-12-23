# tests/tool/devex_cli/test_TOOL_DEVEX_14_pins_and_resolution.py

import ast, json, logging, os, subprocess, sys
from pathlib import Path
from typing import Any, Dict

import pytest

from config.settings import load_config
from core.utils.dag import (
    collect_pinned_cascade_whitelist as pkg_collect_wl, list_all_pins as pkg_list_pins,
    resolve_pin_path as pkg_resolve_pin, validate_pin_alias as pkg_validate_alias,
)
from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.dag.pin_resolver import (
    BETA_ID_RE, PATCH_RELEASE_ID_RE, PIN_DAG_KEYS, RELEASE_ID_RE, RELEASE_MANIFEST_FILENAME,
    RELEASE_SCHEMA_VERSION, collect_pinned_cascade_whitelist, list_all_pins, resolve_pin_path, validate_pin_alias,
)
from core.utils.utils_dag_routing import (
    collect_pinned_cascade_whitelist as fac_collect_wl, list_all_pins as fac_list_pins,
    resolve_pin_path as fac_resolve_pin, validate_pin_alias as fac_validate_alias,
)
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.inspect_capsule import InspectCapsuleTool
from tools.make_help import MakeHelpTool
from tools.manage_pins import ManagePinsTool
from tools.mixins.toggle_aliases import ParentPinResolverMixin
from tools.toggle_aliases import ToggleAliasesTool, generate_override_file


class TestToolDevex14PinsAndResolution(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-14] [TOOL-DEVEX-05] [GLOBAL-ARC-52] Git-like release_pin_v1, pin:{release|latest}/{dag}, sentinels/, and 5-DAG cascade."""

    def test_TOOL_DEVEX_14_pins_and_resolution(self, caplog: pytest.LogCaptureFixture) -> None:
        # 1. Re-export identity & AST fractal def budgets
        assert validate_pin_alias is pkg_validate_alias is fac_validate_alias
        assert resolve_pin_path is pkg_resolve_pin is fac_resolve_pin
        assert list_all_pins is pkg_list_pins is fac_list_pins
        assert collect_pinned_cascade_whitelist is pkg_collect_wl is fac_collect_wl
        assert PIN_DAG_KEYS == ("overture_raw", "overture", "infra", "iso", "exports")
        assert all(RELEASE_ID_RE.match(v) for v in ("v1.03", "v1.03.01", "v12.34.56"))
        assert not any(RELEASE_ID_RE.match(v) for v in ("v1.3", "v1.03.1", "v1.03.01.01", "v1.03_beta001"))
        assert PATCH_RELEASE_ID_RE.match("v1.03.01") and not PATCH_RELEASE_ID_RE.match("v1.03")
        assert all(BETA_ID_RE.match(v) for v in ("v1.04_beta001", "v1.03.01_beta001"))
        assert not BETA_ID_RE.match("v1.03.01")
        for rel_p, exp_defs in (
            ("core/utils/dag/pin_resolver.py", 4),
            ("core/utils/dag/dag_run_paths.py", 4),
            ("core/utils/utils_dag_routing.py", 0),
        ):
            t = ast.parse(Path(rel_p).read_text(encoding="utf-8"))
            fns = [n for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            assert len(fns) == exp_defs and not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in fns for c in ast.walk(fn))

        # 2. validate_pin_alias (5 DAGs including overture_raw) + Fail-Fast rejects
        assert validate_pin_alias("prod_v1.0-be", dag_name="iso") == "prod_v1.0-be"
        assert validate_pin_alias("rel_nov", dag_name="overture_raw") == "rel_nov"
        for bad_a in ("", "BadUpper", "a/b", "a\\b", "a..b", "with space", ".lead", "-lead", "a" * 65):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                validate_pin_alias(bad_a)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            validate_pin_alias("ok_alias", dag_name="unknown_dag")

        # 3. Seed isolated 5-DAG Data Lake under self.tmp_path (0 mutation of repo data/pins/)
        data_dir = self.tmp_path / "data"
        runs_dir = data_dir / "runs"
        ov_raw = data_dir / "in" / "overture" / "2026-11-18.0"
        ov_raw.mkdir(parents=True)
        (ov_raw / "release_manifest.json").write_text(json.dumps({"release": "2026-11-18.0", "build_id": "b649-lot286.1", "git_commit": "80c8a8ce"}), encoding="utf-8")
        ov_cap = runs_dir / "overture" / "OVERTURE_20261223T010500_2026-11-18.0_benelux_border_corridor"
        ov_cap.mkdir(parents=True)
        (ov_cap / "lineage_manifest.json").write_text(json.dumps({
            "run_id": ov_cap.name, "revision_id": "OVERTURE_REV_20261223", "overture_release": "2026-11-18.0",
            "build_id": "b719-lot312.7", "git_commit": "aaa1111",
        }), encoding="utf-8")
        rev_dir = data_dir / "infra" / "manifests" / "revisions"
        rev_dir.mkdir(parents=True)
        (rev_dir / "REV_20261223_01.json").write_text(json.dumps({
            "revision_id": "REV_20261223_01", "producer_run_id": "INFRA_20261223T013000_be",
            "build_id": "b719-lot312.7", "git_commit": "aaa1111", "overture_release": "2026-11-18.0", "drop_date": "2026-12-09",
            "tiles_hash": "aaaa1111bbbb2222", "osm_bundle_id": "benelux_fr_de", "osm_graph_hash": "cccc3333dddd4444", "gtfs_bundle_hash": "eeee5555ffff6666",
            "active_artifacts": {"valhalla_tiles": "/x/tiles_art", "gtfs_patched": "/x/gtfs_art", "valhalla_v3_cache": "/x/v3_cache_art"},
        }), encoding="utf-8")
        iso_run = runs_dir / "iso" / "ISO_20261223T084600_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        iso_run.mkdir(parents=True)
        (iso_run / "lineage_manifest.json").write_text(json.dumps({
            "run_id": iso_run.name, "build_id": "b719-lot312.7", "git_commit": "aaa1111",
            "active_toi": "benelux_fr_de", "overture_dataset": "benelux_border_corridor", "overture_release": "2026-11-18.0",
            "overture_run_id": ov_cap.name, "profile": "benelux_fr_de__gtfs_peak", "drop_date": "2026-12-09",
            "tiles_hash": "aaaa1111bbbb2222", "valhalla_graph_hash": "aaaa1111bbbb2222",
            "osm_bundle_id": "benelux_fr_de", "osm_graph_hash": "cccc3333dddd4444", "gtfs_bundle_hash": "eeee5555ffff6666",
        }), encoding="utf-8")
        exp_run = runs_dir / "exports" / "EXP_20261223T091900_v1.03"
        (exp_run / "40_exp_validate_sandbox_and_publish" / "reports").mkdir(parents=True)
        (exp_run / "lineage_manifest.json").write_text(json.dumps({
            "run_id": exp_run.name, "build_id": "b719-lot312.7", "git_commit": "aaa1111",
            "parent_iso_run_id": iso_run.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name,
        }), encoding="utf-8")
        (exp_run / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        (exp_run / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt").write_text(
            "STATUS: CERTIFIED_COMMERCIAL\nTOI: benelux_fr_de\n", encoding="utf-8",
        )
        verdict_ok = self.tmp_path / "verdict_go.md"
        verdict_ok.write_text("# Audit\n## VERDICT EXPLICITE : **`GO`**\n", encoding="utf-8")

        exp_patch = runs_dir / "exports" / "EXP_20261223T170000_v1.03.01"
        (exp_patch / "40_exp_validate_sandbox_and_publish" / "reports").mkdir(parents=True)
        (exp_patch / "lineage_manifest.json").write_text(json.dumps({
            "run_id": exp_patch.name, "build_id": "b770-lot326.1", "git_commit": "ddd4444",
            "parent_iso_run_id": iso_run.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_cap.name,
        }), encoding="utf-8")
        (exp_patch / "40_exp_validate_sandbox_and_publish" / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        (exp_patch / "40_exp_validate_sandbox_and_publish" / "reports" / "01_report_exp_validate_sandbox_and_publish.txt").write_text("STATUS: CERTIFIED_COMMERCIAL\nTOI: benelux_fr_de\n", encoding="utf-8")
        exp_patch_beta = runs_dir / "exports" / "EXP_20261223T171000_v1.03.01_beta001"
        exp_patch_beta.mkdir(parents=True)
        (exp_patch_beta / "lineage_manifest.json").write_text(json.dumps({"run_id": exp_patch_beta.name, "build_id": "b770-beta", "git_commit": "eee5555", "parent_iso_run_id": iso_run.name}), encoding="utf-8")

        iso_beta = runs_dir / "iso" / "ISO_20261225T100000_beta"
        iso_beta.mkdir(parents=True)
        (iso_beta / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_beta.name, "build_id": "b720-beta", "git_commit": "bbb2222", "overture_release": "2026-11-18.0"}), encoding="utf-8")
        iso_sent = runs_dir / "iso" / "ISO_20261222T120000_sentinel_uccle"
        iso_sent.mkdir(parents=True)
        (iso_sent / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_sent.name, "build_id": "b710-sent", "git_commit": "ccc3333", "overture_release": "2026-11-18.0"}), encoding="utf-8")

        tool = ManagePinsTool(root_dir=self.tmp_path, config={"global.output_base_dir": runs_dir.as_posix()})
        r_v103 = tool.pin(
            release="v1.03",
            targets={"overture_raw": "2026-11-18.0", "overture": ov_cap.name, "infra": "REV_20261223_01", "iso": iso_run.name, "exports": exp_run.name},
            promotion_mode="E2E_FULL", verdict=verdict_ok.as_posix(),
        )
        assert r_v103["status"] == "RELEASE" and r_v103["latest"] == "v1.03"
        assert r_v103["manifest"]["schema_version"] == RELEASE_SCHEMA_VERSION
        assert (data_dir / "pins" / "v1.03" / RELEASE_MANIFEST_FILENAME).is_file()
        assert not (data_dir / "pins" / "_meta").exists()

        r_patch = tool.pin(
            release="v1.03.01", parent="v1.03", origin_dag="exports", change_reason="svg basemap patch",
            targets={"exports": exp_patch.name}, verdict=verdict_ok.as_posix(),
        )
        assert r_patch["status"] == "RELEASE" and r_patch["latest"] == "v1.03.01"
        assert r_patch["manifest"]["promotion_mode"] == "PATCH_EXPORTS" and r_patch["manifest"]["origin_dag"] == "exports"
        assert r_patch["manifest"]["change_reason"] == "svg basemap patch" and r_patch["manifest"]["own"] == ["exports"]

        r_patch_beta = tool.pin(release="v1.03.01_beta001", parent="v1.03.01", targets={"exports": exp_patch_beta.name})
        assert r_patch_beta["status"] == "BETA" and r_patch_beta["latest"] == "v1.03.01"

        r_beta = tool.pin(release="v1.04_beta001", parent="v1.03", targets={"iso": iso_beta.name})
        assert r_beta["status"] == "BETA" and r_beta["latest"] == "v1.03.01"
        assert r_beta["manifest"]["own"] == ["iso"] and r_beta["manifest"]["inherited"]["overture"] == "v1.03"
        r_sent = tool.pin(sentinel="sentinel_uccle_commune", target=iso_sent.name)
        assert r_sent["sentinel"] == "sentinel_uccle_commune" and not Path(r_sent["raw_target"]).is_absolute()

        # Legacy pin directory on disk must be strictly ignored by inventory and rejected Fail-Fast on resolution
        leg_dir = data_dir / "pins" / "iso"
        leg_dir.mkdir(parents=True, exist_ok=True)
        os.symlink(f"../../runs/iso/{iso_run.name}", leg_dir / "legacy_baseline")

        # 4. Transparent resolution via resolve_pin_path, resolve_run_dir, InspectCapsuleTool & ToggleAliasesTool
        cfg: Dict[str, Any] = dict(self.config)
        assert resolve_run_dir(cfg, run_override="pin:v1.03/iso", runs_base_dir=runs_dir) == iso_run.resolve()
        assert resolve_run_dir(cfg, run_override="pin:v1.03.01/exports", runs_base_dir=runs_dir, dag_name="exports") == exp_patch.resolve()
        assert resolve_run_dir(cfg, run_override="pin:v1.03.01/iso", runs_base_dir=runs_dir) == iso_run.resolve()
        assert resolve_run_dir(cfg, run_override="pin:latest/exports", runs_base_dir=runs_dir, dag_name="exports") == exp_patch.resolve()
        assert resolve_run_dir(cfg, run_override="pin:latest/iso", runs_base_dir=runs_dir) == iso_run.resolve()
        assert resolve_run_dir(cfg, run_override="pin:latest", runs_base_dir=runs_dir, dag_name="iso") == iso_run.resolve()
        assert resolve_run_dir(cfg, run_override="pin:latest/overture_raw", runs_base_dir=runs_dir, dag_name="overture_raw") == ov_raw.resolve()
        assert resolve_run_dir(cfg, run_override="pin:v1.03.01_beta001/exports", runs_base_dir=runs_dir, dag_name="exports") == exp_patch_beta.resolve()
        assert resolve_run_dir(cfg, run_override="pin:v1.04_beta001/iso", runs_base_dir=runs_dir) == iso_beta.resolve()
        assert resolve_run_dir(cfg, run_override="pin:sentinels/sentinel_uccle_commune", runs_base_dir=runs_dir) == iso_sent.resolve()
        all_rows = list_all_pins(data_dir, include_betas=True)
        patch_rows = [r for r in all_rows if r["release_id"] == "v1.03.01"]
        assert len(patch_rows) == 5 and all(r["origin_dag"] == "exports" and r["change_reason"] == "svg basemap patch" for r in patch_rows)
        assert all(r["origin_dag"] is None and r["change_reason"] is None for r in all_rows if r["release_id"] in ("v1.03", "sentinels"))
        for legacy_ref in ("pin:legacy_baseline", "pin:iso/legacy_baseline"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                resolve_run_dir(cfg, run_override=legacy_ref, runs_base_dir=runs_dir)
        assert not any(row["kind"] == "legacy" for row in list_all_pins(data_dir, include_betas=True))
        assert InspectCapsuleTool(root_dir=self.tmp_path, config=cfg).resolve_run_dir(run_override="pin:latest/iso", runs_base_dir=runs_dir) == iso_run.resolve()
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_pin_path("pin:latest", data_dir)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_pin_path("pin:sentinels/sentinel_uccle_commune", data_dir, dag_name="exports")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_run_dir(cfg, run_override="pin:v1.03/infra", runs_base_dir=runs_dir)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"):
            resolve_run_dir(cfg, run_override="pin:v9.99/iso", runs_base_dir=runs_dir)

        ini_dir, _, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text(
            f"[global]\nactive_toi = \"brussels\"\noverture_release = \"2026-11-18.0\"\noverture_source_dataset = \"brussels\"\n"
            f"halo_buffer_km = 0.0\noutput_base_dir = \"{runs_dir.as_posix()}\"\n"
            "active_gtfs_profile = \"benelux_fr_de__gtfs_peak\"\ngtfs_profiles_cfg_csv = \"config/csv/gtfs_profiles_cfg.csv\"\n"
            "gtfs_prune_polygons_cfg_csv = \"config/csv/gtfs_prune_polygons_cfg.csv\"\nperimeters_toi_cfg_csv = \"config/csv/perimeters_toi_cfg.csv\"\n"
            "toi_brussels = [4.2200, 50.7000, 4.5200, 50.9300]\n",
            encoding="utf-8",
        )
        ov_path = generate_override_file(
            {"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(),
            override_dir=self.tmp_path / "ov_pins", runs_base_dir=runs_dir,
            baseline_run_override="pin:latest/iso", parent_run_override="pin:v1.03/iso",
        )
        ov_cfg = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=(self.tmp_path / "ov_pins").as_posix(), apply_override=True)
        assert ov_cfg["global.pinned_baseline_run"] == iso_run.name and ov_cfg["global.parent_iso_run"] == iso_run.name and ov_cfg["global.overture_run_id"] == ov_cap.name
        assert issubclass(ToggleAliasesTool, ParentPinResolverMixin)

        # 5. collect_pinned_cascade_whitelist (5 DAGs + beta_purgeable + keep_betas + sentinels + broken pin warning)
        os.symlink("../../runs/iso/ISO_GONE", data_dir / "pins" / "sentinels" / "broken_sent")
        with caplog.at_level(logging.WARNING):
            casc = collect_pinned_cascade_whitelist(data_dir)
        wl = casc["whitelist"]
        assert {ov_cap.name, iso_run.name, exp_run.name, exp_patch.name, "INFRA_20261223T013000_be", iso_sent.name}.issubset(wl["runs"])
        assert iso_beta.name not in wl["runs"] and exp_patch_beta.name not in wl["runs"]
        assert "2026-11-18.0" in wl["overture_releases"] and "OVERTURE_REV_20261223" in wl["overture_revisions"]
        assert "REV_20261223_01" in wl["infra_revisions"] and "aaaa1111bbbb2222" in wl["infra_valhalla_tiles"]
        assert "benelux_fr_de__cccc3333dddd4444" in wl["infra_valhalla_cache"] and "eeee5555ffff6666" in wl["infra_gtfs"]
        assert {b["release_id"] for b in casc["beta_purgeable"]} == {"v1.03.01_beta001", "v1.04_beta001"}
        assert len(casc["broken_pins"]) == 1 and any("WARN [BROKEN_PIN]" in r.message for r in caplog.records)

        casc_kept = collect_pinned_cascade_whitelist(data_dir, keep_betas=["v1.03.01_beta001", "v1.04_beta001"])
        assert {iso_beta.name, exp_patch_beta.name}.issubset(casc_kept["whitelist"]["runs"]) and casc_kept["beta_purgeable"] == []
        assert len(list_all_pins(data_dir, include_betas=False)) < len(list_all_pins(data_dir, include_betas=True))

        # 6. Autonomous CLI without PYTHONPATH & Makefile surface
        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        cli_h = subprocess.run([sys.executable, "tools/manage_pins.py", "--help"], env=no_pypath, capture_output=True, text=True)
        assert cli_h.returncode == 0 and "backfill" not in cli_h.stdout
        for mk_cmd in (
            ["make", "-n", "pin", "release=v1.04_beta001", "parent=v1.03", "iso=ISO_X"],
            ["make", "-n", "pin", "release=v1.03.01", "parent=v1.03", "origin=exports", "reason=svg basemap patch", "exports=EXP_X"],
            ["make", "-n", "pin", "sentinel=s1", "target=ISO_X"],
            ["make", "-n", "unpin", "release=v1.04_beta001"],
            ["make", "-n", "pins", "release=v1.03", "beta=0", "full=1"],
        ):
            res_mk = subprocess.run(mk_cmd, capture_output=True, text=True)
            assert res_mk.returncode == 0 and "tools/manage_pins.py" in res_mk.stdout
            if "origin=exports" in mk_cmd:
                assert '--origin "exports"' in res_mk.stdout and '--reason "svg basemap patch"' in res_mk.stdout
        assert MakeHelpTool(root_dir=Path(".")).validate_makefile_docs() == []
