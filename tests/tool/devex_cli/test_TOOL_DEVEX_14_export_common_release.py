# tests/tool/devex_cli/test_TOOL_DEVEX_14_export_common_release.py

import ast, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
from typing import Any, Dict, Tuple
from unittest.mock import patch
import pytest
import yaml

from core.utils.dag.pin_resolver import RELEASE_MANIFEST_FILENAME, RELEASE_SCHEMA_VERSION
from tests.base_test import BaseGeoETLTest
from tools.export_common_release import ExportCommonReleaseTool
from tools.make_help import MakeHelpTool
from tools.manage_pins import ManagePinsTool
from tools.mixins.datalake_cockpit import CockpitReleasePinsMixin
from tools.mixins.export_common_release import (
    COMMON_CATALOG_CSVS, COMMON_EXPORTS_META_FILES, COMMON_LEGAL_FILES,
    COMMON_MANIFEST_FILENAME, COMMON_SCHEMA_VERSION, RELEASE_SEAL_KEYS,
)
from tools.publish_ssot import PublishSsotTool


class TestToolDevex14ExportCommonRelease(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Hermetic Option A common release export & release.json sealing tests."""

    def _build_fixture(self, name: str = "ws", release_id: str = "v1.03", commit_msg: str = "b739-lot319.2: fixture") -> Tuple[Path, Path, Path, Path]:
        repo, data_dir = self.tmp_path / name, self.tmp_path / name / "data"
        for rel_p, body in (
            (".gitignore", "data/\n"), ("config/agent_harness_contract.yaml", "contract: 1\n"),
            ("meta_prompt.yaml", "document:\n  title: mock\n"), ("AGENTS.md", "# AGENTS\n"),
            ("docs/ssot/prompt_initio.txt", "# prompt\n"), ("config/audit_rules.yaml", "stray_scanner:\n  tool_mixin_subdirs: []\n"),
        ):
            fp = repo / rel_p
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(body, encoding="utf-8")
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "test@example.com"], ["git", "config", "user.name", "GeoETL Test"], ["git", "add", "."], ["git", "commit", "-q", "-m", commit_msg]):
            subprocess.run(cmd, cwd=str(repo), check=True, capture_output=True, text=True)

        ov_raw = data_dir / "in/overture/2026-11-18.0"
        ov_run = data_dir / "runs/overture/OVERTURE_20261222T152211_2026-11-18.0_benelux_border_corridor"
        inf_rev = data_dir / "infra/manifests/revisions/REV_20261222T235106_benelux_fr_de__gtfs_peak_abc123.json"
        iso_run = data_dir / "runs/iso/ISO_20261222T235708_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        exp_run = data_dir / "runs/exports/EXP_20261223T002949_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.03"
        for d in (ov_raw, ov_run, iso_run, exp_run, inf_rev.parent):
            d.mkdir(parents=True, exist_ok=True)
        (ov_run / "lineage_manifest.json").write_text(json.dumps({"overture_release": "2026-11-18.0"}), encoding="utf-8")
        inf_rev.write_text(json.dumps({"revision_id": inf_rev.stem, "overture_release": "2026-11-18.0", "tiles_hash": "th1", "gtfs_bundle_hash": "gh1", "drop_date": "2026-12-09"}), encoding="utf-8")
        (iso_run / "lineage_manifest.json").write_text(json.dumps({"overture_release": "2026-11-18.0", "overture_run_id": ov_run.name, "tiles_hash": "th1", "gtfs_bundle_hash": "gh1", "drop_date": "2026-12-09"}), encoding="utf-8")
        (exp_run / "lineage_manifest.json").write_text(json.dumps({"overture_release": "2026-11-18.0", "overture_run_id": ov_run.name, "parent_iso_run_id": iso_run.name}), encoding="utf-8")

        s40_dir = exp_run / "40_exp_validate_sandbox_and_publish"
        (s40_dir / "reports").mkdir(parents=True, exist_ok=True)
        (s40_dir / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "global_status": "PASS", "exit_code": 0, "spec_id": "REG-EXP-04"}), encoding="utf-8")
        (s40_dir / "reports/01_report_exp_validate_sandbox_and_publish.txt").write_text("MODE: CERTIFIED_COMMERCIAL\nTOI: benelux_fr_de\n", encoding="utf-8")

        (exp_run / "csv").mkdir(parents=True, exist_ok=True)
        (exp_run / "csv/commercial_territories_cfg.csv").write_text("# c\nterritory_slug,enabled\nbe_national,true\nlu_basin,true\n", encoding="utf-8")
        (exp_run / "csv/commercial_portal_routing_cfg.csv").write_text("# c\nroute_id,enabled\nr1,true\nr2,true\nr3,false\n", encoding="utf-8")
        (exp_run / "csv/commercial_columns_cfg.csv").write_text("# c\ncol_name\nh3_res12\nlat\nlon\n", encoding="utf-8")
        (exp_run / "csv/gtfs_sources_cfg.csv").write_text("# c\noperator_name,enabled\nstib,true\nsncb,true\nold_op,false\n", encoding="utf-8")

        rel_sub = exp_run / f"release_{release_id}"
        for sub in ("datarade/manifests", "datarade/docs", "datarade/legal"):
            (rel_sub / sub).mkdir(parents=True, exist_ok=True)
        (rel_sub / "datarade/manifests/release_manifest.json").write_text(json.dumps({"crs": "OGC:CRS84", "deliverable_files_count": 105, "qa_companion_txt_count": 79, "routed_territories": ["be_national", "sample_brussels_uccle"], "sample_territories": ["sample_brussels_uccle"]}), encoding="utf-8")
        (rel_sub / "datarade/manifests/s3_upload_manifest.json").write_text(json.dumps({"s3_bucket_uri": "s3://isfyou-geo-etl-commercial-eu-central-1", "s3_region": "eu-central-1"}), encoding="utf-8")
        (rel_sub / "datarade/manifests/territory_boundaries.geojson").write_text('{"type":"FeatureCollection","features":[]}\n', encoding="utf-8")
        (rel_sub / "datarade/docs/DATA_DICTIONARY.csv").write_text("col_name,dtype\nlat,DOUBLE\n", encoding="utf-8")
        (rel_sub / "datarade/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md").write_text("# Offers\n", encoding="utf-8")
        (rel_sub / "datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md").write_text("# Playbook\n", encoding="utf-8")
        (exp_run / "MASTER_CATALOG_AND_PRICING_MATRIX.md").write_text("# Master Catalog Root\n", encoding="utf-8")
        for leg in COMMON_LEGAL_FILES:
            (rel_sub / "datarade/legal" / leg).write_text(f"# {leg}\n", encoding="utf-8")

        pin_dir = data_dir / "pins" / release_id
        pin_dir.mkdir(parents=True, exist_ok=True)
        targets = {"overture_raw": ov_raw, "overture": ov_run, "infra": inf_rev, "iso": iso_run, "exports": exp_run}
        for dk, tgt in targets.items():
            os.symlink(Path(os.path.relpath(tgt, pin_dir)).as_posix(), pin_dir / dk)
        os.symlink(release_id, data_dir / "pins/latest")
        rel_doc: Dict[str, Any] = {
            "schema_version": RELEASE_SCHEMA_VERSION, "release_id": release_id, "status": "RELEASE", "promotion_mode": "QUASI_E2E_COLD",
            "parent": "v1.02", "created_at": "2026-12-23T01:48:12+01:00", "build_id": "b729-lot317.1", "git_commit": "f108a14c",
            "lot_id": None, "batch_id": None, "go_verdict_report": "docs/verdict.md", "own": list(targets.keys()), "inherited": {},
            "overture_raw": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": ov_raw.name, "symlink": "overture_raw", "target_rel": f"in/overture/{ov_raw.name}"},
            "overture": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": ov_run.name, "symlink": "overture", "target_rel": f"runs/overture/{ov_run.name}"},
            "infra": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "revision_id": inf_rev.stem, "source_run_id": "INFRA_1", "symlink": "infra", "target_rel": f"infra/manifests/revisions/{inf_rev.name}"},
            "iso": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": iso_run.name, "symlink": "iso", "target_rel": f"runs/iso/{iso_run.name}"},
            "exports": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": exp_run.name, "symlink": "exports", "target_rel": f"runs/exports/{exp_run.name}"},
        }
        (pin_dir / RELEASE_MANIFEST_FILENAME).write_text(json.dumps(rel_doc, indent=2, sort_keys=True), encoding="utf-8")
        return repo, data_dir, pin_dir, exp_run

    def test_TOOL_DEVEX_14_export_common_release(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1) AST/MRO budgets of the 2 mixins, audit_rules registration & 0 modules.* imports
        new_files = [
            repo_root / "tools/mixins/export_common_release/__init__.py",
            repo_root / "tools/mixins/export_common_release/mixin_common_release_guards.py",
            repo_root / "tools/mixins/export_common_release/mixin_common_release_writer.py",
            repo_root / "tools/export_common_release.py",
        ]
        for nf in new_files:
            lines = nf.read_text(encoding="utf-8").splitlines()
            assert len(lines) <= 250, f"{nf} exceeds 250L ({len(lines)})"
            tree = ast.parse("\n".join(lines), filename=nf.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import): assert all(not a.name.startswith("modules") for a in node.names)
                elif isinstance(node, ast.ImportFrom): assert not (node.module or "").startswith("modules")
        for mf in new_files[1:3]:
            tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            assert not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
            classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            assert len(classes) == 1 and len(classes[0].bases) == 0
            methods = [n for n in classes[0].body if isinstance(n, ast.FunctionDef)]
            assert 1 <= len(methods) <= 4 and all(not [sub for sub in ast.walk(m) if sub is not m and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))] for m in methods)
        assert "tools/mixins/export_common_release" in yaml.safe_load((repo_root / "config/audit_rules.yaml").read_text(encoding="utf-8"))["stray_scanner"]["tool_mixin_subdirs"]

        # 2) Nominal export on clean temporary Git repo + 3) Idempotence + 4) ManagePins / Cockpit non-regression
        repo, data_dir, pin_dir, _ = self._build_fixture("nominal")
        tool = ExportCommonReleaseTool(root_dir=repo)
        res = tool.export_release(release_id="v1.03", data_dir=data_dir)
        assert res["status"] == "exported" and res["ssot_status"] == "published" and res["seal_status"] == "sealed"
        assert res["release_id"] == "v1.03" and res["build_id"] == "b739-lot319.2" and (data_dir / "ssot/b739-lot319.2/ssot_manifest.json").is_file()
        bundle_dir = data_dir / "common/v1.03_b739-lot319.2"
        all_files = sorted(p for p in bundle_dir.rglob("*") if p.is_file() or p.is_symlink())
        assert len(all_files) == len(COMMON_CATALOG_CSVS) + len(COMMON_EXPORTS_META_FILES) + len(COMMON_LEGAL_FILES) + 1 == 15
        assert all(p.is_file() and not p.is_symlink() and p.suffix.lower() not in {".py", ".parquet"} for p in all_files)
        cm = json.loads((bundle_dir / COMMON_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        assert cm["schema_version"] == COMMON_SCHEMA_VERSION and cm["file_count"] == 14 and cm["crs"] == "OGC:CRS84" and cm["s3_region"] == "eu-central-1" and cm["certification"]["status"] == "PASS"
        assert cm["catalog_summary"]["gtfs_operators_count"] == 2 and cm["catalog_summary"]["portal_routes_active"] == 2 and cm["catalog_summary"]["portal_routes_reserve"] == 1
        sealed = json.loads((pin_dir / RELEASE_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        assert all(k in sealed for k in RELEASE_SEAL_KEYS) and sealed["build_id"] == "b729-lot317.1" and sealed["exports"]["build_id"] == "b729-lot317.1"
        assert sealed["ssot_build_id"] == "b739-lot319.2" and sealed["common_export_rel"] == "common/v1.03_b739-lot319.2" and sealed["common_bundle_sha256"] == cm["bundle_sha256"]

        res2 = tool.export_release(release_id="v1.03", data_dir=data_dir)
        assert res2["status"] == "already_exported" and res2["seal_status"] == "already_sealed" and res2["ssot_status"] == "already_published"
        pins_rows = ManagePinsTool(root_dir=repo).execute(action="list", data_dir=data_dir)
        assert len(pins_rows) == 5 and all(r["status"] == "OK" and r["release_id"] == "v1.03" for r in pins_rows)
        cockpit_scan = CockpitReleasePinsMixin.scan_pinned_releases(repo, {"global.data_dir": data_dir.as_posix()})
        assert cockpit_scan["latest_release_id"] == "v1.03" and cockpit_scan["counts"]["official"] == 1

        # 5) dry_run=True on dirty Git tree -> 0 disk writes
        repo_d, data_d, pin_d, _ = self._build_fixture("dirty_dry", commit_msg="b740-lot319.3: dirty")
        (repo_d / "AGENTS.md").write_text("# AGENTS dirty\n", encoding="utf-8")
        dry_res = ExportCommonReleaseTool(root_dir=repo_d).export_release(release_id="v1.03", data_dir=data_d, dry_run=True)
        assert dry_res["status"] == "dry_run" and dry_res["ssot_status"] == "dry_run" and dry_res["seal_status"] == "dry_run"
        assert not (data_d / "ssot").exists() and not (data_d / "common").exists()
        assert not any(k in json.loads((pin_d / RELEASE_MANIFEST_FILENAME).read_text(encoding="utf-8")) for k in RELEASE_SEAL_KEYS)
        with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": ""}, clear=False):
            for subj, exp_bid in (("b747-lot320.5: legacy", "b747-lot320.5"), ("[b42-lot12.3] bracket", "b42-lot12.3"), ("b0766-lot325.0__geo-etl__20261223T153409: ext", "b0766-lot325.0__geo-etl__20261223T153409"), ("[geo-etl] b0766-lot325.0__geo-etl__20261223T153409: pfx", "b0766-lot325.0__geo-etl__20261223T153409"), ("b0766-lot325.0__isfyou-builder__20261223T153409 [isfyou-builder]: sfx", "b0766-lot325.0__isfyou-builder__20261223T153409")):
                with patch.object(PublishSsotTool, "_run_git", side_effect=lambda _r, a, _s=subj: "" if a[0] == "status" else ("b" * 40 if a == ["rev-parse", "HEAD"] else ("main" if a[0] == "rev-parse" else _s))):
                    assert tool.resolve_git_and_build_state(None, dry_run=True, allow_dirty=False)["build_id"] == exp_bid
            for bad_subj in ("chore: untagged", "b42-lot12.3x: bad", "b123456-lot1.0: over", "b0766-lot325.0__BAD__20261223T153409: upper", "b0766-lot325.0__geo-etl__20261223: short"):
                with patch.object(PublishSsotTool, "_run_git", side_effect=lambda _r, a, _s=bad_subj: "" if a[0] == "status" else ("b" * 40 if a == ["rev-parse", "HEAD"] else ("main" if a[0] == "rev-parse" else _s))), pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                    tool.resolve_git_and_build_state(None, dry_run=True, allow_dirty=False)

        # 6) Fail-Fast rejections (dirty tree, BETA, TEST_ONLY, missing release.json, broken/missing symlink, Stage 40 FAIL/BLOCKED_TEST_ONLY, inter-DAG, missing Option A, seal/bundle divergence)
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-14\].*dirty"): ExportCommonReleaseTool(root_dir=repo_d).export_release(release_id="v1.03", data_dir=data_d)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"): tool.export_release(release_id="v1.03_beta001", data_dir=data_dir)

        repo_f, data_f, pin_f, exp_f = self._build_fixture("fail_cases", commit_msg="b741-lot319.4: fails")
        ftool, mp_f = ExportCommonReleaseTool(root_dir=repo_f), pin_f / RELEASE_MANIFEST_FILENAME
        orig_doc = json.loads(mp_f.read_text(encoding="utf-8"))
        mp_f.write_text(json.dumps({**orig_doc, "status": "TEST_ONLY"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        mp_f.write_text(json.dumps({k: v for k, v in orig_doc.items() if k != "release_id"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*release_id"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        mp_f.write_text(json.dumps({**orig_doc, "release_id": ""}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*release_id"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        mp_f.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        mp_f.write_text(json.dumps(orig_doc), encoding="utf-8")

        iso_link = pin_f / "iso"
        orig_iso_target = os.readlink(iso_link)
        iso_link.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        os.symlink("../../runs/iso/DOES_NOT_EXIST", iso_link)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        iso_link.unlink()
        os.symlink(orig_iso_target, iso_link)

        s40_j, s40_t = exp_f / "40_exp_validate_sandbox_and_publish/sandbox_validation_report.json", exp_f / "40_exp_validate_sandbox_and_publish/reports/01_report_exp_validate_sandbox_and_publish.txt"
        s40_j.write_text(json.dumps({"status": "FAIL", "exit_code": 1}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        s40_j.write_text(json.dumps({"status": "PASS", "global_status": "PASS", "exit_code": 0}), encoding="utf-8")
        s40_t.write_text("BLOCKED_TEST_ONLY\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        s40_t.write_text("CERTIFIED_COMMERCIAL\nbenelux_fr_de\n", encoding="utf-8")

        exp_lin = exp_f / "lineage_manifest.json"
        orig_lin = exp_lin.read_text(encoding="utf-8")
        exp_lin.write_text(json.dumps({"overture_release": "2026-11-18.0", "parent_iso_run_id": "ISO_WRONG"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        exp_lin.write_text(orig_lin, encoding="utf-8")

        leg_p = exp_f / "release_v1.03/datarade/legal/PRIVACY_GDPR_STATEMENT.md"
        leg_txt = leg_p.read_text(encoding="utf-8")
        leg_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        leg_p.write_text(leg_txt, encoding="utf-8")

        rm_p = exp_f / "release_v1.03/datarade/manifests/release_manifest.json"
        orig_rm = rm_p.read_text(encoding="utf-8")
        rm_p.write_text(json.dumps({**json.loads(orig_rm), "crs": "EPSG:3857"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\].*OGC:CRS84"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        rm_p.write_text(orig_rm, encoding="utf-8")

        mp_f.write_text(json.dumps({**orig_doc, "ssot_build_id": "b001-lot1.0"}), encoding="utf-8")
        with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-14\].*Partial seal"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        mp_f.write_text(json.dumps({**orig_doc, "ssot_build_id": "b001-lot1.0", "ssot_snapshot_rel": "ssot/b001-lot1.0", "ssot_bundle_sha256": "0" * 64, "common_export_rel": "common/v1.03_b001-lot1.0", "common_bundle_sha256": "f" * 64}), encoding="utf-8")
        with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-14\]"): ftool.export_release(release_id="v1.03", data_dir=data_f)
        assert not (data_f / "common/v1.03_b741-lot319.4").exists()

        # Nominal fallbacks: config/csv/<f> when exports/csv/ absent & release_*/datarade/docs/MASTER_CATALOG_AND_PRICING_MATRIX.md
        mp_f.write_text(json.dumps(orig_doc), encoding="utf-8")
        shutil.copytree(exp_f / "csv", repo_f / "config/csv")
        shutil.rmtree(exp_f / "csv")
        (exp_f / "MASTER_CATALOG_AND_PRICING_MATRIX.md").unlink()
        fb_doc_txt = "# Master Catalog Fallback\n"
        (exp_f / "release_v1.03/datarade/docs/MASTER_CATALOG_AND_PRICING_MATRIX.md").write_text(fb_doc_txt, encoding="utf-8")
        fb_res = ftool.export_release(release_id="v1.03", data_dir=data_f, dry_run=True)
        assert fb_res["status"] == "dry_run" and fb_res["manifest"]["file_count"] == 14 and fb_res["manifest"]["catalog_summary"]["gtfs_operators_count"] == 2
        mc_entry = next(f for f in fb_res["manifest"]["files"] if f["path"] == "exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md")
        assert mc_entry["sha256"] == hashlib.sha256(fb_doc_txt.encode("utf-8")).hexdigest()

        rogue_p = bundle_dir / "rogue.py"
        rogue_p.write_text("# intrus\n", encoding="utf-8")
        with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-14\].*unexpected"): tool.export_release(release_id="v1.03", data_dir=data_dir)
        rogue_p.unlink()

        (bundle_dir / COMMON_MANIFEST_FILENAME).write_text(json.dumps({**cm, "bundle_sha256": "a" * 64}), encoding="utf-8")
        with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-14\]"): tool.export_release(release_id="v1.03", data_dir=data_dir)

        # 7) Autonomous CLI without PYTHONPATH + 8) make -n common-export & MakeHelpTool parity
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        r_help = subprocess.run([sys.executable, "tools/export_common_release.py", "--help"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True)
        assert r_help.returncode == 0 and "--release" in r_help.stdout and "--dry-run" in r_help.stdout and "--json" in r_help.stdout
        r_dry = subprocess.run([sys.executable, "tools/export_common_release.py", "--release", "v1.03", "--root-dir", repo_d.as_posix(), "--data-dir", data_d.as_posix(), "--dry-run", "--json"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True)
        assert r_dry.returncode == 0 and json.loads(r_dry.stdout)["status"] == "dry_run"

        mk0_lines = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines()
        phony_00 = [t for ln in mk0_lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert "common-export" in phony_00 and len(phony_00) == 41 and MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == []
        dry_base = subprocess.run(["make", "-n", "common-export", "release=v1.03"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "python3 tools/export_common_release.py" in dry_base and '--release "v1.03"' in dry_base and "--dry-run" not in dry_base and "--json" not in dry_base
        dry_opts = subprocess.run(["make", "-n", "common-export", "release=v1.03", "build_id=b739-lot319.2", "data_dir=tmp/d", "dry_run=1", "json=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert all(tok in dry_opts for tok in ('--release "v1.03"', '--build-id "b739-lot319.2"', '--data-dir "tmp/d"', "--dry-run", "--json"))
        dry_env = subprocess.run(["make", "-n", "common-export"], cwd=str(repo_root), env={**os.environ, "release": "v1.99", "build_id": "ENV_BID", "data_dir": "/tmp/env", "dry_run": "1", "json": "1"}, capture_output=True, text=True, check=True).stdout
        assert all(tok not in dry_env for tok in ("--release", "--build-id", "--data-dir", "--dry-run", "--json"))
