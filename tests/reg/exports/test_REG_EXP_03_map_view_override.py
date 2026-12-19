# tests/reg/exports/test_REG_EXP_03_map_view_override.py

import ast
import contextlib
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
