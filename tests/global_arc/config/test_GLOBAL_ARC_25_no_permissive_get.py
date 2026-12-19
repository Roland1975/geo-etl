# tests/global_arc/config/test_GLOBAL_ARC_25_no_permissive_get.py

import ast
from pathlib import Path
import re
from typing import Dict, List, Set
from unittest.mock import patch
import pytest

from core.logic_infra_build_transit_probes import InfraBuildTransitProbesProcessor
from core.utils.config.ssot_footprint_preflight import verify_active_footprint_preflight
from core.utils.config.ssot_footprint_resolver import resolve_toi_active_operators
from core.utils.config.toi_ring_resolver import compute_ring_res6_tiles_and_bbox, parse_toi_ring_slug
from core.utils.dag.dag_run_paths import get_dag_run_dir, iter_dag_run_dirs, resolve_run_dir
from core.utils.execution.exec_valhalla_manifest_refs import resolve_protected_valhalla_tiles_hashes
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.config.mixin_config import ConfigSuiteMixin
from tools.discover_sources import DiscoverSourcesTool
from tools.mixins.build_transit_baseline.mixin_infra_cache_admin import InfraCacheAdminMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_indexer import CockpitE2eIndexerMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_runs_indexer import CockpitRunsIndexerMixin
from tools.mixins.datalake_cockpit.mixin_cockpit_store_scanner import CockpitStoreScannerMixin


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
            r"global\.cube_theme_dimensions|global\.transit_route_types|"
            r"global\.gtfs_sources_cfg_csv|global\.gtfs_route_types_cfg_csv|global\.valhalla_routing_profiles_cfg_csv|"
            r"global\.halo_buffer_km|global\.active_osm_bundle|global\.active_countries|global\.output_base_dir|"
            r"perimeters_toi\.ring_ks|perimeters_toi\.ring_suffix_pattern|perimeters_toi\.ring_clip_to_profile|"
            r"global\.audit_fast_summarize_max_rows|global\.audit_struct_array_max_items|"
            r"infra_build_valhalla_graph\.mjolnir_max_cache_size|infra_build_valhalla_graph\.valhalla_docker_uid_gid|"
            r"infra_build_transit_probes\.(?:enabled|probes_memory_limit_gb)|"
            r"(?:[a-z0-9_]+|\{self\.dag_id\})\.(?:division_levels_cfg_csv|gtfs_sources_cfg_csv|export_ascii_reports|p7_preclip_min_cells|lpt_waves_per_worker|"
            r"true_intersection_max_dist_m|h3_res8_halo_ring_k|probes_memory_limit_gb|prune_obsolete_cache|"
            r"oneway_offset_penalty_factor|enable_sovereign_hygiene_filter|onramp_junction_max_dist_m|"
            r"max_walk_euclid_m|max_bike_euclid_m|max_auto_euclid_m|chunk_flush_min_rows|"
            r"street_lexical_rules_cfg_csv))$"
        )
        cfg_aliases = {"config", "CONFIG", "cfg", "cfg_obj", "active_cfg", "base_config", "inputs_dict"}
        cfg_prefixes = ("global.", "engine.", "dag.", "dags.", "infra_dag.", "overture_dag.", "fractal_limits.", "perimeters_toi.", "batch.")
        violations: List[str] = []
        scan_files = [Path("main.py")]
        for d in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if d.exists():
                scan_files.extend(sorted(d.rglob("*.py")))
        bad_cfg = self.tmp_path / "bad_cfg_guard.py"
        bad_cfg.write_text(
            "def f(self, config, d, ok, sid, cfg_obj):\n"
            "    if ok and 'global.active_countries' in self.config: return True\n"
            "    if 'global.output_base_dir' not in config: return False\n"
            "    if 'global.output_base_dir' in cfg_obj: return False\n"
            "    if 'infra_build_transit_probes.enabled' in self.config: return False\n"
            "    if 'infra_build_transit_probes.probes_memory_limit_gb' in config: return False\n"
            "    if f'{sid}.prune_obsolete_cache' in self.config: return False\n"
            "    if 'global.overture_base_dir' in config: return False\n"
            "    if 'perimeters_toi.ring_ks' in config: return d.get('perimeters_toi.ring_ks') or d.get('batch.max_timeout_sec')\n"
            "    return False\n",
            encoding="utf-8",
        )
        targeted_strict_keys: Dict[str, Set[str]] = {
            "tools/mixins/datalake_cockpit/mixin_cockpit_store_scanner.py": {"global.overture_base_dir", "global.overture_manifest_path", "global.infra_manifest_path", "global.valhalla_cache_dir", "infra_build_routing_pillars.macro_rare_radii_m"},
            "tools/mixins/datalake_cockpit/mixin_cockpit_runs_indexer.py": {"global.metrics_dir"},
            "tools/mixins/datalake_cockpit/mixin_cockpit_e2e_indexer.py": {"global.metrics_dir"},
            "tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py": {
                "infra_build_routing_pillars.macro_rare_radii_m", "global.overture_base_dir", "global.overture_release",
                "global.overture_source_dataset", "global.overture_manifest_path", "global.infra_manifest_path",
            },
            "core/utils/config/ssot_footprint_preflight.py": {"global.perimeters_toi_cfg_csv"},
            "core/utils/execution/exec_valhalla_manifest_refs.py": {"global.infra_manifest_path", "global.perimeters_toi_cfg_csv"},
            bad_cfg.as_posix(): {"global.overture_base_dir"},
        }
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
                        if key_str and (mandatory_key_re.match(key_str) or key_str in targeted_strict_keys.get(rel, set())):
                            bucket.append(f"{rel}:{node.lineno}: AST forbidden silent membership guard -> {ast.unparse(node)}")
        assert len(neg_cfg_violations) == 10, f"[GLOBAL-ARC-25] Negative AST membership guard failed: {neg_cfg_violations}"

        op_re = re.compile(r"['\"](?:SNCB|STIB|TEC|De Lijn|CFL|RGTR|NS|SNCF|RATP|DB|DELIJN|NMBS|MIVB)['\"]")
        for op_dir in (Path("tools/mixins/build_transit_baseline"), Path("tools/mixins/prepare_infra_sources")):
            for py_file in sorted(op_dir.glob("*.py")):
                clean_code = read_code_without_comments(py_file)
                for idx, line in enumerate(clean_code.splitlines(), start=1):
                    if op_re.search(line):
                        violations.append(f"{py_file.as_posix()}:{idx}: hardcoded GTFS operator literal -> {line.strip()}")

        if violations:
            pytest.fail("[GLOBAL-ARC-25] Permissive .get() or silent fallback detected in production modules:\n" + "\n".join(violations))

        # Runtime Fail-Fast checks on ring resolver, dag_run_paths, ssot_footprint_resolver & discover_sources
        assert parse_toi_ring_slug("brussels_ring1_res6") == ("brussels", 1)
        with pytest.raises(KeyError, match=r"perimeters_toi\.ring_ks"):
            parse_toi_ring_slug("brussels_ring1_res6", config={})
        with pytest.raises(KeyError, match=r"perimeters_toi\.ring_ks"):
            compute_ring_res6_tiles_and_bbox({}, [4.2, 50.8, 4.5, 50.9], 1)
        with pytest.raises(KeyError, match=r"perimeters_toi\.ring_clip_to_profile"):
            compute_ring_res6_tiles_and_bbox({"perimeters_toi.ring_ks": [1, 2, 3]}, [4.2, 50.8, 4.5, 50.9], 1)
        cfg_no_out = {k: v for k, v in self.config.items() if k != "global.output_base_dir"}
        cfg_empty_out = {**cfg_no_out, "global.output_base_dir": ""}
        for fn in (
            lambda c: get_dag_run_dir(c, "iso", "ISO_20261204T010644_test"),
            lambda c: iter_dag_run_dirs(c, dag_name="iso"),
            lambda c: resolve_run_dir(c, run_override="ISO_20261204T010644_test", dag_name="iso"),
        ):
            with pytest.raises(KeyError, match=r"global\.output_base_dir"):
                fn(cfg_no_out)
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"):
                fn(cfg_empty_out)
        with pytest.raises(KeyError, match=r"global\.gtfs_sources_cfg_csv"):
            resolve_toi_active_operators({"global.active_countries": ["BE"]})
        with pytest.raises(KeyError, match=r"http"):
            DiscoverSourcesTool.discover_gtfs_sources({"gtfs_sources": []}, ["BE"], offline=True)
        with pytest.raises(KeyError, match=r"http"):
            DiscoverSourcesTool.discover_osm_geofabrik_sources(
                {"osm_geofabrik": {"unitary_regions": {}, "split_parent_regions": {}, "source_key_map": {}}},
                [4.2, 50.8, 4.5, 50.9],
                offline=True,
            )
        assert "1.62" not in Path("config/sources_catalog.yaml").read_text(encoding="utf-8")

        # Runtime Fail-Fast checks on Cockpit scanners, Preflight & Stage 55 transit probes
        with pytest.raises(KeyError, match=r"global\.overture_base_dir"): CockpitStoreScannerMixin.scan_overture_store(self.tmp_path, {})
        with pytest.raises(KeyError, match=r"global\.overture_manifest_path"): CockpitStoreScannerMixin.scan_overture_store(self.tmp_path, {"global.overture_base_dir": "data/in/overture"})
        with pytest.raises(KeyError, match=r"global\.infra_manifest_path"): CockpitStoreScannerMixin.scan_infra_store(self.tmp_path, {})
        with pytest.raises(KeyError, match=r"global\.valhalla_cache_dir"): CockpitStoreScannerMixin.scan_infra_store(self.tmp_path, {"global.infra_manifest_path": "data/infra/manifests/infra_manifest.json"})
        csv_ws = self.tmp_path / "cockpit_csv_ws"
        (csv_ws / "config/csv").mkdir(parents=True, exist_ok=True)
        cfg_no_radii = {k: v for k, v in self.config.items() if k != "infra_build_routing_pillars.macro_rare_radii_m"}
        with pytest.raises(KeyError, match=r"infra_build_routing_pillars\.macro_rare_radii_m"): CockpitStoreScannerMixin.scan_infra_store(csv_ws, cfg_no_radii)
        cfg_bad_radii = {**self.config, "infra_build_routing_pillars.macro_rare_radii_m": [0, 0, 0]}
        with patch("tools.mixins.datalake_cockpit.mixin_cockpit_store_scanner.logger.warning") as mock_warn:
            CockpitStoreScannerMixin.scan_infra_store(csv_ws, cfg_bad_radii)
            assert any("[TOOL-DEVEX-12]" in str(c.args[0]) for c in mock_warn.call_args_list)
        with pytest.raises(KeyError, match=r"global\.metrics_dir"): CockpitRunsIndexerMixin.scan_runs_index(self.tmp_path, {"global.output_base_dir": "data/runs"})
        with pytest.raises(KeyError, match=r"global\.metrics_dir"): CockpitE2eIndexerMixin.load_e2e_metrics_sources(self.tmp_path, {})
        with pytest.raises(KeyError, match=r"global\.perimeters_toi_cfg_csv"): verify_active_footprint_preflight({}, toi_slug="brussels", root_dir=None)
        cfg_no_pmem = {k: v for k, v in self.config.items() if k != "infra_build_transit_probes.probes_memory_limit_gb"}
        with pytest.raises(KeyError, match=r"infra_build_transit_probes\.probes_memory_limit_gb"): InfraBuildTransitProbesProcessor(self.db, config=cfg_no_pmem)
        cfg_no_pprune = {k: v for k, v in self.config.items() if k != "infra_build_transit_probes.prune_obsolete_cache"}
        assert "infra_build_isochrones_res9.prune_obsolete_cache" in cfg_no_pprune
        proc_s55 = InfraBuildTransitProbesProcessor(self.db, config=cfg_no_pprune)
        with patch("core.mixins.infra_build_routing_pillars.mixin_infra_probes_and_manifest.InfraBuildIsochronesRes9Processor.publish_infra_manifest_atomic", return_value=self.tmp_path / "infra_manifest.json"), patch("core.mixins.infra_build_routing_pillars.mixin_infra_probes_and_manifest.export_infra_maps", return_value=None):
            with pytest.raises(KeyError, match=r"infra_build_transit_probes\.prune_obsolete_cache"):
                proc_s55.publish_stage50_infra_manifest(
                    {"tiles_hash": "a" * 16},
                    {"overture_origins_hash": "b" * 16, "overture_targets_hash": "c" * 16, "routing_cfg_hash": "d" * 16},
                    "INFRA_TEST", "2026-11-18.0", "brussels",
                )
        with pytest.raises(KeyError, match=r"global\.infra_manifest_path"):
            resolve_protected_valhalla_tiles_hashes({k: v for k, v in self.config.items() if k != "global.infra_manifest_path"}, "a" * 16, lambda _c: ("", {}))
        with pytest.raises(KeyError, match=r"global\.perimeters_toi_cfg_csv"):
            resolve_protected_valhalla_tiles_hashes({k: v for k, v in self.config.items() if k != "global.perimeters_toi_cfg_csv"}, "a" * 16, lambda _c: ("", {}))
        for req_k in ("infra_build_routing_pillars.macro_rare_radii_m", "global.overture_base_dir", "global.overture_release", "global.overture_source_dataset", "global.overture_manifest_path", "global.infra_manifest_path"):
            with pytest.raises(KeyError, match=re.escape(req_k)):
                InfraCacheAdminMixin._resolve_active_v3_hashes({k: v for k, v in self.config.items() if k != req_k}, "uccle_churchill", {}, {})
