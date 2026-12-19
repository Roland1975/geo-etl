# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py

import ast
from pathlib import Path
from typing import Dict, FrozenSet, Iterator, List, Set, Tuple
import pytest

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest

_INTERNAL_ROOTS: FrozenSet[str] = frozenset({"main", "config", "core", "executors", "tools"})
_OV_MODS: Tuple[str, ...] = (
    "core.logic_overture_", "core.mixins.overture_", "executors.exec_overture_", "tools.overture_admin",
    "tools.mixins.overture_admin", "tools.fetch_overture", "tools.audit_overture",
    "tools.mixins.audit_overture", "core.utils.dag.overture_", "core.utils.execution.exec_overture_",
)
_IN_MODS: Tuple[str, ...] = (
    "core.logic_infra_", "core.mixins.infra_", "executors.exec_infra_", "tools.build_transit_baseline",
    "tools.mixins.build_transit_baseline", "tools.build_valhalla_isochrones", "tools.mixins.build_valhalla_isochrones",
    "tools.prepare_infra_sources", "tools.mixins.prepare_infra_sources", "tools.discover_sources",
    "tools.mixins.discover_sources", "tools.migrate_infra_layout", "tools.mixins.migrate_infra_layout",
    "tools.export_infra_maps", "core.utils.config.infra_", "core.utils.dag.infra_", "core.utils.execution.exec_gtfs_",
    "core.utils.execution.exec_infra_", "core.utils.execution.exec_valhalla_", "core.utils.geometry.infra_",
)
_EX_MODS: Tuple[str, ...] = (
    "core.logic_exp_", "core.mixins.exp_", "executors.exec_exp_", "tools.sandbox_validator",
    "tools.mixins.sandbox_validator", "core.utils.config.exports_", "core.utils.dag.exports_",
)
_IS_MODS: Tuple[str, ...] = (
    "core.logic_", "executors.exec_", "core.mixins.backprop_", "core.mixins.build_",
    "core.mixins.compute_", "core.mixins.enrich_", "core.mixins.prep_", "core.utils.execution.exec_wide12_",
)
_DAG_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("dag_overture", _OV_MODS), ("dag_infra", _IN_MODS), ("dag_exports", _EX_MODS), ("dag_iso", _IS_MODS),
)
_ALL_DAGS: FrozenSet[str] = frozenset({"dag_overture", "dag_infra", "dag_iso", "dag_exports"})
_AGENT_HARNESS_FILES: FrozenSet[str] = frozenset(f"tools/{n}.py" for n in (
    "agy_run", "audit_dead_refs", "audit_fractal", "audit_workspace", "base_tool", "batch_scheduler",
    "batch_spawn_plan", "check_qa", "export_codebase", "generate_docs", "impact_graph", "make_help", "om_manager", "sync_headers",
))
_AGENT_HARNESS_DIRS: Tuple[str, ...] = tuple(f"tools/mixins/{d}/" for d in (
    "audit_fractal", "audit_workspace", "batch_scheduler", "export_codebase", "generate_docs", "impact_graph", "om_manager", "sync_headers",
))
_CONSUMER_FILES: FrozenSet[str] = frozenset(f"tools/{n}.py" for n in (
    "audit_parquet_meta", "capsule_audit", "capsule_widget", "datalake_cockpit", "diff_brands_stratum",
    "export_validate", "inspect_capsule", "metrics_forecast", "qa_viewer", "reproduce_script", "schema_probe", "sql_probe",
))
_CONSUMER_DIRS: Tuple[str, ...] = tuple(f"tools/mixins/{d}/" for d in (
    "capsule_widget", "datalake_cockpit", "export_validate", "inspect_capsule", "metrics_forecast", "reproduce_script",
))
_FOUR_CLI_UTILS: FrozenSet[str] = frozenset({"now_brussels", "format_ascii_table", "resolve_ssot_dir", "resolve_current_build_id", "get_latest_doc_version"})
_FOUR_CLI_MODS: FrozenSet[str] = frozenset({
    "core.utils.utils_logging_cli", "core.utils.utils_stats", "core.utils.logging.cli_log_formatters",
    "core.utils.logging.cli_doc_consolidator", "core.utils.stats.stats_ascii_formatter",
})
_PAIR_ALLOWLISTS: Dict[str, FrozenSet[Tuple[str, str]]] = {
    "ALLOWLIST_CORE_TO_TOOLS": frozenset({
        ("core/logic_infra_audit_drop.py", "tools.mixins.prepare_infra_sources.mixin_infra_sources_osm"),
        ("core/logic_infra_build_isochrones_res9.py", "tools.build_valhalla_isochrones"),
        ("core/logic_infra_build_isochrones_res9.py", "tools.export_infra_maps"),
        ("core/logic_infra_build_isochrones_res9.py", "tools.mixins.build_valhalla_isochrones.mixin_iso_origins"),
        ("core/logic_infra_build_transit_baseline.py", "tools.build_transit_baseline"),
        ("core/logic_infra_build_transit_isochrones.py", "tools.build_valhalla_isochrones"),
        ("core/logic_infra_build_transit_isochrones.py", "tools.export_infra_maps"),
        ("core/logic_infra_build_transit_isochrones.py", "tools.mixins.build_valhalla_isochrones.mixin_iso_exporter"),
        ("core/logic_infra_build_transit_isochrones.py", "tools.mixins.build_valhalla_isochrones.mixin_iso_origins"),
        ("core/logic_infra_prep_gtfs.py", "tools.build_transit_baseline"),
        ("core/mixins/infra_audit_drop/mixin_infra_audit_drop_checks.py", "tools.mixins.prepare_infra_sources.mixin_infra_sources_gtfs"),
        ("core/mixins/infra_audit_drop/mixin_infra_audit_drop_checks.py", "tools.mixins.prepare_infra_sources.mixin_infra_sources_osm"),
        ("core/mixins/infra_build_routing_pillars/mixin_infra_probes_and_manifest.py", "tools.export_infra_maps"),
        ("core/mixins/infra_swap_and_healthcheck/mixin_infra_atomic_swap.py", "tools.build_transit_baseline"),
        ("core/utils/execution/exec_gtfs_profiles.py", "tools.build_transit_baseline"),
    }),
    "ALLOWLIST_EXECUTORS_TO_TOOLS": frozenset(), "ALLOWLIST_EXP_TO_OTHER_DAGS": frozenset(), "ALLOWLIST_HARNESS_TO_DAGS": frozenset(),
    "ALLOWLIST_CONFIG_TO_CORE": frozenset({("config/settings.py", "core.utils.config.toi_ring_resolver")}),
    "ALLOWLIST_EXT_TO_EXP_MIXINS": frozenset({("tools/toggle_aliases.py", "core.mixins.exp_assemble_portal_kits_and_map")}),
    "ALLOWLIST_CONSUMERS_TO_DAG_INTERNALS": frozenset({
        ("tools/audit_parquet_meta.py", "core.utils.execution.exec_overture_locks"),
        ("tools/capsule_audit.py", "core.logic_build_wide_feature_table_res12"),
        ("tools/capsule_audit.py", "core.utils.dag.infra_pillars_guard"),
        ("tools/capsule_widget.py", "core.utils.dag.infra_pillars_guard"),
        ("tools/mixins/capsule_widget/mixin_widget_rules.py", "core.utils.dag.infra_pillars_guard"),
        ("tools/mixins/datalake_cockpit/mixin_cockpit_coherence.py", "core.utils.execution.exec_valhalla_h3_partitions"),
        ("tools/mixins/datalake_cockpit/mixin_cockpit_store_scanner.py", "core.utils.dag.infra_pillars_guard"),
        ("tools/sql_probe.py", "core.utils.dag.infra_pillars_guard"),
    }),
    "ALLOWLIST_LINEAGE_TO_EXP": frozenset({
        ("core/utils/time_capsule/capsule_lineage.py", "core.utils.config.exports_catalog_loader"),
        ("core/utils/time_capsule/capsule_lineage.py", "core.utils.dag.exports_preflight_guard"),
    }),
    "ALLOWLIST_BATCH_RUNS_TO_CORE_DOMAIN": frozenset({
        ("tools/mixins/batch_scheduler/mixin_batch_runs.py", "core.utils.utils_execution"),
        ("tools/mixins/batch_scheduler/mixin_batch_runs.py", "core.utils.utils_geometry"),
    }),
}
_ALLOWLIST_HARNESS_4UTILS_ONLY: FrozenSet[str] = frozenset({
    "tools/agy_run.py", "tools/audit_workspace.py", "tools/batch_scheduler.py", "tools/check_qa.py",
    "tools/mixins/audit_fractal/mixin_ascii_table_renderer.py", "tools/mixins/audit_workspace/mixin_line_header_auditor.py",
    "tools/mixins/export_codebase/mixin_tree_walker.py", "tools/mixins/impact_graph/mixin_ssot_impact_resolver.py",
    "tools/mixins/om_manager/mixin_om_scaffold.py",
    *(f"tools/mixins/batch_scheduler/mixin_{m}.py" for m in (
        "agy_prompt_contract", "batch_admin", "batch_archive", "batch_control", "batch_git_commit",
        "batch_kv_telemetry", "batch_materializer", "batch_reports", "batch_self_heal_runner", "batch_worker",
    )),
})
_MAX_TOOLS_IN_CORE_SCC: int = 13


class TestGlobalArc31WorkspaceIntegrity(BaseGeoETLTest):
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-52] Verifies workspace integrity, line ceilings, and AST inter-layer boundaries."""

    def test_GLOBAL_ARC_31_workspace_and_line_ceiling_integrity(self) -> None:
        max_prod_lines = int(CONFIG["global.fractal_max_lines_prod"])
        max_tools_lines = int(CONFIG["global.fractal_max_lines_tools"])
        prod_py = [Path("main.py")] + [
            p for d in ("config", "core", "executors", "tools") if Path(d).exists() for p in sorted(Path(d).rglob("*.py"))
        ]
        violations: List[str] = []
        stem_map: Dict[str, List[str]] = {}
        all_mods: Set[str] = set()
        raw_edges: List[Tuple[str, str, str, Tuple[str, ...]]] = []

        for py_file in prod_py:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            if py_file.name != "__init__.py":
                stem_map.setdefault(py_file.stem, []).append(rel)
            lines = py_file.read_text(encoding="utf-8").splitlines()
            limit = max_tools_lines if rel.startswith("tools/") else max_prod_lines
            if len(lines) > limit:
                violations.append(f"{rel}: {len(lines)} lines (exceeds limit={limit})")
            is_pkg = rel.endswith("/__init__.py")
            mod_name = rel[:-12].replace("/", ".") if is_pkg else rel[:-3].replace("/", ".")
            all_mods.add(mod_name)
            mod_dot = rel[:-3].replace("/", ".")
            pkg_parts = mod_name.split(".") if is_pkg else mod_name.split(".")[:-1]
            for node in ast.walk(ast.parse("\n".join(lines), filename=rel)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split(".", 1)[0] in _INTERNAL_ROOTS:
                            raw_edges.append((rel, mod_name, alias.name, ()))
                elif isinstance(node, ast.ImportFrom):
                    if node.module == mod_dot:
                        violations.append(f"{rel}:{node.lineno}: circular self-import from '{mod_dot}'")
                    up = node.level - 1
                    tgt = ".".join((pkg_parts[: len(pkg_parts) - up] if up else pkg_parts) + ([node.module] if node.module else [])) if node.level > 0 else (node.module or "")
                    if tgt and tgt.split(".", 1)[0] in _INTERNAL_ROOTS:
                        raw_edges.append((rel, mod_name, tgt, tuple(a.name for a in node.names)))

        for stem, paths in stem_map.items():
            if len(paths) > 1:
                violations.append(f"Duplicate module stem '{stem}': {paths}")
        for mk_file in ("00_helpers.mk", "01_dag_overture.mk", "02_dag_infra.mk", "03_dag_iso.mk", "04_dag_exports.mk", "05_batch.mk"):
            if not (Path("makefiles") / mk_file).exists():
                violations.append(f"Missing makefiles/{mk_file}")

        adj: Dict[str, Set[str]] = {m: set() for m in all_mods}
        actual_pairs: Dict[str, Set[Tuple[str, str]]] = {k: set() for k in _PAIR_ALLOWLISTS}
        harness_cc: Dict[str, List[Tuple[str, Tuple[str, ...]]]] = {}
        for rel, src_mod, tgt, names in raw_edges:
            resolved: Set[str] = ({tgt} if tgt in all_mods else set()) | {f"{tgt}.{n}" for n in names if f"{tgt}.{n}" in all_mods}
            if not resolved:
                parts = tgt.split(".")
                pref = next((".".join(parts[:i]) for i in range(len(parts) - 1, 0, -1) if ".".join(parts[:i]) in all_mods), None)
                if pref:
                    resolved.add(pref)
            adj[src_mod].update(r for r in resolved if r != src_mod)
            src_dag = next((d for d, ps in _DAG_GROUPS if any(src_mod.startswith(p) for p in ps)), "shared")
            tgt_dag = next((d for d, ps in _DAG_GROUPS if any(tgt.startswith(p) for p in ps)), "shared")
            is_h = rel in _AGENT_HARNESS_FILES or rel.startswith(_AGENT_HARNESS_DIRS)
            is_c = rel in _CONSUMER_FILES or rel.startswith(_CONSUMER_DIRS)
            if is_h and (tgt.startswith("core") or tgt.startswith("config")):
                harness_cc.setdefault(rel, []).append((tgt, names))
            for rule_key, matched in (
                ("ALLOWLIST_CORE_TO_TOOLS", rel.startswith("core/") and tgt.startswith("tools")),
                ("ALLOWLIST_EXECUTORS_TO_TOOLS", rel.startswith("executors/") and tgt.startswith("tools")),
                ("ALLOWLIST_CONFIG_TO_CORE", rel.startswith("config/") and tgt.startswith("core")),
                ("ALLOWLIST_EXT_TO_EXP_MIXINS", src_dag != "dag_exports" and tgt.startswith("core.mixins.exp_")),
                ("ALLOWLIST_EXP_TO_OTHER_DAGS", src_dag == "dag_exports" and tgt_dag in {"dag_overture", "dag_infra", "dag_iso"}),
                ("ALLOWLIST_HARNESS_TO_DAGS", is_h and tgt_dag in _ALL_DAGS),
                ("ALLOWLIST_CONSUMERS_TO_DAG_INTERNALS", is_c and tgt_dag in _ALL_DAGS),
                ("ALLOWLIST_LINEAGE_TO_EXP", rel == "core/utils/time_capsule/capsule_lineage.py" and tgt_dag == "dag_exports"),
                ("ALLOWLIST_BATCH_RUNS_TO_CORE_DOMAIN", rel == "tools/mixins/batch_scheduler/mixin_batch_runs.py" and tgt.startswith("core.") and tgt != "core.utils.utils_dag_routing"),
            ):
                if matched:
                    actual_pairs[rule_key].add((rel, tgt))

        for label, expected_p in _PAIR_ALLOWLISTS.items():
            actual_p = actual_pairs[label]
            if actual_p - expected_p:
                violations.append(f"{label} NEW LEAK: {sorted(actual_p - expected_p)}")
            if expected_p - actual_p:
                violations.append(f"{label} STALE ALLOWLIST (decrement required): {sorted(expected_p - actual_p)}")
        act_h4u: Set[str] = {
            r for r, imps in harness_cc.items()
            if all(t in _FOUR_CLI_MODS and bool(ns) and all(n in _FOUR_CLI_UTILS for n in ns) for t, ns in imps)
        }
        if act_h4u - _ALLOWLIST_HARNESS_4UTILS_ONLY:
            violations.append(f"ALLOWLIST_HARNESS_4UTILS_ONLY NEW LEAK: {sorted(act_h4u - _ALLOWLIST_HARNESS_4UTILS_ONLY)}")
        if _ALLOWLIST_HARNESS_4UTILS_ONLY - act_h4u:
            violations.append(f"ALLOWLIST_HARNESS_4UTILS_ONLY STALE ALLOWLIST (decrement required): {sorted(_ALLOWLIST_HARNESS_4UTILS_ONLY - act_h4u)}")

        index_map: Dict[str, int] = {}
        lowlink: Dict[str, int] = {}
        on_stack: Set[str] = set()
        t_stack: List[str] = []
        sccs: List[List[str]] = []
        idx_c = 0
        for start_node in sorted(adj):
            if start_node in index_map:
                continue
            index_map[start_node] = lowlink[start_node] = idx_c
            idx_c += 1
            t_stack.append(start_node)
            on_stack.add(start_node)
            call_stack: List[Tuple[str, Iterator[str]]] = [(start_node, iter(sorted(adj[start_node])))]
            while call_stack:
                v, it = call_stack[-1]
                w = next(it, None)
                if w is not None:
                    if w not in index_map:
                        index_map[w] = lowlink[w] = idx_c
                        idx_c += 1
                        t_stack.append(w)
                        on_stack.add(w)
                        call_stack.append((w, iter(sorted(adj[w]))))
                    elif w in on_stack:
                        lowlink[v] = min(lowlink[v], index_map[w])
                else:
                    call_stack.pop()
                    if call_stack:
                        lowlink[call_stack[-1][0]] = min(lowlink[call_stack[-1][0]], lowlink[v])
                    if lowlink[v] == index_map[v]:
                        comp: List[str] = []
                        while (m_node := t_stack.pop()) != v:
                            on_stack.remove(m_node)
                            comp.append(m_node)
                        on_stack.remove(v)
                        comp.append(v)
                        sccs.append(comp)
        tools_in_core_scc = sorted({
            m for comp in sccs if len(comp) > 1 and any(x == "core" or x.startswith("core.") for x in comp)
            for m in comp if m == "tools" or m.startswith("tools.")
        })
        if len(tools_in_core_scc) != _MAX_TOOLS_IN_CORE_SCC:
            kind = "NEW CYCLE LEAK" if len(tools_in_core_scc) > _MAX_TOOLS_IN_CORE_SCC else "STALE CEILING (decrement required)"
            violations.append(f"MAX_TOOLS_IN_CORE_SCC {kind}: actual={len(tools_in_core_scc)} expected={_MAX_TOOLS_IN_CORE_SCC} modules={tools_in_core_scc}")
        if violations:
            pytest.fail("[GLOBAL-ARC-31] Workspace integrity violation:\n  - " + "\n  - ".join(violations))
