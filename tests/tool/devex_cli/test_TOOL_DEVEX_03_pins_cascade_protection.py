# tests/tool/devex_cli/test_TOOL_DEVEX_03_pins_cascade_protection.py

import ast, contextlib, io, json, logging, os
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
        for rel_m, exp_defs in (("tools/mixins/clean_datalake/mixin_clean_whitelist.py", 3), ("tools/mixins/clean_datalake/mixin_clean_scanner.py", 4)):
            tree = ast.parse(Path(rel_m).read_text(encoding="utf-8"))
            cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            assert len(cls_nodes) == 1 and cls_nodes[0].bases == []
            fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            assert len(fns) == exp_defs and not any(c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) for fn in fns for c in ast.walk(fn))

        # 2) Build realistic 5-DAG Data Lake (active, v1.03 RELEASE, sentinel, kept/unprotected betas, obsolete) + broken sentinel
        sb = self.tmp_path / "pins_cascade_sb"; data_dir, ov_base = sb / "data", sb / "data/in/overture"
        rel_dirs = (
            "in/overture/2026-11-18.0/brussels", "in/overture/2026-10-21.0/brussels", "in/overture/2026-09-01.0/brussels",
            "in/overture/manifests/releases", "in/overture/manifests/revisions",
            "in/drops/2026-12-09", "in/drops/2026-11-26", "in/drops/2026-10-01",
            "infra/prepared/2026-12-09", "infra/prepared/2026-11-26", "infra/prepared/2026-10-01",
            "infra/valhalla_cache/benelux_fr_de__osm__act_osm_00000000", "infra/valhalla_cache/benelux_fr_de__osm__pin_osm_22222222", "infra/valhalla_cache/benelux_fr_de__osm__obs_osm_99999999",
            "infra/valhalla_tiles/act_tiles_000000", "infra/valhalla_tiles/pin_tiles_111111", "infra/valhalla_tiles/obs_tiles_999999",
            "infra/gtfs_patched/act_gtfs_0000000", "infra/gtfs_patched/pin_gtfs_3333333", "infra/gtfs_patched/obs_gtfs_9999999",
            "infra/transit_baseline/act_gtfs_0000000", "infra/transit_baseline/pin_gtfs_3333333", "infra/transit_baseline/obs_gtfs_9999999",
            "infra/manifests/profiles", "infra/manifests/revisions", "infra/maps",
            "runs/overture/OVERTURE_ACT", "runs/overture/OVERTURE_PIN", "runs/overture/OVERTURE_SENT", "runs/overture/OVERTURE_OBS",
            "runs/infra/INFRA_ACT", "runs/infra/INFRA_PIN", "runs/infra/INFRA_OBS",
            "runs/iso/ISO_ACT", "runs/iso/ISO_PIN", "runs/iso/ISO_SENT", "runs/iso/ISO_BETA1", "runs/iso/ISO_BETA2", "runs/iso/ISO_OBS", "runs/iso/_archive/ISO_ARCH_OBS",
            "runs/exports/EXP_PIN/40_exp_validate_sandbox_and_publish/reports", "runs/exports/EXP_BETA1", "metrics",
            "ssot/b736-lot318.4", "common/v1.03_b731-lot317.3", "isfyou-builder/site_build",
        )
        for rel_d in rel_dirs:
            d = data_dir / rel_d; d.mkdir(parents=True, exist_ok=True); (d / "stub.bin").write_bytes(b"p" * 512)

        os.symlink("2026-11-18.0", ov_base / "active")
        os.symlink("act_tiles_000000", data_dir / "infra/valhalla_tiles/active")
        os.symlink("2026-12-09", data_dir / "infra/prepared/active")
        prov = {"build_id": "b720-lot312.8", "git_commit": "fd226b23"}
        ov_manifest = {"active_release": "2026-11-18.0", "revision_id": "OVERTURE_REV_ACT", "datasets": {"brussels": {"derived_run_id": "OVERTURE_ACT"}}}
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps(ov_manifest), encoding="utf-8")
        (ov_base / "manifests/revisions/OVERTURE_REV_ACT.json").write_text(json.dumps(ov_manifest), encoding="utf-8")
        for rname in ("2026-11-18.0.json", "2026-10-21.0.json", "2026-09-01.0.json"):
            (ov_base / "manifests/releases" / rname).write_text(json.dumps(prov), encoding="utf-8")

        revs: Dict[str, Dict[str, Any]] = {}
        for rev_id, run_id, osm_h, til_h, gtf_h, drop_d, extra in (
            ("REV_ACT", "INFRA_ACT", "act_osm_00000000", "act_tiles_000000", "act_gtfs_0000000", "2026-12-09", {}),
            ("REV_PIN", "INFRA_PIN", "pin_osm_22222222", "pin_tiles_111111", "pin_gtfs_3333333", "2026-11-26", {"overture_release": "2026-10-21.0", **prov}),
            ("REV_OBS", "INFRA_OBS", "obs_osm_99999999", "obs_tiles_999999", "obs_gtfs_9999999", None, {}),
        ):
            r_doc: Dict[str, Any] = {
                "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "osm_bundle_id": "benelux_fr_de__osm",
                "osm_graph_hash": osm_h, "tiles_hash": til_h, "gtfs_bundle_hash": gtf_h, "revision_id": rev_id, "producer_run_id": run_id, **extra,
            }
            if drop_d is not None:
                r_doc["v3_cache_layout"], r_doc["drop_date"] = "h3_res6_v3", drop_d
                r_doc["active_artifacts"] = {
                    "valhalla_v3_cache": f"data/infra/valhalla_cache/benelux_fr_de__osm__{osm_h}",
                    "valhalla_tiles": f"data/infra/valhalla_tiles/{til_h}",
                    "gtfs_patched": f"data/infra/gtfs_patched/{gtf_h}",
                    "transit_baseline": f"data/infra/transit_baseline/{gtf_h}",
                }
            revs[rev_id] = r_doc
            (data_dir / f"infra/manifests/revisions/{rev_id}.json").write_text(json.dumps(r_doc), encoding="utf-8")
        (data_dir / "infra/manifests/infra_manifest.json").write_text(json.dumps(revs["REV_ACT"]), encoding="utf-8")

        for rel_lin, payload in (
            ("runs/overture/OVERTURE_PIN", {"run_id": "OVERTURE_PIN", "overture_release": "2026-10-21.0", **prov}),
            ("runs/overture/OVERTURE_SENT", {"run_id": "OVERTURE_SENT", "overture_release": "2026-11-18.0", **prov}),
            ("runs/iso/ISO_PIN", {"run_id": "ISO_PIN", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", "drop_date": "2026-11-26", "tiles_hash": "pin_tiles_111111", "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "pin_osm_22222222", "gtfs_bundle_hash": "pin_gtfs_3333333", **prov}),
            ("runs/iso/ISO_SENT", {"run_id": "ISO_SENT", "overture_release": "2026-11-18.0", "overture_run_id": "OVERTURE_SENT", "drop_date": "2026-12-09", **prov}),
            ("runs/iso/ISO_BETA1", {"run_id": "ISO_BETA1", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", **prov}),
            ("runs/iso/ISO_BETA2", {"run_id": "ISO_BETA2", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", **prov}),
            ("runs/exports/EXP_PIN", {"run_id": "EXP_PIN", "parent_iso_run_id": "ISO_PIN", "overture_release": "2026-10-21.0", "overture_run_id": "OVERTURE_PIN", **prov}),
            ("runs/exports/EXP_BETA1", {"run_id": "EXP_BETA1", "parent_iso_run_id": "ISO_BETA1", "overture_release": "2026-10-21.0", **prov}),
        ):
            (data_dir / rel_lin / "lineage_manifest.json").write_text(json.dumps(payload), encoding="utf-8")
        s40_dir = data_dir / "runs/exports/EXP_PIN/40_exp_validate_sandbox_and_publish"
        (s40_dir / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "exit_code": 0}), encoding="utf-8")
        (s40_dir / "reports/01_report_exp_validate_sandbox_and_publish.txt").write_text("Status: CERTIFIED_COMMERCIAL | TOI: benelux_fr_de\n", encoding="utf-8")
        verdict_p = sb / "verdict_go.md"; verdict_p.write_text("# Audit\nVerdict: GO\n", encoding="utf-8")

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
        bid_v, sha_v = prov["build_id"], prov["git_commit"]
        pin_tool.pin_release(release_id="v1.03", targets={"overture_raw": "2026-10-21.0", "overture": "OVERTURE_PIN", "infra": "REV_PIN", "iso": "ISO_PIN", "exports": "EXP_PIN"}, verdict=verdict_p.as_posix(), build_id=bid_v, git_commit=sha_v)
        pin_tool.pin(sentinel="sentinel_uccle_commune", target="ISO_SENT", build_id=bid_v, git_commit=sha_v)
        pin_tool.pin_release(release_id="v1.04_beta001", targets={"iso": "ISO_BETA1", "exports": "EXP_BETA1"}, parent="v1.03", build_id=bid_v, git_commit=sha_v)
        pin_tool.pin_release(release_id="v1.04_beta002", targets={"iso": "ISO_BETA2"}, parent="v1.03", build_id=bid_v, git_commit=sha_v)
        os.symlink("../../runs/iso/ISO_GONE", data_dir / "pins/sentinels/broken_sent")

        # 3) Dry-run: 5-DAG v1.03 + sentinel + kept beta protected; unprotected beta001 queued in beta_pins; WARN [BROKEN_PIN]
        clean_tool = CleanDatalakeTool(root_dir=sb, config=cfg)
        with caplog.at_level(logging.WARNING):
            dry = clean_tool.execute(apply=False, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"], keep_betas=["v1.04_beta002"])
        assert any("WARN [BROKEN_PIN]" in r.message for r in caplog.records)
        prot = dry["protected"]; static_dirs = tuple((data_dir / d).as_posix() for d in ("ssot", "common", "isfyou-builder"))
        assert {(data_dir / d).as_posix() for d in ("pins", "ssot", "common", "isfyou-builder")}.issubset(set(prot["static_protected"]))
        assert not any(c["path"] == sd or c["path"].startswith(f"{sd}/") for c in dry["candidates"] for sd in static_dirs)
        assert "v1.04_beta002" in prot["kept_betas"] and "v1.04_beta001" not in prot["kept_betas"]
        assert dry["beta_pins_count"] == 1 and dry["pins_index_refreshed"] is False and [b["release_id"] for b in dry["beta_purgeable"]] == ["v1.04_beta001"]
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
        for rel_k in (
            "pins/v1.03", "pins/latest", "pins/INDEX.md", "pins/sentinels/sentinel_uccle_commune", "pins/v1.04_beta002",
            "runs/exports/EXP_PIN", "runs/iso/ISO_PIN", "runs/infra/INFRA_PIN", "runs/overture/OVERTURE_PIN", "runs/overture/OVERTURE_ACT",
            "runs/iso/ISO_SENT", "runs/overture/OVERTURE_SENT", "runs/iso/ISO_BETA2",
            "in/overture/2026-10-21.0", "in/overture/manifests/releases/2026-10-21.0.json",
            "infra/manifests/revisions/REV_PIN.json", "infra/valhalla_tiles/pin_tiles_111111", "infra/valhalla_cache/benelux_fr_de__osm__pin_osm_22222222",
            "infra/gtfs_patched/pin_gtfs_3333333", "infra/transit_baseline/pin_gtfs_3333333", "in/drops/2026-11-26", "infra/prepared/2026-11-26",
            "ssot/b736-lot318.4/stub.bin", "common/v1.03_b731-lot317.3/stub.bin", "isfyou-builder/site_build/stub.bin",
        ):
            kept = data_dir / rel_k
            assert kept.exists() or kept.is_symlink(), f"[TOOL-DEVEX-03] Protected artifact missing: {kept}"
        for rel_g in (
            "pins/v1.04_beta001", "runs/iso/ISO_BETA1", "runs/exports/EXP_BETA1", "runs/overture/OVERTURE_OBS",
            "in/overture/2026-09-01.0", "in/overture/manifests/releases/2026-09-01.0.json", "in/drops/2026-10-01", "infra/prepared/2026-10-01",
            "infra/manifests/revisions/REV_OBS.json", "infra/valhalla_tiles/obs_tiles_999999", "infra/valhalla_cache/benelux_fr_de__osm__obs_osm_99999999",
            "infra/gtfs_patched/obs_gtfs_9999999", "infra/transit_baseline/obs_gtfs_9999999", "runs/infra/INFRA_OBS", "runs/iso/ISO_OBS", "runs/iso/_archive/ISO_ARCH_OBS",
        ):
            gone = data_dir / rel_g
            assert not gone.exists(), f"[TOOL-DEVEX-03] Unprotected artifact survived: {gone}"
        idx_txt = (data_dir / "pins/INDEX.md").read_text(encoding="utf-8")
        active_betas_sec = idx_txt.split("## Active Betas", 1)[1].split("## Sentinels", 1)[0]
        assert "v1.04_beta001" not in active_betas_sec and "v1.04_beta002" in active_betas_sec and "| purge | beta | v1.04_beta001 | PURGED |" in idx_txt

        # 6) Post-unpin of v1.03: entire formerly pinned 5-DAG cascade becomes eligible for purge
        pin_tool.unpin(release="v1.03")
        post = clean_tool.execute(apply=False, strict_active_only=True, include_archives=True, purge_old_drops=True, keep_runs=["ISO_ACT"])
        cand_paths = {c["path"] for c in post["candidates"]}
        for rel_c in ("runs/exports/EXP_PIN", "runs/iso/ISO_PIN", "runs/infra/INFRA_PIN", "runs/overture/OVERTURE_PIN", "in/overture/2026-10-21.0", "infra/manifests/revisions/REV_PIN.json", "in/drops/2026-11-26"):
            expected_cand = (data_dir / rel_c).as_posix()
            assert expected_cand in cand_paths, f"[TOOL-DEVEX-03] Expected post-unpin candidate missing: {expected_cand}"

        # 7) Orphan legacy data/exports/active symlink without pin does NOT protect EXP_ACTIVE or ISO_EXP_PARENT
        exp_act, iso_exp_p = data_dir / "runs/exports/EXP_ACTIVE", data_dir / "runs/iso/ISO_EXP_PARENT"
        (exp_act / "release_v1.0").mkdir(parents=True, exist_ok=True); iso_exp_p.mkdir(parents=True, exist_ok=True)
        (iso_exp_p / "lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_EXP_PARENT", "overture_release": "2026-11-18.0", "drop_date": "2026-12-09"}), encoding="utf-8")
        (exp_act / "lineage_manifest.json").write_text(json.dumps({"parent_iso_run_id": "ISO_EXP_PARENT"}), encoding="utf-8")
        (data_dir / "exports").mkdir(parents=True, exist_ok=True); os.symlink("../runs/exports/EXP_ACTIVE/release_v1.0", data_dir / "exports/active")
        act_res = clean_tool.execute(apply=True, strict_active_only=True, include_archives=True, purge_old_drops=True)
        assert "EXP_ACTIVE" not in act_res["protected"]["runs"] and "ISO_EXP_PARENT" not in act_res["protected"]["runs"]
        assert not exp_act.exists() and not iso_exp_p.exists() and not (data_dir / "runs/iso/ISO_PIN").exists()
        assert set(static_dirs).issubset(set(act_res["protected"]["static_protected"]))
        assert all((data_dir / rel).is_file() for rel in ("ssot/b736-lot318.4/stub.bin", "common/v1.03_b731-lot317.3/stub.bin", "isfyou-builder/site_build/stub.bin"))
