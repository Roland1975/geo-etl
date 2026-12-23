# tests/reg/exports/test_REG_EXP_03_map_view_override.py

import ast
import contextlib
import json
from pathlib import Path
import subprocess
from typing import Any, Dict, Tuple
from unittest.mock import patch
import pytest

from config.settings import StrictConfig, load_config
from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import DataradeInteractiveMapMixin
import core.utils.geometry as geom_pkg
from core.utils.geometry.halo_envelope import parse_map_view_overrides as halo_parse_map_view_overrides
from core.utils.utils_dag_routing import get_dag_spec
from core.utils.utils_execution import get_stage_dir_name
import core.utils.utils_geometry as geom_facade
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin
from tools.toggle_aliases import ToggleAliasesTool, parse_stages

_BANNED_CRS_4326 = "EPSG" + ":4326"
_BANNED_CRS_3812 = "EPSG" + ":3812"


class TestRegExp03MapViewOverride(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Declarative sql_minimap_bbox_overrides & make exp-docs map_view chaining."""

    def test_REG_EXP_03_map_view_override(self) -> None:
        # 1) INI default key "" & make -n exp-docs/exp-activate dry-run propagation of --map-view
        base_cfg = load_config(apply_override=False)
        assert base_cfg["exp_assemble_portal_kits_and_map.sql_minimap_bbox_overrides"] == ""
        mv_sample = "dr_sample_brussels_free:sample_m1:4.34000,50.80500,4.38000,50.82500"
        for tgt, extra in (("exp-docs", ()), ("exp-activate", ('stages=30-40',))):
            res_mk = subprocess.run(["make", "-n", tgt, *extra, f"map_view={mv_sample}"], capture_output=True, text=True, check=True)
            assert "--map-view" in res_mk.stdout and mv_sample in res_mk.stdout

        # 2) ToggleAliasesTool normalization (no space before ';'), injection with & without pre-existing section, load_config round-trip & 0 inline comment
        exec_order = get_dag_spec(base_cfg, "exports")["execution_order"]
        raw_multi = "r1:q1:4.34,50.80,4.38,50.82 ; r2:q2:5.70,49.60,5.95,49.72"
        exp_clean = "r1:q1:4.34,50.80,4.38,50.82;r2:q2:5.70,49.60,5.95,49.72"
        for tag, stages_s in (("existing_sec", "10-20"), ("new_sec", "10-40")):
            ov_dir = self.tmp_path / f"ov_{tag}"
            ov_path = ToggleAliasesTool.generate_override_file(parse_stages(stages_s, exec_order), exec_order, override_dir=ov_dir, dag_name="exports", map_view_override=raw_multi)
            ov_txt = ov_path.read_text(encoding="utf-8")
            assert "[exp_assemble_portal_kits_and_map]" in ov_txt and f'sql_minimap_bbox_overrides = "{exp_clean}"' in ov_txt
            assert all(not ConfigSuiteMixin.has_inline_comment(ln) for ln in ov_txt.splitlines() if ln.strip() and not ln.lstrip().startswith((";", "#")))
            reloaded = load_config(override_dir_name=ov_dir.as_posix(), apply_override=True, dag_name="exports")
            assert reloaded["exp_assemble_portal_kits_and_map.sql_minimap_bbox_overrides"] == exp_clean

        # 3) parse_map_view_overrides ratio 780/462 in EPSG:3035, pure-geometry re-export parity & map_geom["_bbox_overrides"] wiring
        metric_crs = str(base_cfg["global.metric_crs"]).strip().strip('"').strip("'")
        assert geom_pkg.parse_map_view_overrides is halo_parse_map_view_overrides
        assert geom_facade.parse_map_view_overrides is halo_parse_map_view_overrides
        parsed = DataradeInteractiveMapMixin().parse_map_view_overrides(exp_clean, metric_crs)
        assert halo_parse_map_view_overrides(exp_clean, metric_crs) == parsed
        assert set(parsed.keys()) == {("r1", "q1"), ("r2", "q2")}
        for min_x, max_x, min_y, max_y in parsed.values():
            assert max_x > min_x and max_y > min_y and abs(((max_x - min_x) / (max_y - min_y)) - (780.0 / 462.0)) < 1e-4
        parsed_ar2 = halo_parse_map_view_overrides(exp_clean, metric_crs, aspect_ratio=2.0)
        for min_x, max_x, min_y, max_y in parsed_ar2.values():
            assert abs(((max_x - min_x) / (max_y - min_y)) - 2.0) < 1e-4
        for bad_ar in (0.0, -1.5, float("nan"), float("inf")):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                halo_parse_map_view_overrides(exp_clean, metric_crs, aspect_ratio=bad_ar)
        toggle_tree = ast.parse(Path("tools/toggle_aliases.py").read_text(encoding="utf-8"), filename="tools/toggle_aliases.py")
        toggle_imports = {
            (n.module or "") if isinstance(n, ast.ImportFrom) else a.name
            for n in ast.walk(toggle_tree) if isinstance(n, (ast.Import, ast.ImportFrom))
            for a in (n.names if isinstance(n, ast.Import) else [ast.alias(name="")])
        }
        assert all(not imp.startswith("core.mixins.exp_assemble_portal_kits_and_map") for imp in toggle_imports)
        assert DataradeInteractiveMapMixin().parse_map_view_overrides("", metric_crs) == {}

        c_root, r_root, rel_dir = self.tmp_path / "can", self.tmp_path / "rol", self.tmp_path / "release_v1.0"
        c_root.mkdir(); r_root.mkdir()
        cfg_ok = StrictConfig(self.config)
        cfg_ok["exp_assemble_portal_kits_and_map.sql_minimap_bbox_overrides"] = exp_clean
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_ok)
        captured: Dict[str, Any] = {}
        patches: Tuple[Tuple[str, Dict[str, Any]], ...] = (
            ("build_territory_boundaries_geojson", {"return_value": ({}, {})}),
            ("materialize_datarade_flat_catalog", {"return_value": {"deliverables": [], "files": []}}),
            ("generate_parquet_txt_companions", {"return_value": {"companions": []}}),
            ("write_datarade_s3_upload_manifest", {"return_value": rel_dir / "s3.json"}),
            ("build_data_dictionary_and_changelog", {"return_value": ({}, {})}),
            ("render_portal_playbooks_and_listings", {"return_value": {"total_active_routes": 13, "playbooks": {}, "listings": {}}}),
            ("render_legal_and_manifests", {"return_value": {"legal_files": [], "delta_sharing_config": None, "gtfs_operators_count": 13}}),
            ("render_portal_sql_scripts", {"return_value": []}),
            ("render_portal_notebooks", {"return_value": {"client_notebooks": {}, "qa_notebook": None, "all_notebooks": []}}),
            ("render_master_pricing_matrix", {"return_value": rel_dir / "m.md"}),
            ("render_portal_pricing_matrices", {"return_value": {}}),
            ("_extract_res6_tile_matrix_and_contours", {"return_value": {"bounds": (0.0, 1.0, 0.0, 1.0), "raw_hex_xy": {}, "slug_r6": {}, "country_rings_xy": {}, "cities": []}}),
            ("render_portal_and_root_coverage_maps", {"return_value": {"portal_maps": {}, "root_svg_path": rel_dir / "a.svg", "mirror_svg_path": rel_dir / "b.svg", "root_size_bytes": 100, "res6_tiles_count": 1}}),
            ("render_marketing_asset_svgs", {"return_value": []}),
            ("render_portal_thematic_map_svgs", {"return_value": []}),
            ("build_route_business_sql_bundle", {"return_value": {"route_id": "r1", "territory_slug": "be_national", "sku_id": "PRO_FULL", "multi_table": [], "tables": {}}}),
            ("execute_business_sql_previews", {"return_value": {}}),
            ("render_datarade_sql_minimap_svgs", {"side_effect": lambda _d, _b, _p, mg, _cv, overture_divisions_dir=None: (captured.setdefault("ov", mg["_bbox_overrides"]), {"assets_dir": None, "svg_paths": {}, "svgs_count": 0, "total_bytes": 0})[1]}),
            ("render_datarade_business_sql_markdown", {"return_value": {"path": None, "routes_count": 0, "rendered_queries_count": 0, "showcase_blocks_count": 0}}),
            ("render_datarade_html_portal", {"return_value": {"index_path": None, "pages": [], "pages_count": 0}}),
            ("write_release_manifest_and_audit_report", {"return_value": {"portal_geojsons": {}, "portal_manifests": {}, "release_manifest": rel_dir / "rm.json", "reports": [], "audit_parquet": None}}),
        )
        with contextlib.ExitStack() as stack:
            for attr, kw in patches:
                stack.enter_context(patch.object(proc, attr, **kw))
            proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, root_dir=Path("."))
        assert captured["ov"] == parsed

        # 4) Fail-Fast guards: banned CRS, inverted/out-of-range BBOX, duplicate key, invalid id, non-numeric, syntax, control chars & missing INI key
        for bad_spec, crs_arg in (
            ("r1:q1:4.34,50.80,4.38,50.82", _BANNED_CRS_4326),
            ("r1:q1:4.34,50.80,4.38,50.82", _BANNED_CRS_3812),
            (f"r1:q1:{_BANNED_CRS_4326}", metric_crs),
            ("r1:q1:4.38,50.80,4.34,50.82", metric_crs),
            ("r1:q1:4.34,50.82,4.38,50.80", metric_crs),
            ("r1:q1:-181.0,50.80,4.38,50.82", metric_crs),
            ("r1:q1:4.34,-95.0,4.38,50.82", metric_crs),
            ("r1:q1:4.34,50.80,4.38,50.82;r1:q1:4.35,50.81,4.39,50.83", metric_crs),
            ("bad-id:q1:4.34,50.80,4.38,50.82", metric_crs),
            ("r1:q1:nan,50.80,4.38,50.82", metric_crs),
            ("r1:q1:abc,50.80,4.38,50.82", metric_crs),
            ("r1:q1:4.34,50.80,4.38", metric_crs),
            ("r1_only_no_colons", metric_crs),
            (" ; ; ", metric_crs),
        ):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                DataradeInteractiveMapMixin().parse_map_view_overrides(bad_spec, crs_arg)
        for bad_cli in ('r1:q1:4.34,50.80,4.38,50.82\n[global]', 'r1:q1:"4.34"', " ; ; ", "bad_syntax"):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                ToggleAliasesTool.generate_override_file(parse_stages("30-40", exec_order), exec_order, override_dir=self.tmp_path / "ov_bad", dag_name="exports", map_view_override=bad_cli)
        cfg_missing = StrictConfig(self.config)
        del cfg_missing["exp_assemble_portal_kits_and_map.sql_minimap_bbox_overrides"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_missing).process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, root_dir=Path("."))

        # 5) CLI catalog_version= override (make -n, stages 10-40 & 30-40 triplet_glob, variants, Fail-Fast, HANDS_OFF_INI & 5 .PHONY)
        for tgt, extra in (("exp-activate", ("stages=10-40",)), ("exp-docs", ())):
            mk_no_cv = subprocess.run(["make", "-n", tgt, *extra], capture_output=True, text=True, check=True)
            assert 'if [ -n "" ]; then CMD="$CMD --catalog-version \\"\\""; fi;' in mk_no_cv.stdout and "v1.03.01" not in mk_no_cv.stdout
            mk_cv = subprocess.run(["make", "-n", tgt, *extra, "catalog_version=v1.03.01"], capture_output=True, text=True, check=True)
            assert '--catalog-version \\"v1.03.01\\"' in mk_cv.stdout

        runs_cv = self.tmp_path / "runs_cv"
        iso_run = runs_cv / "iso" / "ISO_20261222T235708_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        iso_run.mkdir(parents=True)
        (iso_run / "lineage_manifest.json").write_text(json.dumps({"active_toi": "benelux_fr_de", "overture_dataset": "benelux_border_corridor", "overture_release": "2026-11-18.0", "profile": "benelux_fr_de__gtfs_peak", "drop_date": "2026-12-09"}), encoding="utf-8")
        ov_1040 = self.tmp_path / "ov_cv_1040"
        ov_p1040 = ToggleAliasesTool.generate_override_file(parse_stages("10-40", exec_order), exec_order, override_dir=ov_1040, runs_base_dir=runs_cv, dag_name="exports", parent_run_override=iso_run.name, catalog_version_override="v1.03.01")
        txt_1040 = ov_p1040.read_text(encoding="utf-8")
        assert txt_1040.count("[exp_build_canonical_packs]") == 1 and 'catalog_version = "v1.03.01"' in txt_1040 and f'parent_iso_run = "{iso_run.name}"' in txt_1040
        assert all(not ConfigSuiteMixin.has_inline_comment(ln) for ln in txt_1040.splitlines() if ln.strip() and not ln.lstrip().startswith((";", "#")))
        rel_1040 = load_config(override_dir_name=ov_1040.as_posix(), apply_override=True, dag_name="exports")
        assert rel_1040["exp_build_canonical_packs.catalog_version"] == "v1.03.01" and rel_1040["exp_build_canonical_packs.parent_iso_run"] == iso_run.name

        s10_dir, s20_dir = get_stage_dir_name(base_cfg, "exp_build_canonical_packs"), get_stage_dir_name(base_cfg, "exp_build_rollups_and_gis")
        exp_v03 = runs_cv / "exports" / "EXP_20261223T002949_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.03"
        exp_v0301 = runs_cv / "exports" / "EXP_20261223T170000_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.03.01"
        for erun in (exp_v03, exp_v0301):
            for sd in (s10_dir, s20_dir):
                (erun / sd).mkdir(parents=True, exist_ok=True)
                (erun / sd / "part_00.parquet").write_bytes(b"PAR1")
        ov_3040 = self.tmp_path / "ov_cv_3040"
        ov_p3040 = ToggleAliasesTool.generate_override_file(parse_stages("30-40", exec_order), exec_order, override_dir=ov_3040, runs_base_dir=runs_cv, dag_name="exports", parent_run_override=iso_run.name, catalog_version_override="v1.03.01")
        txt_3040 = ov_p3040.read_text(encoding="utf-8")
        assert txt_3040.count("[exp_build_canonical_packs]") == 1 and exp_v0301.name in txt_3040 and f"{exp_v03.name}/" not in txt_3040
        for cv_ok in ("v1.0", "v1.03", "v1.03.01", "v1.03.01_beta001"):
            ov_v = self.tmp_path / f"ov_cv_{cv_ok.replace('.', '_')}"
            ToggleAliasesTool.generate_override_file(parse_stages("10-40", exec_order), exec_order, override_dir=ov_v, dag_name="exports", catalog_version_override=cv_ok)
            assert load_config(override_dir_name=ov_v.as_posix(), apply_override=True, dag_name="exports")["exp_build_canonical_packs.catalog_version"] == cv_ok
        for bad_cv in ("", "   ", "v1.03\n[global]", "v1.03\r", "v1.03;bad", 'v1.03"bad', "v1.03'bad", "v1.03#c", "../v1.03", "v1.03/sub", "v1.03\\sub", "1.03", "v1.03.1", "v1.03.001", "v1.03 01", "v1.03_beta1", "latest"):
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\].*\[GLOBAL-ARC-25\]"):
                ToggleAliasesTool.generate_override_file(parse_stages("10-40", exec_order), exec_order, override_dir=self.tmp_path / "ov_cv_bad", dag_name="exports", catalog_version_override=bad_cv)
        iso_order = get_dag_spec(base_cfg, "iso")["execution_order"]
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\].*\[GLOBAL-ARC-25\]"):
            ToggleAliasesTool.generate_override_file(parse_stages("0-100", iso_order), iso_order, override_dir=self.tmp_path / "ov_cv_iso", dag_name="iso", catalog_version_override="v1.03.01")
        assert load_config(apply_override=False)["exp_build_canonical_packs.catalog_version"] == "v1.03"
        phony_lines = [ln for ln in Path("makefiles/04_dag_exports.mk").read_text(encoding="utf-8").splitlines() if ln.startswith(".PHONY:")]
        assert len(phony_lines) == 1 and len(phony_lines[0].split(":", 1)[1].split()) == 5
