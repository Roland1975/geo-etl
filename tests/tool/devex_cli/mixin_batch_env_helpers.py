# tests/tool/devex_cli/mixin_batch_env_helpers.py
"""[TOOL-DEVEX-01] [TOOL-DEVEX-08] [TOOL-DEVEX-09] [GLOBAL-ARC-28] Autonomous DevEx test helpers (0 legacy harness imports)."""

import ast, os, re, subprocess
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Set, Tuple
import pyarrow as pa

from tools.publish_ssot import PublishSsotTool

_SUBPROCESS_EXEC_FUNCS = frozenset({"run", "Popen", "check_output", "check_call", "call"})
_SHELL_BATCH_MAKE_RE = re.compile(r"\bmake\b.*\b(?:batch|om)-")

LEAKED_MAKE_ENV_KEYS = (
    "lot", "ids", "id", "MAKEOVERRIDES", "MAKELEVEL", "MAKEFLAGS", "MFLAGS",
    "runs", "status", "out", "dry_run", "resume", "reinv", "bg", "model",
    "inv_model", "run_model", "effort", "head", "after", "timeout", "idle_timeout",
    "slug", "body", "from_lot", "dryrun", "file", "title", "keep_recent",
    "compact", "prune_orphans", "min_age_hours", "target",
)

BATCH_QUEUE_SCHEMA = pa.schema([
    ("batch_id", pa.string()), ("lot", pa.int32()), ("status", pa.string()), ("missions_count", pa.int32()),
    ("mission_ids", pa.string()), ("inv_model", pa.string()), ("run_model", pa.string()),
    ("queued_at", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()),
    ("duration_s", pa.float64()), ("pid", pa.int32()), ("exit_code", pa.int32()), ("error_reason", pa.string()),
    ("batch_path", pa.string()), ("launch_command", pa.string()),
    ("spawn_depth", pa.int32()), ("fail_fast_lot", pa.bool_()), ("parent_batch_id", pa.string()),
    ("lot_minor", pa.int32()), ("parent_lot", pa.int32()), ("queue_rank", pa.float64()),
    ("commit_sha", pa.string()), ("build_id", pa.string()),
    ("enqueued_paths", pa.string()), ("enqueued_sha256", pa.string()), ("materialized", pa.bool_()),
    ("parent_report", pa.string()), ("parent_seq", pa.string()),
])

BATCH_STATE_SCHEMA = pa.schema([
    ("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()),
    ("inv_model", pa.string()), ("run_model", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()),
    ("duration_s", pa.float64()), ("commit_sha", pa.string()), ("exit_code", pa.int32()),
    ("batch_path", pa.string()), ("launch_command", pa.string()),
])


def _isolated_batch_env(
    sim_root: Path, ignore_live_worker: bool = True, base_env: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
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
    """[GLOBAL-ARC-28] AST guard ensuring every subprocess.* make batch-*/om-* call uses _isolated_batch_env."""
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


def publish_minimal_ssot_snapshot(
    base_dir: Path, files: Mapping[str, str], *, commit_msg: str = "b999-lot292.3: sim_snap",
    src_name: str = "src_ssot", out_name: str = "published_ssot",
) -> Tuple[Path, Path]:
    """[TOOL-DEVEX-08] Create a minimal Git repo, publish a full SSOT snapshot, and return (src_repo, snap_dir)."""
    src_repo = base_dir / src_name
    for rel_p, content in files.items():
        dst = src_repo / rel_p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
    for gcmd in (("init",), ("config", "user.email", "ci@geo-etl.local"), ("config", "user.name", "CI"), ("add", "-A"), ("commit", "-m", commit_msg)):
        subprocess.run(["git", *gcmd], cwd=str(src_repo), capture_output=True, text=True, check=True)
    pub_res = PublishSsotTool(root_dir=src_repo).publish(scope="full", output_dir=base_dir / out_name)
    assert pub_res["status"] == "published"
    return src_repo, Path(pub_res["target_dir"])
