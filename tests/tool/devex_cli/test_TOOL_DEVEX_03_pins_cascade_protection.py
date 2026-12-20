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
from tools.mixins.audit_workspace.mixin_stray_scanner import EXPECTED_MIXIN_SUBDIRS
from tools.mixins.clean_datalake import CleanScannerMixin, CleanWhitelistMixin


class TestToolDevex03PinsCascadeProtection(BaseGeoETLTest):
    """[TOOL-DEVEX-03] [TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Fractal clean_datalake mixins & transitive pin cascade protection."""

    def test_TOOL_DEVEX_03_pins_cascade_protection(self, caplog: pytest.LogCaptureFixture) -> None:
        # 1) AST/MRO invariants, mixin registry & orchestrator line budget
        assert issubclass(CleanDatalakeTool, (CleanWhitelistMixin, CleanScannerMixin))
        assert "tools/mixins/clean_datalake" in EXPECTED_MIXIN_SUBDIRS
        assert len(Path("tools/clean_datalake.py").read_text(encoding="utf-8").splitlines()) <= 140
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

        # 2) Build realistic Data Lake with 3 strata (active, exports-pinned cascade, obsolete) + broken pin
        sb = self.tmp_path / "pins_cascade_sb"
        data_dir = sb / "data"
        ov_base = data_dir / "in/overture"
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
            data_dir / "runs/infra/INFRA_ACT", data_dir / "runs/infra/INFRA_PIN", data_dir / "runs/infra/INFRA_OBS",
            data_dir / "runs/iso/ISO_ACT", data_dir / "runs/iso/ISO_PIN", data_dir / "runs/iso/ISO_OBS", data_dir / "runs/iso/_archive/ISO_ARCH_OBS",
            data_dir / "runs/exports/EXP_PIN", data_dir / "metrics",
        ):
            d.mkdir(parents=True, exist_ok=True)
            (d / "stub.bin").write_bytes(b"p" * 512)

        os.symlink("2026-11-18.0", ov_base / "active")
        os.symlink("act_tiles_000000", data_dir / "infra/valhalla_tiles/active")
        os.symlink("2026-12-09", data_dir / "infra/prepared/active")
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps({"active_release": "2026-11-18.0", "revision_id": "OVERTURE_REV_ACT"}), encoding="utf-8")
        for rname in ("2026-11-18.0.json", "2026-10-21.0.json", "2026-09-01.0.json"):
            (ov_base / "manifests/releases" / rname).write_text("{}", encoding="utf-8")
        (ov_base / "manifests/revisions/OVERTURE_REV_ACT.json").write_text("{}", encoding="utf-8")

        act_rev = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "v3_cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "act_osm_00000000",
            "tiles_hash": "act_tiles_000000", "gtfs_bundle_hash": "act_gtfs_0000000",
            "revision_id": "REV_ACT", "producer_run_id": "INFRA_ACT",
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
        (data_dir / "runs/iso/ISO_PIN/lineage_manifest.json").write_text(json.dumps({
            "run_id": "ISO_PIN", "overture_release": "2026-10-21.0", "drop_date": "2026-11-26",
            "tiles_hash": "pin_tiles_111111", "osm_bundle_id": "benelux_fr_de__osm",
            "osm_graph_hash": "pin_osm_22222222", "gtfs_bundle_hash": "pin_gtfs_3333333",
        }), encoding="utf-8")
        (data_dir / "runs/exports/EXP_PIN/lineage_manifest.json").write_text(
            json.dumps({"run_id": "EXP_PIN", "build_id": "b550-lot252.3", "git_commit": "e5c79abf", "parent_iso_run_id": "ISO_PIN"}),
            encoding="utf-8",
        )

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
        pin_tool.pin("exports", "release_v1", "EXP_PIN")
        broken_dir = data_dir / "pins/iso"
        broken_dir.mkdir(parents=True, exist_ok=True)
        os.symlink("../../runs/iso/ISO_GONE", broken_dir / "broken_v1")

        # 3) Dry-run under aggressive flags: WARN [BROKEN_PIN], data/pins/ static_protected & full cascade protected
        clean_tool = CleanDatalakeTool(root_dir=sb, config=cfg)
        with caplog.at_level(logging.WARNING):
            dry = clean_tool.execute(apply=False, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"])
        assert any("WARN [BROKEN_PIN]" in r.message for r in caplog.records)
        prot = dry["protected"]
        assert (data_dir / "pins").as_posix() in prot["static_protected"]
        assert any(p["alias"] == "release_v1" and p["dag"] == "exports" for p in dry["pinned_protected"])
        assert any(b["alias"] == "broken_v1" and b["dag"] == "iso" for b in dry["broken_pins"])
        assert {"EXP_PIN", "ISO_PIN", "INFRA_PIN"}.issubset(set(prot["runs"]))
        assert "2026-10-21.0" in prot["overture_releases"] and "REV_PIN" in prot["infra_revisions"]
        assert "pin_tiles_111111" in prot["infra_valhalla_tiles"] and "pin_gtfs_3333333" in prot["infra_gtfs"]
        assert "benelux_fr_de__osm__pin_osm_22222222" in prot["infra_valhalla_cache"] and "2026-11-26" in prot["drops"]

        # 4) CLI main() JSON & ASCII outputs expose pinned_protected & broken_pins
        buf_json, buf_ascii = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_json):
            assert clean_main(["--data-dir", data_dir.as_posix(), "--strict-active-only", "--json"]) == 0
        j_out = json.loads(buf_json.getvalue())
        assert len(j_out["pinned_protected"]) == 1 and len(j_out["broken_pins"]) == 1
        with contextlib.redirect_stdout(buf_ascii):
            assert clean_main(["--data-dir", data_dir.as_posix(), "--strict-active-only"]) == 0
        a_out = buf_ascii.getvalue()
        assert "Pinned" in a_out and "release_v1" in a_out and "WARN [BROKEN_PIN]" in a_out

        # 5) Aggressive apply=True purge: 100% pinned cascade + data/pins survive, 100% obsolete purged
        applied = clean_tool.execute(apply=True, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"])
        assert applied["mode"] == "apply" and applied["deleted_count"] == applied["candidates_count"] and applied["deleted_count"] > 0
        for kept in (
            data_dir / "pins/exports/release_v1", data_dir / "runs/exports/EXP_PIN", data_dir / "runs/iso/ISO_PIN",
            data_dir / "runs/infra/INFRA_PIN", ov_base / "2026-10-21.0", ov_base / "manifests/releases/2026-10-21.0.json",
            data_dir / "infra/manifests/revisions/REV_PIN.json", data_dir / "infra/valhalla_tiles/pin_tiles_111111",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__pin_osm_22222222",
            data_dir / "infra/gtfs_patched/pin_gtfs_3333333", data_dir / "infra/transit_baseline/pin_gtfs_3333333",
            data_dir / "in/drops/2026-11-26", data_dir / "infra/prepared/2026-11-26",
        ):
            assert kept.exists() or kept.is_symlink(), f"[TOOL-DEVEX-03] Pinned cascade artifact missing: {kept}"
        for gone in (
            ov_base / "2026-09-01.0", ov_base / "manifests/releases/2026-09-01.0.json",
            data_dir / "in/drops/2026-10-01", data_dir / "infra/prepared/2026-10-01",
            data_dir / "infra/manifests/revisions/REV_OBS.json", data_dir / "infra/valhalla_tiles/obs_tiles_999999",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__obs_osm_99999999",
            data_dir / "infra/gtfs_patched/obs_gtfs_9999999", data_dir / "infra/transit_baseline/obs_gtfs_9999999",
            data_dir / "runs/infra/INFRA_OBS", data_dir / "runs/iso/ISO_OBS", data_dir / "runs/iso/_archive/ISO_ARCH_OBS",
        ):
            assert not gone.exists(), f"[TOOL-DEVEX-03] Unpinned obsolete artifact survived: {gone}"

        # 6) Post-unpin: entire formerly pinned cascade becomes eligible for purge
        pin_tool.unpin("exports", "release_v1")
        post = clean_tool.execute(apply=False, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"])
        assert post["pinned_protected"] == []
        cand_paths = {c["path"] for c in post["candidates"]}
        for expected_cand in (
            (data_dir / "runs/iso/ISO_PIN").as_posix(),
            (data_dir / "runs/infra/INFRA_PIN").as_posix(),
            (ov_base / "2026-10-21.0").as_posix(),
            (data_dir / "infra/manifests/revisions/REV_PIN.json").as_posix(),
            (data_dir / "in/drops/2026-11-26").as_posix(),
        ):
            assert expected_cand in cand_paths, f"[TOOL-DEVEX-03] Expected post-unpin candidate missing: {expected_cand}"

        # 7) Orphan legacy data/exports/active symlink without pin does NOT protect EXP_ACTIVE or ISO_EXP_PARENT
        exp_act = data_dir / "runs/exports/EXP_ACTIVE"
        (exp_act / "release_v1.0").mkdir(parents=True, exist_ok=True)
        iso_exp_p = data_dir / "runs/iso/ISO_EXP_PARENT"
        iso_exp_p.mkdir(parents=True, exist_ok=True)
        (iso_exp_p / "lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_EXP_PARENT", "overture_release": "2026-11-18.0", "drop_date": "2026-12-09"}), encoding="utf-8")
        (exp_act / "lineage_manifest.json").write_text(json.dumps({"parent_iso_run_id": "ISO_EXP_PARENT"}), encoding="utf-8")
        (data_dir / "exports").mkdir(parents=True, exist_ok=True)
        os.symlink("../runs/exports/EXP_ACTIVE/release_v1.0", data_dir / "exports/active")
        act_res = clean_tool.execute(apply=True, strict_active_only=True, include_archives=True, purge_old_drops=True)
        assert "EXP_ACTIVE" not in act_res["protected"]["runs"] and "ISO_EXP_PARENT" not in act_res["protected"]["runs"]
        assert not exp_act.exists() and not iso_exp_p.exists() and not (data_dir / "runs/iso/ISO_PIN").exists()
