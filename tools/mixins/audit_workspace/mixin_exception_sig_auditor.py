# tools/mixins/audit_workspace/mixin_exception_sig_auditor.py

import ast
import csv
from pathlib import Path
import re
from typing import Dict, List, Set, Tuple
import yaml

from config.settings import CONFIG, load_config
from core.utils.utils_dag_routing import (
    get_all_dag_stage_ids,
    get_dag_spec,
    list_registered_dags,
    resolve_stage_ini_path,
)
from core.utils.utils_logging_cli import resolve_ssot_dir

_INI_TAG_COMMENT_RE = re.compile(r"^\s*[;#]\s*\[(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+\]")
_TAG_ID_RE = re.compile(r"\[((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_-]+)\]")
_INLINE_SQL_RE = re.compile(r"\b(?:SELECT|WITH|CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?(?:TABLE|VIEW|MACRO)|INSERT\s+INTO)\b", re.IGNORECASE)
_ALL_STAGE_ALT = "|".join(sorted(re.escape(s) for s in get_all_dag_stage_ids(CONFIG)))
_HARDCODED_STAGE_IDX_RE = re.compile(rf"^(?:\d{{2}}_(?:{_ALL_STAGE_ALT})|stage_\d{{2}})$")

FORBIDDEN_DEFAULT_SIGNATURES: Dict[Tuple[str, str], Tuple[str, ...]] = {
    ("core/udfs/udfs_polyfill_flat.py", "polyfill_wkb_to_flat_arrow_table"): ("target_res", "parent_res"),
    ("core/udfs/udfs_polyfill_flat.py", "polyfill_divisions_to_flat_arrow_table"): ("target_res", "parent_res"),
    ("core/mixins/build_entity_clipped_store/mixin_clip_worker.py", "build_clip_chunk_sql"): ("p7_preclip_min_cells", "metric_crs"),
    ("core/mixins/base_mapreduce/mixin_batch_spill.py", "prepare_batch_spill_parquet"): ("waves_per_worker",),
    ("tools/mixins/audit_workspace/mixin_line_header_auditor.py", "collect_line_and_header_issues"): ("max_tools", "max_conftest", "max_yaml_spec"),
    ("core/logic_probe_regional_macro_routes.py", "_probe_single_parent_route"): ("offset_auto_speed_mps", "fallback_min_auto_dist_m"),
    ("core/utils/geometry/toi_country_clip.py", "build_effective_toi_polygon_wkt"): ("halo_buffer_km", "metric_crs"),
    ("tools/mixins/build_transit_baseline/mixin_gtfs_pruner.py", "_prune_and_patch_gtfs"): ("config",),
    ("tools/mixins/build_valhalla_isochrones/mixin_iso_exporter.py", "verify_multimodal_gtfs_coverage"): ("min_ratio",),
    ("tools/mixins/discover_sources/mixin_gtfs_discovery.py", "_probe_http_head"): ("timeout_sec", "user_agent"),
    ("tools/mixins/discover_sources/mixin_gtfs_discovery.py", "resolve_gtfs_portal_entry"): ("timeout_sec", "user_agent"),
    ("tools/mixins/discover_sources/mixin_osm_geofabrik_discovery.py", "fetch_geofabrik_md5_sidecar"): ("timeout_sec", "user_agent"),
    ("tools/mixins/discover_sources/mixin_sources_fetch.py", "_transfer_source_atomic"): ("timeout_sec", "user_agent"),
}


class ExceptionAndSignatureAuditorMixin:
    """[GLOBAL-ARC-25], [GLOBAL-ARC-27] & [GLOBAL-ARC-31] Audits INI modularity/tags, exceptions, signature defaults, and inline SQL strings."""

    @staticmethod
    def collect_ini_hygiene_issues(root_dir: Path, max_ini_lines: int) -> List[str]:
        ini_dir = root_dir / "config/ini"
        if not ini_dir.exists():
            return []
        issues: List[str] = []
        for ini_path in sorted(ini_dir.glob("*.ini")):
            rel, lines = ini_path.relative_to(root_dir).as_posix(), ini_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > max_ini_lines:
                issues.append(f"{rel}: {len(lines)} lines > max_ini_lines={max_ini_lines}")
            if not any(_INI_TAG_COMMENT_RE.match(ln) for ln in lines):
                issues.append(f"{rel}: missing '; [TAG]' architectural comment header")
        return issues

    @staticmethod
    def collect_untagged_raises_and_defaults(root_dir: Path, prod_py: List[Path]) -> Tuple[List[str], List[str]]:
        raise_issues: List[str] = []
        sig_issues: List[str] = []
        for py_file in prod_py:
            if not py_file.exists():
                continue
            rel = py_file.relative_to(root_dir).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Raise):
                    if node.exc is None or isinstance(node.exc, ast.Name):
                        raise_issues.append(f"{rel}:{node.lineno}: bare 'raise' or 'raise <var>' forbidden [GLOBAL-ARC-27]")
                    elif isinstance(node.exc, ast.Call):
                        unparsed = ast.unparse(node.exc)
                        if not (_TAG_ID_RE.search(unparsed) or "rule_tag" in unparsed or "tagged_msg" in unparsed):
                            raise_issues.append(f"{rel}:{node.lineno}: exception raised without [TAG] -> {unparsed}")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    key = (rel, node.name)
                    if key in FORBIDDEN_DEFAULT_SIGNATURES:
                        arg_names, num_defs = [a.arg for a in node.args.args], len(node.args.defaults)
                        defaulted = set(arg_names[-num_defs:]) if num_defs > 0 else set()
                        bad = sorted(set(FORBIDDEN_DEFAULT_SIGNATURES[key]) & defaulted)
                        if bad:
                            sig_issues.append(f"{rel}:{node.lineno}: forbidden hardcoded default on {node.name}({', '.join(bad)})")
                elif isinstance(node, (ast.Constant, ast.JoinedStr)):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _HARDCODED_STAGE_IDX_RE.match(node.value.strip()):
                        sig_issues.append(f"[HARDCODED STAGE IDX] {rel}:{node.lineno}: hardcoded stage index literal '{node.value}' forbidden [GLOBAL-ARC-35]")
                    span = (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1
                    if span >= 20:
                        raw_txt = (
                            node.value if isinstance(node, ast.Constant) and isinstance(node.value, str)
                            else ("".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)) if isinstance(node, ast.JoinedStr) else "")
                        )
                        if raw_txt and _INLINE_SQL_RE.search(raw_txt):
                            sig_issues.append(f"[INLINE SQL >= 20L] {rel}:{node.lineno}: inline SQL string spans {span} lines (>= 20L)")
        return raise_issues, sig_issues

    @staticmethod
    def collect_traceability_graph_issues(root_dir: Path) -> List[str]:
        if not any((root_dir / "config/ini" / n).exists() for n in ("global_dags.ini", "00_global.ini")) or not (root_dir / "Makefile").exists():
            return []
        issues: List[str] = []
        cfg = load_config(ini_dir_name=(root_dir.resolve() / "config/ini").as_posix(), apply_override=False)
        all_dag_ids = get_all_dag_stage_ids(cfg)

        pq_producers: Dict[str, Set[str]] = {}
        contract_ids: Set[str] = set()
        contracts_dir = root_dir / "config/contracts"
        if contracts_dir.exists():
            for cf in sorted(contracts_dir.rglob("*.yaml")):
                if cf.parent == contracts_dir and cf.name.startswith("contract_"):
                    c_stem = cf.stem.removeprefix("contract_")
                    if c_stem not in all_dag_ids and c_stem not in ("telemetry", "metrics_registry", "valhalla_cache", "valhalla_isochrones_res9"):
                        issues.append(f"{cf.relative_to(root_dir).as_posix()}: stem '{c_stem}' not in registered DAGs")
                data = yaml.safe_load(cf.read_text(encoding="utf-8")) or {}
                for c_blk in data.get("contracts", []):
                    if "contract_id" in c_blk:
                        cid = str(c_blk["contract_id"])
                        if cid in contract_ids:
                            issues.append(f"{cf.name}: duplicate contract_id '{cid}'")
                        contract_ids.add(cid)
                    ex_sid = str(c_blk.get("executor", "")).removeprefix("exec_")
                    if ex_sid and ex_sid not in all_dag_ids and ex_sid not in ("telemetry", "core.telemetry_docker", "metrics_registry", "core.utils.logging.metrics_registry_sink", "core.utils.logging.crescendo_matrix_store", "valhalla_cache", "core.utils.execution.exec_valhalla_cache", "valhalla_isochrones_res9", "tools.build_valhalla_isochrones"):
                        issues.append(f"{cf.name}: executor 'exec_{ex_sid}' not in registered DAGs")
                    fp = str(c_blk.get("file_pattern", "")).split("/")[-1]
                    if fp and "*" not in fp and "{" not in fp and ex_sid in all_dag_ids:
                        pq_producers.setdefault(fp, set()).add(ex_sid)
        for fp, prods in sorted(pq_producers.items()):
            if len(prods) > 1:
                issues.append(f"Duplicate Parquet file_pattern '{fp}' across executors: {sorted(prods)}")

        for d_name in list_registered_dags(cfg):
            dag_ids = [str(e["id"]) if isinstance(e, dict) else str(e) for e in get_dag_spec(cfg, d_name)["execution_order"]]
            dag_pos = {sid: idx for idx, sid in enumerate(dag_ids)}
            for sid in dag_ids:
                ini_rel = resolve_stage_ini_path(cfg, sid, root_dir / "config/ini").relative_to(root_dir).as_posix()
                for rel_p in (ini_rel, f"executors/exec_{sid}.py", f"core/logic_{sid}.py"):
                    if not (root_dir / rel_p).exists():
                        issues.append(f"Missing DAG stage file: {rel_p}")
                deps = [str(d) for d in cfg[f"{sid}.depends_on"]]
                for dep in deps:
                    if dep not in dag_pos:
                        issues.append(f"{sid}.depends_on references stage '{dep}' outside DAG '{d_name}'")
                    elif dag_pos[dep] >= dag_pos[sid]:
                        issues.append(f"{sid}.depends_on topological inversion: '{dep}' ({dag_pos[dep]}) >= '{sid}' ({dag_pos[sid]})")
                    if f"{sid}.load_{dep}_current_run" not in cfg:
                        issues.append(f"{sid}: missing routing key '{sid}.load_{dep}_current_run'")
                for k in cfg.keys():
                    if k.startswith(f"{sid}.load_") and k.endswith("_current_run"):
                        dep_k = k[len(f"{sid}.load_") : -len("_current_run")]
                        if dep_k not in deps:
                            issues.append(f"{sid}: orphan routing key '{k}' not in {sid}.depends_on")
                exec_p = root_dir / f"executors/exec_{sid}.py"
                if exec_p.exists():
                    exec_txt = exec_p.read_text(encoding="utf-8")
                    consumed: Set[str] = {d for d in deps if f'"{d}"' in exec_txt or f"'{d}'" in exec_txt}
                    if 'f"{schema}.parquet"' in exec_txt or '"divisions_division.parquet"' in exec_txt:
                        consumed.update(set(deps) & {"ingest_overture_transit", "build_entity_store", "build_entity_clipped_store"})
                    for pq_n in re.findall(r"(?:find_upstream_file|_pq|_resolve_pq)\([^)\n]*[\"']([a-z0-9_]+\.parquet)[\"']", exec_txt):
                        prods = pq_producers.get(pq_n, set())
                        if prods:
                            if not (prods & set(deps)):
                                issues.append(f"{sid}: reads upstream '{pq_n}' from {sorted(prods)} not in {sid}.depends_on")
                            consumed.update(prods & set(deps))
                    for dep in deps:
                        if dep not in consumed:
                            issues.append(f"{sid}: dependency '{dep}' declared in depends_on but unconsumed in exec_{sid}.py")

        csv_dir = root_dir / "config/csv"
        if csv_dir.exists():
            for csv_f in sorted(csv_dir.glob("*.csv")):
                rows = [ln for ln in csv_f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
                for row in csv.DictReader(rows):
                    ep, cref, s_stg = (row.get("code_entrypoint") or "").strip(), (row.get("contract_ref") or "").strip(), (row.get("source_stage") or "").strip()
                    if ep and not (root_dir / ep).exists():
                        issues.append(f"config/csv/{csv_f.name}: missing code_entrypoint '{ep}'")
                    if cref and cref.upper() != "NONE":
                        c_clean = cref.split(":")[0].strip()
                        if not (root_dir / c_clean).exists() and not (contracts_dir / c_clean).exists() and c_clean not in contract_ids and cref not in contract_ids:
                            issues.append(f"config/csv/{csv_f.name}: invalid contract_ref '{cref}'")
                    if s_stg and s_stg not in all_dag_ids:
                        issues.append(f"config/csv/{csv_f.name}: unknown source_stage '{s_stg}'")

        sql_root = root_dir / "core/sql"
        if sql_root.exists():
            for sf in sorted(sql_root.rglob("*.sql")):
                stg = sf.parent.name
                if stg not in all_dag_ids:
                    issues.append(f"core/sql/{stg}/{sf.name}: parent dir '{stg}' not in registered DAGs")
                py_cands = [root_dir / f"core/logic_{stg}.py"] + sorted((root_dir / f"core/mixins/{stg}").glob("*.py"))
                if sf.name not in "\n".join(p.read_text(encoding="utf-8") for p in py_cands if p.exists()):
                    issues.append(f"core/sql/{stg}/{sf.name}: unreferenced in core/logic_{stg}.py or core/mixins/{stg}/")

        ssot_dir = resolve_ssot_dir(root_dir)
        if ssot_dir.is_dir():
            ssot_rel, spec_ids = ssot_dir.relative_to(root_dir).as_posix(), set()
            for sp_f in sorted((ssot_dir / "yaml/specs").rglob("*.yaml")):
                for sp in (yaml.safe_load(sp_f.read_text(encoding="utf-8")) or {}).get("specifications", []):
                    if "id" in sp:
                        spec_ids.add(str(sp["id"]))
            for scan_base in ("config", "core", "executors", "tools", "tests", f"{ssot_rel}/yaml/pipeline"):
                bp = root_dir / scan_base
                if bp.exists():
                    for f in sorted(bp.rglob("*")):
                        if f.is_file() and f.suffix in (".py", ".sql", ".ini", ".yaml"):
                            for tag in _TAG_ID_RE.findall(f.read_text(encoding="utf-8")):
                                if not tag.endswith("-X") and not tag.endswith("_X") and tag not in spec_ids:
                                    issues.append(f"{f.relative_to(root_dir).as_posix()}: unknown tag '[{tag}]'")
        return issues
