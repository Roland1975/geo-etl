# tests/tool/devex_cli/test_TOOL_DEVEX_14_patch_common_and_cockpit.py

import ast, hashlib, io, json, os, re, subprocess
from contextlib import redirect_stdout
from pathlib import Path
from typing import Dict, Tuple
import pytest

from core.utils.dag.pin_resolver import RELEASE_MANIFEST_FILENAME
from tests.base_test import BaseGeoETLTest
from tools.export_common_release import ExportCommonReleaseTool
from tools.manage_pins import ManagePinsTool
from tools.mixins.datalake_cockpit import CockpitReleasePinsMixin
from tools.mixins.export_common_release import (
    COMMON_CATALOG_CSVS, COMMON_EXPORTS_META_FILES, COMMON_LEGAL_FILES,
    COMMON_MANIFEST_FILENAME, COMMON_SCHEMA_VERSION, RELEASE_SEAL_KEYS,
)
from tools.mixins.publish_ssot import SSOT_MANIFEST_FILENAME


class TestToolDevex14PatchCommonAndCockpit(BaseGeoETLTest):
    """[TOOL-DEVEX-14] [TOOL-DEVEX-12] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Hermetic tests for vX.XX.YY patch common export & cockpit 3-tuple semver."""

    def _make_exports_run(self, data_dir: Path, run_name: str, rel_sub_id: str, ov_run_name: str, iso_run_name: str, bid: str, gsha: str, marker: str) -> Path:
        exp_run = data_dir / "runs/exports" / run_name
        s40_dir = exp_run / "40_exp_validate_sandbox_and_publish"
        rel_sub = exp_run / f"release_{rel_sub_id}"
        for d in (s40_dir / "reports", exp_run / "csv", rel_sub / "datarade/manifests", rel_sub / "datarade/docs", rel_sub / "datarade/legal"):
            d.mkdir(parents=True, exist_ok=True)
        (exp_run / "lineage_manifest.json").write_text(
            json.dumps({"run_id": run_name, "overture_release": "2026-11-18.0", "overture_run_id": ov_run_name, "parent_iso_run_id": iso_run_name, "build_id": bid, "git_commit": gsha}),
            encoding="utf-8",
        )
        (s40_dir / "sandbox_validation_report.json").write_text(
            json.dumps({"status": "PASS", "global_status": "PASS", "exit_code": 0, "spec_id": "REG-EXP-04"}), encoding="utf-8",
        )
        (s40_dir / "reports/01_report_exp_validate_sandbox_and_publish.txt").write_text("MODE: CERTIFIED_COMMERCIAL\nTOI: benelux_fr_de\n", encoding="utf-8")
        (exp_run / "csv/commercial_territories_cfg.csv").write_text("# c\nterritory_slug,enabled\nbe_national,true\nlu_basin,true\n", encoding="utf-8")
        (exp_run / "csv/commercial_portal_routing_cfg.csv").write_text("# c\nroute_id,enabled\nr1,true\nr2,true\nr3,false\n", encoding="utf-8")
        (exp_run / "csv/commercial_columns_cfg.csv").write_text("# c\ncol_name\nh3_res12\nlat\nlon\n", encoding="utf-8")
        (exp_run / "csv/gtfs_sources_cfg.csv").write_text("# c\noperator_name,enabled\nstib,true\nsncb,true\n", encoding="utf-8")
        (rel_sub / "datarade/manifests/release_manifest.json").write_text(
            json.dumps({"crs": "OGC:CRS84", "deliverable_files_count": 105, "qa_companion_txt_count": 79, "routed_territories": ["be_national"], "sample_territories": ["sample_brussels_uccle"], "marker": marker}),
            encoding="utf-8",
        )
        (rel_sub / "datarade/manifests/s3_upload_manifest.json").write_text(
            json.dumps({"s3_bucket_uri": "s3://isfyou-geo-etl-commercial-eu-central-1", "s3_region": "eu-central-1"}), encoding="utf-8",
        )
        (rel_sub / "datarade/manifests/territory_boundaries.geojson").write_text('{"type":"FeatureCollection","features":[]}\n', encoding="utf-8")
        (rel_sub / "datarade/docs/DATA_DICTIONARY.csv").write_text("col_name,dtype\nlat,DOUBLE\n", encoding="utf-8")
        (rel_sub / "datarade/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md").write_text(f"# Offers {marker}\n", encoding="utf-8")
        (rel_sub / "datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md").write_text(f"# Playbook {marker}\n", encoding="utf-8")
        (exp_run / "MASTER_CATALOG_AND_PRICING_MATRIX.md").write_text(f"# Master {marker}\n", encoding="utf-8")
        for leg in COMMON_LEGAL_FILES:
            (rel_sub / "datarade/legal" / leg).write_text(f"# {leg} {marker}\n", encoding="utf-8")
        return exp_run

    def _build_workspace(self, name: str, commit_msg: str) -> Tuple[Path, Path, Dict[str, Path]]:
        repo, data_dir = self.tmp_path / name, self.tmp_path / name / "data"
        for rel_p, body in (
            (".gitignore", "data/\n"), ("config/agent_harness_contract.yaml", "contract: 1\n"),
            ("meta_prompt.yaml", "document:\n  title: mock\n"), ("AGENTS.md", "# AGENTS\n"),
            ("docs/ssot/prompt_initio.txt", "# prompt\n"), ("docs/verdict.md", "# Verdict: GO\n"),
            ("config/audit_rules.yaml", "stray_scanner:\n  tool_mixin_subdirs: []\n"),
        ):
            fp = repo / rel_p
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(body, encoding="utf-8")
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@example.com"], ["git", "config", "user.name", "Test"], ["git", "add", "."], ["git", "commit", "-q", "-m", commit_msg]):
            subprocess.run(cmd, cwd=str(repo), check=True, capture_output=True, text=True)

        ov_raw = data_dir / "in/overture/2026-11-18.0"
        ov_run = data_dir / "runs/overture/OVERTURE_20261222T152211_2026-11-18.0_benelux_border_corridor"
        inf_rev = data_dir / "infra/manifests/revisions/REV_20261222T235106_benelux_fr_de__gtfs_peak_abc123.json"
        iso_run = data_dir / "runs/iso/ISO_20261222T235708_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        for d in (ov_raw, ov_run, iso_run, inf_rev.parent):
            d.mkdir(parents=True, exist_ok=True)
        bid0, sha0 = "b729-lot317.1", "f108a14c"
        (ov_raw / "release_manifest.json").write_text(json.dumps({"overture_release": "2026-11-18.0", "build_id": bid0, "git_commit": sha0}), encoding="utf-8")
        (ov_run / "lineage_manifest.json").write_text(json.dumps({"run_id": ov_run.name, "overture_release": "2026-11-18.0", "build_id": bid0, "git_commit": sha0}), encoding="utf-8")
        inf_rev.write_text(json.dumps({"revision_id": inf_rev.stem, "producer_run_id": "INFRA_1", "overture_release": "2026-11-18.0", "tiles_hash": "th1", "gtfs_bundle_hash": "gh1", "drop_date": "2026-12-09", "build_id": bid0, "git_commit": sha0}), encoding="utf-8")
        (iso_run / "lineage_manifest.json").write_text(json.dumps({"run_id": iso_run.name, "overture_release": "2026-11-18.0", "overture_run_id": ov_run.name, "tiles_hash": "th1", "gtfs_bundle_hash": "gh1", "drop_date": "2026-12-09", "build_id": bid0, "git_commit": sha0}), encoding="utf-8")
        exp_v103 = self._make_exports_run(data_dir, "EXP_20261223T002949_v1.03", "v1.03", ov_run.name, iso_run.name, bid0, sha0, "v1.03")
        exp_v10301 = self._make_exports_run(data_dir, "EXP_20261223T161000_v1.03.01", "v1.03.01", ov_run.name, iso_run.name, "b771-lot326.2", "db7f0ed4", "v1.03.01")
        return repo, data_dir, {"overture_raw": ov_raw, "overture": ov_run, "infra": inf_rev, "iso": iso_run, "exp_v103": exp_v103, "exp_v10301": exp_v10301}

    def test_TOOL_DEVEX_14_patch_common_and_cockpit(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1) AST & fractal budget guards (<=250L, 4/4 defs, 0 nested, 0 bases, 0 modules.* imports)
        for rel_f, is_mixin in (
            ("tools/mixins/datalake_cockpit/mixin_cockpit_release_pins.py", True),
            ("tools/mixins/export_common_release/mixin_common_release_guards.py", True),
            ("tools/export_common_release.py", False),
        ):
            fp = repo_root / rel_f
            lines = fp.read_text(encoding="utf-8").splitlines()
            assert len(lines) <= 250, f"{rel_f} exceeds 250L ({len(lines)})"
            tree = ast.parse("\n".join(lines), filename=fp.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import): assert all(not a.name.startswith("modules") for a in node.names)
                elif isinstance(node, ast.ImportFrom): assert not (node.module or "").startswith("modules")
            if is_mixin:
                assert not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
                classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
                assert len(classes) == 1 and len(classes[0].bases) == 0
                methods = [n for n in classes[0].body if isinstance(n, ast.FunctionDef)]
                assert len(methods) == 4 and all(not [s for s in ast.walk(m) if s is not m and isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))] for m in methods)

        # 2) ManagePinsTool + ExportCommonReleaseTool on standard v1.03 & patch v1.03.01
        repo, data_dir, t = self._build_workspace("patch_ws", commit_msg="b771-lot326.2: patch_export_test")
        pins_tool, exp_tool = ManagePinsTool(root_dir=repo), ExportCommonReleaseTool(root_dir=repo)
        base_targets = {k: t[k].name for k in ("overture_raw", "overture", "infra", "iso")}
        pins_tool.pin_release(release_id="v1.03", targets={**base_targets, "exports": t["exp_v103"].name}, promotion_mode="E2E_FULL", verdict="docs/verdict.md", build_id="b729-lot317.1", git_commit="f108a14c", data_dir=data_dir)
        reason_p1 = "Fix SVG basemap parks and roads"
        pins_tool.pin_release(release_id="v1.03.01", parent="v1.03", targets={"exports": t["exp_v10301"].name}, promotion_mode="PATCH_EXPORTS", origin_dag="exports", change_reason=reason_p1, verdict="docs/verdict.md", build_id="b771-lot326.2", git_commit="db7f0ed4", data_dir=data_dir)

        # Standard v1.03 compatibility: origin_dag is None, change_reason is None, no ", origin=" in CLI stdout
        buf_std = io.StringIO()
        with redirect_stdout(buf_std):
            rc_std = exp_tool.execute(release_id="v1.03", data_dir=data_dir)
        assert rc_std == 0 and ", origin=" not in buf_std.getvalue()
        cm_std = json.loads((data_dir / "common/v1.03_b771-lot326.2" / COMMON_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        assert cm_std["schema_version"] == COMMON_SCHEMA_VERSION and cm_std["origin_dag"] is None and cm_std["change_reason"] is None
        assert set(cm_std["pins_ref"]["own"]) == {"overture_raw", "overture", "infra", "iso", "exports"} and cm_std["pins_ref"]["inherited"] == {}

        # Patch v1.03.01 export, 3-way SHA-256 parity, additive keys, release.json 5-key seal, idempotence & CLI stdout
        res_p1 = exp_tool.export_release(release_id="v1.03.01", data_dir=data_dir)
        assert res_p1["status"] == "exported" and res_p1["seal_status"] == "sealed" and res_p1["origin_dag"] == "exports" and res_p1["change_reason"] == reason_p1
        bdir_p1 = data_dir / "common/v1.03.01_b771-lot326.2"
        all_p1 = sorted(p for p in bdir_p1.rglob("*") if p.is_file() or p.is_symlink())
        assert len(all_p1) == len(COMMON_CATALOG_CSVS) + len(COMMON_EXPORTS_META_FILES) + len(COMMON_LEGAL_FILES) + 1 == 15
        cm_p1 = json.loads((bdir_p1 / COMMON_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        assert cm_p1["schema_version"] == COMMON_SCHEMA_VERSION and cm_p1["promotion_mode"] == "PATCH_EXPORTS"
        assert cm_p1["origin_dag"] == "exports" and cm_p1["change_reason"] == reason_p1 and cm_p1["pins_ref"]["parent"] == "v1.03"
        assert cm_p1["pins_ref"]["own"] == ["exports"] and cm_p1["pins_ref"]["inherited"] == {"overture_raw": "v1.03", "overture": "v1.03", "infra": "v1.03", "iso": "v1.03"}
        recomp_sha = hashlib.sha256("\n".join(f"{it['path']}:{hashlib.sha256((bdir_p1 / it['path']).read_bytes()).hexdigest()}" for it in cm_p1["files"]).encode("utf-8")).hexdigest()
        sealed_p1 = json.loads((data_dir / "pins/v1.03.01" / RELEASE_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        ssot_m = json.loads((data_dir / "ssot/b771-lot326.2" / SSOT_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        assert all(k in sealed_p1 for k in RELEASE_SEAL_KEYS)
        assert recomp_sha == cm_p1["bundle_sha256"] == sealed_p1["common_bundle_sha256"] and ssot_m["bundle_sha256"] == cm_p1["ssot_ref"]["bundle_sha256"] == sealed_p1["ssot_bundle_sha256"]

        res_p1_idem = exp_tool.export_release(release_id="v1.03.01", data_dir=data_dir)
        assert res_p1_idem["status"] == "already_exported" and res_p1_idem["seal_status"] == "already_sealed"
        buf_p1 = io.StringIO()
        with redirect_stdout(buf_p1):
            rc_p1 = exp_tool.execute(release_id="v1.03.01", data_dir=data_dir)
        assert rc_p1 == 0 and ", origin=exports)" in buf_p1.getvalue()

        # 3) Fail-Fast patch bijection rejections [TOOL-DEVEX-14]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            exp_tool.export_release(release_id="v1.03.01_beta001", data_dir=data_dir, dry_run=True)
        mp_p1, mp_std = data_dir / "pins/v1.03.01" / RELEASE_MANIFEST_FILENAME, data_dir / "pins/v1.03" / RELEASE_MANIFEST_FILENAME
        orig_p1, orig_std = json.loads(mp_p1.read_text(encoding="utf-8")), json.loads(mp_std.read_text(encoding="utf-8"))
        for bad_patch in ({**orig_p1, "promotion_mode": "QUASI_E2E_COLD"}, {**orig_p1, "origin_dag": "iso"}, {**orig_p1, "origin_dag": "bogus"}):
            mp_p1.write_text(json.dumps(bad_patch), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                exp_tool.export_release(release_id="v1.03.01", data_dir=data_dir, dry_run=True)
        mp_p1.write_text(json.dumps(orig_p1), encoding="utf-8")
        for bad_std in ({**orig_std, "promotion_mode": "PATCH_EXPORTS"}, {**orig_std, "origin_dag": "exports"}):
            mp_std.write_text(json.dumps(bad_std), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
                exp_tool.export_release(release_id="v1.03", data_dir=data_dir, dry_run=True)
        mp_std.write_text(json.dumps(orig_std), encoding="utf-8")

        # 4) Cockpit 3-tuple semver sorting, origin_dag/change_reason exposure, beta attachment & HTML escaping
        ck_ws = self.tmp_path / "cockpit_patch_ws"
        ck_pins, ck_data = ck_ws / "data/pins", ck_ws / "data"
        ck_verdict = ck_ws / "docs/verdict.md"
        ck_verdict.parent.mkdir(parents=True, exist_ok=True)
        ck_verdict.write_text("# GO\n", encoding="utf-8")
        dummy_tgts = {
            "overture_raw": ck_data / "in/overture/2026-11-18.0", "overture": ck_data / "runs/overture/OV_1",
            "infra": ck_data / "infra/manifests/revisions/REV_1.json", "iso": ck_data / "runs/iso/ISO_1", "exports": ck_data / "runs/exports/EXP_1",
        }
        for dk, tp in dummy_tgts.items():
            if dk == "infra": tp.parent.mkdir(parents=True, exist_ok=True); tp.write_text("{}", encoding="utf-8")
            else: tp.mkdir(parents=True, exist_ok=True)
        xss_reason = 'Fix SVG <parks> & "roads"'
        for rid, st, par, pmode, orig, reas in (
            ("v1.02", "RELEASE", None, "E2E_FULL", None, None),
            ("v1.03", "RELEASE", "v1.02", "QUASI_E2E_COLD", None, None),
            ("v1.03.01", "RELEASE", "v1.03", "PATCH_EXPORTS", "exports", xss_reason),
            ("v1.03.10", "RELEASE", "v1.03.01", "PATCH_ISO", "iso", "Iso patch"),
            ("v1.04", "RELEASE", "v1.03.10", "E2E_FULL", None, None),
            ("v1.03.01_beta001", "BETA", "v1.03.01", None, None, None),
        ):
            rdir = ck_pins / rid
            rdir.mkdir(parents=True, exist_ok=True)
            for dk, tp in dummy_tgts.items():
                os.symlink(Path(os.path.relpath(tp, rdir)).as_posix(), rdir / dk)
            (rdir / RELEASE_MANIFEST_FILENAME).write_text(json.dumps({
                "schema_version": "release_pin_v1", "release_id": rid, "status": st, "promotion_mode": pmode, "origin_dag": orig, "change_reason": reas,
                "parent": par, "created_at": "2026-12-23T16:20:00+01:00", "build_id": "b771-lot326.2", "git_commit": "db7f0ed4", "go_verdict_report": "docs/verdict.md",
                "own": ["exports"] if orig else list(dummy_tgts.keys()), "inherited": {"iso": "v1.03"} if orig else {},
                **{dk: {"source_run_id": tp.stem if dk == "infra" else tp.name, "target_rel": tp.relative_to(ck_data).as_posix()} for dk, tp in dummy_tgts.items()},
            }), encoding="utf-8")
        os.symlink("v1.04", ck_pins / "latest")

        scan = CockpitReleasePinsMixin.scan_pinned_releases(ck_ws, {"global.data_dir": ck_data.as_posix()})
        assert scan["latest_release_id"] == "v1.04"
        assert [r["release_id"] for r in scan["official_releases"]] == ["v1.04", "v1.03.10", "v1.03.01", "v1.03", "v1.02"]
        by_id = {r["release_id"]: r for r in scan["official_releases"]}
        assert by_id["v1.03.01"]["origin_dag"] == "exports" and by_id["v1.03.01"]["change_reason"] == xss_reason
        assert by_id["v1.03"]["origin_dag"] == "" and by_id["v1.03"]["change_reason"] == ""
        assert [b["release_id"] for b in scan["betas_by_parent"]["v1.03.01"]] == ["v1.03.01_beta001"]

        class _RenderStub(CockpitReleasePinsMixin):
            @staticmethod
            def detail_page_relpath(kind: str, item_id: str) -> str: return f"details/{kind}_{item_id}.html"
            @staticmethod
            def rel_fs_href(page_p: Path, target_p: Path) -> str: return Path(os.path.relpath(target_p, page_p.parent)).as_posix()

        page_p = ck_ws / "data/cockpit/e2e.html"
        page_p.parent.mkdir(parents=True, exist_ok=True)
        html_sec = _RenderStub.render_pinned_releases_section({"pinned_releases": scan}, page_p, ck_ws, {"idx_runs": {}, "idx_revs": {}})
        assert html_sec.index("<code>v1.04</code>") < html_sec.index("<code>v1.03.10</code>") < html_sec.index("<code>v1.03.01</code>") < html_sec.index("<code>v1.03</code>") < html_sec.index("<code>v1.02</code>")
        assert '<span class="chip" title="Fix SVG &lt;parks&gt; &amp; &quot;roads&quot;">origin:exports</span>' in html_sec
        assert '<span class="chip" title="Iso patch">origin:iso</span>' in html_sec
        assert "<td><span class=\"chip\">QUASI_E2E_COLD</span></td>" in html_sec
        assert "Beta iterations from v1.03.01 (1 betas" in html_sec and "v1.03.01_beta001" in html_sec
        assert re.search(r"(?:https?|file)://", html_sec, re.IGNORECASE) is None and "xmlns=" not in html_sec
