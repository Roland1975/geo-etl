# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py

import ast
from pathlib import Path
from typing import Dict, FrozenSet, Iterator, List, Set, Tuple
import pytest
import yaml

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
    "batch_spawn_plan", "check_qa", "export_codebase", "generate_docs", "impact_graph", "make_help", "om_manager", "publish_ssot", "sync_headers",
))
_AGENT_HARNESS_DIRS: Tuple[str, ...] = tuple(f"tools/mixins/{d}/" for d in ("audit_fractal", "audit_workspace", "batch_scheduler", "export_codebase", "generate_docs", "impact_graph", "om_manager", "publish_ssot", "sync_headers"))
_CONSUMER_FILES: FrozenSet[str] = frozenset(f"tools/{n}.py" for n in (
    "audit_parquet_meta", "capsule_audit", "capsule_widget", "datalake_cockpit", "diff_brands_stratum",
    "export_validate", "inspect_capsule", "live_status", "metrics_forecast", "qa_viewer", "reproduce_script", "schema_probe", "sql_probe",
))
_CONSUMER_DIRS: Tuple[str, ...] = tuple(f"tools/mixins/{d}/" for d in ("capsule_widget", "datalake_cockpit", "export_validate", "inspect_capsule", "live_status", "metrics_forecast", "reproduce_script"))
_SHARED_CLI_FILES: FrozenSet[str] = frozenset(f"tools/{n}.py" for n in ("clean_datalake", "export_common_release", "manage_pins", "migrate_runs_layout", "toggle_aliases", "toi_country_selector"))
_MAX_DEPRECATED_WRAPPERS, _MAX_TESTS_ONLY_CONTRACT_DEFS, _MAX_TOOLS_IN_CORE_SCC = 7, 5, 0
_FOUR_CLI_UTILS: FrozenSet[str] = frozenset({"now_brussels", "format_ascii_table", "resolve_ssot_dir", "resolve_current_build_id", "get_latest_doc_version"})
_FOUR_CLI_MODS: FrozenSet[str] = frozenset({"core.utils.utils_logging_cli", "core.utils.utils_stats", "core.utils.logging.cli_log_formatters", "core.utils.logging.cli_doc_consolidator", "core.utils.stats.stats_ascii_formatter"})
_PAIR_ALLOWLISTS: Dict[str, FrozenSet[Tuple[str, str]]] = {k: frozenset() for k in (
    "ALLOWLIST_CORE_TO_TOOLS", "ALLOWLIST_EXECUTORS_TO_TOOLS", "ALLOWLIST_EXP_TO_OTHER_DAGS", "ALLOWLIST_HARNESS_TO_DAGS",
    "ALLOWLIST_CONFIG_TO_CORE", "ALLOWLIST_EXT_TO_EXP_MIXINS", "ALLOWLIST_CONSUMERS_TO_DAG_INTERNALS", "ALLOWLIST_LINEAGE_TO_EXP", "ALLOWLIST_BATCH_RUNS_TO_CORE_DOMAIN",
)}
_ALLOWLIST_HARNESS_4UTILS_ONLY: FrozenSet[str] = frozenset()


class TestGlobalArc31WorkspaceIntegrity(BaseGeoETLTest):
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-52] Verifies workspace integrity, line ceilings, and AST inter-layer boundaries."""

    def test_GLOBAL_ARC_31_workspace_and_line_ceiling_integrity(self) -> None:
        prod_cfg = self.get_prod_config()
        max_prod_lines = int(prod_cfg["global.fractal_max_lines_prod"])
        max_tools_lines = int(prod_cfg["global.fractal_max_lines_tools"])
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

        actual_tools = {p.as_posix() for p in sorted(Path("tools").glob("*.py")) if p.name != "__init__.py"}
        dag_tools = frozenset(f"tools/{p[len('tools.'):]}.py" for _, ps in _DAG_GROUPS for p in ps if p.startswith("tools.") and not p.startswith("tools.mixins."))
        declared_tools: Set[str] = set()
        for b_name, b_set in (("harness", _AGENT_HARNESS_FILES), ("consumer", _CONSUMER_FILES), ("dag", dag_tools), ("shared_cli", _SHARED_CLI_FILES)):
            if declared_tools & b_set: violations.append(f"tools/*.py partition overlap in '{b_name}': {sorted(declared_tools & b_set)}")
            declared_tools |= b_set
        if actual_tools - declared_tools: violations.append(f"Unclassified tools/*.py modules: {sorted(actual_tools - declared_tools)}")
        if declared_tools - actual_tools: violations.append(f"Stale tools/*.py partition entries: {sorted(declared_tools - actual_tools)}")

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
            if start_node in index_map: continue
            index_map[start_node] = lowlink[start_node] = idx_c; idx_c += 1
            t_stack.append(start_node); on_stack.add(start_node)
            call_stack: List[Tuple[str, Iterator[str]]] = [(start_node, iter(sorted(adj[start_node])))]
            while call_stack:
                v, it = call_stack[-1]
                w = next(it, None)
                if w is not None:
                    if w not in index_map:
                        index_map[w] = lowlink[w] = idx_c; idx_c += 1
                        t_stack.append(w); on_stack.add(w); call_stack.append((w, iter(sorted(adj[w]))))
                    elif w in on_stack:
                        lowlink[v] = min(lowlink[v], index_map[w])
                else:
                    call_stack.pop()
                    if call_stack: lowlink[call_stack[-1][0]] = min(lowlink[call_stack[-1][0]], lowlink[v])
                    if lowlink[v] == index_map[v]:
                        comp: List[str] = []
                        while (m_node := t_stack.pop()) != v: on_stack.remove(m_node); comp.append(m_node)
                        on_stack.remove(v); comp.append(v); sccs.append(comp)
        tools_in_core_scc = sorted({
            m for comp in sccs if len(comp) > 1 and any(x == "core" or x.startswith("core.") for x in comp)
            for m in comp if m == "tools" or m.startswith("tools.")
        })
        if len(tools_in_core_scc) != _MAX_TOOLS_IN_CORE_SCC:
            kind = "NEW CYCLE LEAK" if len(tools_in_core_scc) > _MAX_TOOLS_IN_CORE_SCC else "STALE CEILING (decrement required)"
            violations.append(f"MAX_TOOLS_IN_CORE_SCC {kind}: actual={len(tools_in_core_scc)} expected={_MAX_TOOLS_IN_CORE_SCC} modules={tools_in_core_scc}")

        rules_p = Path("config/audit_rules.yaml")
        rules_schema: Dict[str, Tuple[str, ...]] = {
            "csv_sovereignty": ("transverse_consumers", "extra_files", "simple_fk_rules", "enum_rules", "bool_rules", "fk_traceability_cols"),
            "stray_scanner": ("legacy_files_to_eliminate", "tool_mixin_subdirs"),
            "dead_refs": ("tests_only_contract_mods", "tests_only_contract_defs"),
            "exception_sig": ("forbidden_default_signatures", "extra_contract_stems", "extra_contract_executors"),
            "make_help": ("makefile_sections", "deprecated_wrappers", "underscore_aliases", "extra_excluded_aliases"),
        }
        if not rules_p.is_file():
            violations.append("Missing declarative manifest: config/audit_rules.yaml")
        else:
            rules_doc = yaml.safe_load(rules_p.read_text(encoding="utf-8"))
            if not isinstance(rules_doc, dict):
                violations.append("config/audit_rules.yaml must parse as a YAML mapping")
            else:
                for sec, subkeys in rules_schema.items():
                    s_val = rules_doc.get(sec)
                    if not isinstance(s_val, dict):
                        violations.append(f"config/audit_rules.yaml: missing/invalid section '{sec}'")
                    else:
                        for sk in subkeys:
                            if not s_val.get(sk):
                                violations.append(f"config/audit_rules.yaml: empty/missing '{sec}.{sk}'")
                if isinstance(rules_doc.get("stray_scanner"), dict):
                    for uk in ("legacy_files_to_eliminate", "tool_mixin_subdirs"):
                        vals = rules_doc["stray_scanner"].get(uk, [])
                        if isinstance(vals, list) and len(vals) != len(set(vals)):
                            violations.append(f"config/audit_rules.yaml: duplicate entries in stray_scanner.{uk}")
                if isinstance(rules_doc.get("make_help"), dict) and len(rules_doc["make_help"].get("deprecated_wrappers", [])) > _MAX_DEPRECATED_WRAPPERS:
                    violations.append(f"config/audit_rules.yaml: make_help.deprecated_wrappers ratchet exceeded ({len(rules_doc['make_help']['deprecated_wrappers'])} > {_MAX_DEPRECATED_WRAPPERS})")
                if isinstance(rules_doc.get("dead_refs"), dict) and len(rules_doc["dead_refs"].get("tests_only_contract_defs", [])) > _MAX_TESTS_ONLY_CONTRACT_DEFS:
                    violations.append(f"config/audit_rules.yaml: dead_refs.tests_only_contract_defs ratchet exceeded ({len(rules_doc['dead_refs']['tests_only_contract_defs'])} > {_MAX_TESTS_ONLY_CONTRACT_DEFS})")
        for tool_rel, banned_lits in (
            ("tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py", ("mixin_empty_contract.py", "HOUSE_NUM_EXTRACT_RE", "UNIT_EXCLUDE_RE", "PUBLIC_HOLIDAY", "allow_explicit_brand", "guard_in_tt_matrix", "invalid rule_kind values")),
            ("tools/mixins/audit_workspace/mixin_stray_scanner.py", ("core/filters.py", "tools/night_auditor.py", "config/ini/00_global.ini", "tools/mixins/audit_workspace", "tools/mixins/batch_scheduler")),
            ("tools/audit_dead_refs.py", ("core/logic_wide_query.py", "core/audit/utils_assertions.py", "_compute_continuous_bracket_time_scalar", "get_semantic_filter_mappings", "inspect_cache_revisions")),
            ("tools/mixins/audit_workspace/mixin_exception_sig_auditor.py", ("core/udfs/udfs_polyfill_flat.py", "polyfill_wkb_to_flat_arrow_table", "_prune_and_patch_gtfs", "exp_commercial_packs", "core.telemetry_docker")),
            ("tools/make_help.py", ("makefiles/00_helpers.mk", "DAG: OVERTURE", "BATCH SCHEDULER", "fetch-overture", "audit_fractal", "etl-activate")),
        ):
            t_strs = {n.value for n in ast.walk(ast.parse(Path(tool_rel).read_text(encoding="utf-8"), filename=tool_rel)) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            if "config/audit_rules.yaml" not in t_strs:
                violations.append(f"{tool_rel}: missing 'config/audit_rules.yaml' loader reference")
            leaked = sorted(b for b in banned_lits if b in t_strs)
            if leaked:
                violations.append(f"{tool_rel}: externalized business literals reappeared: {leaked}")
        if violations:
            pytest.fail("[GLOBAL-ARC-31] Workspace integrity violation:\n  - " + "\n  - ".join(violations))
