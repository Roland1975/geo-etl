# tests/tool/batch_scheduler/mixin_batch_scheduler.py
"""[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Hermetic environment & AST guard helpers for batch_scheduler tests."""

import ast
import os
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Set

LEAKED_MAKE_ENV_KEYS = ("lot", "ids", "id", "MAKEOVERRIDES", "MAKELEVEL", "MAKEFLAGS", "MFLAGS", "runs", "status", "out", "dry_run", "resume", "reinv", "bg", "model", "inv_model", "run_model", "effort", "head", "after", "timeout", "idle_timeout", "slug", "body", "from_lot", "dryrun", "file", "title")


def _isolated_batch_env(sim_root: Path, ignore_live_worker: bool = True, base_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Return a clean subprocess environment pinned to sim_root with leaked Make vars stripped."""
    env: Dict[str, str] = dict(os.environ if base_env is None else base_env)
    for key in LEAKED_MAKE_ENV_KEYS:
        env.pop(key, None)
    env["GEO_ETL_BATCH_ROOT"] = str(sim_root.resolve())
    if ignore_live_worker:
        env["GEO_ETL_IGNORE_LIVE_WORKER"] = "1"
    else:
        env.pop("GEO_ETL_IGNORE_LIVE_WORKER", None)
    return env


def collect_unisolated_batch_make_calls(test_files: Iterable[Path]) -> List[str]:
    """[TOOL-DEVEX-07] AST guard ensuring every subprocess.run(['make', ..., 'batch-*']) uses _isolated_batch_env."""
    violations: List[str] = []
    for fpath in test_files:
        tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
        scopes: List[List[ast.stmt]] = [tree.body] + [n.body for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        seen_lines: Set[int] = set()
        for stmts in scopes:
            iso_vars: Set[str] = set()
            stack: List[ast.AST] = list(stmts)
            calls: List[ast.Call] = []
            while stack:
                cur = stack.pop()
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if isinstance(cur, ast.Assign) and isinstance(cur.value, ast.Call):
                    fn = cur.value.func
                    if (isinstance(fn, ast.Name) and fn.id == "_isolated_batch_env") or (isinstance(fn, ast.Attribute) and fn.attr == "_isolated_batch_env"):
                        iso_vars.update(t.id for t in cur.targets if isinstance(t, ast.Name))
                elif isinstance(cur, ast.AnnAssign) and isinstance(cur.target, ast.Name) and isinstance(cur.value, ast.Call):
                    fn = cur.value.func
                    if (isinstance(fn, ast.Name) and fn.id == "_isolated_batch_env") or (isinstance(fn, ast.Attribute) and fn.attr == "_isolated_batch_env"):
                        iso_vars.add(cur.target.id)
                elif isinstance(cur, ast.Call):
                    calls.append(cur)
                stack.extend(ast.iter_child_nodes(cur))
            for call in calls:
                if call.lineno in seen_lines or not call.args:
                    continue
                if not (isinstance(call.func, ast.Attribute) and call.func.attr == "run" and isinstance(call.func.value, ast.Name) and call.func.value.id == "subprocess"):
                    continue
                if not isinstance(call.args[0], (ast.List, ast.Tuple)):
                    continue
                elts = call.args[0].elts
                if not elts or not (isinstance(elts[0], ast.Constant) and elts[0].value == "make"):
                    continue
                if not any(isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.startswith("batch-") for e in elts[1:]):
                    continue
                env_kw = next((kw.value for kw in call.keywords if kw.arg == "env"), None)
                is_iso = (isinstance(env_kw, ast.Name) and env_kw.id in iso_vars) or (
                    isinstance(env_kw, ast.Call)
                    and ((isinstance(env_kw.func, ast.Name) and env_kw.func.id == "_isolated_batch_env") or (isinstance(env_kw.func, ast.Attribute) and env_kw.func.attr == "_isolated_batch_env"))
                )
                if not is_iso:
                    seen_lines.add(call.lineno)
                    violations.append(f"{fpath.as_posix()}:{call.lineno}: unisolated make batch-* subprocess.run call")
    return violations
