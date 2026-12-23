# tests/tool/devex_cli/test_TOOL_DEVEX_14_patch_common_and_cockpit.py

import hashlib, io, json, os, re
from contextlib import redirect_stdout
from pathlib import Path
import pytest

from core.utils.dag.pin_resolver import RELEASE_MANIFEST_FILENAME
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_common_release_fixture import CommonReleaseFixtureMixin
from tools.export_common_release import ExportCommonReleaseTool
from tools.manage_pins import ManagePinsTool
from tools.mixins.datalake_cockpit import CockpitReleasePinsMixin
from tools.mixins.export_common_release import (
    COMMON_CATALOG_CSVS, COMMON_EXPORTS_META_FILES, COMMON_LEGAL_FILES,
    COMMON_MANIFEST_FILENAME, COMMON_SCHEMA_VERSION, RELEASE_SEAL_KEYS,
)
from tools.mixins.publish_ssot import SSOT_MANIFEST_FILENAME


class TestToolDevex14PatchCommonAndCockpit(CommonReleaseFixtureMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-14] [TOOL-DEVEX-12] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Hermetic tests for vX.XX.YY patch common export & cockpit 3-tuple semver."""

    def test_TOOL_DEVEX_14_patch_common_and_cockpit(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1) AST & fractal budget guards (<=250L, 4/4 defs, 0 nested, 0 bases, 0 modules.* imports)
        self.assert_common_release_ast_budgets(repo_root, (
            ("tools/mixins/datalake_cockpit/mixin_cockpit_release_pins.py", True, 4),
            ("tools/mixins/export_common_release/mixin_common_release_guards.py", True, 4),
            ("tools/export_common_release.py", False, None),
        ))

        # 2) ManagePinsTool + ExportCommonReleaseTool on standard v1.03 & patch v1.03.01
        repo, data_dir = self.init_temp_git_repo("patch_ws", "b771-lot326.2: patch_export_test", include_verdict=True)
        bid0, sha0 = "b729-lot317.1", "f108a14c"
        up = self.seed_upstream_dag_artifacts(data_dir, bid=bid0, gsha=sha0)
        exp_v103 = self.make_certified_exports_run(data_dir, "EXP_20261223T002949_v1.03", "v1.03", up["overture"].name, up["iso"].name, bid=bid0, gsha=sha0, marker="v1.03")
        exp_v10301 = self.make_certified_exports_run(data_dir, "EXP_20261223T161000_v1.03.01", "v1.03.01", up["overture"].name, up["iso"].name, bid="b771-lot326.2", gsha="db7f0ed4", marker="v1.03.01")
        pins_tool, exp_tool = ManagePinsTool(root_dir=repo), ExportCommonReleaseTool(root_dir=repo)
        base_targets = {k: up[k].name for k in ("overture_raw", "overture", "infra", "iso")}
        pins_tool.pin_release(release_id="v1.03", targets={**base_targets, "exports": exp_v103.name}, promotion_mode="E2E_FULL", verdict="docs/verdict.md", build_id=bid0, git_commit=sha0, data_dir=data_dir)
        reason_p1 = "Fix SVG basemap parks and roads"
        pins_tool.pin_release(release_id="v1.03.01", parent="v1.03", targets={"exports": exp_v10301.name}, promotion_mode="PATCH_EXPORTS", origin_dag="exports", change_reason=reason_p1, verdict="docs/verdict.md", build_id="b771-lot326.2", git_commit="db7f0ed4", data_dir=data_dir)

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
        ck_verdict.parent.mkdir(parents=True, exist_ok=True); ck_verdict.write_text("# GO\n", encoding="utf-8")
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
            rdir = ck_pins / rid; rdir.mkdir(parents=True, exist_ok=True)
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

        page_p = ck_ws / "data/cockpit/e2e.html"; page_p.parent.mkdir(parents=True, exist_ok=True)
        html_sec = _RenderStub.render_pinned_releases_section({"pinned_releases": scan}, page_p, ck_ws, {"idx_runs": {}, "idx_revs": {}})
        assert html_sec.index("<code>v1.04</code>") < html_sec.index("<code>v1.03.10</code>") < html_sec.index("<code>v1.03.01</code>") < html_sec.index("<code>v1.03</code>") < html_sec.index("<code>v1.02</code>")
        assert '<span class="chip" title="Fix SVG &lt;parks&gt; &amp; &quot;roads&quot;">origin:exports</span>' in html_sec
        assert '<span class="chip" title="Iso patch">origin:iso</span>' in html_sec
        assert '<td><span class="chip">QUASI_E2E_COLD</span></td>' in html_sec
        assert "Beta iterations from v1.03.01 (1 betas" in html_sec and "v1.03.01_beta001" in html_sec
        assert re.search(r"(?:https?|file)://", html_sec, re.IGNORECASE) is None and "xmlns=" not in html_sec
