# tests/tool/batch_scheduler/mixin_batch_scheduler.py
"""[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Hermetic environment & AST guard helpers for batch_scheduler tests."""

import ast, json, os, re, subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
import yaml

_SUBPROCESS_EXEC_FUNCS = frozenset({"run", "Popen", "check_output", "check_call", "call"})
_SHELL_BATCH_MAKE_RE = re.compile(r"\bmake\b.*\b(?:batch|om)-")

LEAKED_MAKE_ENV_KEYS = ("lot", "ids", "id", "MAKEOVERRIDES", "MAKELEVEL", "MAKEFLAGS", "MFLAGS", "runs", "status", "out", "dry_run", "resume", "reinv", "bg", "model", "inv_model", "run_model", "effort", "head", "after", "timeout", "idle_timeout", "slug", "body", "from_lot", "dryrun", "file", "title", "keep_recent", "compact", "prune_orphans", "min_age_hours", "target")
_CANONICAL_OM_MODES: Dict[str, Tuple[str, str]] = {
    "READ_ONLY": ("FORBIDDEN", "om_read"),
    "READ_ONLY_PLAN": ("FORBIDDEN", "om_plan"),
    "WRITE_COMMIT": ("ALLOWED", "om_write"),
}
EXPECTED_PROMPT_PFX_HASHES: Dict[str, str] = {
    "inv_read": "7a0a61de", "run_read": "9d472eeb", "inv_plan": "ac7c1dad",
    "run_plan": "d4953fde", "inv_write": "1b68d1b4", "run_write": "64e76614",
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


def write_exec_script(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8"); os.chmod(path, 0o755); return path


def read_self_heal_events(batch_dir: Path) -> List[Dict[str, Any]]:
    return [json.loads(ln) for ln in (batch_dir / "self_heal_events.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]


def make_heal_event(tier: int, reason: str, verdict: str, **overrides: Any) -> Dict[str, Any]:
    ev: Dict[str, Any] = {"seq": "01", "phase": "qa", "mode": "WRITE_COMMIT", "tier": tier, "category": "recoverable_llm" if tier == 2 else "recoverable_deterministic", "reason": reason, "action": f"t{tier}", "attempt": 1, "max_attempts": 2 if tier == 2 else 1, "duration_s": 0.1, "verdict": verdict, "changes": []}
    ev.update(overrides); return ev


def run_isolated_make(
    repo_root: Path, sim_root: Path, args: Sequence[str], *,
    env_overrides: Optional[Mapping[str, str]] = None, drop_env: Sequence[str] = (), check: bool = True,
) -> subprocess.CompletedProcess[str]:
    iso_env = _isolated_batch_env(sim_root)
    for key in drop_env: iso_env.pop(key, None)
    if env_overrides: iso_env.update(env_overrides)
    return subprocess.run(["make", *args], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=check)


def git_run(repo_dir: Path, *args: str, env: Optional[Mapping[str, str]] = None) -> str:
    """Run a git command in repo_dir (check=True) and return stripped stdout."""
    return subprocess.run(["git", *args], cwd=str(repo_dir), env=env, capture_output=True, text=True, check=True).stdout.strip()


def build_auto_plan_manifest_md(
    missions: Sequence[Mapping[str, Any]], *, mode: Optional[str] = "WRITE_COMMIT", fenced: bool = True, prefix: str = "",
) -> str:
    """[TOOL-DEVEX-07] Render an AUTO_PLAN_MANIFEST_START..END block with deterministic YAML serialization."""
    from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
    payload: Dict[str, Any] = {"missions": [dict(m) for m in missions]}
    if mode is not None:
        payload = {"mode": mode, **payload}
    yml = yaml.safe_dump(payload, sort_keys=False).rstrip()
    body = f"```yaml\n{yml}\n```" if fenced else yml
    return f"{prefix}{AUTO_PLAN_START_MARKER}\n{body}\n{AUTO_PLAN_END_MARKER}\n"


def publish_minimal_ssot_snapshot(
    base_dir: Path, files: Mapping[str, str], *, commit_msg: str = "b999-lot292.3: sim_snap",
    src_name: str = "src_ssot", out_name: str = "published_ssot",
) -> Tuple[Path, Path]:
    """[TOOL-DEVEX-07] Create a minimal Git repo, publish a full SSOT snapshot, and return (src_repo, snap_dir)."""
    from tools.publish_ssot import PublishSsotTool
    src_repo = base_dir / src_name
    for rel_p, content in files.items():
        dst = src_repo / rel_p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
    for gcmd in (("init",), ("config", "user.email", "ci@geo-etl.local"), ("config", "user.name", "CI"), ("add", "-A"), ("commit", "-m", commit_msg)):
        git_run(src_repo, *gcmd)
    pub_res = PublishSsotTool(root_dir=src_repo).publish(scope="full", output_dir=base_dir / out_name)
    assert pub_res["status"] == "published"
    return src_repo, Path(pub_res["target_dir"])


def init_batch_sandbox_repo(
    sim_root: Path, *, subdirs: Sequence[str] = ("docs/missions", "docs/prompts", "docs/ssot", "tmp"),
    prompts: Optional[Mapping[str, str]] = None, copy_from_repo: Optional[Tuple[Path, Sequence[str]]] = None,
    missions: Sequence[Tuple[str, ...]] = (), meta_prompt: Optional[str] = "# meta_prompt.yaml\n",
    write_prompt_initio: bool = False, init_git: bool = False, tracked_content: str = "# tracked.py\nX = 1\n",
) -> Path:
    for sub in subdirs: (sim_root / sub).mkdir(parents=True, exist_ok=True)
    if copy_from_repo is not None:
        src_root, rels = copy_from_repo
        for rel in rels: (sim_root / rel).write_text((src_root / rel).read_text(encoding="utf-8"), encoding="utf-8")
    elif meta_prompt is not None:
        (sim_root / "meta_prompt.yaml").write_text(meta_prompt, encoding="utf-8")
    if write_prompt_initio:
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
    for fn, body in (prompts or {}).items(): (sim_root / "docs/prompts" / fn).write_text(body, encoding="utf-8")
    for m_item in missions:
        rel = f"docs/missions/{m_item[0]}_{m_item[1]}.md"
        (sim_root / rel).write_text(render_canonical_om(rel, m_item[0], mode=m_item[2], title=m_item[3], note=m_item[4] if len(m_item) > 4 else "Ok"), encoding="utf-8")
    if init_git:
        (sim_root / "tracked.py").write_text(tracked_content, encoding="utf-8"); (sim_root / ".gitignore").write_text("data/\ntmp/\n", encoding="utf-8")
        for gcmd in (("init", "-q"), ("config", "user.email", "t@t"), ("config", "user.name", "t"), ("add", "."), ("commit", "-q", "-m", "init")):
            git_run(sim_root, *gcmd)
    return sim_root
