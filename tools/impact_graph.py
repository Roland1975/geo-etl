# tools/impact_graph.py

import argparse, ast, re, sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.impact_graph import PythonAstImpactMixin, SsotImpactResolverMixin
from tools.mixins.impact_graph.mixin_python_ast_impact import _TAG_RE, _UPPER_CONST_RE

_GENERIC_INI_KEYS = {"enabled", "executor", "depends_on", "prefix", "mode", "export_ascii_reports", "persistent_fallback_dir", "order_key", "registry", "default_dag"}
_MK_TARGET_RE = re.compile(r"^([a-zA-Z0-9_-]+)\s*:(?!=)")
_PY_REF_RE = re.compile(r"\b((?:tools|core|executors|config)/[a-zA-Z0-9_/-]+\.py|main\.py)\b")
_MK_INCL_RE = re.compile(r"^\s*-?include\s+([^\s#]+)", re.MULTILINE)


class ImpactGraphTool(SsotImpactResolverMixin, PythonAstImpactMixin, BaseCLITool):
    """[TOOL-DEVEX-08] Read-only static impact graph CLI (AST callers/mixins, Makefile, SQL/config/contracts, SSOT, tests & multi-target)."""

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(root_dir=root_dir, config=config)
        self._ast_index_cache: Dict[Path, Dict[str, Any]] = {}

    @staticmethod
    def _scan_makefile_index(root_dir: Path) -> Dict[str, Dict[str, Any]]:
        files: List[Path] = [p for p in (root_dir / "Makefile",) if p.is_file()] + (sorted((root_dir / "makefiles").glob("*.mk")) if (root_dir / "makefiles").is_dir() else [])
        index: Dict[str, Dict[str, Any]] = {}
        for fp in files:
            rel, txt = fp.relative_to(root_dir).as_posix(), fp.read_text(encoding="utf-8", errors="replace")
            lines, i = txt.splitlines(), 0
            targets: Dict[str, Tuple[int, List[str], List[str]]] = {}
            pending_tags: Set[str] = set()
            while i < len(lines):
                ln, stripped = lines[i], lines[i].strip()
                if stripped.startswith("#"):
                    pending_tags.update(_TAG_RE.findall(stripped)); i += 1; continue
                m = _MK_TARGET_RE.match(ln) if stripped else None
                if not m:
                    pending_tags.clear(); i += 1; continue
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
        if kind in ("ini_key", "makefile_target"):
            return {str(rel): {canonical: int(lno)} for rel, lno in target_info["ini_linenos" if kind == "ini_key" else "mk_linenos"].items()}
        if kind not in ("path", "symbol"):
            return {}
        out: Dict[str, Dict[str, int]] = {}
        for rel in target_info["files"]:
            if kind == "path" and rel in mk_index:
                if mk_index[rel]["targets"]:
                    out[str(rel)] = {t: int(v[0]) for t, v in mk_index[rel]["targets"].items()}
                continue
            fp = root_dir / rel
            if not str(rel).endswith(".py") or not fp.is_file():
                continue
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8", errors="replace"), filename=str(rel))
            except SyntaxError:
                continue
            defs = sorted(((n.lineno, n.name) for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and (kind != "symbol" or n.name == canonical)), key=lambda item: item[0])
            c_nodes: List[ast.expr] = [e for s in tree.body if isinstance(s, ast.Assign) for t in s.targets for e in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t])] + [s.target for s in tree.body if isinstance(s, ast.AnnAssign)]
            consts = sorted(((n.lineno, n.id) for n in c_nodes if isinstance(n, ast.Name) and _UPPER_CONST_RE.match(n.id) and (kind != "symbol" or n.id == canonical)), key=lambda item: item[0])
            if defs or consts:
                sym_map: Dict[str, int] = {}
                for lno, name in defs + consts:
                    sym_map.setdefault(name, lno)
                out[str(rel)] = sym_map
        return out

    @staticmethod
    def _resolve_ini_key_references(
        root_dir: Path, ssot_sub: str, target_info: Dict[str, Any], ast_index: Dict[str, Dict[str, Any]]
    ) -> Tuple[List[str], List[str], List[str]]:
        """Resolve Python, SQL, and SSOT pipeline YAML references for an INI section.key target."""
        sec, key, canonical = str(target_info["ini_section"]), str(target_info["ini_key"]), str(target_info["canonical"])
        key_q_re = re.compile(rf"['\"]{re.escape(key)}['\"]")
        stage_prefixes = (f"core/logic_{sec}.py", f"executors/exec_{sec}.py", f"core/mixins/{sec}/")
        py_refs = [rel for rel in sorted(ast_index) if canonical in (src := (root_dir / rel).read_text(encoding="utf-8", errors="replace")) or ((sec in src or rel.startswith(stage_prefixes)) and (f".{key}" in src or (key not in _GENERIC_INI_KEYS and bool(key_q_re.search(src)))))]
        sql_dir, pipe_dir = root_dir / "core/sql", root_dir / "docs" / ssot_sub / "yaml/pipeline"
        sql_refs = [sf.relative_to(root_dir).as_posix() for sf in (sorted(sql_dir.rglob("*.sql")) if sql_dir.is_dir() else []) if f"{{{key}}}" in (t := sf.read_text(encoding="utf-8", errors="replace")) or canonical in t]
        pipe_refs = [yf.relative_to(root_dir).as_posix() for yf in (sorted(pipe_dir.glob("*.yaml")) if pipe_dir.is_dir() else []) if canonical in yf.read_text(encoding="utf-8", errors="replace")]
        return sorted(set(py_refs)), sorted(set(sql_refs)), sorted(set(pipe_refs))

    @staticmethod
    def _resolve_makefile_impact(
        root_dir: Path, target_info: Dict[str, Any], ast_index: Dict[str, Dict[str, Any]], mk_index: Dict[str, Dict[str, Any]]
    ) -> Tuple[List[str], List[str]]:
        kind, files = str(target_info["kind"]), list(target_info["files"])
        py_refs: Set[str] = set()
        mk_refs: Set[str] = set()
        if kind == "path" and len(files) == 1 and files[0] in mk_index:
            rel, fname = files[0], Path(files[0]).name
            py_refs.update(s for s in mk_index[rel]["scripts"] if s in ast_index)
            py_refs.update(r for r in ast_index if rel in (s := (root_dir / r).read_text(encoding="utf-8", errors="replace")) or fname in s)
            mk_refs.update(o for o, info in mk_index.items() if o != rel and (rel in info["includes"] or rel in info["text"]))
        elif kind == "makefile_target":
            tname = str(target_info["canonical"])
            needles = (f"make {tname}", f'"{tname}"', f"'{tname}'")
            py_refs.update(s for s in target_info["mk_scripts"] if s in ast_index)
            py_refs.update(r for r in ast_index if any(n in (root_dir / r).read_text(encoding="utf-8", errors="replace") for n in needles))
            pat = re.compile(rf"(?:\$\(MAKE\)|make)\s+[^\n]*\b{re.escape(tname)}\b")
            mk_refs.update(o for o, info in mk_index.items() if o not in files and (any(f in info["includes"] or f in info["text"] for f in files) or bool(pat.search(info["text"]))))
        else:
            fset = set(files)
            mk_refs.update(o for o, info in mk_index.items() if set(info["scripts"]) & fset)
        return sorted(py_refs), sorted(mk_refs)

    def _analyze_single(
        self, raw_target: str, ssot_sub: str, ast_index: Dict[str, Dict[str, Any]], mk_index: Dict[str, Dict[str, Any]]
    ) -> Dict[str, Any]:
        try:
            target_info = self.resolve_impact_target(self.root_dir, raw_target, ast_index)
        except ValueError as err:
            cleaned = raw_target.strip()
            hits = [(r, info) for r, info in mk_index.items() if cleaned in info["targets"]]
            if not hits:
                raise ValueError(str(err) if "[TOOL-DEVEX-08]" in str(err) else f"[TOOL-DEVEX-08] {err}") from err
            mk_linenos = {r: int(info["targets"][cleaned][0]) for r, info in hits}
            mk_scripts = sorted({s for _, info in hits for s in info["targets"][cleaned][1]})
            mk_tags = sorted({t for _, info in hits for t in info["targets"][cleaned][2]})
            target_info = {"kind": "makefile_target", "raw": raw_target, "canonical": cleaned, "files": sorted(mk_linenos), "symbols": [], "tags": mk_tags, "mk_linenos": mk_linenos, "mk_scripts": mk_scripts}
        def_linenos = self._extract_def_linenos(self.root_dir, target_info, mk_index)
        py_impact = self.compute_python_impact(ast_index, target_info)
        tok_info = {**target_info, "files": list(target_info["mk_scripts"]), "tags": sorted(set(target_info["tags"]) | {t for s in target_info["mk_scripts"] if s in ast_index for t in ast_index[s]["tags"]})} if (target_info["kind"] == "makefile_target" and target_info["mk_scripts"]) else target_info
        tokens = self.extract_target_tokens(tok_info, ast_index)
        sql_cfg, ssot = self.resolve_sql_and_config_impact(self.root_dir, tokens), self.resolve_ssot_specs_and_pipeline(self.root_dir, ssot_sub, tokens)
        if target_info["kind"] == "ini_key":
            py_refs, sql_refs, pipe_refs = self._resolve_ini_key_references(self.root_dir, ssot_sub, target_info, ast_index)
            py_impact["callers"] = sorted(set(py_impact["callers"]) | set(py_refs))
            sql_cfg["sql"] = sorted(set(sql_cfg["sql"]) | set(sql_refs))
            ssot["pipelines"] = sorted(set(ssot["pipelines"]) | set(pipe_refs))
        mk_py_refs, mk_refs = self._resolve_makefile_impact(self.root_dir, target_info, ast_index, mk_index)
        py_impact["callers"], sql_cfg["makefiles"] = sorted(set(py_impact["callers"]) | set(mk_py_refs)), mk_refs
        all_py_refs = sorted(set(py_impact["importers"] + py_impact["callers"] + py_impact["tag_refs"]))
        tests, check_fast_cmd = self.resolve_tests_and_check_fast(self.root_dir, tokens, ssot["spec_test_bindings"], all_py_refs)
        return {"target": target_info, "def_linenos": def_linenos, "python": py_impact, "sql_config": sql_cfg, "ssot": ssot, "tests": tests, "check_fast_cmd": check_fast_cmd}

    @staticmethod
    def _format_target_details(target_info: Dict[str, Any], def_linenos: Dict[str, Dict[str, int]]) -> List[str]:
        lines: List[str] = [f"file: {f}" for f in target_info["files"]]
        if target_info["kind"] in ("symbol", "ini_key", "makefile_target"):
            lines.extend(f"def: {sym} -> {rel}:{lno}" for rel, smap in def_linenos.items() for sym, lno in smap.items())
        elif target_info["kind"] == "path":
            for smap in def_linenos.values():
                items = list(smap.items())
                lines.append("defs: " + ", ".join(f"{sym}:{lno}" for sym, lno in items[:12]) + (f", +{len(items) - 12} more" if len(items) > 12 else ""))
        if target_info["tags"]:
            lines.append(f"tags: {', '.join(target_info['tags'])}")
        return lines

    def execute(self, target: str, max_bytes: int = 4096, refresh_index: bool = False) -> Dict[str, Any]:
        if not target or not target.strip():
            raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Target argument must be a non-empty file path/basename, symbol/constant, INI section.key, Makefile target, or tag.")
        if max_bytes < 256:
            raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        raw_targets = list(dict.fromkeys(tok.strip() for tok in target.split(",") if tok.strip()))
        if not raw_targets:
            raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Target list cannot be empty.")
        ssot_sub, cache_key = self.resolve_ssot_dir().name, self.root_dir.resolve()
        if refresh_index or cache_key not in self._ast_index_cache:
            self._ast_index_cache[cache_key] = self.scan_python_ast_index(self.root_dir)
        ast_index, mk_index = self._ast_index_cache[cache_key], self._scan_makefile_index(self.root_dir)
        sub_results = [self._analyze_single(rt, ssot_sub, ast_index, mk_index) for rt in raw_targets]
        if len(sub_results) == 1:
            r0 = sub_results[0]
            target_info, def_linenos, py_impact, sql_cfg, ssot, tests, check_fast_cmd = r0["target"], r0["def_linenos"], r0["python"], r0["sql_config"], r0["ssot"], r0["tests"], r0["check_fast_cmd"]
            target_lines, extra_out = [f"kind={target_info['kind']} | canonical={target_info['canonical']}", *self._format_target_details(target_info, def_linenos)], {}
        else:
            target_info = {"kind": "multi", "raw": target, "canonical": ",".join(str(r["target"]["canonical"]) for r in sub_results), "files": sorted({f for r in sub_results for f in r["target"]["files"]}), "symbols": sorted({s for r in sub_results for s in r["target"]["symbols"]}), "tags": sorted({t for r in sub_results for t in r["target"]["tags"]}), "count": len(sub_results)}
            def_linenos = {}
            for r in sub_results:
                for rel, smap in r["def_linenos"].items():
                    def_linenos.setdefault(rel, {}).update(smap)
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
        report, truncated = self.format_bounded_impact_report(sections, max_bytes=max_bytes)
        print(report)
        return {"target": target_info, **extra_out, "def_linenos": def_linenos, "python": py_impact, "sql_config": sql_cfg, "ssot": ssot, "tests": tests, "check_fast_cmd": check_fast_cmd, "report": report, "bytes": len(report.encode("utf-8")), "truncated": truncated}


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Static AST + SSOT impact graph probe (<= 4096 B).")
    parser.add_argument("--target", type=str, required=True, help="Relative file path or unique basename, Python symbol/constant, INI section.key, Makefile target, [TAG], or comma-separated list.")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    args = parser.parse_args(argv)
    ImpactGraphTool().execute(target=args.target, max_bytes=args.max_bytes)


__all__ = ["ImpactGraphTool", "main"]

if __name__ == "__main__":
    main()
