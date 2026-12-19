# tests/tool/batch_scheduler/mixin_batch_scheduler.py
"""[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Hermetic environment & AST guard helpers for batch_scheduler tests."""

import ast
import os
from pathlib import Path
import re
from typing import Dict, Iterable, List, Mapping, Optional, Set, Tuple

_SUBPROCESS_EXEC_FUNCS = frozenset({"run", "Popen", "check_output", "check_call", "call"})
_SHELL_BATCH_MAKE_RE = re.compile(r"\bmake\b.*\b(?:batch|om)-")

LEAKED_MAKE_ENV_KEYS = ("lot", "ids", "id", "MAKEOVERRIDES", "MAKELEVEL", "MAKEFLAGS", "MFLAGS", "runs", "status", "out", "dry_run", "resume", "reinv", "bg", "model", "inv_model", "run_model", "effort", "head", "after", "timeout", "idle_timeout", "slug", "body", "from_lot", "dryrun", "file", "title", "keep_recent", "compact")
_CANONICAL_OM_MODES: Dict[str, Tuple[str, str]] = {
    "READ_ONLY": ("FORBIDDEN", "om_read"),
    "READ_ONLY_PLAN": ("FORBIDDEN", "om_plan"),
    "WRITE_COMMIT": ("ALLOWED", "om_write"),
}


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
    """[TOOL-DEVEX-07] [GLOBAL-ARC-28] AST guard ensuring every subprocess.* make batch-*/om-* call uses _isolated_batch_env."""
    violations: List[str] = []
    for fpath in test_files:
        tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
        scopes: List[List[ast.stmt]] = [tree.body] + [n.body for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        seen_lines: Set[int] = set()
        for stmts in scopes:
            iso_vars: Set[str] = set()
            cmd_vars: Dict[str, ast.expr] = {}
            stack: List[ast.AST] = list(stmts)
            calls: List[ast.Call] = []
            while stack:
                cur = stack.pop()
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if isinstance(cur, ast.Assign):
                    if isinstance(cur.value, ast.Call):
                        fn = cur.value.func
                        if (isinstance(fn, ast.Name) and fn.id == "_isolated_batch_env") or (isinstance(fn, ast.Attribute) and fn.attr == "_isolated_batch_env"):
                            iso_vars.update(t.id for t in cur.targets if isinstance(t, ast.Name))
                    elif isinstance(cur.value, (ast.List, ast.Tuple, ast.JoinedStr)) or (isinstance(cur.value, ast.Constant) and isinstance(cur.value.value, str)):
                        for t in cur.targets:
                            if isinstance(t, ast.Name):
                                cmd_vars[t.id] = cur.value
                elif isinstance(cur, ast.AnnAssign) and isinstance(cur.target, ast.Name) and cur.value is not None:
                    if isinstance(cur.value, ast.Call):
                        fn = cur.value.func
                        if (isinstance(fn, ast.Name) and fn.id == "_isolated_batch_env") or (isinstance(fn, ast.Attribute) and fn.attr == "_isolated_batch_env"):
                            iso_vars.add(cur.target.id)
                    elif isinstance(cur.value, (ast.List, ast.Tuple, ast.JoinedStr)) or (isinstance(cur.value, ast.Constant) and isinstance(cur.value.value, str)):
                        cmd_vars[cur.target.id] = cur.value
                elif isinstance(cur, ast.Call):
                    calls.append(cur)
                stack.extend(ast.iter_child_nodes(cur))
            for call in calls:
                if call.lineno in seen_lines:
                    continue
                if not (isinstance(call.func, ast.Attribute) and call.func.attr in _SUBPROCESS_EXEC_FUNCS and isinstance(call.func.value, ast.Name) and call.func.value.id == "subprocess"):
                    continue
                cmd_node = call.args[0] if call.args else next((kw.value for kw in call.keywords if kw.arg == "args"), None)
                if isinstance(cmd_node, ast.Name) and cmd_node.id in cmd_vars:
                    cmd_node = cmd_vars[cmd_node.id]
                is_batch_make = False
                if isinstance(cmd_node, (ast.List, ast.Tuple)):
                    elts = cmd_node.elts
                    if elts and isinstance(elts[0], ast.Constant) and elts[0].value == "make":
                        for e in elts[1:]:
                            if isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.startswith(("batch-", "om-")):
                                is_batch_make = True
                                break
                            if isinstance(e, ast.JoinedStr) and e.values and isinstance(e.values[0], ast.Constant) and isinstance(e.values[0].value, str) and e.values[0].value.startswith(("batch-", "om-")):
                                is_batch_make = True
                                break
                elif isinstance(cmd_node, ast.Constant) and isinstance(cmd_node.value, str):
                    is_batch_make = bool(_SHELL_BATCH_MAKE_RE.search(cmd_node.value))
                elif isinstance(cmd_node, ast.JoinedStr):
                    joined = "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "X" for v in cmd_node.values)
                    is_batch_make = bool(_SHELL_BATCH_MAKE_RE.search(joined))
                if not is_batch_make:
                    continue
                env_kw = next((kw.value for kw in call.keywords if kw.arg == "env"), None)
                is_iso = (isinstance(env_kw, ast.Name) and env_kw.id in iso_vars) or (
                    isinstance(env_kw, ast.Call)
                    and ((isinstance(env_kw.func, ast.Name) and env_kw.func.id == "_isolated_batch_env") or (isinstance(env_kw.func, ast.Attribute) and env_kw.func.attr == "_isolated_batch_env"))
                )
                if not is_iso:
                    seen_lines.add(call.lineno)
                    violations.append(f"{fpath.as_posix()}:{call.lineno}: unisolated make batch-*/om-* subprocess.{call.func.attr} call")
    return violations


def render_canonical_om(
    rel_path: str,
    mid: str,
    mode: str = "WRITE_COMMIT",
    title: str = "Demo",
    note: str = "Ok",
) -> str:
    """[TOOL-DEVEX-07] Render a minimal 6-section canonical OM passing strict OmLinterMixin validation."""
    if mode not in _CANONICAL_OM_MODES:
        raise ValueError(f"[TOOL-DEVEX-07] Unsupported canonical OM mode: {mode}")
    mut, tpl = _CANONICAL_OM_MODES[mode]
    mid_s = f"{int(mid):03d}" if str(mid).isdigit() else str(mid)
    val_cmd = "git status --short && make budget" if mode != "WRITE_COMMIT" else "make check-q"
    return (
        f"# {rel_path}\n"
        f"# Mission {mid_s} [{mode}] — {title}\n"
        f"<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->\n"
        f"<!-- OM_TEMPLATE: {tpl} -->\n\n"
        f"## Contexte\n- {note}\n\n"
        f"## Faits & Mesures\n- Baseline fixture {mid_s}.\n\n"
        f"## Rapports Sources\n- N/A\n\n"
        f"## Objectif & Invariants\n- Validate batch fixture {mid_s}.\n\n"
        f"## Pistes d'Exploration\n- Inspect targeted fixture artifacts.\n\n"
        f"## Validation\n- `{val_cmd}`\n"
    )
