# tools/mixins/live_status/mixin_proc_and_batch_probe.py
"""[TOOL-DEVEX-09], [TOOL-DEVEX-07] & [TOOL-DEVEX-16] Read-only /proc, batch artifact, deviation & E2E plan probes."""

import json, os, re, statistics, time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
import pyarrow as pa, pyarrow.parquet as pq, yaml

_LOT_SUFFIX_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")
_BASH_DEFAULT_RE = re.compile(r'^\s*([A-Z0-9_]+)="\$\{\1:-([^}]*)\}"', re.MULTILINE)
_RAN_BULLET_RE = re.compile(r"^\s*[●○•]\s+(Ran\b.*)$", re.MULTILINE)
_PROMPT_END_SEP, _USAGE_END_MARKER, _EMPTY_METRIC = "=================================\n", "--- [USAGE FIN] ---", "—"
_CLI_FLAGS = ("--phase", "--seq", "--dag", "--om", "--run-model", "--inv-model", "--model")
_E2E_FLAGS = (("RUN_OVERTURE", "OVERTURE"), ("RUN_INFRA_0_30", "INFRA_0_30"), ("RUN_INFRA_40_55", "INFRA_40_55"), ("RUN_ISO", "ISO"), ("RUN_EXPORTS", "EXPORTS"))


class ProcAndBatchProbeMixin:
    """[TOOL-DEVEX-09] [TOOL-DEVEX-16] Read-only /proc tree, batch artifacts, live heal/auto_resume & E2E plan probe."""

    @staticmethod
    def scan_proc_tree(proc_dir: Path) -> Dict[int, Dict[str, Any]]:
        """Scans numeric PID dirs under proc_dir (0 psutil, 0 AWS_* env reads) and classifies process kinds & flags."""
        if not proc_dir.is_dir(): return {}
        try:
            raw_up = (proc_dir / "uptime").read_text(encoding="utf-8", errors="replace").split()
            uptime_s = float(raw_up[0]) if raw_up else 0.0
        except (OSError, ValueError): uptime_s = 0.0
        clk_tck = float(os.sysconf("SC_CLK_TCK")) if hasattr(os, "sysconf") else 100.0
        proc_map: Dict[int, Dict[str, Any]] = {}
        try: entries = sorted(proc_dir.iterdir(), key=lambda p: p.name)
        except OSError: return {}
        for entry in entries:
            if not entry.name.isdigit(): continue
            pid = int(entry.name)
            try: argv = [t.decode("utf-8", errors="replace") for t in (entry / "cmdline").read_bytes().split(b"\x00") if t]
            except OSError: continue
            if not argv: continue
            ppid, age_s = 0, 0.0
            try:
                st = (entry / "stat").read_text(encoding="utf-8", errors="replace"); rp = st.rfind(")")
                fields = st[rp + 2 :].split() if rp != -1 else []
                if len(fields) > 19:
                    ppid = int(fields[1])
                    if uptime_s > 0.0 and clk_tck > 0.0: age_s = max(0.0, uptime_s - (float(fields[19]) / clk_tck))
            except (OSError, ValueError, IndexError): pass
            ar_env, sh_env = False, False
            try:
                ep = (entry / "environ").read_bytes().split(b"\x00")
                ar_env, sh_env = (b"BATCH_AUTO_RESUME_ACTIVE=1" in ep), (b"BATCH_SELF_HEAL_ACTIVE=1" in ep)
            except OSError: pass
            cmd = " ".join(argv)
            if "batch_spawn_plan.py" in cmd: kind = "spawn"
            elif "batch_scheduler.py" in cmd and " heal" in f" {cmd}": kind = "heal"
            elif "batch_scheduler.py" in cmd and " worker" in f" {cmd}": kind = "worker"
            elif "run_batch.sh" in cmd: kind = "run_batch"
            elif "agy_run.py" in cmd:
                is_inv = ("--phase" in argv and argv[argv.index("--phase") + 1 : argv.index("--phase") + 2] == ["inv"]) or "inv_thinking.log" in cmd
                kind = "agy_inv" if is_inv else "agy_run"
            elif "reproduce_e2e" in cmd: kind = "reproduce_e2e"
            elif "main.py" in cmd and "--dag" in argv: kind = "etl_main"
            else: kind = "other"
            opts: Dict[str, str] = {}
            for i, tok in enumerate(argv):
                if tok in _CLI_FLAGS and i + 1 < len(argv): opts[tok] = argv[i + 1]
                elif "=" in tok and tok.split("=", 1)[0] in _CLI_FLAGS: opts[tok.split("=", 1)[0]] = tok.split("=", 1)[1]
            e2e_sc = next((t for t in argv if "reproduce_e2e" in t and t.endswith(".sh")), "")
            proc_map[pid] = {"pid": pid, "ppid": ppid, "age_s": round(age_s, 2), "kind": kind, "argv": argv, "cmdline": cmd, "opts": opts, "e2e_script": e2e_sc, "auto_resume_env": ar_env, "self_heal_env": sh_env}
        return proc_map

    @staticmethod
    def probe_batch_artifacts(root_dir: Path, lot_filter: Optional[str], proc_map: Mapping[int, Dict[str, Any]]) -> Dict[str, Any]:
        """Reads batch_active.pid, batch_queue.parquet, batch_state.parquet, batch_plan.yaml & self_heal_events.jsonl."""
        b_root, q_path = root_dir / "data/batches", root_dir / "data/batches/batch_queue.parquet"
        q_rows: List[Dict[str, Any]] = []
        try: q_rows = pq.read_table(q_path).to_pylist()
        except (OSError, pa.ArrowInvalid, ValueError): q_rows = []
        worker_pid: Optional[int] = None
        try: raw_w = (b_root / "batch_active.pid").read_text(encoding="utf-8", errors="replace").strip(); worker_pid = int(raw_w) if raw_w.isdigit() else None
        except OSError: worker_pid = None
        worker_alive = bool(worker_pid is not None and worker_pid in proc_map)
        queued_count = sum(1 for r in q_rows if str(r.get("status") or "").upper() == "QUEUED")
        om_dur: Dict[str, List[float]] = {"om-write": [], "om-plan": [], "om-read": []}
        for r in q_rows:
            if str(r.get("status") or "").upper() in ("DONE", "ARCHIVED") and float(r.get("duration_s") or 0.0) > 0.0:
                lc = str(r.get("launch_command") or "").lower()
                om_dur["om-plan" if ("batch-plan" in lc or "om-plan" in lc) else ("om-read" if "om-read" in lc else "om-write")].append(float(r["duration_s"]))
        hist_om = {k: round(statistics.median(v), 2) for k, v in om_dur.items() if v}

        sel: Optional[Dict[str, Any]] = None
        if lot_filter:
            flt = str(lot_filter).strip(); nf = flt[3:] if flt.lower().startswith("lot") else flt
            matches = [r for r in q_rows if str(r.get("batch_id") or "") == flt or f"{int(r.get('lot') or 0)}.{int(r.get('lot_minor') or 0)}" == nf or (nf.isdigit() and int(r.get("lot") or 0) == int(nf))]
            if not matches: raise FileNotFoundError(f"[TOOL-DEVEX-09] Requested lot '{lot_filter}' not found in {q_path.as_posix()}.")
            sel = sorted(matches, key=lambda r: (int(r.get("lot") or 0), int(r.get("lot_minor") or 0), str(r.get("queued_at") or "")))[-1]
        else:
            running = [r for r in q_rows if str(r.get("status") or "").upper() == "RUNNING"]
            non_arch = [r for r in q_rows if str(r.get("status") or "").upper() not in ("ARCHIVED", "CANCELLED")]
            sel = running[-1] if running else (non_arch[-1] if non_arch else None)
        if sel is None: return {"found": False, "worker_pid": worker_pid, "worker_alive": worker_alive, "queued_count": queued_count, "hist_medians_by_om": hist_om, "launch_command": ""}

        bid, bpath = str(sel.get("batch_id") or ""), str(sel.get("batch_path") or "").strip()
        bdir = (root_dir / bpath) if bpath else (b_root / bid)
        if not bdir.is_dir() and (b_root / "_archive" / bid).is_dir(): bdir = b_root / "_archive" / bid
        bpid: Optional[int] = int(sel["pid"]) if sel.get("pid") and int(sel["pid"]) > 0 else None
        try:
            rp = (bdir / "batch.pid").read_text(encoding="utf-8", errors="replace").strip()
            if rp.isdigit(): bpid = int(rp)
        except OSError: pass
        bpid_alive = bool(bpid is not None and bpid in proc_map)
        plan: Dict[str, Any] = {}
        try: loaded = yaml.safe_load((bdir / "batch_plan.yaml").read_text(encoding="utf-8", errors="replace")); plan = loaded if isinstance(loaded, dict) else {}
        except (OSError, yaml.YAMLError): plan = {}
        s_rows: List[Dict[str, Any]] = []
        try: s_rows = pq.read_table(bdir / "batch_state.parquet").to_pylist()
        except (OSError, pa.ArrowInvalid, ValueError): s_rows = []
        heal_evs: List[Dict[str, Any]] = []
        try: heal_evs = [ev for ln in (bdir / "self_heal_events.jsonl").read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip() and isinstance((ev := json.loads(ln)), dict)]
        except (OSError, json.JSONDecodeError, ValueError): pass
        step = next((r for r in s_rows if str(r.get("status") or "").startswith("RUNNING")), s_rows[-1] if s_rows else None)
        sdir: Optional[Path] = None
        if step is not None and bdir.is_dir():
            cand = bdir / f"{step['seq']}__{step['source_id']}_{step['slug']}"
            sdir = cand if cand.is_dir() else next(iter(sorted(d for d in bdir.glob(f"{step['seq']}__*") if d.is_dir())), None)
        tel_dirs: List[Path] = [sdir] if (step is not None and sdir is not None) else []
        if step is None and bdir.is_dir():
            try: tel_dirs = sorted(d for d in bdir.iterdir() if d.is_dir() and "__" in d.name)
            except OSError: tel_dirs = []
        tot_passes, tot_tokens, has_tel = 0, 0, False
        for sd in tel_dirs:
            try: h_logs = sorted(sd.glob("heal_attempt*.log"))
            except OSError: h_logs = []
            sd_passes, sd_chars = 0, 0
            for lp in (sd / "inv_thinking.log", sd / "run_thinking.log", *h_logs):
                try:
                    if not lp.is_file() or lp.stat().st_size == 0: continue
                    txt = lp.read_text(encoding="utf-8", errors="replace")
                except OSError: continue
                sd_chars += len(txt)
                body = txt.split(_PROMPT_END_SEP, 1)[1] if _PROMPT_END_SEP in txt else txt
                if _USAGE_END_MARKER in body: body = body.rsplit(_USAGE_END_MARKER, 1)[0]
                sd_passes += len(dict.fromkeys(m.strip() for m in _RAN_BULLET_RE.findall(body) if m.strip()))
            if sd_chars > 0: has_tel, tot_passes, tot_tokens = True, tot_passes + sd_passes, tot_tokens + (sd_chars // 4)
        passes_s = str(tot_passes) if has_tel else _EMPTY_METRIC
        tok_s = _EMPTY_METRIC if not has_tel else (f"~{tot_tokens}" if tot_tokens < 1000 else (f"~{tot_tokens / 1000.0:.1f}k" if tot_tokens < 100_000 else f"~{round(tot_tokens / 1000.0)}k"))
        log_hb_age: Optional[float] = None
        if sdir is not None:
            for ln_f in (("inv_thinking.log", "run_thinking.log") if "INV" in str((step or {}).get("status") or "").upper() else ("run_thinking.log", "inv_thinking.log")):
                try: log_hb_age = round(max(0.0, time.time() - (sdir / ln_f).stat().st_mtime), 1); break
                except OSError: pass
        lc_sel = str(sel.get("launch_command") or "").lower()
        om_t = str(plan.get("om_type") or ("om-plan" if ("batch-plan" in lc_sel or "om-plan" in lc_sel) else ("om-read" if "om-read" in lc_sel else "om-write")))
        mode = str(plan.get("mode") or ("READ_ONLY_PLAN" if om_t == "om-plan" else ("READ_ONLY" if om_t == "om-read" else "WRITE_COMMIT"))).upper()
        ln_i, lm_i = int(sel.get("lot") or 0), int(sel.get("lot_minor") or 0)
        if ln_i == 0 and (ml := _LOT_SUFFIX_RE.search(bid)): ln_i, lm_i = int(ml.group(1)), int(ml.group(2) or 0)
        dur_s = float(sel.get("duration_s") or 0.0)
        if dur_s <= 0.0 and bpid_alive and bpid is not None: dur_s = float(proc_map[bpid]["age_s"])
        if dur_s <= 0.0 and step is not None: dur_s = float(step.get("duration_s") or 0.0)
        return {
            "found": True, "batch_id": bid, "lot": ln_i, "lot_minor": lm_i, "build_id": str(sel.get("build_id") or plan.get("build_id") or f"lot{ln_i}.{lm_i}"),
            "queue_status": str(sel.get("status") or "UNKNOWN").upper(), "mode": mode, "om_type": om_t, "batch_dir": bdir, "step_dir": sdir,
            "batch_pid": bpid, "batch_pid_alive": bpid_alive, "worker_pid": worker_pid, "worker_alive": worker_alive, "queued_count": queued_count,
            "active_step": step, "state_rows": s_rows, "heal_events": heal_evs, "passes": passes_s, "est_tok": tok_s, "log_hb_age_s": log_hb_age, "hist_medians_by_om": hist_om, "duration_s": round(dur_s, 2),
            "launch_command": str(sel.get("launch_command") or (step.get("launch_command") if isinstance(step, dict) else "") or "").strip(),
        }

    @staticmethod
    def detect_live_deviations(batch_info: Mapping[str, Any], proc_map: Mapping[int, Dict[str, Any]], config: Mapping[str, Any]) -> Dict[str, Any]:
        """Detects active Tier-2 heal, spawn guard (99% cap), and Layer-3 auto_resume from /proc & batch artifacts."""
        max_heal, heal_to_s, max_ar, idle_to_s = int(config["batch.max_self_heal_attempts"]), float(config["batch.self_heal_timeout_sec"]), int(config["batch.max_auto_resume"]), float(config["batch.idle_timeout_sec"])
        if not batch_info.get("found"):
            return {"heal_active": False, "heal_phase": "", "heal_seq": "", "heal_attempt": 0, "heal_max": max_heal, "heal_elapsed_s": 0.0, "heal_timeout_s": heal_to_s, "idle_timeout_s": idle_to_s, "completed_heal_s": 0.0, "spawn_active": False, "auto_resume_active": False, "auto_resume_attempt": 0, "auto_resume_max": max_ar}
        bdir_s, bpid = str(batch_info["batch_dir"]), batch_info.get("batch_pid")
        bdir_n, desc = Path(bdir_s).name, set()
        if isinstance(bpid, int) and bpid in proc_map:
            stack = [bpid]
            while stack:
                if (cur := stack.pop()) not in desc:
                    desc.add(cur); stack.extend(p for p, inf in proc_map.items() if inf["ppid"] == cur and p not in desc)
        rel_p = [inf for pid, inf in proc_map.items() if pid in desc or bdir_n in inf["cmdline"] or bdir_s in inf["cmdline"]]
        h_evs: List[Dict[str, Any]] = list(batch_info.get("heal_events") or [])
        comp_h = round(sum(max(0.0, float(e.get("duration_s") or 0.0)) for e in h_evs), 2)
        h_proc = next((p for p in rel_p if p["kind"] == "heal"), None)
        h_act, h_ph, h_seq, h_el = (h_proc is not None), (str(h_proc["opts"].get("--phase") or "run").lower() if h_proc else ""), (str(h_proc["opts"].get("--seq") or "").strip() if h_proc else ""), (float(h_proc["age_s"]) if h_proc else 0.0)
        prior_t2 = sum(1 for e in h_evs if int(e.get("tier") or 0) == 2 and (not h_seq or str(e.get("seq") or "") == h_seq) and (not h_ph or str(e.get("phase") or "").lower() == h_ph))
        spawn_act = any(p["kind"] == "spawn" for p in rel_p) or (h_act and h_ph == "spawn")
        sdir = batch_info.get("step_dir")
        ar_act = bool(isinstance(sdir, Path) and (sdir / "resume_context.md").is_file()) or any(bool(p.get("auto_resume_env")) for p in rel_p)
        return {"heal_active": h_act, "heal_phase": h_ph, "heal_seq": h_seq, "heal_attempt": (prior_t2 + 1) if h_act else 0, "heal_max": max_heal, "heal_elapsed_s": round(h_el, 2), "heal_timeout_s": heal_to_s, "idle_timeout_s": idle_to_s, "completed_heal_s": comp_h, "spawn_active": spawn_act, "auto_resume_active": ar_act, "auto_resume_attempt": 1 if ar_act else 0, "auto_resume_max": max_ar}

    @staticmethod
    def parse_reproduce_e2e_plan(step_dir: Optional[Path], proc_map: Mapping[int, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Locates and parses reproduce_e2e*.sh default macro phase flags and live process state."""
        e2e_p = next((p for p in proc_map.values() if p["kind"] == "reproduce_e2e"), None)
        sc: Optional[Path] = None
        if e2e_p is not None and e2e_p.get("e2e_script"):
            cand = Path(str(e2e_p["e2e_script"]))
            sc = cand if cand.is_file() else ((step_dir / cand.name) if (step_dir is not None and (step_dir / cand.name).is_file()) else None)
        if sc is None and step_dir is not None and (step_dir / "reproduce_e2e_forward.sh").is_file(): sc = step_dir / "reproduce_e2e_forward.sh"
        if sc is None or not sc.is_file(): return None
        try: vm = {m.group(1): m.group(2).strip() for m in _BASH_DEFAULT_RE.finditer(sc.read_text(encoding="utf-8", errors="replace"))}
        except OSError: return None
        return {
            "script_name": sc.name, "script_path": sc.as_posix(), "phases": [lbl for k, lbl in _E2E_FLAGS if vm.get(k, "0") == "1"],
            "toi": vm.get("TOI", ""), "dataset": vm.get("DATASET", ""), "release": vm.get("RELEASE", ""), "profile": vm.get("PROFILE", ""),
            "infra_stages_40_55": vm.get("INFRA_STAGES_40_55", "40-55"), "run_infra_promote": vm.get("RUN_INFRA_PROMOTE", "0") == "1",
            "run_cockpit": vm.get("RUN_COCKPIT", "0") == "1", "pid": int(e2e_p["pid"]) if e2e_p is not None else None, "pid_alive": e2e_p is not None,
        }
