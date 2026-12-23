# tests/tool/devex_cli/test_TOOL_DEVEX_03_pins_cascade_protection.py

import ast
import contextlib
import io
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict

import pytest

from tests.base_test import BaseGeoETLTest
from tools.clean_datalake import CleanDatalakeTool, main as clean_main
from tools.manage_pins import ManagePinsTool
from tools.mixins.audit_workspace import EXPECTED_MIXIN_SUBDIRS
from tools.mixins.clean_datalake import CleanScannerMixin, CleanWhitelistMixin


class TestToolDevex03PinsCascadeProtection(BaseGeoETLTest):
    """[TOOL-DEVEX-03] [TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Fractal clean_datalake mixins, 5-DAG release/sentinel cascade & beta_pins purge."""

    def test_TOOL_DEVEX_03_pins_cascade_protection(self, caplog: pytest.LogCaptureFixture) -> None:
        # 1) AST/MRO invariants, mixin registry & orchestrator line budget
        assert issubclass(CleanDatalakeTool, (CleanWhitelistMixin, CleanScannerMixin))
        assert "tools/mixins/clean_datalake" in EXPECTED_MIXIN_SUBDIRS
        assert len(Path("tools/clean_datalake.py").read_text(encoding="utf-8").splitlines()) <= 160
        for rel_m, exp_defs in (
            ("tools/mixins/clean_datalake/mixin_clean_whitelist.py", 3),
            ("tools/mixins/clean_datalake/mixin_clean_scanner.py", 4),
        ):
            tree = ast.parse(Path(rel_m).read_text(encoding="utf-8"))
            cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            assert len(cls_nodes) == 1 and cls_nodes[0].bases == []
            fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            assert len(fns) == exp_defs
            assert not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in fns for c in ast.walk(fn))

        # 2) Build realistic 5-DAG Data Lake (active, v1.03 RELEASE, sentinel, kept/unprotected betas, obsolete) + broken sentinel
        sb = self.tmp_path / "pins_cascade_sb"
        data_dir, ov_base = sb / "data", sb / "data/in/overture"
        for d in (
            ov_base / "2026-11-18.0/brussels", ov_base / "2026-10-21.0/brussels", ov_base / "2026-09-01.0/brussels",
            ov_base / "manifests/releases", ov_base / "manifests/revisions",
            data_dir / "in/drops/2026-12-09", data_dir / "in/drops/2026-11-26", data_dir / "in/drops/2026-10-01",
            data_dir / "infra/prepared/2026-12-09", data_dir / "infra/prepared/2026-11-26", data_dir / "infra/prepared/2026-10-01",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__act_osm_00000000",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__pin_osm_22222222",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__obs_osm_99999999",
            data_dir / "infra/valhalla_tiles/act_tiles_000000", data_dir / "infra/valhalla_tiles/pin_tiles_111111", data_dir / "infra/valhalla_tiles/obs_tiles_999999",
            data_dir / "infra/gtfs_patched/act_gtfs_0000000", data_dir / "infra/gtfs_patched/pin_gtfs_3333333", data_dir / "infra/gtfs_patched/obs_gtfs_9999999",
            data_dir / "infra/transit_baseline/act_gtfs_0000000", data_dir / "infra/transit_baseline/pin_gtfs_3333333", data_dir / "infra/transit_baseline/obs_gtfs_9999999",
            data_dir / "infra/manifests/profiles", data_dir / "infra/manifests/revisions", data_dir / "infra/maps",
            data_dir / "runs/overture/OVERTURE_ACT", data_dir / "runs/overture/OVERTURE_PIN",
            data_dir / "runs/overture/OVERTURE_SENT", data_dir / "runs/overture/OVERTURE_OBS",
            data_dir / "runs/infra/INFRA_ACT", data_dir / "runs/infra/INFRA_PIN", data_dir / "runs/infra/INFRA_OBS",
            data_dir / "runs/iso/ISO_ACT", data_dir / "runs/iso/ISO_PIN", data_dir / "runs/iso/ISO_SENT",
            data_dir / "runs/iso/ISO_BETA1", data_dir / "runs/iso/ISO_BETA2", data_dir / "runs/iso/ISO_OBS",
            data_dir / "runs/iso/_archive/ISO_ARCH_OBS",
            data_dir / "runs/exports/EXP_PIN/40_exp_validate_sandbox_and_publish/reports",
            data_dir / "runs/exports/EXP_BETA1", data_dir / "metrics",
            data_dir / "ssot/b736-lot318.4", data_dir / "common/v1.03_b731-lot317.3", data_dir / "isfyou-builder/site_build",
        ):
            d.mkdir(parents=True, exist_ok=True)
            (d / "stub.bin").write_bytes(b"p" * 512)

        os.symlink("2026-11-18.0", ov_base / "active")
        os.symlink("act_tiles_000000", data_dir / "infra/valhalla_tiles/active")
        os.symlink("2026-12-09", data_dir / "infra/prepared/active")
        ov_manifest = {
            "active_release": "2026-11-18.0", "revision_id": "OVERTURE_REV_ACT",
            "datasets": {"brussels": {"derived_run_id": "OVERTURE_ACT"}},
        }
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps(ov_manifest), encoding="utf-8")
        for rname in ("2026-11-18.0.json", "2026-10-21.0.json", "2026-09-01.0.json"):
            (ov_base / "manifests/releases" / rname).write_text(json.dumps({"build_id": "b720-lot312.8", "git_commit": "fd226b23"}), encoding="utf-8")
        (ov_base / "manifests/revisions/OVERTURE_REV_ACT.json").write_text(json.dumps(ov_manifest), encoding="utf-8")

        act_rev = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "v3_cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "act_osm_00000000",
            "tiles_hash": "act_tiles_000000", "gtfs_bundle_hash": "act_gtfs_0000000",
            "revision_id": "REV_ACT", "producer_run_id": "INFRA_ACT", "drop_date": "2026-12-09",
            "active_artifacts": {
                "valhalla_v3_cache": "data/infra/valhalla_cache/benelux_fr_de__osm__act_osm_00000000",
                "valhalla_tiles": "data/infra/valhalla_tiles/act_tiles_000000",
                "gtfs_patched": "data/infra/gtfs_patched/act_gtfs_0000000",
                "transit_baseline": "data/infra/transit_baseline/act_gtfs_0000000",
            },
        }
        pin_rev = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "v3_cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "pin_osm_22222222",
            "tiles_hash": "pin_tiles_111111", "gtfs_bundle_hash": "pin_gtfs_3333333",
            "revision_id": "REV_PIN", "producer_run_id": "INFRA_PIN",
            "overture_release": "2026-10-21.0", "drop_date": "2026-11-26",
            "build_id": "b720-lot312.8", "git_commit": "fd226b23",
            "active_artifacts": {
                "valhalla_v3_cache": "data/infra/valhalla_cache/benelux_fr_de__osm__pin_osm_22222222",
                "valhalla_tiles": "data/infra/valhalla_tiles/pin_tiles_111111",
                "gtfs_patched": "data/infra/gtfs_patched/pin_gtfs_3333333",
                "transit_baseline": "data/infra/transit_baseline/pin_gtfs_3333333",
            },
        }
        obs_rev = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "obs_osm_99999999",
            "tiles_hash": "obs_tiles_999999", "gtfs_bundle_hash": "obs_gtfs_9999999",
            "revision_id": "REV_OBS", "producer_run_id": "INFRA_OBS",
        }
        (data_dir / "infra/manifests/infra_manifest.json").write_text(json.dumps(act_rev), encoding="utf-8")
        (data_dir / "infra/manifests/revisions/REV_ACT.json").write_text(json.dumps(act_rev), encoding="utf-8")
        (data_dir / "infra/manifests/revisions/REV_PIN.json").write_text(json.dumps(pin_rev), encoding="utf-8")
        (data_dir / "infra/manifests/revisions/REV_OBS.json").write_text(json.dumps(obs_rev), encoding="utf-8")

        prov = {"build_id": "b720-lot312.8", "git_commit": "fd226b23"}
        (data_dir / "runs/overture/OVERTURE_PIN/lineage_manifest.json").write_text(json.dumps({"run_id": "OVERTURE_PIN", "overture_release": "2026-10-21.0", **prov}), encoding="utf-8")
        (data_dir / "runs/overture/OVERTURE_SENT/lineage_manifest.json").write_text(json.dumps({"run_id": "OVERTURE_SENT", "overture_release": "2026-11-18.0", **prov}), encoding="utf-8")
        (data_dir / "runs/iso/ISO_PIN/lineage_manifest.json").write_text(json.dumps({
            "run_id": "ISO_PIN", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", "drop_date": "2026-11-26",
            "tiles_hash": "pin_tiles_111111", "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "pin_osm_22222222", "gtfs_bundle_hash": "pin_gtfs_3333333", **prov,
        }), encoding="utf-8")
        (data_dir / "runs/iso/ISO_SENT/lineage_manifest.json").write_text(json.dumps({
            "run_id": "ISO_SENT", "overture_release": "2026-11-18.0", "overture_run_id": "OVERTURE_SENT", "drop_date": "2026-12-09", **prov,
        }), encoding="utf-8")
        (data_dir / "runs/iso/ISO_BETA1/lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_BETA1", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", **prov}), encoding="utf-8")
        (data_dir / "runs/iso/ISO_BETA2/lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_BETA2", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", **prov}), encoding="utf-8")
        (data_dir / "runs/exports/EXP_PIN/lineage_manifest.json").write_text(json.dumps({"run_id": "EXP_PIN", "parent_iso_run_id": "ISO_PIN", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", **prov}), encoding="utf-8")
        (data_dir / "runs/exports/EXP_BETA1/lineage_manifest.json").write_text(json.dumps({"run_id": "EXP_BETA1", "parent_iso_run_id": "ISO_BETA1", "overture_release": "2026-10-21.0", **prov}), encoding="utf-8")
        s40_dir = data_dir / "runs/exports/EXP_PIN/40_exp_validate_sandbox_and_publish"
        (s40_dir / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        (s40_dir / "reports/01_report_exp_validate_sandbox_and_publish.txt").write_text("Status: CERTIFIED_COMMERCIAL | TOI: benelux_fr_de\n", encoding="utf-8")
        verdict_p = sb / "verdict_go.md"
        verdict_p.write_text("# Audit\nVerdict: GO\n", encoding="utf-8")

        cfg: Dict[str, Any] = {
            **self.config, "global.output_base_dir": (data_dir / "runs").as_posix(), "global.overture_base_dir": ov_base.as_posix(),
            "global.overture_manifest_path": (ov_base / "manifests/overture_manifest.json").as_posix(),
            "global.infra_manifest_path": (data_dir / "infra/manifests/infra_manifest.json").as_posix(),
            "global.valhalla_cache_dir": (data_dir / "infra/valhalla_cache").as_posix(),
            "global.valhalla_tiles_base_dir": (data_dir / "infra/valhalla_tiles").as_posix(),
            "global.gtfs_patched_base_dir": (data_dir / "infra/gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (data_dir / "infra/transit_baseline").as_posix(),
            "global.infra_raw_drops_dir": (data_dir / "in/drops").as_posix(),
            "global.infra_prepared_dir": (data_dir / "infra/prepared").as_posix(),
            "global.infra_maps_dir": (data_dir / "infra/maps").as_posix(),
            "global.metrics_dir": (data_dir / "metrics").as_posix(), "global.active_infra_drop": "2026-12-09",
        }
        pin_tool = ManagePinsTool(root_dir=sb, config=cfg)
        pin_tool.pin_release(
            release_id="v1.03",
            targets={"overture_raw": "2026-10-21.0", "overture": "OVERTURE_PIN", "infra": "REV_PIN", "iso": "ISO_PIN", "exports": "EXP_PIN"},
            verdict=verdict_p.as_posix(), build_id="b720-lot312.8", git_commit="fd226b23",
        )
        pin_tool.pin(sentinel="sentinel_uccle_commune", target="ISO_SENT", build_id="b720-lot312.8", git_commit="fd226b23")
        pin_tool.pin_release(release_id="v1.04_beta001", targets={"iso": "ISO_BETA1", "exports": "EXP_BETA1"}, parent="v1.03", build_id="b720-lot312.8", git_commit="fd226b23")
        pin_tool.pin_release(release_id="v1.04_beta002", targets={"iso": "ISO_BETA2"}, parent="v1.03", build_id="b720-lot312.8", git_commit="fd226b23")
        os.symlink("../../runs/iso/ISO_GONE", data_dir / "pins/sentinels/broken_sent")

        # 3) Dry-run: 5-DAG v1.03 + sentinel + kept beta protected; unprotected beta001 queued in beta_pins; WARN [BROKEN_PIN]
        clean_tool = CleanDatalakeTool(root_dir=sb, config=cfg)
        with caplog.at_level(logging.WARNING):
            dry = clean_tool.execute(apply=False, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"], keep_betas=["v1.04_beta002"])
        assert any("WARN [BROKEN_PIN]" in r.message for r in caplog.records)
        prot = dry["protected"]
        static_dirs = tuple((data_dir / d).as_posix() for d in ("ssot", "common", "isfyou-builder"))
        assert {(data_dir / d).as_posix() for d in ("pins", "ssot", "common", "isfyou-builder")}.issubset(set(prot["static_protected"]))
        assert not any(c["path"] == sd or c["path"].startswith(f"{sd}/") for c in dry["candidates"] for sd in static_dirs)
        assert "v1.04_beta002" in prot["kept_betas"] and "v1.04_beta001" not in prot["kept_betas"]
        assert dry["beta_pins_count"] == 1 and dry["pins_index_refreshed"] is False
        assert [b["release_id"] for b in dry["beta_purgeable"]] == ["v1.04_beta001"]
        assert any(b["alias"] == "broken_sent" and b["kind"] == "sentinel" for b in dry["broken_pins"])
        assert {"EXP_PIN", "ISO_PIN", "INFRA_PIN", "OVERTURE_PIN", "OVERTURE_ACT", "ISO_SENT", "OVERTURE_SENT", "ISO_BETA2"}.issubset(set(prot["runs"]))
        assert "ISO_BETA1" not in prot["runs"] and "EXP_BETA1" not in prot["runs"]
        assert "2026-10-21.0" in prot["overture_releases"] and "REV_PIN" in prot["infra_revisions"]
        assert "pin_tiles_111111" in prot["infra_valhalla_tiles"] and "pin_gtfs_3333333" in prot["infra_gtfs"]
        assert "benelux_fr_de__osm__pin_osm_22222222" in prot["infra_valhalla_cache"] and "2026-11-26" in prot["drops"]

        # 4) CLI main() with --keep-betas in JSON & ASCII modes
        buf_json, buf_ascii = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_json):
            assert clean_main(["--data-dir", data_dir.as_posix(), "--strict-active-only", "--keep-betas", "v1.04_beta002", "--json"]) == 0
        j_out = json.loads(buf_json.getvalue())
        assert j_out["beta_pins_count"] == 1 and len(j_out["broken_pins"]) == 1 and len(j_out["beta_purgeable"]) == 1
        with contextlib.redirect_stdout(buf_ascii):
            assert clean_main(["--data-dir", data_dir.as_posix(), "--strict-active-only", "--keep-betas", "v1.04_beta002"]) == 0
        a_out = buf_ascii.getvalue()
        assert "Pinned" in a_out and "v1.03/exports" in a_out and "beta_pins=1" in a_out and "WARN [BROKEN_PIN]" in a_out

        # 5) Apply purge: RELEASE v1.03 (5 DAGs), latest, sentinel, kept beta002 & INDEX.md survive; beta001 + own runs + obsolete purged
        applied = clean_tool.execute(apply=True, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"], keep_betas=["v1.04_beta002"])
        assert applied["mode"] == "apply" and applied["deleted_count"] == applied["candidates_count"] and applied["beta_pins_count"] == 1 and applied["pins_index_refreshed"] is True
        for kept in (
            data_dir / "pins/v1.03", data_dir / "pins/latest", data_dir / "pins/INDEX.md",
            data_dir / "pins/sentinels/sentinel_uccle_commune", data_dir / "pins/v1.04_beta002",
            data_dir / "runs/exports/EXP_PIN", data_dir / "runs/iso/ISO_PIN", data_dir / "runs/infra/INFRA_PIN",
            data_dir / "runs/overture/OVERTURE_PIN", data_dir / "runs/overture/OVERTURE_ACT",
            data_dir / "runs/iso/ISO_SENT", data_dir / "runs/overture/OVERTURE_SENT", data_dir / "runs/iso/ISO_BETA2",
            ov_base / "2026-10-21.0", ov_base / "manifests/releases/2026-10-21.0.json",
            data_dir / "infra/manifests/revisions/REV_PIN.json", data_dir / "infra/valhalla_tiles/pin_tiles_111111",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__pin_osm_22222222",
            data_dir / "infra/gtfs_patched/pin_gtfs_3333333", data_dir / "infra/transit_baseline/pin_gtfs_3333333",
            data_dir / "in/drops/2026-11-26", data_dir / "infra/prepared/2026-11-26",
            data_dir / "ssot/b736-lot318.4/stub.bin", data_dir / "common/v1.03_b731-lot317.3/stub.bin",
            data_dir / "isfyou-builder/site_build/stub.bin",
        ):
            assert kept.exists() or kept.is_symlink(), f"[TOOL-DEVEX-03] Protected artifact missing: {kept}"
        for gone in (
            data_dir / "pins/v1.04_beta001", data_dir / "runs/iso/ISO_BETA1", data_dir / "runs/exports/EXP_BETA1",
            data_dir / "runs/overture/OVERTURE_OBS", ov_base / "2026-09-01.0", ov_base / "manifests/releases/2026-09-01.0.json",
            data_dir / "in/drops/2026-10-01", data_dir / "infra/prepared/2026-10-01",
            data_dir / "infra/manifests/revisions/REV_OBS.json", data_dir / "infra/valhalla_tiles/obs_tiles_999999",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__obs_osm_99999999",
            data_dir / "infra/gtfs_patched/obs_gtfs_9999999", data_dir / "infra/transit_baseline/obs_gtfs_9999999",
            data_dir / "runs/infra/INFRA_OBS", data_dir / "runs/iso/ISO_OBS", data_dir / "runs/iso/_archive/ISO_ARCH_OBS",
        ):
            assert not gone.exists(), f"[TOOL-DEVEX-03] Unprotected artifact survived: {gone}"
        idx_txt = (data_dir / "pins/INDEX.md").read_text(encoding="utf-8")
        active_betas_sec = idx_txt.split("## Active Betas", 1)[1].split("## Sentinels", 1)[0]
        assert "v1.04_beta001" not in active_betas_sec and "v1.04_beta002" in active_betas_sec
        assert "| purge | beta | v1.04_beta001 | PURGED |" in idx_txt

        # 6) Post-unpin of v1.03: entire formerly pinned 5-DAG cascade becomes eligible for purge
        pin_tool.unpin(release="v1.03")
        post = clean_tool.execute(apply=False, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"])
        cand_paths = {c["path"] for c in post["candidates"]}
        for expected_cand in (
            (data_dir / "runs/exports/EXP_PIN").as_posix(), (data_dir / "runs/iso/ISO_PIN").as_posix(),
            (data_dir / "runs/infra/INFRA_PIN").as_posix(), (data_dir / "runs/overture/OVERTURE_PIN").as_posix(),
            (ov_base / "2026-10-21.0").as_posix(), (data_dir / "infra/manifests/revisions/REV_PIN.json").as_posix(),
            (data_dir / "in/drops/2026-11-26").as_posix(),
        ):
            assert expected_cand in cand_paths, f"[TOOL-DEVEX-03] Expected post-unpin candidate missing: {expected_cand}"

        # 7) Orphan legacy data/exports/active symlink without pin does NOT protect EXP_ACTIVE or ISO_EXP_PARENT
        exp_act, iso_exp_p = data_dir / "runs/exports/EXP_ACTIVE", data_dir / "runs/iso/ISO_EXP_PARENT"
        (exp_act / "release_v1.0").mkdir(parents=True, exist_ok=True)
        iso_exp_p.mkdir(parents=True, exist_ok=True)
        (iso_exp_p / "lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_EXP_PARENT", "overture_release": "2026-11-18.0", "drop_date": "2026-12-09"}), encoding="utf-8")
        (exp_act / "lineage_manifest.json").write_text(json.dumps({"parent_iso_run_id": "ISO_EXP_PARENT"}), encoding="utf-8")
        (data_dir / "exports").mkdir(parents=True, exist_ok=True)
        os.symlink("../runs/exports/EXP_ACTIVE/release_v1.0", data_dir / "exports/active")
        act_res = clean_tool.execute(apply=True, strict_active_only=True, include_archives=True, purge_old_drops=True)
        assert "EXP_ACTIVE" not in act_res["protected"]["runs"] and "ISO_EXP_PARENT" not in act_res["protected"]["runs"]
        assert not exp_act.exists() and not iso_exp_p.exists() and not (data_dir / "runs/iso/ISO_PIN").exists()
        assert set(static_dirs).issubset(set(act_res["protected"]["static_protected"]))
        assert all((data_dir / rel).is_file() for rel in ("ssot/b736-lot318.4/stub.bin", "common/v1.03_b731-lot317.3/stub.bin", "isfyou-builder/site_build/stub.bin"))
