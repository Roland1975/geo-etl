# tests/tool/devex_cli/mixin_common_release_fixture.py
"""[TOOL-DEVEX-14] [TOOL-DEVEX-17] Shared hermetic Git/pins/exports fixture builder and AST budget checks."""

import ast, json, os, subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from core.utils.dag.pin_resolver import RELEASE_MANIFEST_FILENAME, RELEASE_SCHEMA_VERSION
from tests.base_test import BaseGeoETLTest
from tools.mixins.export_common_release import COMMON_LEGAL_FILES


class CommonReleaseFixtureMixin(BaseGeoETLTest):
    """[TOOL-DEVEX-14] Shared hermetic builders for common release export, patch, and cockpit tests."""

    def init_temp_git_repo(self, name: str, commit_msg: str, *, include_verdict: bool = False) -> Tuple[Path, Path]:
        repo, data_dir = self.tmp_path / name, self.tmp_path / name / "data"
        seed = [
            (".gitignore", "data/\n"), ("config/agent_harness_contract.yaml", "contract: 1\n"),
            ("meta_prompt.yaml", "document:\n  title: mock\n"), ("AGENTS.md", "# AGENTS\n"),
            ("docs/ssot/prompt_initio.txt", "# prompt\n"), ("config/audit_rules.yaml", "stray_scanner:\n  tool_mixin_subdirs: []\n"),
        ]
        if include_verdict:
            seed.append(("docs/verdict.md", "# Verdict: GO\n"))
        for rel_p, body in seed:
            fp = repo / rel_p; fp.parent.mkdir(parents=True, exist_ok=True); fp.write_text(body, encoding="utf-8")
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "test@example.com"], ["git", "config", "user.name", "GeoETL Test"], ["git", "add", "."], ["git", "commit", "-q", "-m", commit_msg]):
            subprocess.run(cmd, cwd=str(repo), check=True, capture_output=True, text=True)
        return repo, data_dir

    def make_certified_exports_run(
        self, data_dir: Path, run_name: str, rel_sub_id: str, ov_run_name: str, iso_run_name: str, *,
        bid: Optional[str] = None, gsha: Optional[str] = None, marker: str = "", include_old_gtfs_op: bool = False,
    ) -> Path:
        exp_run = data_dir / "runs/exports" / run_name
        s40_dir, rel_sub = exp_run / "40_exp_validate_sandbox_and_publish", exp_run / f"release_{rel_sub_id}"
        for d in (s40_dir / "reports", exp_run / "csv", rel_sub / "datarade/manifests", rel_sub / "datarade/docs", rel_sub / "datarade/legal"):
            d.mkdir(parents=True, exist_ok=True)
        lin: Dict[str, Any] = {"overture_release": "2026-11-18.0", "overture_run_id": ov_run_name, "parent_iso_run_id": iso_run_name}
        if bid and gsha:
            lin.update({"run_id": run_name, "build_id": bid, "git_commit": gsha})
        (exp_run / "lineage_manifest.json").write_text(json.dumps(lin), encoding="utf-8")
        (s40_dir / "sandbox_validation_report.json").write_text(json.dumps({"status": "PASS", "global_status": "PASS", "exit_code": 0, "spec_id": "REG-EXP-04"}), encoding="utf-8")
        (s40_dir / "reports/01_report_exp_validate_sandbox_and_publish.txt").write_text("MODE: CERTIFIED_COMMERCIAL\nTOI: benelux_fr_de\n", encoding="utf-8")
        (exp_run / "csv/commercial_territories_cfg.csv").write_text("# c\nterritory_slug,enabled\nbe_national,true\nlu_basin,true\n", encoding="utf-8")
        (exp_run / "csv/commercial_portal_routing_cfg.csv").write_text("# c\nroute_id,enabled\nr1,true\nr2,true\nr3,false\n", encoding="utf-8")
        (exp_run / "csv/commercial_columns_cfg.csv").write_text("# c\ncol_name\nh3_res12\nlat\nlon\n", encoding="utf-8")
        gtfs_extra = "old_op,false\n" if include_old_gtfs_op else ""
        (exp_run / "csv/gtfs_sources_cfg.csv").write_text(f"# c\noperator_name,enabled\nstib,true\nsncb,true\n{gtfs_extra}", encoding="utf-8")
        rm_doc: Dict[str, Any] = {"crs": "OGC:CRS84", "deliverable_files_count": 105, "qa_companion_txt_count": 79, "routed_territories": ["be_national", "sample_brussels_uccle"], "sample_territories": ["sample_brussels_uccle"]}
        if marker:
            rm_doc["marker"] = marker
        sfx = f" {marker}" if marker else ""
        (rel_sub / "datarade/manifests/release_manifest.json").write_text(json.dumps(rm_doc), encoding="utf-8")
        (rel_sub / "datarade/manifests/s3_upload_manifest.json").write_text(json.dumps({"s3_bucket_uri": "s3://isfyou-geo-etl-commercial-eu-central-1", "s3_region": "eu-central-1"}), encoding="utf-8")
        (rel_sub / "datarade/manifests/territory_boundaries.geojson").write_text('{"type":"FeatureCollection","features":[]}\n', encoding="utf-8")
        (rel_sub / "datarade/docs/DATA_DICTIONARY.csv").write_text("col_name,dtype\nlat,DOUBLE\n", encoding="utf-8")
        (rel_sub / "datarade/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md").write_text(f"# Offers{sfx}\n", encoding="utf-8")
        (rel_sub / "datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md").write_text(f"# Playbook{sfx}\n", encoding="utf-8")
        (exp_run / "MASTER_CATALOG_AND_PRICING_MATRIX.md").write_text(f"# Master{sfx or ' Catalog Root'}\n", encoding="utf-8")
        for leg in COMMON_LEGAL_FILES:
            (rel_sub / "datarade/legal" / leg).write_text(f"# {leg}{sfx}\n", encoding="utf-8")
        return exp_run

    def seed_upstream_dag_artifacts(self, data_dir: Path, *, bid: Optional[str] = None, gsha: Optional[str] = None) -> Dict[str, Path]:
        ov_raw = data_dir / "in/overture/2026-11-18.0"
        ov_run = data_dir / "runs/overture/OVERTURE_20261222T152211_2026-11-18.0_benelux_border_corridor"
        inf_rev = data_dir / "infra/manifests/revisions/REV_20261222T235106_benelux_fr_de__gtfs_peak_abc123.json"
        iso_run = data_dir / "runs/iso/ISO_20261222T235708_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        for d in (ov_raw, ov_run, iso_run, inf_rev.parent):
            d.mkdir(parents=True, exist_ok=True)
        extra: Dict[str, Any] = {"build_id": bid, "git_commit": gsha} if (bid and gsha) else {}
        if extra:
            (ov_raw / "release_manifest.json").write_text(json.dumps({"overture_release": "2026-11-18.0", **extra}), encoding="utf-8")
        (ov_run / "lineage_manifest.json").write_text(json.dumps({**({"run_id": ov_run.name} if extra else {}), "overture_release": "2026-11-18.0", **extra}), encoding="utf-8")
        inf_rev.write_text(json.dumps({"revision_id": inf_rev.stem, **({"producer_run_id": "INFRA_1"} if extra else {}), "overture_release": "2026-11-18.0", "tiles_hash": "th1", "gtfs_bundle_hash": "gh1", "drop_date": "2026-12-09", **extra}), encoding="utf-8")
        (iso_run / "lineage_manifest.json").write_text(json.dumps({**({"run_id": iso_run.name} if extra else {}), "overture_release": "2026-11-18.0", "overture_run_id": ov_run.name, "tiles_hash": "th1", "gtfs_bundle_hash": "gh1", "drop_date": "2026-12-09", **extra}), encoding="utf-8")
        return {"overture_raw": ov_raw, "overture": ov_run, "infra": inf_rev, "iso": iso_run}

    def build_pinned_common_release_fixture(self, name: str = "ws", release_id: str = "v1.03", commit_msg: str = "b739-lot319.2: fixture") -> Tuple[Path, Path, Path, Path]:
        repo, data_dir = self.init_temp_git_repo(name, commit_msg)
        up = self.seed_upstream_dag_artifacts(data_dir)
        exp_run = self.make_certified_exports_run(data_dir, f"EXP_20261223T002949_2026-11-18.0_benelux_border_corridor_benelux_fr_de_{release_id}", release_id, up["overture"].name, up["iso"].name, include_old_gtfs_op=True)
        pin_dir = data_dir / "pins" / release_id
        pin_dir.mkdir(parents=True, exist_ok=True)
        targets = {**up, "exports": exp_run}
        for dk, tgt in targets.items():
            os.symlink(Path(os.path.relpath(tgt, pin_dir)).as_posix(), pin_dir / dk)
        os.symlink(release_id, data_dir / "pins/latest")
        rel_doc: Dict[str, Any] = {
            "schema_version": RELEASE_SCHEMA_VERSION, "release_id": release_id, "status": "RELEASE", "promotion_mode": "QUASI_E2E_COLD",
            "parent": "v1.02", "created_at": "2026-12-23T01:48:12+01:00", "build_id": "b729-lot317.1", "git_commit": "f108a14c",
            "lot_id": None, "batch_id": None, "go_verdict_report": "docs/verdict.md", "own": list(targets.keys()), "inherited": {},
            "overture_raw": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": up["overture_raw"].name, "symlink": "overture_raw", "target_rel": f"in/overture/{up['overture_raw'].name}"},
            "overture": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": up["overture"].name, "symlink": "overture", "target_rel": f"runs/overture/{up['overture'].name}"},
            "infra": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "revision_id": up["infra"].stem, "source_run_id": "INFRA_1", "symlink": "infra", "target_rel": f"infra/manifests/revisions/{up['infra'].name}"},
            "iso": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": up["iso"].name, "symlink": "iso", "target_rel": f"runs/iso/{up['iso'].name}"},
            "exports": {"build_id": "b729-lot317.1", "git_commit": "f108a14c", "source_run_id": exp_run.name, "symlink": "exports", "target_rel": f"runs/exports/{exp_run.name}"},
        }
        (pin_dir / RELEASE_MANIFEST_FILENAME).write_text(json.dumps(rel_doc, indent=2, sort_keys=True), encoding="utf-8")
        return repo, data_dir, pin_dir, exp_run

    @staticmethod
    def assert_common_release_ast_budgets(repo_root: Path, file_specs: Sequence[Tuple[str, bool, Optional[int]]]) -> None:
        for rel_f, is_mixin, exact_defs in file_specs:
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
                assert (len(methods) == exact_defs if exact_defs is not None else 1 <= len(methods) <= 4)
                assert all(not [s for s in ast.walk(m) if s is not m and isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))] for m in methods)
