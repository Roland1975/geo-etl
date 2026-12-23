# tools/audit_dead_refs.py

import argparse, ast, configparser, csv, re, sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple
import yaml

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.impact_graph.mixin_ssot_impact_resolver import SsotImpactResolverMixin

_PY_ALLOWLIST = frozenset({"main", "run", "execute", "format", "filter", "emit", "close", "sql", "cleanup", "get"})
_UTILS_FACADE_RE = re.compile(r"^core/utils/utils_[a-z0-9_]+\.py$")
_DEFAULT_DEAD_RULES_CACHE: Optional[Tuple[FrozenSet[str], FrozenSet[Tuple[str, str]]]] = None
_INI_SKIP_SECTIONS = frozenset({"engine.profiles", "perimeters_toi", "perimeters_toi.typologies", "fractal_limits"})
_INI_SKIP_KEYS = frozenset({"enabled", "executor", "depends_on", "execution_order", "export_ascii_reports"})
_SQL_CREATE_TEMP_RE = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP|TEMPORARY)\s+(?:TABLE|VIEW)\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z_][a-zA-Z0-9_{}]*)", re.IGNORECASE)


class AuditDeadRefsTool(BaseCLITool):
    """[TOOL-DEVEX-11] Read-only static dead-reference auditor across Python AST, INI, CSV, and SQL (<= 4096 B)."""

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None, rules_path: Optional[Path] = None) -> None:
        super().__init__(root_dir=root_dir, config=config)
        self.rules_path: Optional[Path] = Path(rules_path) if rules_path is not None else None

    def _load_dead_rules(self, rules_path: Optional[Path] = None) -> Tuple[FrozenSet[str], FrozenSet[Tuple[str, str]]]:
        global _DEFAULT_DEAD_RULES_CACHE
        eff_rp, use_default_cache = Path(rules_path) if rules_path is not None else self.rules_path, False
        if eff_rp is not None:
            if not eff_rp.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Audit rules file not found: {eff_rp}")
            target = eff_rp
        elif (local_rp := self.root_dir / "config/audit_rules.yaml").is_file():
            target = local_rp
        else:
            if _DEFAULT_DEAD_RULES_CACHE is not None: return _DEFAULT_DEAD_RULES_CACHE
            target, use_default_cache = Path(__file__).resolve().parents[1] / "config/audit_rules.yaml", True
            if not target.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Default audit rules file not found: {target}")
        try:
            doc = yaml.safe_load(target.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(doc["dead_refs"], dict): raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Invalid 'dead_refs' mapping in {target}")
            sec = doc["dead_refs"]
            mods, defs = sec["tests_only_contract_mods"], sec["tests_only_contract_defs"]
            if not isinstance(mods, list) or not isinstance(defs, list): raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Invalid list fields in 'dead_refs' ({target})")
            parsed = (frozenset(str(m) for m in mods), frozenset((str(d["file"]), str(d["def"])) for d in defs))
            if use_default_cache: _DEFAULT_DEAD_RULES_CACHE = parsed
            return parsed
        except (yaml.YAMLError, KeyError, TypeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Invalid audit rules in {target}: {exc}") from exc

    def _collect_text_corpus(self, dirs_exts: Tuple[Tuple[str, Tuple[str, ...]], ...], include_main: bool = False) -> str:
        chunks: List[str] = [(self.root_dir / "main.py").read_text(encoding="utf-8", errors="replace")] if (include_main and (self.root_dir / "main.py").is_file()) else []
        for base, exts in dirs_exts:
            if (self.root_dir / base).is_dir():
                chunks.extend(f.read_text(encoding="utf-8", errors="replace") for f in sorted((self.root_dir / base).rglob("*")) if f.is_file() and f.suffix in exts and "__pycache__" not in f.parts and not ({"modules", "orchestrator"} & set(f.relative_to(self.root_dir).parts)))
        return "\n".join(chunks)

    def _scan_dead_py_defs(self, rules_path: Optional[Path] = None) -> Tuple[List[str], List[str]]:
        contract_mods, contract_defs = self._load_dead_rules(rules_path=rules_path)
        ref_counts: Dict[str, int] = {}
        defs_to_check: List[Tuple[str, int, str, int]] = []
        reexp_to_check: List[Tuple[str, int, str]] = []
        py_files: List[Path] = [p for p in (self.root_dir / "main.py",) if p.is_file()]
        for sub in ("config", "core", "executors", "tools"):
            if (self.root_dir / sub).is_dir(): py_files.extend(p for p in sorted((self.root_dir / sub).rglob("*.py")) if "__pycache__" not in p.parts and not ({"modules", "orchestrator"} & set(p.relative_to(self.root_dir).parts)))
        for pf in py_files:
            rel = pf.relative_to(self.root_dir).as_posix()
            try: tree = ast.parse(pf.read_text(encoding="utf-8", errors="replace"), filename=rel)
            except SyntaxError: continue
            has_top_defs = any(isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for st in tree.body)
            if (rel.endswith("/__init__.py") or bool(_UTILS_FACADE_RE.match(rel))) and not has_top_defs:
                for st in tree.body:
                    if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets):
                        reexp_to_check.extend((rel, s.lineno, s.value) for s in ast.walk(st.value) if isinstance(s, ast.Constant) and isinstance(s.value, str))
                continue
            for st in tree.body:
                if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets): continue
                for node in ast.walk(st):
                    if isinstance(node, ast.Name): ref_counts[node.id] = (ref_counts[node.id] if node.id in ref_counts else 0) + 1
                    elif isinstance(node, ast.Attribute): ref_counts[node.attr] = (ref_counts[node.attr] if node.attr in ref_counts else 0) + 1
                    elif isinstance(node, ast.ImportFrom):
                        for al in node.names: ref_counts[al.name] = (ref_counts[al.name] if al.name in ref_counts else 0) + 1
            if not rel.startswith(("core/", "executors/", "tools/")): continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
                fn = node.name
                if (fn.startswith("__") and fn.endswith("__")) or fn in _PY_ALLOWLIST or (fn.startswith("get_") and fn.endswith("_contract")) or (fn.startswith("_") and fn.endswith("_udf")) or fn.endswith("_arrow_udf") or fn.startswith("test_"): continue
                self_refs = sum(1 for s in ast.walk(node) if (isinstance(s, ast.Name) and s.id == fn) or (isinstance(s, ast.Attribute) and s.attr == fn))
                defs_to_check.append((rel, node.lineno, fn, self_refs))
        test_refs: Set[str] = set()
        for tf in sorted((self.root_dir / "tests").rglob("*.py")) if (self.root_dir / "tests").is_dir() else []:
            if "__pycache__" in tf.parts or ({"modules", "orchestrator"} & set(tf.relative_to(self.root_dir).parts)): continue
            try: t_tree = ast.parse(tf.read_text(encoding="utf-8", errors="replace"), filename=tf.as_posix())
            except SyntaxError: continue
            for n in ast.walk(t_tree):
                if isinstance(n, ast.Name): test_refs.add(n.id)
                elif isinstance(n, ast.Attribute): test_refs.add(n.attr)
                elif isinstance(n, ast.ImportFrom): test_refs.update(al.name for al in n.names)
        dead_defs = [f"{rel}:{lineno} {fn}{(' (tests-only:contract)' if (rel in contract_mods or (rel, fn) in contract_defs) else ' (tests-only)') if fn in test_refs else ''}" for rel, lineno, fn, self_refs in defs_to_check if (ref_counts[fn] if fn in ref_counts else 0) - self_refs <= 0]
        dead_reexp = [f"{rel}:{lineno} {sym}{' (tests-only)' if sym in test_refs else ''}" for rel, lineno, sym in reexp_to_check if (ref_counts[sym] if sym in ref_counts else 0) == 0]
        return dead_defs, dead_reexp

    def _scan_dead_ini_keys(self) -> List[str]:
        ini_dir = self.root_dir / "config/ini"
        if not ini_dir.is_dir(): return []
        corpus = self._collect_text_corpus((("config", (".py", ".yaml")), ("core", (".py", ".sql")), ("executors", (".py",)), ("tools", (".py",))), include_main=True)
        findings: List[str] = []
        for ini_path in sorted(ini_dir.glob("*.ini")):
            parser = configparser.ConfigParser(interpolation=None); parser.read(ini_path, encoding="utf-8")
            rel = ini_path.relative_to(self.root_dir).as_posix()
            for sec in parser.sections():
                if sec in _INI_SKIP_SECTIONS or sec.startswith("dags."): continue
                for key in parser.options(sec):
                    if key in _INI_SKIP_KEYS or (key.startswith("load_") and key.endswith("_current_run")) or key.endswith("_cfg_csv"): continue
                    if key not in corpus and f"{sec}.{key}" not in corpus: findings.append(f"{rel}: [{sec}] {key}")
        return findings

    def _scan_dead_csv_rows(self) -> List[str]:
        csv_dir = self.root_dir / "config/csv"
        if not csv_dir.is_dir(): return []
        from config.settings import load_config
        from core.utils.utils_dag_routing import get_all_dag_stage_ids
        ini_dir, contracts_dir = self.root_dir / "config/ini", self.root_dir / "config/contracts"
        dag_ids = get_all_dag_stage_ids(load_config(ini_dir_name=ini_dir.resolve().as_posix(), apply_override=False)) if (ini_dir / "global_dags.ini").is_file() else get_all_dag_stage_ids(self.config)
        contract_ids: Set[str] = set()
        if contracts_dir.is_dir():
            for cf in sorted(contracts_dir.rglob("*.yaml")):
                doc = yaml.safe_load(cf.read_text(encoding="utf-8", errors="replace")) or {}
                if isinstance(doc, dict) and "contracts" in doc and isinstance(doc["contracts"], list):
                    contract_ids.update(str(b["contract_id"]) for b in doc["contracts"] if isinstance(b, dict) and "contract_id" in b)
        ref_corpus = self._collect_text_corpus((("config/ini", (".ini",)), ("core", (".py",)), ("executors", (".py",)), ("tools", (".py",))))
        findings: List[str] = []
        for cf in sorted(csv_dir.glob("*_cfg.csv")):
            rel = cf.relative_to(self.root_dir).as_posix()
            if cf.name not in ref_corpus: findings.append(f"{rel}: unreferenced CSV file")
            reader = csv.DictReader([ln for ln in cf.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
            fnames = list(reader.fieldnames or [])
            for row in reader:
                if "enabled" in fnames and row["enabled"].strip().lower() != "true": continue
                pk = row[fnames[0]].strip() if fnames else "?"
                if "code_entrypoint" in fnames and row["code_entrypoint"].strip() and not (self.root_dir / row["code_entrypoint"].strip()).exists(): findings.append(f"{rel} [{pk}]: missing code_entrypoint '{row['code_entrypoint'].strip()}'")
                if "source_stage" in fnames and row["source_stage"].strip() and row["source_stage"].strip().upper() != "NONE" and row["source_stage"].strip() not in dag_ids: findings.append(f"{rel} [{pk}]: unknown source_stage '{row['source_stage'].strip()}'")
                if "contract_ref" in fnames and row["contract_ref"].strip() and row["contract_ref"].strip().upper() != "NONE":
                    cref = row["contract_ref"].strip(); c_clean = cref.split(":")[0].strip()
                    if not ((self.root_dir / c_clean).exists() or (contracts_dir / c_clean).exists() or c_clean in contract_ids or cref in contract_ids): findings.append(f"{rel} [{pk}]: unknown contract_ref '{cref}'")
        return findings

    def _scan_dead_sql_rels(self) -> List[str]:
        sql_root = self.root_dir / "core/sql"
        if not sql_root.is_dir(): return []
        findings: List[str] = []
        for stg_dir in sorted(d for d in sql_root.iterdir() if d.is_dir()):
            stg = stg_dir.name
            cleaned_sql = {sf: "\n".join(re.sub(r"--.*$", "", ln) for ln in sf.read_text(encoding="utf-8", errors="replace").splitlines()) for sf in sorted(stg_dir.glob("*.sql"))}
            py_cands = [self.root_dir / f"core/logic_{stg}.py", self.root_dir / f"executors/exec_{stg}.py"] + (sorted((self.root_dir / f"core/mixins/{stg}").glob("*.py")) if (self.root_dir / f"core/mixins/{stg}").is_dir() else [])
            py_blob = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in py_cands if p.is_file())
            for sf, clean_txt in cleaned_sql.items():
                rel = sf.relative_to(self.root_dir).as_posix()
                for m in _SQL_CREATE_TEMP_RE.finditer(clean_txt):
                    rel_name = m.group(1)
                    if "{" in rel_name or "}" in rel_name: continue
                    other_sql = "\n".join(txt for p, txt in cleaned_sql.items() if p != sf)
                    if not re.search(rf"\b{re.escape(rel_name)}\b", f"{clean_txt[: m.start()]}{clean_txt[m.end() :]}\n{other_sql}\n{py_blob}"): findings.append(f"{rel}: unreferenced temp relation '{rel_name}'")
        return findings

    def execute(self, scope: str = "all", fail_on_dead: bool = False, max_bytes: int = 4096, exclude_tests_only: bool = False, rules_path: Optional[Path] = None) -> Dict[str, Any]:
        clean_scope = scope.strip().lower()
        if clean_scope not in ("all", "py", "ini", "csv", "sql"): raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Invalid scope '{scope}'. Expected all|py|ini|csv|sql.")
        if max_bytes < 256: raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        eff_rp = rules_path if rules_path is not None else self.rules_path
        self._load_dead_rules(rules_path=eff_rp)
        raw_dead_py, raw_dead_reexport = self._scan_dead_py_defs(rules_path=eff_rp) if clean_scope in ("all", "py") else ([], [])
        dead_py_tests_only = [x for x in raw_dead_py if x.endswith((" (tests-only)", " (tests-only:contract)"))]
        dead_py_contract = [x for x in dead_py_tests_only if x.endswith(" (tests-only:contract)")]
        dead_py_strict = [x for x in raw_dead_py if not x.endswith((" (tests-only)", " (tests-only:contract)"))]
        dead_py = dead_py_strict if exclude_tests_only else raw_dead_py
        dead_reexport_tests_only = [x for x in raw_dead_reexport if x.endswith(" (tests-only)")]
        dead_reexport_strict = [x for x in raw_dead_reexport if not x.endswith(" (tests-only)")]
        dead_reexport = dead_reexport_strict if exclude_tests_only else raw_dead_reexport
        dead_ini = self._scan_dead_ini_keys() if clean_scope in ("all", "ini") else []
        dead_csv = self._scan_dead_csv_rows() if clean_scope in ("all", "csv") else []
        dead_sql = self._scan_dead_sql_rels() if clean_scope in ("all", "sql") else []
        strict_dead = len(dead_py_strict) + len(dead_reexport_strict) + len(dead_ini) + len(dead_csv) + len(dead_sql)
        tests_only = len(dead_py_tests_only) + len(dead_reexport_tests_only)
        total_dead = len(dead_py) + len(dead_reexport) + len(dead_ini) + len(dead_csv) + len(dead_sql)
        exit_code = 2 if (fail_on_dead and total_dead > 0) else 0
        sections: List[Tuple[str, List[str]]] = [("AUDIT TARGET", [f"root={self.root_dir.resolve().name} | scope={clean_scope} | fail_on_dead={fail_on_dead} | exclude_tests_only={exclude_tests_only}"])]
        for key_s, hdr, items in (("py", "DEAD_PY_DEF", dead_py), ("py", "DEAD_REEXPORT", dead_reexport), ("ini", "DEAD_INI_KEY", dead_ini), ("csv", "DEAD_CSV_ROW", dead_csv), ("sql", "DEAD_SQL_REL", dead_sql)):
            if clean_scope in ("all", key_s):
                sections.append((hdr, items))
        sections.append(("SUMMARY", [f"total_dead={total_dead} | strict_dead={strict_dead} | tests_only={tests_only} [contract={len(dead_py_contract)}, review={tests_only - len(dead_py_contract)}] (py={len(dead_py)}, reexp={len(dead_reexport)}, ini={len(dead_ini)}, csv={len(dead_csv)}, sql={len(dead_sql)}) | exit={exit_code}"]))
        report, truncated = SsotImpactResolverMixin.format_bounded_impact_report(sections, max_bytes=max_bytes)
        print(report)
        return {"scope": clean_scope, "exclude_tests_only": exclude_tests_only, "dead_py": dead_py, "dead_py_strict": dead_py_strict, "dead_py_tests_only": dead_py_tests_only, "dead_py_contract": dead_py_contract, "dead_reexport": dead_reexport, "dead_reexport_strict": dead_reexport_strict, "dead_reexport_tests_only": dead_reexport_tests_only, "dead_ini": dead_ini, "dead_csv": dead_csv, "dead_sql": dead_sql, "total_dead": total_dead, "strict_dead": strict_dead, "tests_only": tests_only, "tests_only_contract": len(dead_py_contract), "exit_code": exit_code, "report": report, "bytes": len(report.encode("utf-8")), "truncated": truncated}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-11] Read-only static dead-reference auditor (<= 4096 B).")
    parser.add_argument("--scope", choices=("all", "py", "ini", "csv", "sql"), default="all", help="Audit scope.")
    parser.add_argument("--fail-on-dead", action="store_true", help="Exit 2 when dead references are detected.")
    parser.add_argument("--exclude-tests-only", action="store_true", help="Exclude tests-only Python defs from DEAD_PY_DEF and fail-on-dead exit code.")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    parser.add_argument("--root-dir", type=str, default=None, help="Optional workspace root directory.")
    parser.add_argument("--rules-path", type=str, default=None, help="Optional path to audit_rules.yaml.")
    args = parser.parse_args(argv)
    return int(AuditDeadRefsTool(root_dir=Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent, rules_path=Path(args.rules_path) if args.rules_path else None).execute(scope=args.scope, fail_on_dead=args.fail_on_dead, max_bytes=args.max_bytes, exclude_tests_only=args.exclude_tests_only)["exit_code"])


__all__ = ["AuditDeadRefsTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
