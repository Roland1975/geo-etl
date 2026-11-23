# tools/impact_graph.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.impact_graph import PythonAstImpactMixin, SsotImpactResolverMixin


class ImpactGraphTool(SsotImpactResolverMixin, PythonAstImpactMixin, BaseCLITool):
    """[TOOL-DEVEX-08] Read-only static impact graph CLI (AST callers/mixins, SQL/config/contracts, SSOT specs/pipeline, tests & check-fast)."""

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(root_dir=root_dir, config=config)
        self._ast_index_cache: Dict[Path, Dict[str, Any]] = {}

    def execute(self, target: str, max_bytes: int = 4096, refresh_index: bool = False) -> Dict[str, Any]:
        if not target or not target.strip():
            raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Target argument must be a non-empty file path, symbol, or tag.")
        if max_bytes < 256:
            raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        version = self.get_latest_version()
        cache_key = self.root_dir.resolve()
        if refresh_index or cache_key not in self._ast_index_cache:
            self._ast_index_cache[cache_key] = self.scan_python_ast_index(self.root_dir)
        ast_index = self._ast_index_cache[cache_key]
        target_info = self.resolve_impact_target(self.root_dir, target, ast_index)
        py_impact = self.compute_python_impact(ast_index, target_info)
        tokens = self.extract_target_tokens(target_info, ast_index)
        sql_cfg = self.resolve_sql_and_config_impact(self.root_dir, tokens)
        ssot = self.resolve_ssot_specs_and_pipeline(self.root_dir, version, tokens)
        all_py_refs = sorted(set(py_impact["importers"] + py_impact["callers"] + py_impact["tag_refs"]))
        tests, check_fast_cmd = self.resolve_tests_and_check_fast(
            self.root_dir, tokens, ssot["spec_test_bindings"], all_py_refs
        )

        target_lines: List[str] = [f"kind={target_info['kind']} | canonical={target_info['canonical']}"]
        target_lines.extend(f"file: {f}" for f in target_info["files"])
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
    parser.add_argument("--target", type=str, required=True, help="Relative file path, Python symbol, or [TAG].")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    args = parser.parse_args(argv)
    ImpactGraphTool().execute(target=args.target, max_bytes=args.max_bytes)


__all__ = ["ImpactGraphTool", "main"]

if __name__ == "__main__":
    main()
