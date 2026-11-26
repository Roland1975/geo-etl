# tests/global_arc/config/test_GLOBAL_ARC_25_no_permissive_get.py

import ast
from pathlib import Path
import re
from typing import List
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25NoPermissiveGet(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Static & AST Meta-Test forbidding config.get(), alias .get() and silent fallbacks."""

    def test_GLOBAL_ARC_25_no_permissive_config_get_in_codebase(self) -> None:
        assert not Path("core/filters.py").exists(), "[GLOBAL-ARC-25] Residual core/filters.py must be deleted."
        assert "filter_script_path" not in Path("config/ini/00_global.ini").read_text(encoding="utf-8")
        forbidden_re = re.compile(
            r"\b(?:self\.)?config\.get\s*\("
            r"|\bCONFIG\.get\s*\("
            r"|\b(?:self\.)?inputs_dict\.get\s*\("
            r"|\bDEFAULT_INCLUDED_SCHEMAS\b"
            r"|\bDEFAULT_THEME_DIMS\b"
            r"|\bDEFAULT_ACCESSIBILITY_TARGETS\b"
            r"|\bglobal\.filter_script_path\b"
            r"|if\s+f?['\"](?:engine\.temp_dir|global\.active_h3_resolution|global\.origin_anchor_h3_resolution|"
            r"build_isochrones\.habitable_roads_classes|compute_metrics\.included_schemas|"
            r"global\.cube_theme_dimensions|global\.transit_route_types|"
            r"global\.gtfs_sources_cfg_csv|global\.gtfs_route_types_cfg_csv|global\.valhalla_routing_profiles_cfg_csv|"
            r"global\.halo_buffer_km|global\.active_osm_bundle|global\.active_countries|"
            r"global\.audit_fast_summarize_max_rows|global\.audit_struct_array_max_items|"
            r"infra_build_valhalla_graph\.mjolnir_max_cache_size|infra_build_valhalla_graph\.valhalla_docker_uid_gid|"
            r"(?:[a-z0-9_]+|\{self\.dag_id\})\.(?:division_levels_cfg_csv|gtfs_sources_cfg_csv|export_ascii_reports|p7_preclip_min_cells|lpt_waves_per_worker|"
            r"true_intersection_max_dist_m|h3_res8_halo_ring_k|barrier_floor_m|"
            r"oneway_offset_penalty_factor|enable_sovereign_hygiene_filter|onramp_junction_max_dist_m|"
            r"max_walk_euclid_m|max_bike_euclid_m|max_auto_euclid_m|chunk_flush_min_rows|"
            r"street_lexical_rules_cfg_csv))['\"]\s+in\s+(?:(?:self\.)?config|CONFIG)"
        )
        cfg_aliases = {"config", "CONFIG", "cfg", "active_cfg", "base_config", "inputs_dict"}
        cfg_prefixes = ("global.", "engine.", "dag.", "dags.", "infra_dag.")
        violations: List[str] = []
        scan_files = [Path("main.py")]
        for d in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if d.exists():
                scan_files.extend(sorted(d.rglob("*.py")))
        for py_file in scan_files:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            clean_code = read_code_without_comments(py_file)
            for idx, line in enumerate(clean_code.splitlines(), start=1):
                if forbidden_re.search(line):
                    violations.append(f"{rel}:{idx}: {line.strip()}")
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
                        violations.append(f"{rel}:{node.lineno}: AST forbidden .get() -> {ast.unparse(node)}")

        op_re = re.compile(r"['\"](?:SNCB|STIB|TEC|De Lijn)['\"]")
        for op_dir in (Path("tools/mixins/build_transit_baseline"), Path("core/mixins/ingest_overture_transit")):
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
