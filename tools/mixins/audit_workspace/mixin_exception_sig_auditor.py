# tools/mixins/audit_workspace/mixin_exception_sig_auditor.py

import ast, csv, re
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Set, Tuple
import yaml

_INI_TAG_COMMENT_RE = re.compile(r"^\s*[;#]\s*\[(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+\]")
_TAG_ID_RE = re.compile(r"\[((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_-]+)\]")
_INLINE_SQL_RE = re.compile(r"\b(?:SELECT|WITH|CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?(?:TABLE|VIEW|MACRO)|INSERT\s+INTO)\b", re.IGNORECASE)
_HARDCODED_RUN_ID_RE = re.compile(r"\b(?:ISO|INFRA|OVERTURE|EXP)_\d{8}T\d{6}(?=_|\b)")
_HARDCODED_STAGE_IDX_RE: Optional[re.Pattern[str]] = None
_DEFAULT_EXC_RULES_CACHE: Optional[Tuple[Dict[Tuple[str, str], Tuple[str, ...]], FrozenSet[str], FrozenSet[str]]] = None


class ExceptionAndSignatureAuditorMixin:
    """[GLOBAL-ARC-25], [GLOBAL-ARC-27] & [GLOBAL-ARC-31] Audits INI modularity/tags, exceptions, signature defaults, and inline SQL strings."""

    @staticmethod
    def _load_exception_sig_rules(root_dir: Optional[Path] = None, rules_path: Optional[Path] = None) -> Tuple[Dict[Tuple[str, str], Tuple[str, ...]], FrozenSet[str], FrozenSet[str]]:
        global _DEFAULT_EXC_RULES_CACHE
        use_default_cache = False
        if rules_path is not None:
            if not (target := Path(rules_path)).is_file(): raise FileNotFoundError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Audit rules file not found: {target}")
        elif (local_rp := (Path(root_dir) / "config/audit_rules.yaml") if root_dir is not None else None) is not None and local_rp.is_file(): target = local_rp
        else:
            if _DEFAULT_EXC_RULES_CACHE is not None: return _DEFAULT_EXC_RULES_CACHE
            if not (target := Path(__file__).resolve().parents[3] / "config/audit_rules.yaml").is_file(): raise FileNotFoundError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Default audit rules file not found: {target}")
            use_default_cache = True
        try:
            doc = yaml.safe_load(target.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(doc["exception_sig"], dict): raise ValueError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Invalid 'exception_sig' mapping in {target}")
            sec = doc["exception_sig"]
            raw_sigs, raw_stems, raw_execs = sec["forbidden_default_signatures"], sec["extra_contract_stems"], sec["extra_contract_executors"]
            if not all(isinstance(x, list) for x in (raw_sigs, raw_stems, raw_execs)) or any(not isinstance(e, dict) or not isinstance(e["args"], list) for e in raw_sigs): raise ValueError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Invalid list fields in 'exception_sig' ({target})")
            parsed = ({(str(e["file"]), str(e["func"])): tuple(str(a) for a in e["args"]) for e in raw_sigs}, frozenset(str(s) for s in raw_stems), frozenset(str(e) for e in raw_execs))
            if use_default_cache: _DEFAULT_EXC_RULES_CACHE = parsed
            return parsed
        except (yaml.YAMLError, KeyError, TypeError) as exc: raise ValueError(f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Invalid audit rules in {target}: {exc}") from exc

    @staticmethod
    def collect_ini_hygiene_issues(root_dir: Path, max_ini_lines: int) -> List[str]:
        if not (ini_dir := root_dir / "config/ini").exists(): return []
        issues: List[str] = []
        for ini_path in sorted(ini_dir.glob("*.ini")):
            rel, lines = ini_path.relative_to(root_dir).as_posix(), ini_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > max_ini_lines: issues.append(f"{rel}: {len(lines)} lines > max_ini_lines={max_ini_lines}")
            if not any(_INI_TAG_COMMENT_RE.match(ln) for ln in lines): issues.append(f"{rel}: missing '; [TAG]' architectural comment header")
            for idx, ln in enumerate(lines, 1):
                if (stripped := ln.strip()) and not stripped.startswith((";", "#", "[")) and (m := _HARDCODED_RUN_ID_RE.search(stripped)) is not None: issues.append(f"{rel}:{idx}: hardcoded timestamped run_id '{m.group(0)}' forbidden (use pin:{{alias}}) [GLOBAL-ARC-25] [GLOBAL-ARC-31]")
        return issues

    @staticmethod
    def collect_untagged_raises_and_defaults(root_dir: Path, prod_py: List[Path], rules_path: Optional[Path] = None) -> Tuple[List[str], List[str]]:
        global _HARDCODED_STAGE_IDX_RE
        forbidden_sigs, _, _ = ExceptionAndSignatureAuditorMixin._load_exception_sig_rules(root_dir=root_dir, rules_path=rules_path)
        if not prod_py: return [], []
        if (stage_idx_re := _HARDCODED_STAGE_IDX_RE) is None:
            from config.settings import CONFIG
            from core.utils.utils_dag_routing import get_all_dag_stage_ids
            stage_idx_re = _HARDCODED_STAGE_IDX_RE = re.compile(rf"^(?:\d{{2}}_(?:{'|'.join(sorted(re.escape(s) for s in get_all_dag_stage_ids(CONFIG)))})|stage_\d{{2}})$")
        raise_issues: List[str] = []; sig_issues: List[str] = []
        for py_file in prod_py:
            if not py_file.exists(): continue
            rel = py_file.relative_to(root_dir).as_posix()
            for node in ast.walk(ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)):
                if isinstance(node, ast.Raise):
                    if node.exc is None or isinstance(node.exc, ast.Name): raise_issues.append(f"{rel}:{node.lineno}: bare 'raise' or 'raise <var>' forbidden [GLOBAL-ARC-27]")
                    elif isinstance(node.exc, ast.Call) and not (_TAG_ID_RE.search(unparsed := ast.unparse(node.exc)) or "rule_tag" in unparsed or "tagged_msg" in unparsed): raise_issues.append(f"{rel}:{node.lineno}: exception raised without [TAG] -> {unparsed}")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (key := (rel, node.name)) in forbidden_sigs:
                    arg_names, num_defs = [a.arg for a in node.args.args], len(node.args.defaults)
                    if bad := sorted(set(forbidden_sigs[key]) & (set(arg_names[-num_defs:]) if num_defs > 0 else set())): sig_issues.append(f"{rel}:{node.lineno}: forbidden hardcoded default on {node.name}({', '.join(bad)})")
                elif isinstance(node, (ast.Constant, ast.JoinedStr)):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str) and stage_idx_re.match(node.value.strip()): sig_issues.append(f"[HARDCODED STAGE IDX] {rel}:{node.lineno}: hardcoded stage index literal '{node.value}' forbidden [GLOBAL-ARC-35]")
                    if (span := (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1) >= 20:
                        raw_txt = node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ("".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)) if isinstance(node, ast.JoinedStr) else "")
                        if raw_txt and _INLINE_SQL_RE.search(raw_txt): sig_issues.append(f"[INLINE SQL >= 20L] {rel}:{node.lineno}: inline SQL string spans {span} lines (>= 20L)")
        return raise_issues, sig_issues

    @staticmethod
    def collect_traceability_graph_issues(root_dir: Path, rules_path: Optional[Path] = None) -> List[str]:
        _, extra_stems, extra_executors = ExceptionAndSignatureAuditorMixin._load_exception_sig_rules(root_dir=root_dir, rules_path=rules_path)
        if not any((root_dir / "config/ini" / n).exists() for n in ("global_dags.ini", "00_global.ini")) or not (root_dir / "Makefile").exists(): return []
        from config.settings import load_config
        from core.utils.utils_dag_routing import get_all_dag_stage_ids, get_dag_spec, list_registered_dags, resolve_stage_ini_path
        from core.utils.utils_logging_cli import resolve_ssot_dir
        issues: List[str] = []
        cfg = load_config(ini_dir_name=(root_dir.resolve() / "config/ini").as_posix(), apply_override=False)
        all_dag_ids, contracts_dir = get_all_dag_stage_ids(cfg), root_dir / "config/contracts"; pq_producers: Dict[str, Set[str]] = {}; contract_ids: Set[str] = set()
        if contracts_dir.exists():
            for cf in sorted(contracts_dir.rglob("*.yaml")):
                if cf.parent == contracts_dir and cf.name.startswith("contract_") and (c_stem := cf.stem.removeprefix("contract_")) not in all_dag_ids and c_stem not in extra_stems: issues.append(f"{cf.relative_to(root_dir).as_posix()}: stem '{c_stem}' not in registered DAGs")
                for c_blk in (yaml.safe_load(cf.read_text(encoding="utf-8")) or {}).get("contracts", []):
                    if "contract_id" in c_blk:
                        if (cid := str(c_blk["contract_id"])) in contract_ids: issues.append(f"{cf.name}: duplicate contract_id '{cid}'")
                        contract_ids.add(cid)
                    if (ex_sid := str(c_blk.get("executor", "")).removeprefix("exec_")) and ex_sid not in all_dag_ids and ex_sid not in extra_executors: issues.append(f"{cf.name}: executor 'exec_{ex_sid}' not in registered DAGs")
                    if (fp := str(c_blk.get("file_pattern", "")).split("/")[-1]) and "*" not in fp and "{" not in fp and ex_sid in all_dag_ids: pq_producers.setdefault(fp, set()).add(ex_sid)
        issues.extend(f"Duplicate Parquet file_pattern '{fp}' across executors: {sorted(prods)}" for fp, prods in sorted(pq_producers.items()) if len(prods) > 1)
        for d_name in list_registered_dags(cfg):
            dag_ids = [str(e["id"]) if isinstance(e, dict) else str(e) for e in get_dag_spec(cfg, d_name)["execution_order"]]
            dag_pos = {sid: idx for idx, sid in enumerate(dag_ids)}
            for sid in dag_ids:
                ini_rel = resolve_stage_ini_path(cfg, sid, root_dir / "config/ini").relative_to(root_dir).as_posix()
                issues.extend(f"Missing DAG stage file: {rel_p}" for rel_p in (ini_rel, f"executors/exec_{sid}.py", f"core/logic_{sid}.py") if not (root_dir / rel_p).exists())
                deps = [str(d) for d in cfg[f"{sid}.depends_on"]]
                for dep in deps:
                    if dep not in dag_pos: issues.append(f"{sid}.depends_on references stage '{dep}' outside DAG '{d_name}'")
                    elif dag_pos[dep] >= dag_pos[sid]: issues.append(f"{sid}.depends_on topological inversion: '{dep}' ({dag_pos[dep]}) >= '{sid}' ({dag_pos[sid]})")
                    if f"{sid}.load_{dep}_current_run" not in cfg: issues.append(f"{sid}: missing routing key '{sid}.load_{dep}_current_run'")
                issues.extend(f"{sid}: orphan routing key '{k}' not in {sid}.depends_on" for k in cfg.keys() if k.startswith(f"{sid}.load_") and k.endswith("_current_run") and k[len(f"{sid}.load_") : -len("_current_run")] not in deps)
                if (exec_p := root_dir / f"executors/exec_{sid}.py").exists():
                    exec_txt = exec_p.read_text(encoding="utf-8")
                    consumed: Set[str] = {d for d in deps if f'"{d}"' in exec_txt or f"'{d}'" in exec_txt}
                    for pq_n in re.findall(r"(?:find_upstream_file|_pq|_resolve_pq)\([^)\n]*[\"']([a-z0-9_]+\.parquet)[\"']", exec_txt):
                        if prods := pq_producers.get(pq_n, set()):
                            if not (prods & set(deps)): issues.append(f"{sid}: reads upstream '{pq_n}' from {sorted(prods)} not in {sid}.depends_on")
                            consumed.update(prods & set(deps))
                    issues.extend(f"{sid}: dependency '{dep}' declared in depends_on but unconsumed in exec_{sid}.py" for dep in deps if dep not in consumed)
        if (csv_dir := root_dir / "config/csv").exists():
            for csv_f in sorted(csv_dir.glob("*.csv")):
                for row in csv.DictReader([ln for ln in csv_f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]):
                    ep, cref, s_stg = (row.get("code_entrypoint") or "").strip(), (row.get("contract_ref") or "").strip(), (row.get("source_stage") or "").strip()
                    if ep and not (root_dir / ep).exists(): issues.append(f"config/csv/{csv_f.name}: missing code_entrypoint '{ep}'")
                    if cref and cref.upper() != "NONE" and not ((root_dir / (c_clean := cref.split(":")[0].strip())).exists() or (contracts_dir / c_clean).exists() or c_clean in contract_ids or cref in contract_ids): issues.append(f"config/csv/{csv_f.name}: invalid contract_ref '{cref}'")
                    if s_stg and s_stg not in all_dag_ids: issues.append(f"config/csv/{csv_f.name}: unknown source_stage '{s_stg}'")
        if (sql_root := root_dir / "core/sql").exists():
            for sf in sorted(sql_root.rglob("*.sql")):
                if (stg := sf.parent.name) not in all_dag_ids: issues.append(f"core/sql/{stg}/{sf.name}: parent dir '{stg}' not in registered DAGs")
                py_cands = [root_dir / f"core/logic_{stg}.py"] + sorted((root_dir / f"core/mixins/{stg}").glob("*.py"))
                if sf.name not in "\n".join(p.read_text(encoding="utf-8") for p in py_cands if p.exists()): issues.append(f"core/sql/{stg}/{sf.name}: unreferenced in core/logic_{stg}.py or core/mixins/{stg}/")
        if (ssot_dir := resolve_ssot_dir(root_dir)).is_dir():
            ssot_rel = ssot_dir.relative_to(root_dir).as_posix()
            spec_ids = {str(sp["id"]) for sp_f in sorted((ssot_dir / "yaml/specs").rglob("*.yaml")) for sp in (yaml.safe_load(sp_f.read_text(encoding="utf-8")) or {}).get("specifications", []) if "id" in sp}
            for scan_base in ("config", "core", "executors", "tools", "tests", f"{ssot_rel}/yaml/pipeline"):
                if (bp := root_dir / scan_base).exists():
                    for f in sorted(bp.rglob("*")):
                        if f.is_file() and f.suffix in (".py", ".sql", ".ini", ".yaml"):
                            issues.extend(f"{f.relative_to(root_dir).as_posix()}: unknown tag '[{tag}]'" for tag in _TAG_ID_RE.findall(f.read_text(encoding="utf-8")) if not tag.endswith("-X") and not tag.endswith("_X") and tag not in spec_ids)
        return issues
