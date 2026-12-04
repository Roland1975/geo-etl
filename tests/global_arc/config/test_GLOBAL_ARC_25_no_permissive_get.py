# tests/global_arc/config/test_GLOBAL_ARC_25_no_permissive_get.py

import ast
from pathlib import Path
import re
from typing import List
import pytest

from core.utils.config.ssot_footprint_resolver import resolve_toi_active_operators
from core.utils.config.toi_ring_resolver import compute_ring_res6_tiles_and_bbox, parse_toi_ring_slug
from core.utils.dag.dag_run_paths import get_dag_run_dir, iter_dag_run_dirs, resolve_run_dir
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.config.mixin_config import ConfigSuiteMixin
from tools.discover_sources import DiscoverSourcesTool


class TestGlobalArc25NoPermissiveGet(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Static & AST Meta-Test forbidding config.get(), alias .get() and silent fallbacks."""

    def test_GLOBAL_ARC_25_no_permissive_config_get_in_codebase(self) -> None:
        assert not Path("core/filters.py").exists(), "[GLOBAL-ARC-25] Residual core/filters.py must be deleted."
        assert "filter_script_path" not in Path("config/ini/global_dags.ini").read_text(encoding="utf-8")
        forbidden_re = re.compile(
            r"\b(?:self\.)?config\.get\s*\("
            r"|\bCONFIG\.get\s*\("
            r"|\b(?:self\.)?inputs_dict\.get\s*\("
            r"|\bDEFAULT_INCLUDED_SCHEMAS\b"
            r"|\bDEFAULT_THEME_DIMS\b"
            r"|\bDEFAULT_ACCESSIBILITY_TARGETS\b"
            r"|\bglobal\.filter_script_path\b"
        )
        mandatory_key_re = re.compile(
            r"^(?:engine\.temp_dir|global\.active_h3_resolution|global\.origin_anchor_h3_resolution|"
            r"build_isochrones\.habitable_roads_classes|compute_metrics\.included_schemas|"
            r"global\.cube_theme_dimensions|global\.transit_route_types|"
            r"global\.gtfs_sources_cfg_csv|global\.gtfs_route_types_cfg_csv|global\.valhalla_routing_profiles_cfg_csv|"
            r"global\.halo_buffer_km|global\.active_osm_bundle|global\.active_countries|global\.output_base_dir|"
            r"perimeters_toi\.ring_ks|perimeters_toi\.ring_suffix_pattern|perimeters_toi\.ring_clip_to_profile|"
            r"global\.audit_fast_summarize_max_rows|global\.audit_struct_array_max_items|"
            r"infra_build_valhalla_graph\.mjolnir_max_cache_size|infra_build_valhalla_graph\.valhalla_docker_uid_gid|"
            r"(?:[a-z0-9_]+|\{self\.dag_id\})\.(?:division_levels_cfg_csv|gtfs_sources_cfg_csv|export_ascii_reports|p7_preclip_min_cells|lpt_waves_per_worker|"
            r"true_intersection_max_dist_m|h3_res8_halo_ring_k|"
            r"oneway_offset_penalty_factor|enable_sovereign_hygiene_filter|onramp_junction_max_dist_m|"
            r"max_walk_euclid_m|max_bike_euclid_m|max_auto_euclid_m|chunk_flush_min_rows|"
            r"street_lexical_rules_cfg_csv))$"
        )
        cfg_aliases = {"config", "CONFIG", "cfg", "active_cfg", "base_config", "inputs_dict"}
        cfg_prefixes = ("global.", "engine.", "dag.", "dags.", "infra_dag.", "overture_dag.", "fractal_limits.", "perimeters_toi.", "batch.")
        violations: List[str] = []
        scan_files = [Path("main.py")]
        for d in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if d.exists():
                scan_files.extend(sorted(d.rglob("*.py")))
        bad_cfg = self.tmp_path / "bad_cfg_guard.py"
        bad_cfg.write_text(
            "def f(self, config, d, ok):\n"
            "    if ok and 'global.active_countries' in self.config:\n"
            "        return True\n"
            "    if 'global.output_base_dir' not in config:\n"
            "        return False\n"
            "    if 'perimeters_toi.ring_ks' in config:\n"
            "        return d.get('perimeters_toi.ring_ks') or d.get('batch.max_timeout_sec')\n"
            "    return False\n",
            encoding="utf-8",
        )
        neg_cfg_violations: List[str] = []
        for py_file in [*scan_files, bad_cfg]:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            bucket = neg_cfg_violations if py_file == bad_cfg else violations
            clean_code = read_code_without_comments(py_file)
            for idx, line in enumerate(clean_code.splitlines(), start=1):
                if forbidden_re.search(line):
                    bucket.append(f"{rel}:{idx}: {line.strip()}")
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                    if rel == "config/settings.py":
                        continue
                    recv = node.func.value
                    is_cfg_recv = (
                        (isinstance(recv, ast.Name) and recv.id in cfg_aliases)
                        or (isinstance(recv, ast.Attribute) and isinstance(recv.value, ast.Name) and recv.value.id == "self" and recv.attr in cfg_aliases)
                    )
                    first_key = node.args[0].value if (node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)) else ""
                    if is_cfg_recv or first_key.startswith(cfg_prefixes):
                        bucket.append(f"{rel}:{node.lineno}: AST forbidden .get() -> {ast.unparse(node)}")
                elif isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
                    comp_is_cfg = any(
                        (isinstance(c, ast.Name) and c.id in cfg_aliases)
                        or (isinstance(c, ast.Attribute) and isinstance(c.value, ast.Name) and c.value.id == "self" and c.attr in cfg_aliases)
                        for c in node.comparators
                    )
                    if comp_is_cfg:
                        key_str = ""
                        if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                            key_str = node.left.value
                        elif isinstance(node.left, ast.JoinedStr):
                            key_str = "".join(
                                p.value if isinstance(p, ast.Constant) and isinstance(p.value, str) else "{self.dag_id}"
                                for p in node.left.values
                            )
                        if key_str and mandatory_key_re.match(key_str):
                            bucket.append(f"{rel}:{node.lineno}: AST forbidden silent membership guard -> {ast.unparse(node)}")
        assert len(neg_cfg_violations) == 5, f"[GLOBAL-ARC-25] Negative AST membership guard failed: {neg_cfg_violations}"

        op_re = re.compile(r"['\"](?:SNCB|STIB|TEC|De Lijn|CFL|RGTR|NS|SNCF|RATP|DB|DELIJN|NMBS|MIVB)['\"]")
        for op_dir in (Path("tools/mixins/build_transit_baseline"), Path("core/mixins/ingest_overture_transit"), Path("tools/mixins/prepare_infra_sources")):
            for py_file in sorted(op_dir.glob("*.py")):
                clean_code = read_code_without_comments(py_file)
                for idx, line in enumerate(clean_code.splitlines(), start=1):
                    if op_re.search(line):
                        violations.append(f"{py_file.as_posix()}:{idx}: hardcoded GTFS operator literal -> {line.strip()}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-25] Permissive .get() or silent fallback detected in production modules:\n"
                + "\n".join(violations)
            )

        # Runtime Fail-Fast checks on ring resolver, dag_run_paths, ssot_footprint_resolver & discover_sources
        assert parse_toi_ring_slug("brussels_ring1_res6") == ("brussels", 1)
        with pytest.raises(KeyError):
            parse_toi_ring_slug("brussels_ring1_res6", config={})
        with pytest.raises(KeyError):
            compute_ring_res6_tiles_and_bbox({}, [4.2, 50.8, 4.5, 50.9], 1)
        with pytest.raises(KeyError):
            compute_ring_res6_tiles_and_bbox({"perimeters_toi.ring_ks": [1, 2, 3]}, [4.2, 50.8, 4.5, 50.9], 1)
        cfg_no_out = {k: v for k, v in self.config.items() if k != "global.output_base_dir"}
        cfg_empty_out = {**cfg_no_out, "global.output_base_dir": ""}
        for fn in (
            lambda c: get_dag_run_dir(c, "iso", "ISO_20261204T010644_test"),
            lambda c: iter_dag_run_dirs(c, dag_name="iso"),
            lambda c: resolve_run_dir(c, run_override="ISO_20261204T010644_test", dag_name="iso"),
        ):
            with pytest.raises(KeyError):
                fn(cfg_no_out)
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"):
                fn(cfg_empty_out)
        with pytest.raises(KeyError):
            resolve_toi_active_operators({"global.active_countries": ["BE"]})
        with pytest.raises(KeyError):
            DiscoverSourcesTool.discover_gtfs_sources({"gtfs_sources": []}, ["BE"], offline=True)
        with pytest.raises(KeyError):
            DiscoverSourcesTool.discover_osm_geofabrik_sources(
                {"osm_geofabrik": {"unitary_regions": {}, "split_parent_regions": {}, "source_key_map": {}}},
                [4.2, 50.8, 4.5, 50.9],
                offline=True,
            )
        assert "1.62" not in Path("config/sources_catalog.yaml").read_text(encoding="utf-8")
