# tools/impact_graph.py

import argparse
import ast
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.impact_graph import PythonAstImpactMixin, SsotImpactResolverMixin

_GENERIC_INI_KEYS = {"enabled", "executor", "depends_on", "prefix", "mode", "export_ascii_reports", "persistent_fallback_dir", "order_key", "registry", "default_dag"}


class ImpactGraphTool(SsotImpactResolverMixin, PythonAstImpactMixin, BaseCLITool):
    """[TOOL-DEVEX-08] Read-only static impact graph CLI (AST callers/mixins, SQL/config/contracts, SSOT specs/pipeline, tests & check-fast)."""

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(root_dir=root_dir, config=config)
        self._ast_index_cache: Dict[Path, Dict[str, Any]] = {}

    @staticmethod
    def _extract_def_linenos(root_dir: Path, target_info: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
        """Extract AST or INI definition line numbers for path, symbol, and ini_key targets."""
        kind = str(target_info["kind"])
        canonical = str(target_info["canonical"])
        if kind == "ini_key":
            return {str(rel): {canonical: int(lno)} for rel, lno in target_info["ini_linenos"].items()}
        if kind not in ("path", "symbol"):
            return {}
        out: Dict[str, Dict[str, int]] = {}
        for rel in target_info["files"]:
            if not str(rel).endswith(".py"):
                continue
            fp = root_dir / rel
            if not fp.is_file():
                continue
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8", errors="replace"), filename=str(rel))
            except SyntaxError:
                continue
            defs = sorted(
                (
                    (node.lineno, node.name)
                    for node in ast.walk(tree)
                    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                    and (kind != "symbol" or node.name == canonical)
                ),
                key=lambda item: item[0],
            )
            if defs:
                sym_map: Dict[str, int] = {}
                for lno, name in defs:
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
        py_refs: Set[str] = set()
        for rel in sorted(ast_index.keys()):
            src = (root_dir / rel).read_text(encoding="utf-8", errors="replace")
            scoped = sec in src or rel.startswith(stage_prefixes)
            if (
                canonical in src
                or (f".{key}" in src and scoped)
                or (key not in _GENERIC_INI_KEYS and bool(key_q_re.search(src)) and scoped)
            ):
                py_refs.add(rel)
        sql_refs: Set[str] = set()
        sql_dir = root_dir / "core/sql"
        if sql_dir.is_dir():
            for sf in sorted(sql_dir.rglob("*.sql")):
                txt = sf.read_text(encoding="utf-8", errors="replace")
                if f"{{{key}}}" in txt or canonical in txt:
                    sql_refs.add(sf.relative_to(root_dir).as_posix())
        pipe_refs: Set[str] = set()
        pipe_dir = root_dir / "docs" / ssot_sub / "yaml/pipeline"
        if pipe_dir.is_dir():
            for yf in sorted(pipe_dir.glob("*.yaml")):
                if canonical in yf.read_text(encoding="utf-8", errors="replace"):
                    pipe_refs.add(yf.relative_to(root_dir).as_posix())
        return sorted(py_refs), sorted(sql_refs), sorted(pipe_refs)

    def execute(self, target: str, max_bytes: int = 4096, refresh_index: bool = False) -> Dict[str, Any]:
        if not target or not target.strip():
            raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Target argument must be a non-empty file path, symbol, INI section.key, or tag.")
        if max_bytes < 256:
            raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        ssot_sub = self.resolve_ssot_dir().name
        cache_key = self.root_dir.resolve()
        if refresh_index or cache_key not in self._ast_index_cache:
            self._ast_index_cache[cache_key] = self.scan_python_ast_index(self.root_dir)
        ast_index = self._ast_index_cache[cache_key]
        target_info = self.resolve_impact_target(self.root_dir, target, ast_index)
        def_linenos = self._extract_def_linenos(self.root_dir, target_info)
        py_impact = self.compute_python_impact(ast_index, target_info)
        tokens = self.extract_target_tokens(target_info, ast_index)
        sql_cfg = self.resolve_sql_and_config_impact(self.root_dir, tokens)
        ssot = self.resolve_ssot_specs_and_pipeline(self.root_dir, ssot_sub, tokens)
        if target_info["kind"] == "ini_key":
            py_refs, sql_refs, pipe_refs = self._resolve_ini_key_references(self.root_dir, ssot_sub, target_info, ast_index)
            py_impact["callers"] = sorted(set(py_impact["callers"]) | set(py_refs))
            sql_cfg["sql"] = sorted(set(sql_cfg["sql"]) | set(sql_refs))
            ssot["pipelines"] = sorted(set(ssot["pipelines"]) | set(pipe_refs))
        all_py_refs = sorted(set(py_impact["importers"] + py_impact["callers"] + py_impact["tag_refs"]))
        tests, check_fast_cmd = self.resolve_tests_and_check_fast(
            self.root_dir, tokens, ssot["spec_test_bindings"], all_py_refs
        )

        target_lines: List[str] = [f"kind={target_info['kind']} | canonical={target_info['canonical']}"]
        target_lines.extend(f"file: {f}" for f in target_info["files"])
        if target_info["kind"] in ("symbol", "ini_key"):
            for rel, sym_map in def_linenos.items():
                target_lines.extend(f"def: {sym} -> {rel}:{lno}" for sym, lno in sym_map.items())
        elif target_info["kind"] == "path":
            for rel, sym_map in def_linenos.items():
                items = list(sym_map.items())
                preview = ", ".join(f"{sym}:{lno}" for sym, lno in items[:12])
                if len(items) > 12:
                    preview += f", +{len(items) - 12} more"
                target_lines.append(f"defs: {preview}")
        if target_info["tags"]:
            target_lines.append(f"tags: {', '.join(target_info['tags'])}")

        py_lines: List[str] = []
        py_lines.extend(f"hierarchy: {h}" for h in py_impact["hierarchy"])
        py_lines.extend(f"importer: {p}" for p in py_impact["importers"])
        py_lines.extend(f"caller: {p}" for p in py_impact["callers"])
        py_lines.extend(f"tag_ref: {p}" for p in py_impact["tag_refs"])

        cfg_lines: List[str] = []
        cfg_lines.extend(f"stage_code: {p}" for p in sql_cfg["stage_code"])
        cfg_lines.extend(f"sql: {p}" for p in sql_cfg["sql"])
        cfg_lines.extend(f"contract: {p}" for p in sql_cfg["contracts"])
        cfg_lines.extend(f"ini: {p}" for p in sql_cfg["ini"])
        cfg_lines.extend(f"csv: {p}" for p in sql_cfg["csv"])

        ssot_lines: List[str] = []
        ssot_lines.extend(f"spec: {s}" for s in ssot["specs"])
        ssot_lines.extend(f"pipeline: {p}" for p in ssot["pipelines"])

        test_lines: List[str] = [f"test: {t}" for t in tests]
        test_lines.append(f"cmd: {check_fast_cmd}")

        sections: List[Tuple[str, List[str]]] = [
            ("TARGET", target_lines),
            ("PYTHON CALLERS & MIXINS", py_lines),
            ("SQL & CONFIG/CONTRACTS", cfg_lines),
            ("SSOT SPECS & PIPELINE", ssot_lines),
            ("TESTS & CHECK-FAST CMD", test_lines),
        ]
        report, truncated = self.format_bounded_impact_report(sections, max_bytes=max_bytes)
        print(report)
        return {
            "target": target_info,
            "def_linenos": def_linenos,
            "python": py_impact,
            "sql_config": sql_cfg,
            "ssot": ssot,
            "tests": tests,
            "check_fast_cmd": check_fast_cmd,
            "report": report,
            "bytes": len(report.encode("utf-8")),
            "truncated": truncated,
        }


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Static AST + SSOT impact graph probe (<= 4096 B).")
    parser.add_argument("--target", type=str, required=True, help="Relative file path, Python symbol, INI section.key, or [TAG].")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    args = parser.parse_args(argv)
    ImpactGraphTool().execute(target=args.target, max_bytes=args.max_bytes)


__all__ = ["ImpactGraphTool", "main"]

if __name__ == "__main__":
    main()
