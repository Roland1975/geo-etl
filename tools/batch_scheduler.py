#!/usr/bin/env python3
# tools/batch_scheduler.py
# VERSION ID: 06
"""[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Sequential Batch Planner, Atomic ZSTD Parquet State Tracker & Detached Runner."""

import argparse, os, re, shutil, signal, subprocess, sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa, pyarrow.parquet as pq, yaml

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.night_auditor import NightBatchRunsMixin

DEFAULT_AGY_MODEL, STEP_LOG_FILES, _MISSION_FILE_RE, _LOT_DIR_RE = "gemini-4-argon-high", ("inv_raw.log", "inv_thinking.log", "run_raw.log", "run_thinking.log"), re.compile(r"^(\d{2})_([a-z0-9_]+)\.md$"), re.compile(r"_lot(\d+)$")
BATCH_STATE_SCHEMA = pa.schema([("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()), ("duration_s", pa.float64()), ("commit_sha", pa.string()), ("exit_code", pa.int32())])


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

    def render_run_batch_script(self, batch_dir: Path, version: str, queue: List[Tuple[str, str, str, Path]], model: str = DEFAULT_AGY_MODEL) -> Path:
        root_pos, batch_id, clean_ver, clean_model = self.root_dir.resolve().as_posix(), batch_dir.name, version.lstrip("v"), (model or "").strip() or DEFAULT_AGY_MODEL
        batch_pos = f"data/batches/{batch_id}"
        lines = [
            "#!/usr/bin/env bash", "set -euo pipefail", "trap '' HUP PIPE", "unset MAKEFLAGS MFLAGS",
            f'ROOT_DIR="{root_pos}" ; BATCH_DIR="{batch_pos}" ; BATCH_ID="{batch_id}" ; VERSION="{clean_ver}"',
            f'BATCH_MODEL="${{BATCH_MODEL:-{clean_model}}}" ; BATCH_RESUME="${{BATCH_RESUME:-0}}" ; BATCH_REINV="${{BATCH_REINV:-0}}"',
            'cd "${ROOT_DIR}" && mkdir -p "${ROOT_DIR}/data/batches"',
            'echo "$$" > "${ROOT_DIR}/data/batches/batch_active.pid" && echo "$$" > "${BATCH_DIR}/batch.pid"',
            'trap \'pkill -P $$ 2>/dev/null || true; rm -f "${ROOT_DIR}/data/batches/batch_active.pid" "${BATCH_DIR}/batch.pid" "${ROOT_DIR}/tmp/agy_logs/agy_active.pid"\' EXIT',
            "run_step() {",
            '  local SEQ="$1" SOURCE_ID="$2" SLUG="$3" STEP_DIR="${BATCH_DIR}/$1__$2_$3" STEP_STATUS COMMIT_SHA',
            '  STEP_STATUS=$(python3 -c "import pyarrow.parquet as pq; rows = pq.read_table(\'${BATCH_DIR}/batch_state.parquet\').to_pylist(); print(next((r[\'status\'] for r in rows if r[\'seq\'] == \'${SEQ}\'), \'PENDING\'))")',
            '  if [ "${BATCH_RESUME}" = "1" ] && [ "${STEP_STATUS}" = "DONE" ]; then echo "⏭️ [SKIP DONE] ${SEQ}__${SOURCE_ID}_${SLUG}"; return 0; fi',
            '  rm -f "tmp/audit_report_${SLUG}.md" "tmp/report_${SLUG}.md" && make tree && cp tmp/repo_tree.txt "${STEP_DIR}/repo_tree.txt"',
            '  if [ "${BATCH_RESUME}" = "1" ] && [ "${BATCH_REINV}" != "1" ] && [ -s "${STEP_DIR}/prompt_initio.txt" ]; then',
            '    cp "${STEP_DIR}/prompt_initio.txt" "docs/v${VERSION}/prompt_initio.txt" && python3 tools/sync_headers.py && make tree',
            "  else",
            '    : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
            '    if ! env -u MAKEFLAGS -u MFLAGS make agy-inv bg=0 model="${BATCH_MODEL}" om="${SLUG}" draft="${STEP_DIR}/draft.md" log_file="${STEP_DIR}/inv_thinking.log" raw_log_file="${STEP_DIR}/inv_raw.log" || [ ! -s "docs/v${VERSION}/prompt_initio.txt" ]; then',
            '      python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1',
            '    fi; cp "docs/v${VERSION}/prompt_initio.txt" "${STEP_DIR}/prompt_initio.txt"',
            "  fi",
            '  rm -f "${STEP_DIR}/final_report.md" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_RUN',
            '  if ! env -u MAKEFLAGS -u MFLAGS make agy-run bg=0 model="${BATCH_MODEL}" om="${SLUG}" log_file="${STEP_DIR}/run_thinking.log" raw_log_file="${STEP_DIR}/run_raw.log" || [ ! -s "tmp/audit_report_${SLUG}.md" ] || ! grep -qE "=== RAPPORT DE CLÔTURE ===|\\[TÉLÉMÉTRIE FIN\\]" "${STEP_DIR}/run_thinking.log"; then',
            '    python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1',
            '  fi; cp "tmp/audit_report_${SLUG}.md" "${STEP_DIR}/final_report.md"',
            '  if ! (python3 tools/sync_headers.py && make tree && make check-q); then python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
            '  git add -A && git commit --allow-empty -m "batch(${BATCH_ID}): [${SEQ}__${SOURCE_ID}_${SLUG}] automated checkpoint" && COMMIT_SHA=$(git rev-parse --short HEAD)',
            '  python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status DONE --exit-code 0 --commit-sha "${COMMIT_SHA}"',
            "}",
            *[f'run_step "{seq}" "{src_id}" "{slug}"' for seq, src_id, slug, _ in queue],
        ]
        script_path = batch_dir / "run_batch.sh"
        script_path.write_text("\n".join(lines) + "\n", encoding="utf-8"); os.chmod(script_path, 0o755)
        return script_path

    def plan_batch(self, ids_str: str, lot_override: Optional[int] = None, model: str = DEFAULT_AGY_MODEL, runs_str: Optional[str] = None) -> Path:
        self._check_git_clean()
        queue, target_runs, lot_num, version, now_dt, clean_model = self.resolve_mission_queue(ids_str), self.resolve_target_runs(runs_str), self.detect_next_lot_number(lot_override), self.get_latest_version().lstrip("v"), datetime.now(), (model or "").strip() or DEFAULT_AGY_MODEL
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
            state_rows.append({"seq": seq, "source_id": src_id, "slug": slug, "status": "PENDING", "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0})
        plan_payload = {"batch_id": batch_id, "version": version, "lot": lot_num, "model": clean_model, "created_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "target_runs": target_runs, "missions": plan_missions}
        (batch_dir / "batch_plan.yaml").write_text(yaml.safe_dump(plan_payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
        self.write_state_parquet_atomic(batch_dir, state_rows); self.render_run_batch_script(batch_dir, version, queue, model=clean_model)
        print(f"📦 [BATCH PLANNED] {batch_id} ({len(queue)} mission(s), model={clean_model}, runs={len(target_runs)}) -> {batch_dir.as_posix()}")
        return batch_dir

    def update_step_state(self, batch_dir: Path, seq: str, status: str, exit_code: Optional[int] = None, commit_sha: Optional[str] = None) -> Path:
        state_path = batch_dir / "batch_state.parquet"
        if not state_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-04] batch_state.parquet not found in {batch_dir.as_posix()}")
        rows, now_iso, matched = pq.read_table(state_path).to_pylist(), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), False
        for r in rows:
            if r["seq"] == seq:
                matched = True
                if status == "RUNNING_INV" and (not r["started_at"] or r["status"] == "FAILED"):
                    r["started_at"], r["ended_at"], r["duration_s"], r["exit_code"] = now_iso, "", 0.0, 0
                elif status == "RUNNING_RUN" and not r["started_at"]: r["started_at"] = now_iso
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

    def run_batch(self, batch_id: str, resume: bool = False, reinv: bool = False, bg: bool = False, model: Optional[str] = None) -> int:
        if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal.SIG_IGN)
        cand = Path(batch_id)
        direct = cand if cand.is_absolute() else (self.root_dir / cand)
        batch_dir = direct if direct.is_dir() else (self.root_dir / "data/batches" / batch_id)
        script_path, state_path = batch_dir / "run_batch.sh", batch_dir / "batch_state.parquet"
        if not batch_dir.is_dir() or not script_path.is_file() or not state_path.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-04] Invalid or incomplete batch directory: {batch_dir.as_posix()}")
        self._check_no_active_pid()
        rows = pq.read_table(state_path).to_pylist()
        if not resume:
            self._check_git_clean()
            if any(r["status"] != "PENDING" for r in rows):
                raise RuntimeError("[TOOL-DEVEX-04] Fail-Fast: Batch contains non-PENDING steps; rerun with resume=1 (--resume).")
        env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS")}
        env.update({"BATCH_RESUME": "1" if resume else "0", "BATCH_REINV": "1" if reinv else "0", **({"BATCH_MODEL": model.strip()} if model and model.strip() else {})})
        master_log = batch_dir / "batch_master.log"
        if bg:
            (self.root_dir / "data/batches").mkdir(parents=True, exist_ok=True)
            with open(master_log, "a", encoding="utf-8") as log_f:
                bg_proc = subprocess.Popen(["bash", script_path.as_posix()], cwd=str(self.root_dir), env=env, stdin=subprocess.DEVNULL, stdout=log_f, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
            (self.root_dir / "data/batches/batch_active.pid").write_text(f"{bg_proc.pid}\n", encoding="utf-8")
            (batch_dir / "batch.pid").write_text(f"{bg_proc.pid}\n", encoding="utf-8")
            print(f"🚀 [BATCH-RUN BG] Detached PID={bg_proc.pid} | Log: {master_log.as_posix()} | Follow: make batch-tail")
            return 0
        fg_proc = subprocess.Popen(["bash", script_path.as_posix()], cwd=str(self.root_dir), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, close_fds=True, start_new_session=True)
        with open(master_log, "a", encoding="utf-8") as log_f:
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
    p_plan = sub.add_parser("plan"); p_plan.add_argument("--ids", required=True, type=str); p_plan.add_argument("--lot", default=None, type=int); p_plan.add_argument("--model", default=DEFAULT_AGY_MODEL, type=str); p_plan.add_argument("--runs", default=None, type=str)
    p_run = sub.add_parser("run"); p_run.add_argument("--id", required=True, type=str); p_run.add_argument("--resume", action="store_true"); p_run.add_argument("--reinv", action="store_true"); p_run.add_argument("--bg", action="store_true"); p_run.add_argument("--model", default=None, type=str)
    p_upd = sub.add_parser("update-state"); p_upd.add_argument("--batch-dir", required=True, type=str); p_upd.add_argument("--seq", required=True, type=str); p_upd.add_argument("--status", required=True, choices=("PENDING", "RUNNING_INV", "RUNNING_RUN", "DONE", "FAILED")); p_upd.add_argument("--exit-code", default=None, type=int); p_upd.add_argument("--commit-sha", default=None, type=str)
    args, tool = parser.parse_args(argv), BatchSchedulerTool()
    if args.cmd == "plan": tool.plan_batch(args.ids, lot_override=args.lot, model=args.model, runs_str=args.runs); return 0
    if args.cmd == "run": return tool.run_batch(args.id, resume=args.resume, reinv=args.reinv, bg=args.bg, model=args.model)
    tool.update_step_state(Path(args.batch_dir), args.seq, args.status, exit_code=args.exit_code, commit_sha=args.commit_sha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
