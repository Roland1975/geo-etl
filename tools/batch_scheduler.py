#!/usr/bin/env python3
# tools/batch_scheduler.py
# VERSION ID: 08
"""[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Sequential Batch Planner, Atomic ZSTD Parquet State Tracker & Detached Runner."""

import argparse, os, re, shutil, signal, subprocess, sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa, pyarrow.parquet as pq, yaml

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.night_auditor import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL, DEFAULT_AGY_RUN_MODEL, VALID_EFFORT_LEVELS, NightBatchRunsMixin, NightSettingsMixin

STEP_LOG_FILES, _MISSION_FILE_RE, _LOT_DIR_RE = ("inv_raw.log", "inv_thinking.log", "run_raw.log", "run_thinking.log"), re.compile(r"^(\d{2})_([a-z0-9_]+)\.md$"), re.compile(r"_lot(\d+)$")
BATCH_STATE_SCHEMA = pa.schema([("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()), ("inv_model", pa.string()), ("run_model", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()), ("duration_s", pa.float64()), ("commit_sha", pa.string()), ("exit_code", pa.int32())])


class BatchSchedulerTool(NightBatchRunsMixin, BaseCLITool):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Plans and executes sequential multi-mission AGY batches."""

    def detect_next_lot_number(self, lot_override: Optional[int] = None) -> int:
        if lot_override is not None:
            if int(lot_override) <= 0: raise ValueError(f"[TOOL-DEVEX-04] lot_override must be strictly positive, got {lot_override}.")
            return int(lot_override)
        batches_dir = self.root_dir / "data/batches"
        if not batches_dir.is_dir(): return 1
        found = [int(m.group(1)) for d in batches_dir.glob("*_lot*") if d.is_dir() and (m := _LOT_DIR_RE.search(d.name)) is not None]
        return max(found, default=0) + 1

    def resolve_mission_queue(self, ids_str: str) -> List[Tuple[str, str, str, Path]]:
        tokens = [t.strip() for t in (ids_str or "").split(",") if t.strip()]
        if not tokens: raise ValueError("[TOOL-DEVEX-04] --ids must contain at least one mission ID (e.g. '01,02').")
        missions_dir = self.root_dir / "docs/missions"
        if not missions_dir.is_dir(): raise FileNotFoundError(f"[TOOL-DEVEX-04] Missions directory not found: {missions_dir.as_posix()}")
        queue: List[Tuple[str, str, str, Path]] = []
        for idx, raw_tok in enumerate(tokens, start=1):
            if not raw_tok.isdigit() or not (1 <= int(raw_tok) <= 99):
                raise ValueError(f"[TOOL-DEVEX-04] Invalid mission ID token '{raw_tok}'. Expected 2-digit number.")
            src_id = f"{int(raw_tok):02d}"
            matches = [p for p in sorted(missions_dir.glob(f"{src_id}_*.md")) if p.is_file() and _MISSION_FILE_RE.match(p.name)]
            if len(matches) != 1:
                raise ValueError(f"[TOOL-DEVEX-04] Expected exactly 1 mission file for ID '{src_id}' in {missions_dir.as_posix()}, found {len(matches)}.")
            m = _MISSION_FILE_RE.match(matches[0].name)
            if m is None: raise ValueError(f"[TOOL-DEVEX-04] Mission filename '{matches[0].name}' violates '<XX>_<slug>.md' pattern.")
            queue.append((f"{idx:02d}", src_id, m.group(2), matches[0]))
        return queue

    def _check_git_clean(self) -> None:
        res = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.root_dir), capture_output=True, text=True, check=False)
        if res.returncode != 0: raise RuntimeError(f"[TOOL-DEVEX-04] Failed to inspect Git status: {res.stderr.strip()}")
        if res.stdout.strip(): raise RuntimeError(f"[TOOL-DEVEX-04] Fail-Fast: Git working tree is not clean:\n{res.stdout.strip()}")

    def _check_no_active_pid(self) -> None:
        for rel_pid in ("data/batches/batch_active.pid", "tmp/agy_logs/agy_active.pid"):
            pf = self.root_dir / rel_pid
            if pf.is_file() and (raw := pf.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                pid, alive = int(raw), False
                try: os.kill(pid, 0); alive = True
                except OSError: alive = False
                if alive: raise RuntimeError(f"[TOOL-DEVEX-04] Fail-Fast: Active runner process already running (PID={pid} in {rel_pid}).")

    def write_state_parquet_atomic(self, batch_dir: Path, rows: List[Dict[str, Any]]) -> Path:
        state_path, tmp_path = batch_dir / "batch_state.parquet", batch_dir / "batch_state.parquet.tmp"
        pq.write_table(pa.Table.from_pylist(rows, schema=BATCH_STATE_SCHEMA), tmp_path, compression="ZSTD")
        os.replace(tmp_path, state_path)
        return state_path

    def plan_batch(self, ids_str: str, lot_override: Optional[int] = None, model: Optional[str] = None, runs_str: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None) -> Path:
        self._check_git_clean()
        c_inv_m, c_inv_e, c_run_m, c_run_e = NightSettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        queue, target_runs, lot_num, version, now_dt = self.resolve_mission_queue(ids_str), self.resolve_target_runs(runs_str), self.detect_next_lot_number(lot_override), self.get_latest_version().lstrip("v"), datetime.now()
        batch_id = f"ISO_{now_dt.strftime('%Y%m%d_%H%M%S')}_lot{lot_num}"
        batch_dir = self.root_dir / "data/batches" / batch_id; batch_dir.mkdir(parents=True, exist_ok=True)
        plan_missions, state_rows = [], []
        for seq, src_id, slug, src_path in queue:
            step_name, step_dir = f"{seq}__{src_id}_{slug}", batch_dir / f"{seq}__{src_id}_{slug}"; step_dir.mkdir(parents=True, exist_ok=True)
            (step_dir / "draft.md").write_text(self.hydrate_draft_target_runs(src_path.read_text(encoding="utf-8"), target_runs), encoding="utf-8")
            for src_f, dst_n in ((self.root_dir / "docs/prompts/inv.txt", "inv.txt"), (self.root_dir / "docs/prompts/run.txt", "run.txt"), (self.root_dir / "meta_prompt.yaml", "meta_prompt.yaml")):
                shutil.copy2(src_f, step_dir / dst_n)
            for log_n in STEP_LOG_FILES: (step_dir / log_n).write_text("", encoding="utf-8")
            plan_missions.append({"seq": seq, "source_id": src_id, "slug": slug, "step_dir": step_name, "source_file": f"docs/missions/{src_path.name}"})
            state_rows.append({"seq": seq, "source_id": src_id, "slug": slug, "status": "PENDING", "inv_model": c_inv_m, "run_model": c_run_m, "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0})
        plan_payload = {"batch_id": batch_id, "version": version, "lot": lot_num, "model": c_inv_m, "inv_model": c_inv_m, "run_model": c_run_m, "effort": c_inv_e, "inv_effort": c_inv_e, "run_effort": c_run_e, "created_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "target_runs": target_runs, "missions": plan_missions}
        (batch_dir / "batch_plan.yaml").write_text(yaml.safe_dump(plan_payload, sort_keys=False, allow_unicode=True), encoding="utf-8"); (batch_dir / "batch_master.log").write_text("", encoding="utf-8")
        self.write_state_parquet_atomic(batch_dir, state_rows); self.render_run_batch_script(batch_dir, version, queue, model=model, effort=effort, inv_model=c_inv_m, run_model=c_run_m)
        print(f"📦 [BATCH PLANNED] {batch_id} ({len(queue)} mission(s), inv_model={c_inv_m}, run_model={c_run_m}, runs={len(target_runs)}) -> {batch_dir.as_posix()}")
        return batch_dir

    def update_step_state(self, batch_dir: Path, seq: str, status: str, exit_code: Optional[int] = None, commit_sha: Optional[str] = None) -> Path:
        state_path = batch_dir / "batch_state.parquet"
        if not state_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-04] batch_state.parquet not found in {batch_dir.as_posix()}")
        rows, now_iso, matched = pq.read_table(state_path).to_pylist(), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), False
        for r in rows:
            r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL); r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
            if r["seq"] == seq:
                matched = True
                if status == "RUNNING_INV": r["started_at"], r["ended_at"], r["duration_s"], r["exit_code"] = now_iso, "", 0.0, 0
                elif status == "RUNNING_RUN":
                    if not r["started_at"]: r["started_at"] = now_iso
                    r["ended_at"], r["exit_code"] = "", 0
                elif status in ("DONE", "FAILED"):
                    if not r["started_at"]: r["started_at"] = now_iso
                    r["ended_at"] = now_iso
                    dt_s, dt_e = datetime.strptime(str(r["started_at"]), "%Y-%m-%d %H:%M:%S"), datetime.strptime(now_iso, "%Y-%m-%d %H:%M:%S")
                    r["duration_s"] = round(max(0.0, (dt_e - dt_s).total_seconds()), 2)
                    r["exit_code"] = int(exit_code) if exit_code is not None else (1 if status == "FAILED" else 0)
                    if commit_sha is not None: r["commit_sha"] = str(commit_sha)
                r["status"] = status
        if not matched: raise ValueError(f"[TOOL-DEVEX-04] Sequence '{seq}' not found in {state_path.as_posix()}")
        self.write_state_parquet_atomic(batch_dir, rows)
        headers: Tuple[str, ...] = ("SEQ", "ID", "SLUG", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_S", "COMMIT", "EXIT")
        t_rows: List[Tuple[str, ...]] = [(str(r["seq"]), str(r["source_id"]), str(r["slug"]), str(r["status"]), str(r["started_at"]), str(r["ended_at"]), f"{float(r['duration_s']):.2f}", str(r["commit_sha"]), str(r["exit_code"])) for r in rows]
        print(format_ascii_table(headers, t_rows))
        return state_path

    def run_batch(self, batch_id: str, resume: bool = False, reinv: bool = False, bg: bool = False, model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None) -> int:
        if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal.SIG_IGN)
        cand = Path(batch_id)
        direct = cand if cand.is_absolute() else (self.root_dir / cand)
        batch_dir = direct if direct.is_dir() else (self.root_dir / "data/batches" / batch_id)
        script_path, state_path = batch_dir / "run_batch.sh", batch_dir / "batch_state.parquet"
        if not batch_dir.is_dir() or not script_path.is_file() or not state_path.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-04] Invalid or incomplete batch directory: {batch_dir.as_posix()}")
        self._check_no_active_pid()
        rows = pq.read_table(state_path).to_pylist()
        for r in rows: r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL); r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
        if not resume:
            self._check_git_clean()
            if any(r["status"] != "PENDING" for r in rows):
                raise RuntimeError("[TOOL-DEVEX-04] Fail-Fast: Batch contains non-PENDING steps; rerun with resume=1 (--resume).")
        env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS")}
        ov_env: Dict[str, str] = {"BATCH_RESUME": "1" if resume else "0", "BATCH_REINV": "1" if reinv else "0"}
        has_m, has_im, has_rm, has_ef = bool(model and model.strip()), bool(inv_model and inv_model.strip()), bool(run_model and run_model.strip()), bool(effort and effort.strip())
        if has_m or has_im or has_rm or has_ef:
            c_im, c_ie, c_rm, _ = NightSettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
            if has_m: ov_env["BATCH_MODEL"] = c_im if not has_im else NightSettingsMixin.resolve_model_and_effort(model, effort)[0]
            if has_im or has_m: ov_env["BATCH_INV_MODEL"] = c_im
            if has_rm or has_m: ov_env["BATCH_RUN_MODEL"] = c_rm
            if has_ef or (has_m and c_im.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS): ov_env["BATCH_EFFORT"] = c_ie
            for r in rows:
                if r["status"] != "DONE":
                    if "BATCH_INV_MODEL" in ov_env: r["inv_model"] = ov_env["BATCH_INV_MODEL"]
                    if "BATCH_RUN_MODEL" in ov_env: r["run_model"] = ov_env["BATCH_RUN_MODEL"]
            self.write_state_parquet_atomic(batch_dir, rows)
        env.update(ov_env)
        master_log, log_mode = batch_dir / "batch_master.log", ("a" if resume else "w")
        if bg:
            (self.root_dir / "data/batches").mkdir(parents=True, exist_ok=True)
            with open(master_log, log_mode, encoding="utf-8") as log_f:
                bg_proc = subprocess.Popen(["bash", script_path.as_posix()], cwd=str(self.root_dir), env=env, stdin=subprocess.DEVNULL, stdout=log_f, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
            (self.root_dir / "data/batches/batch_active.pid").write_text(f"{bg_proc.pid}\n", encoding="utf-8")
            (batch_dir / "batch.pid").write_text(f"{bg_proc.pid}\n", encoding="utf-8")
            print(f"🚀 [BATCH-RUN BG] Detached PID={bg_proc.pid} | Log: {master_log.as_posix()} | Follow: make batch-tail")
            return 0
        fg_proc = subprocess.Popen(["bash", script_path.as_posix()], cwd=str(self.root_dir), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, close_fds=True, start_new_session=True)
        with open(master_log, log_mode, encoding="utf-8") as log_f:
            if fg_proc.stdout is not None:
                for line in fg_proc.stdout:
                    log_f.write(line); log_f.flush()
                    try: sys.stdout.write(line); sys.stdout.flush()
                    except OSError: pass
        return fg_proc.wait()

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        return self.plan_batch(*args, **kwargs)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-04] Sequential AGY Batch Planner & Runner.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_plan = sub.add_parser("plan"); p_plan.add_argument("--ids", required=True, type=str); p_plan.add_argument("--lot", default=None, type=int); p_plan.add_argument("--model", default=None, type=str); p_plan.add_argument("--inv-model", default=None, type=str); p_plan.add_argument("--run-model", default=None, type=str); p_plan.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str); p_plan.add_argument("--runs", default=None, type=str)
    p_run = sub.add_parser("run"); p_run.add_argument("--id", required=True, type=str); p_run.add_argument("--resume", action="store_true"); p_run.add_argument("--reinv", action="store_true"); p_run.add_argument("--bg", action="store_true"); p_run.add_argument("--model", default=None, type=str); p_run.add_argument("--inv-model", default=None, type=str); p_run.add_argument("--run-model", default=None, type=str); p_run.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str)
    p_upd = sub.add_parser("update-state"); p_upd.add_argument("--batch-dir", required=True, type=str); p_upd.add_argument("--seq", required=True, type=str); p_upd.add_argument("--status", required=True, choices=("PENDING", "RUNNING_INV", "RUNNING_RUN", "DONE", "FAILED")); p_upd.add_argument("--exit-code", default=None, type=int); p_upd.add_argument("--commit-sha", default=None, type=str)
    args, tool = parser.parse_args(argv), BatchSchedulerTool()
    if args.cmd == "plan": tool.plan_batch(args.ids, lot_override=args.lot, model=args.model, runs_str=args.runs, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model); return 0
    if args.cmd == "run": return tool.run_batch(args.id, resume=args.resume, reinv=args.reinv, bg=args.bg, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model)
    tool.update_step_state(Path(args.batch_dir), args.seq, args.status, exit_code=args.exit_code, commit_sha=args.commit_sha)
    return 0

__all__ = ["BATCH_STATE_SCHEMA", "BatchSchedulerTool", "DEFAULT_AGY_INV_MODEL", "DEFAULT_AGY_MODEL", "DEFAULT_AGY_RUN_MODEL", "STEP_LOG_FILES", "main"]


if __name__ == "__main__":
    sys.exit(main())
