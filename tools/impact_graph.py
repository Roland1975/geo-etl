# tools/impact_graph.py

import argparse, ast, re, sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import yaml

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.impact_graph import PythonAstImpactMixin, SsotImpactResolverMixin
from tools.mixins.impact_graph.mixin_python_ast_impact import _BARE_TAG_RE, _TAG_RE, _UPPER_CONST_RE
from tools.mixins.impact_graph.mixin_ssot_impact_resolver import _TEST_FILE_RE

_GENERIC_INI_KEYS = {"enabled", "executor", "depends_on", "prefix", "mode", "export_ascii_reports", "persistent_fallback_dir", "order_key", "registry", "default_dag"}
_MK_TARGET_RE = re.compile(r"^([a-zA-Z0-9_-]+)\s*:(?!=)")
_PY_REF_RE = re.compile(r"\b((?:tools|core|executors|config)/[a-zA-Z0-9_/-]+\.py|main\.py)\b")
_MK_INCL_RE = re.compile(r"^\s*-?include\s+([^\s#]+)", re.MULTILINE)


class ImpactGraphTool(SsotImpactResolverMixin, PythonAstImpactMixin, BaseCLITool):
    """[TOOL-DEVEX-08] Read-only static impact graph CLI (AST callers/mixins, Makefile, SQL/config/contracts, SSOT, tests & multi-target)."""

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None, ssot_dir: Optional[Path] = None) -> None:
        super().__init__(root_dir=root_dir, config=config, ssot_dir=ssot_dir)
        self._ast_index_cache: Dict[Path, Dict[str, Any]] = {}
        self._corpus_cache: Dict[Tuple[Path, Path], Dict[str, Any]] = {}

    @staticmethod
    def _safe_rel(path: Path, root_dir: Path) -> str:
        if path.is_relative_to(root_dir): return path.relative_to(root_dir).as_posix()
        p_res, r_res = path.resolve(), root_dir.resolve()
        return p_res.relative_to(r_res).as_posix() if p_res.is_relative_to(r_res) else path.as_posix()

    def _get_corpus(self, ssot_dir: Path, ast_index: Dict[str, Dict[str, Any]], refresh_index: bool = False) -> Dict[str, Any]:
        ckey = (self.root_dir.resolve(), ssot_dir.resolve())
        if not refresh_index and ckey in self._corpus_cache: return self._corpus_cache[ckey]
        rdir = self.root_dir
        specs_entries: List[Tuple[str, str, List[str], List[str], Set[str]]] = []
        if (specs_dir := ssot_dir / "yaml/specs").is_dir():
            for sf in sorted(specs_dir.rglob("*.yaml")):
                if sf.name == "00_document.yaml": continue
                rel_s = self._safe_rel(sf, rdir)
                for sp in (yaml.safe_load(sf.read_text(encoding="utf-8", errors="replace")) or {}).get("specifications", []):
                    if isinstance(sp, dict): specs_entries.append((str(sp.get("id", "")).strip(), rel_s, [tok.strip() for tok in re.split(r"[,&]", str(sp.get("implementation", ""))) if tok.strip()], _TEST_FILE_RE.findall(str(sp.get("test_binding", ""))), {str(p).strip() for p in sp.get("perimeters", [])}))
        corpus: Dict[str, Any] = {
            "mk_index": self._scan_makefile_index(rdir),
            "py_texts": {rel: (rdir / rel).read_text(encoding="utf-8", errors="replace") for rel in ast_index},
            "sql": {p.relative_to(rdir).as_posix(): p.read_text(encoding="utf-8", errors="replace") for p in (sorted((rdir / "core/sql").rglob("*.sql")) if (rdir / "core/sql").is_dir() else [])},
            "contracts": {p.relative_to(rdir).as_posix(): p.read_text(encoding="utf-8", errors="replace") for p in (sorted((rdir / "config/contracts").rglob("*.yaml")) if (rdir / "config/contracts").is_dir() else [])},
            "ini": {p.relative_to(rdir).as_posix(): p.read_text(encoding="utf-8", errors="replace") for p in (sorted((rdir / "config/ini").glob("*.ini")) if (rdir / "config/ini").is_dir() else [])},
            "csv": {p.relative_to(rdir).as_posix(): p.read_text(encoding="utf-8", errors="replace") for p in (sorted((rdir / "config/csv").glob("*.csv")) if (rdir / "config/csv").is_dir() else [])},
            "pipelines": {self._safe_rel(p, rdir): p.read_text(encoding="utf-8", errors="replace") for p in (sorted((ssot_dir / "yaml/pipeline").glob("*.yaml")) if (ssot_dir / "yaml/pipeline").is_dir() else [])},
            "specs": specs_entries,
            "tests": [(p.relative_to(rdir).as_posix(), p.name, p.stem) for p in (sorted((rdir / "tests").rglob("test_*.py")) if (rdir / "tests").is_dir() else [])],
        }
        self._corpus_cache[ckey] = corpus; return corpus

    @staticmethod
    def _scan_makefile_index(root_dir: Path) -> Dict[str, Dict[str, Any]]:
        files: List[Path] = [p for p in (root_dir / "Makefile",) if p.is_file()] + (sorted((root_dir / "makefiles").glob("*.mk")) if (root_dir / "makefiles").is_dir() else [])
        index: Dict[str, Dict[str, Any]] = {}
        for fp in files:
            rel, txt = fp.relative_to(root_dir).as_posix(), fp.read_text(encoding="utf-8", errors="replace")
            lines, i = txt.splitlines(), 0
            targets: Dict[str, Tuple[int, List[str], List[str]]] = {}; pending_tags: Set[str] = set()
            while i < len(lines):
                ln, stripped = lines[i], lines[i].strip()
                if stripped.startswith("#"): pending_tags.update(_TAG_RE.findall(stripped)); i += 1; continue
                m = _MK_TARGET_RE.match(ln) if stripped else None
                if not m: pending_tags.clear(); i += 1; continue
                j, recipe, cont = i + 1, [ln], ln.rstrip().endswith("\\")
                while j < len(lines) and (lines[j].startswith("\t") or (cont and lines[j].strip())):
                    recipe.append(lines[j]); cont = lines[j].rstrip().endswith("\\"); j += 1
                blk = "\n".join(recipe)
                targets.setdefault(m.group(1), (i + 1, sorted(set(_PY_REF_RE.findall(blk))), sorted(pending_tags | set(_TAG_RE.findall(blk)))))
                pending_tags.clear(); i = j
            index[rel] = {"text": txt, "targets": targets, "scripts": sorted(set(_PY_REF_RE.findall(txt))), "includes": sorted(set(_MK_INCL_RE.findall(txt)))}
        return index

    @staticmethod
    def _extract_def_linenos(root_dir: Path, target_info: Dict[str, Any], mk_index: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
        kind, canonical = str(target_info["kind"]), str(target_info["canonical"])
        if kind in ("ini_key", "makefile_target"): return {str(rel): {canonical: int(lno)} for rel, lno in target_info["ini_linenos" if kind == "ini_key" else "mk_linenos"].items()}
        if kind not in ("path", "symbol"): return {}
        out: Dict[str, Dict[str, int]] = {}
        for rel in target_info["files"]:
            if kind == "path" and rel in mk_index:
                if mk_index[rel]["targets"]: out[str(rel)] = {t: int(v[0]) for t, v in mk_index[rel]["targets"].items()}
                continue
            fp = root_dir / rel
            if not str(rel).endswith(".py") or not fp.is_file(): continue
            try: tree = ast.parse(fp.read_text(encoding="utf-8", errors="replace"), filename=str(rel))
            except SyntaxError: continue
            defs = sorted(((n.lineno, n.name) for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and (kind != "symbol" or n.name == canonical)), key=lambda item: item[0])
            c_nodes: List[ast.expr] = [e for s in tree.body if isinstance(s, ast.Assign) for t in s.targets for e in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t])] + [s.target for s in tree.body if isinstance(s, ast.AnnAssign)]
            consts = sorted(((n.lineno, n.id) for n in c_nodes if isinstance(n, ast.Name) and _UPPER_CONST_RE.match(n.id) and (kind != "symbol" or n.id == canonical)), key=lambda item: item[0])
            if defs or consts:
                sym_map: Dict[str, int] = {}
                for lno, name in defs + consts: sym_map.setdefault(name, lno)
                out[str(rel)] = sym_map
        return out

    @staticmethod
    def _resolve_ini_key_references(root_dir: Path, ssot_dir: Path, target_info: Dict[str, Any], ast_index: Dict[str, Dict[str, Any]], corpus: Optional[Dict[str, Any]] = None) -> Tuple[List[str], List[str], List[str]]:
        sec, key, canonical = str(target_info["ini_section"]), str(target_info["ini_key"]), str(target_info["canonical"])
        key_q_re, stage_prefixes = re.compile(rf"['\"]{re.escape(key)}['\"]"), (f"core/logic_{sec}.py", f"executors/exec_{sec}.py", f"core/mixins/{sec}/")
        py_texts = corpus["py_texts"] if corpus is not None else None
        py_refs = [rel for rel in sorted(ast_index) if canonical in (src := (py_texts[rel] if (py_texts is not None and rel in py_texts) else (root_dir / rel).read_text(encoding="utf-8", errors="replace"))) or ((sec in src or rel.startswith(stage_prefixes)) and (f".{key}" in src or (key not in _GENERIC_INI_KEYS and bool(key_q_re.search(src)))))]
        sql_items = list(corpus["sql"].items()) if corpus is not None else [(sf.relative_to(root_dir).as_posix(), sf.read_text(encoding="utf-8", errors="replace")) for sf in (sorted((root_dir / "core/sql").rglob("*.sql")) if (root_dir / "core/sql").is_dir() else [])]
        sql_refs = [rel for rel, t in sql_items if f"{{{key}}}" in t or canonical in t]
        pipe_items = list(corpus["pipelines"].items()) if corpus is not None else [(ImpactGraphTool._safe_rel(yf, root_dir), yf.read_text(encoding="utf-8", errors="replace")) for yf in (sorted((ssot_dir / "yaml/pipeline").glob("*.yaml")) if (ssot_dir / "yaml/pipeline").is_dir() else [])]
        return sorted(set(py_refs)), sorted(set(sql_refs)), sorted({rel for rel, t in pipe_items if canonical in t})

    @staticmethod
    def _resolve_makefile_impact(root_dir: Path, target_info: Dict[str, Any], ast_index: Dict[str, Dict[str, Any]], mk_index: Dict[str, Dict[str, Any]], corpus: Optional[Dict[str, Any]] = None) -> Tuple[List[str], List[str]]:
        kind, files = str(target_info["kind"]), list(target_info["files"])
        py_refs: Set[str] = set(); mk_refs: Set[str] = set()
        py_texts = corpus["py_texts"] if corpus is not None else None
        if kind == "path" and len(files) == 1 and files[0] in mk_index:
            rel, fname = files[0], Path(files[0]).name
            py_refs.update(s for s in mk_index[rel]["scripts"] if s in ast_index)
            py_refs.update(r for r in ast_index if rel in (s := (py_texts[r] if (py_texts is not None and r in py_texts) else (root_dir / r).read_text(encoding="utf-8", errors="replace"))) or fname in s)
            mk_refs.update(o for o, info in mk_index.items() if o != rel and (rel in info["includes"] or rel in info["text"]))
        elif kind == "makefile_target":
            tname = str(target_info["canonical"]); needles = (f"make {tname}", f'"{tname}"', f"'{tname}'")
            py_refs.update(s for s in target_info["mk_scripts"] if s in ast_index)
            py_refs.update(r for r in ast_index if any(n in (py_texts[r] if (py_texts is not None and r in py_texts) else (root_dir / r).read_text(encoding="utf-8", errors="replace")) for n in needles))
            pat = re.compile(rf"(?:\$\(MAKE\)|make)\s+[^\n]*\b{re.escape(tname)}\b")
            mk_refs.update(o for o, info in mk_index.items() if o not in files and (any(f in info["includes"] or f in info["text"] for f in files) or bool(pat.search(info["text"]))))
        else:
            fset = set(files); mk_refs.update(o for o, info in mk_index.items() if set(info["scripts"]) & fset)
        return sorted(py_refs), sorted(mk_refs)

    def _analyze_single(self, raw_target: str, ssot_dir: Path, ast_index: Dict[str, Dict[str, Any]], mk_index: Dict[str, Dict[str, Any]], corpus: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try: target_info = self.resolve_impact_target(self.root_dir, raw_target, ast_index)
        except ValueError as err:
            cleaned = raw_target.strip(); hits = [(r, info) for r, info in mk_index.items() if cleaned in info["targets"]]
            if hits:
                mk_linenos = {r: int(info["targets"][cleaned][0]) for r, info in hits}
                mk_scripts, mk_tags = sorted({s for _, info in hits for s in info["targets"][cleaned][1]}), sorted({t for _, info in hits for t in info["targets"][cleaned][2]})
                target_info = {"kind": "makefile_target", "raw": raw_target, "canonical": cleaned, "files": sorted(mk_linenos), "symbols": [], "tags": mk_tags, "mk_linenos": mk_linenos, "mk_scripts": mk_scripts}
            elif corpus is not None and (m_tag := _BARE_TAG_RE.match(cleaned)) is not None and (spec_files := sorted({rel_s for sp_id, rel_s, *_ in corpus["specs"] if sp_id == m_tag.group(1)})):
                target_info = {"kind": "tag", "raw": raw_target, "canonical": m_tag.group(1), "files": spec_files, "symbols": [], "tags": [m_tag.group(1)]}
            else: raise ValueError(str(err) if "[TOOL-DEVEX-08]" in str(err) else f"[TOOL-DEVEX-08] {err}") from err
        def_linenos, py_impact = self._extract_def_linenos(self.root_dir, target_info, mk_index), self.compute_python_impact(ast_index, target_info)
        tok_info = {**target_info, "files": list(target_info["mk_scripts"]), "tags": sorted(set(target_info["tags"]) | {t for s in target_info["mk_scripts"] if s in ast_index for t in ast_index[s]["tags"]})} if (target_info["kind"] == "makefile_target" and target_info["mk_scripts"]) else target_info
        tokens = self.extract_target_tokens(tok_info, ast_index)
        sql_cfg, ssot = self.resolve_sql_and_config_impact(self.root_dir, tokens, corpus=corpus), self.resolve_ssot_specs_and_pipeline(self.root_dir, ssot_dir.name, tokens, corpus=corpus, ssot_dir=self.ssot_dir)
        if target_info["kind"] == "ini_key":
            py_refs, sql_refs, pipe_refs = self._resolve_ini_key_references(self.root_dir, ssot_dir, target_info, ast_index, corpus=corpus)
            py_impact["callers"], sql_cfg["sql"], ssot["pipelines"] = sorted(set(py_impact["callers"]) | set(py_refs)), sorted(set(sql_cfg["sql"]) | set(sql_refs)), sorted(set(ssot["pipelines"]) | set(pipe_refs))
        mk_py_refs, mk_refs = self._resolve_makefile_impact(self.root_dir, target_info, ast_index, mk_index, corpus=corpus)
        py_impact["callers"], sql_cfg["makefiles"] = sorted(set(py_impact["callers"]) | set(mk_py_refs)), mk_refs
        all_py_refs = sorted(set(py_impact["importers"] + py_impact["callers"] + py_impact["tag_refs"]))
        tests, check_fast_cmd = self.resolve_tests_and_check_fast(self.root_dir, tokens, ssot["spec_test_bindings"], all_py_refs, corpus=corpus)
        return {"target": target_info, "def_linenos": def_linenos, "python": py_impact, "sql_config": sql_cfg, "ssot": ssot, "tests": tests, "check_fast_cmd": check_fast_cmd}

    @staticmethod
    def _format_target_details(target_info: Dict[str, Any], def_linenos: Dict[str, Dict[str, int]]) -> List[str]:
        lines: List[str] = [f"file: {f}" for f in target_info["files"]]
        if target_info["kind"] in ("symbol", "ini_key", "makefile_target"): lines.extend(f"def: {sym} -> {rel}:{lno}" for rel, smap in def_linenos.items() for sym, lno in smap.items())
        elif target_info["kind"] == "path":
            for smap in def_linenos.values():
                items = list(smap.items()); lines.append("defs: " + ", ".join(f"{sym}:{lno}" for sym, lno in items[:12]) + (f", +{len(items) - 12} more" if len(items) > 12 else ""))
        if target_info["tags"]: lines.append(f"tags: {', '.join(target_info['tags'])}")
        return lines

    def execute(self, target: str, max_bytes: int = 4096, refresh_index: bool = False) -> Dict[str, Any]:
        if not Path(self.root_dir).is_dir(): raise FileNotFoundError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Root directory does not exist: '{self.root_dir}'.")
        if not target or not target.strip(): raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Target argument must be a non-empty file path/basename, symbol/constant, INI section.key, Makefile target, or tag.")
        if max_bytes < 256: raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        raw_targets = list(dict.fromkeys(tok.strip() for tok in target.split(",") if tok.strip()))
        if not raw_targets: raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Target list cannot be empty.")
        ssot_dir, cache_key = self.resolve_ssot_dir(), self.root_dir.resolve()
        if refresh_index or cache_key not in self._ast_index_cache: self._ast_index_cache[cache_key] = self.scan_python_ast_index(self.root_dir)
        ast_index = self._ast_index_cache[cache_key]
        corpus = self._get_corpus(ssot_dir, ast_index, refresh_index=refresh_index)
        sub_results = [self._analyze_single(rt, ssot_dir, ast_index, corpus["mk_index"], corpus=corpus) for rt in raw_targets]
        if len(sub_results) == 1:
            r0 = sub_results[0]
            target_info, def_linenos, py_impact, sql_cfg, ssot, tests, check_fast_cmd = r0["target"], r0["def_linenos"], r0["python"], r0["sql_config"], r0["ssot"], r0["tests"], r0["check_fast_cmd"]
            target_lines, extra_out = [f"kind={target_info['kind']} | canonical={target_info['canonical']}", *self._format_target_details(target_info, def_linenos)], {}
        else:
            target_info = {"kind": "multi", "raw": target, "canonical": ",".join(str(r["target"]["canonical"]) for r in sub_results), "files": sorted({f for r in sub_results for f in r["target"]["files"]}), "symbols": sorted({s for r in sub_results for s in r["target"]["symbols"]}), "tags": sorted({t for r in sub_results for t in r["target"]["tags"]}), "count": len(sub_results)}
            def_linenos = {}; [def_linenos.setdefault(rel, {}).update(smap) for r in sub_results for rel, smap in r["def_linenos"].items()]
            py_impact = {k: sorted({x for r in sub_results for x in r["python"][k]}) for k in ("importers", "hierarchy", "callers", "tag_refs")}
            sql_cfg = {k: sorted({x for r in sub_results for x in r["sql_config"][k]}) for k in ("sql", "contracts", "ini", "csv", "stage_code", "makefiles")}
            ssot = {k: sorted({x for r in sub_results for x in r["ssot"][k]}) for k in ("specs", "pipelines", "spec_test_bindings")}
            max_t = max((len(r["tests"]) for r in sub_results), default=0)
            tests = list(dict.fromkeys(r["tests"][idx] for idx in range(max_t) for r in sub_results if idx < len(r["tests"])))
            k_parts = list(dict.fromkeys([Path(t).stem.replace("test_", "", 1) for t in tests[:4]] or [Path(str(r["target"]["canonical"])).stem.replace("-", "_") for r in sub_results[:4]]))
            check_fast_cmd = f'make check-fast k="{" or ".join(k_parts)}"'
            target_lines = [f"kind=multi | count={len(sub_results)} | canonical={target_info['canonical']}"] + [ln for r in sub_results for ln in self._format_target_details(r["target"], r["def_linenos"])]
            extra_out = {"targets": [r["target"] for r in sub_results]}
        py_lines = [*(f"hierarchy: {h}" for h in py_impact["hierarchy"]), *(f"importer: {p}" for p in py_impact["importers"]), *(f"caller: {p}" for p in py_impact["callers"]), *(f"tag_ref: {p}" for p in py_impact["tag_refs"])]
        cfg_lines = [*(f"stage_code: {p}" for p in sql_cfg["stage_code"]), *(f"sql: {p}" for p in sql_cfg["sql"]), *(f"contract: {p}" for p in sql_cfg["contracts"]), *(f"ini: {p}" for p in sql_cfg["ini"]), *(f"csv: {p}" for p in sql_cfg["csv"]), *(f"makefile: {p}" for p in sql_cfg["makefiles"])]
        sections: List[Tuple[str, List[str]]] = [("TARGET", target_lines), ("PYTHON CALLERS & MIXINS", py_lines), ("SQL & CONFIG/CONTRACTS", cfg_lines), ("SSOT SPECS & PIPELINE", [*(f"spec: {s}" for s in ssot["specs"]), *(f"pipeline: {p}" for p in ssot["pipelines"])]), ("TESTS & CHECK-FAST CMD", [*(f"test: {t}" for t in tests), f"cmd: {check_fast_cmd}"])]
        report, truncated = self.format_bounded_impact_report(sections, max_bytes=max_bytes); print(report)
        return {"target": target_info, **extra_out, "def_linenos": def_linenos, "python": py_impact, "sql_config": sql_cfg, "ssot": ssot, "tests": tests, "check_fast_cmd": check_fast_cmd, "report": report, "bytes": len(report.encode("utf-8")), "truncated": truncated}

def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Static AST + SSOT impact graph probe (<= 4096 B).")
    parser.add_argument("--target", type=str, required=True, help="Relative file path or unique basename, Python symbol/constant, INI section.key, Makefile target, [TAG], or comma-separated list.")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    parser.add_argument("--root-dir", type=str, default=None, help="Target repository root directory (default: current directory).")
    parser.add_argument("--ssot-dir", type=str, default=None, help="Explicit SSOT directory or published snapshot root.")
    args = parser.parse_args(argv)
    ImpactGraphTool(root_dir=Path(args.root_dir) if args.root_dir else Path("."), ssot_dir=Path(args.ssot_dir) if args.ssot_dir else None).execute(target=args.target, max_bytes=args.max_bytes)

__all__ = ["ImpactGraphTool", "main"]
if __name__ == "__main__": main()
