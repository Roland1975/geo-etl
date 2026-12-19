# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_batch_kv_telemetry.py

import ast, json, os, subprocess, sys, time
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import pyarrow as pa, pyarrow.parquet as pq, pytest
from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tools.agy_run import detect_latest_version, run_pty_session
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool
from tools.mixins.batch_scheduler import (
    DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD,
    KV_TELEMETRY_FILENAME,
    AgyUsageHygieneMixin,
    BatchKvTelemetryMixin,
)
from tools.mixins.batch_scheduler.mixin_batch_kv_telemetry import AGY_BRAIN_DIR_ENV, _MAX_FALLBACK_SCAN_DIRS


class TestToolDevex07BatchKvTelemetry(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates BatchKvTelemetryMixin, agy_run KV capture, KV% columns & Stop-Loss."""

    def test_TOOL_DEVEX_07_batch_kv_telemetry(self) -> None:
        # 1) MRO, schema invariance & AST fractal contract (4/4 defs, 0 base, 0 nested def, 0 time.monotonic)
        assert issubclass(BatchSchedulerTool, BatchKvTelemetryMixin)
        assert KV_TELEMETRY_FILENAME == "kv_telemetry.json" and len(BATCH_QUEUE_SCHEMA) == 29 and len(BATCH_STATE_SCHEMA) == 13
        mixin_path = Path("tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py")
        mixin_src = mixin_path.read_text(encoding="utf-8")
        assert len(mixin_src.splitlines()) <= 250 and "time.monotonic" not in mixin_src
        tree = ast.parse(mixin_src, filename=mixin_path.as_posix())
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "BatchKvTelemetryMixin" and cls_nodes[0].bases == []
        free_defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        all_defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        nested_defs = [c for fn in all_defs for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert free_defs == [] and len(all_defs) == 4 and nested_defs == []

        # 2) compute_prefix_fingerprint determinism & static ratio
        assert BatchKvTelemetryMixin.compute_prefix_fingerprint("") == ("", 0.0)
        static_body = "STATIC_PREFIX_" * 40
        h1, r1 = BatchKvTelemetryMixin.compute_prefix_fingerprint(f"{static_body}\n- BUILD=b1-lot1.0 | LOG_FILE=a.log")
        h2, r2 = BatchKvTelemetryMixin.compute_prefix_fingerprint(f"{static_body}\n- BUILD=b2-lot2.0 | LOG_FILE=b.log")
        assert len(h1) == 8 and h1 == h2 and 85.0 <= r1 <= 99.0 and r1 == r2
        h3, r3 = BatchKvTelemetryMixin.compute_prefix_fingerprint("STATIC_NO_MARKER")
        assert len(h3) == 8 and r3 == 100.0

        # 3) extract_transcript_kv_stats (transcript_full.jsonl correlation, exact formula, pre_existing_ids, 0 PII, mismatches)
        fake_brain = self.tmp_path / "fake_brain"
        log_inv_rel = "data/batches/ISO_20261217_200000_lot10.0/01__501_alpha/inv_thinking.log"
        log_run_rel = "data/batches/ISO_20261217_200000_lot10.0/01__501_alpha/run_thinking.log"
        now_ep = time.time()

        def _mk_conv(cid: str, full_prompt: str, turns: List[Dict[str, Any]], trunc_compact: bool = True, mtime: float = now_ep) -> Path:
            ld = fake_brain / cid / ".system_generated/logs"
            ld.mkdir(parents=True, exist_ok=True)
            u_full = {"type": "USER_INPUT", "content": full_prompt}
            u_comp = {"type": "USER_INPUT", "content": full_prompt[:24], "truncated_fields": ["content"]} if trunc_compact else u_full
            full_p, comp_p = ld / "transcript_full.jsonl", ld / "transcript.jsonl"
            full_p.write_text("\n".join(json.dumps(x) for x in [u_full, *turns]) + "\n", encoding="utf-8")
            comp_p.write_text("\n".join(json.dumps(x) for x in [u_comp, *turns]) + "\n", encoding="utf-8")
            os.utime(full_p, (mtime, mtime)); os.utime(comp_p, (mtime, mtime))
            return ld

        _mk_conv("conv-old", f"PROMPT\n- BUILD=b9-lot10.0 | LOG_FILE={log_inv_rel}", [{"type": "PLANNER_RESPONSE", "input_tokens": 100, "cache_read_tokens": 100, "output_tokens": 10, "model": "old-model"}], mtime=now_ep + 1.0)
        inv_turns = [{"type": "PLANNER_RESPONSE", "input_tokens": 51232, "cache_read_tokens": 200000, "output_tokens": 5183, "model": "gemini-4-neon-high", "thinking": "secret_thought"}, {"type": "PLANNER_RESPONSE", "input_tokens": 100000, "cache_read_tokens": 398335, "output_tokens": 7000, "model": "gemini-4-neon-high"}]
        _mk_conv("conv-new-inv", f"STATIC_PROMPT_TRUNCATED_IN_COMPACT\n- BUILD=b9-lot10.0 | LOG_FILE={log_inv_rel}", inv_turns, trunc_compact=True, mtime=now_ep)
        run_turns = [{"type": "PLANNER_RESPONSE", "input_tokens": 99637, "cache_read_tokens": 873480, "output_tokens": 25482, "model": "gemini-4-neon-medium"}]
        _mk_conv("conv-new-run", f"STATIC_PROMPT_TRUNCATED_IN_COMPACT\n- BUILD=b9-lot10.0 | LOG_FILE={log_run_rel}", run_turns, trunc_compact=True, mtime=now_ep)
        _mk_conv("conv-stale", f"PROMPT\n- BUILD=b9-lot10.0 | LOG_FILE=stale.log", run_turns, mtime=now_ep - 60.0)

        with patch.dict(os.environ, {AGY_BRAIN_DIR_ENV: str(fake_brain)}):
            st_inv = BatchKvTelemetryMixin.extract_transcript_kv_stats(log_inv_rel, build_id="b9-lot10.0", session_start_epoch=now_ep - 1.0, pre_existing_ids={"conv-old"})
            assert st_inv is not None and st_inv["kv_src"] == "agy_transcript" and st_inv["turns"] == 2
            assert st_inv["cached_tok"] == 598335 and st_inv["uncached_tok"] == 151232 and st_inv["output_tok"] == 12183 and st_inv["kv_hit_pct"] == 79.8 and st_inv["model"] == "gemini-4-neon-high"
            assert all(k not in st_inv for k in ("conversation_id", "thinking", "content", "email"))
            assert BatchKvTelemetryMixin.extract_transcript_kv_stats(log_inv_rel, build_id="b999-lot99.0", session_start_epoch=now_ep - 1.0) is None
            assert BatchKvTelemetryMixin.extract_transcript_kv_stats("stale.log", build_id="b9-lot10.0", session_start_epoch=now_ep) is None
            assert BatchKvTelemetryMixin.extract_transcript_kv_stats("unknown.log", build_id="b9-lot10.0") is None

        # 4) capture_phase_kv_telemetry (inv+run merge, inv re-run purges stale run, proxy_pfx fallback, atomicity)
        sim_root = self.tmp_path / "sim_kv_repo"
        batches_dir = sim_root / "data/batches"
        b10 = batches_dir / "ISO_20261217_200000_lot10.0"
        s10 = b10 / "01__501_alpha"
        s10.mkdir(parents=True, exist_ok=True)
        inv_prompt = f"{'P' * 400}\n- BUILD=b9-lot10.0 | LOG_FILE={log_inv_rel}"
        run_prompt = f"{'R' * 400}\n- BUILD=b9-lot10.0 | LOG_FILE={log_run_rel}"
        p_inv = BatchKvTelemetryMixin.capture_phase_kv_telemetry(s10, "inv", inv_prompt, log_inv_rel, build_id="b9-lot10.0", model="gemini-4-neon-high", session_start_epoch=now_ep - 1.0, pre_existing_ids={"conv-old"}, brain_dir=fake_brain)
        assert p_inv == s10 / KV_TELEMETRY_FILENAME and list(s10.glob("*.tmp.*")) == []
        p_run = BatchKvTelemetryMixin.capture_phase_kv_telemetry(s10, "run", run_prompt, log_run_rel, build_id="b9-lot10.0", model="gemini-4-neon-medium", session_start_epoch=now_ep - 1.0, pre_existing_ids={"conv-old"}, brain_dir=fake_brain)
        assert p_run == s10 / KV_TELEMETRY_FILENAME
        merged = json.loads((s10 / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))
        assert merged["schema_version"] == 1 and merged["kv_src"] == "agy_transcript" and merged["cached_tok"] == 1471815 and merged["uncached_tok"] == 250869 and merged["output_tok"] == 37665 and merged["turns"] == 3 and merged["kv_hit_pct"] == 85.4 and set(merged["phases"]) == {"inv", "run"}
        # Re-running inv purges obsolete run phase
        re_dir = self.tmp_path / "rerun_step"
        BatchKvTelemetryMixin.capture_phase_kv_telemetry(re_dir, "inv", inv_prompt, log_inv_rel, build_id="b9-lot10.0", session_start_epoch=now_ep - 1.0, pre_existing_ids={"conv-old"}, brain_dir=fake_brain)
        BatchKvTelemetryMixin.capture_phase_kv_telemetry(re_dir, "run", run_prompt, log_run_rel, build_id="b9-lot10.0", session_start_epoch=now_ep - 1.0, pre_existing_ids={"conv-old"}, brain_dir=fake_brain)
        BatchKvTelemetryMixin.capture_phase_kv_telemetry(re_dir, "inv", inv_prompt, log_inv_rel, build_id="b9-lot10.0", session_start_epoch=now_ep - 1.0, pre_existing_ids={"conv-old"}, brain_dir=fake_brain)
        assert list(json.loads((re_dir / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))["phases"].keys()) == ["inv"]
        # Fallback proxy_pfx when no transcript matches
        b12 = batches_dir / "ISO_20261217_201000_lot12.0"
        s12 = b12 / "01__503_proxy"
        BatchKvTelemetryMixin.capture_phase_kv_telemetry(s12, "inv", f"{'S' * 89}\n- BUILD=b11", "missing/inv_thinking.log", build_id="b11", brain_dir=fake_brain)
        px_doc = json.loads((s12 / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))
        assert px_doc["kv_src"] == "proxy_pfx" and px_doc["kv_hit_pct"] is None and len(px_doc["pfx_hash"]) == 8

        # 5) Integration agy_run.run_pty_session (native AGY_BRAIN_DIR + proxy_pfx fallback)
        ver = detect_latest_version(Path("docs"))
        ssot_rel = "docs/ssot" if ver == "ssot" else f"docs/v{ver}"
        for sub in (ssot_rel, "docs/prompts"): (sim_root / sub).mkdir(parents=True, exist_ok=True)
        (sim_root / f"{ssot_rel}/prompt_initio.txt").write_text("# tpl\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "docs/prompts/inv.txt").write_text("STATIC_BODY\n- BUILD={BUILD_ID} | LOG_FILE={LOG_FILE} | DRAFT={DRAFT_CONTENT}", encoding="utf-8")
        draft_p = sim_root / "draft_kv.md"; draft_p.write_text("KV test draft", encoding="utf-8")
        pty_brain = self.tmp_path / "pty_brain"; pty_brain.mkdir(parents=True, exist_ok=True)
        pty_step = batches_dir / "ISO_20261217_202000_lot13.0/01__504_pty_native"; pty_step.mkdir(parents=True, exist_ok=True)
        pty_log_rel = "data/batches/ISO_20261217_202000_lot13.0/01__504_pty_native/inv_thinking.log"
        mock_native = f"import json, pathlib, sys\nld = pathlib.Path({str(pty_brain / 'conv-live' / '.system_generated/logs')!r}); ld.mkdir(parents=True, exist_ok=True)\n(ld / 'transcript_full.jsonl').write_text(json.dumps({{'type':'USER_INPUT','content':'STATIC\\n- LOG_FILE={pty_log_rel}'}}) + '\\n', encoding='utf-8')\n(ld / 'transcript.jsonl').write_text(json.dumps({{'type':'USER_INPUT','content':'STATIC'}}) + '\\n' + json.dumps({{'type':'PLANNER_RESPONSE','input_tokens':200,'cache_read_tokens':800,'output_tokens':50,'model':'gemini-4-neon-high'}}) + '\\n', encoding='utf-8')\nsys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush()\nbuf = ''\nwhile (ch := sys.stdin.read(1)):\n    if ch == '\\x1b': sys.stdout.write('\\n? for shortcuts\\n'); sys.stdout.flush(); continue\n    buf += ch\n    if ch in ('\\r','\\n'):\n        ln, buf = buf.strip(), ''\n        if '/usage' in ln: sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 99%\\nesc Close\\n'); sys.stdout.flush()\n        elif '/exit' in ln: break\n        elif ln: sys.stdout.write('○ Thought for 0.1s\\nDone.\\n? for shortcuts\\n'); sys.stdout.flush()\n"
        with patch.dict(os.environ, {AGY_BRAIN_DIR_ENV: str(pty_brain)}):
            run_pty_session("inv", "pty_native", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", mock_native], idle_timeout=0.1, max_timeout=10.0, log_file=pty_step / "inv_thinking.log", raw_log_file=pty_step / "inv_raw.log", prompt_file=pty_step / "prompt_initio.txt")
        live_kv = json.loads((pty_step / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))
        assert live_kv["kv_src"] == "agy_transcript" and live_kv["kv_hit_pct"] == 80.0 and live_kv["cached_tok"] == 800 and live_kv["uncached_tok"] == 200
        pty_empty_brain = self.tmp_path / "empty_brain"; pty_empty_brain.mkdir(parents=True, exist_ok=True)
        pty_px_step = batches_dir / "ISO_20261217_202500_lot14.0/01__505_pty_px"; pty_px_step.mkdir(parents=True, exist_ok=True)
        with patch.dict(os.environ, {AGY_BRAIN_DIR_ENV: str(pty_empty_brain)}):
            run_pty_session("inv", "pty_px", draft_file=draft_p, root_dir=sim_root, agy_cmd=[sys.executable, "-u", "-c", "import sys\nsys.stdout.write('>\\n? for shortcuts\\n'); sys.stdout.flush()\nbuf=''\nwhile (ch:=sys.stdin.read(1)):\n    if ch=='\\x1b': sys.stdout.write('\\n? for shortcuts\\n'); sys.stdout.flush(); continue\n    buf+=ch\n    if ch in ('\\r','\\n'):\n        ln,buf=buf.strip(),''\n        if '/usage' in ln: sys.stdout.write('Models & Quota\\nWeekly Limit Remaining 99%\\nesc Close\\n'); sys.stdout.flush()\n        elif '/exit' in ln: break\n        elif ln: sys.stdout.write('○ Thought for 0.1s\\nDone.\\n? for shortcuts\\n'); sys.stdout.flush()\n"], idle_timeout=0.1, max_timeout=10.0, log_file=pty_px_step / "inv_thinking.log", raw_log_file=pty_px_step / "inv_raw.log", prompt_file=pty_px_step / "prompt_initio.txt")
        assert json.loads((pty_px_step / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))["kv_src"] == "proxy_pfx"

        # 6) render_batch_status, export_batch_reports parity, historical em-dash, Stop-Loss <= 4096 B & < 1.0 s, CLI make batch-status
        tool = BatchSchedulerTool(root_dir=sim_root)
        b11 = batches_dir / "ISO_20261217_200500_lot11.0"
        s11 = b11 / "01__502_mono"; s11.mkdir(parents=True, exist_ok=True)
        (s11 / KV_TELEMETRY_FILENAME).write_text(json.dumps({"schema_version": 1, "kv_src": "agy_transcript", "kv_hit_pct": 81.2, "cached_tok": 978000, "uncached_tok": 227000, "output_tok": 9800, "turns": 8, "pfx_hash": "a1b2c3d4", "pfx_ratio_pct": 88.5, "phases": {"inv": {"kv_src": "agy_transcript", "cached_tok": 978000, "uncached_tok": 227000}}}), encoding="utf-8")
        for bdir, sid, slug in ((b10, "501", "alpha"), (b11, "502", "mono"), (b12, "503", "proxy")):
            tool.write_state_parquet_atomic(bdir, [{"seq": "01", "source_id": sid, "slug": slug, "status": "DONE", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "started_at": "2026-12-17 20:00:00", "ended_at": "2026-12-17 20:05:00", "duration_s": 300.0, "commit_sha": "abc12345", "exit_code": 0, "batch_path": f"data/batches/{bdir.name}", "launch_command": ""}])
        q_rows: List[Dict[str, Any]] = [
            {"batch_id": f"ISO_20261217_19000{i}_lot{i}.0", "lot": i, "status": "ARCHIVED", "missions_count": 1, "mission_ids": f"{400 + i}", "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": f"2026-12-17 19:00:0{i}", "started_at": f"2026-12-17 19:00:0{i}", "ended_at": f"2026-12-17 19:01:0{i}", "duration_s": 60.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": f"data/batches/_archive/ISO_20261217_19000{i}_lot{i}.0", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "queue_rank": float(i * 100), "commit_sha": "deadbeef", "build_id": f"b{i}-lot{i}.0", "enqueued_paths": "", "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": ""}
            for i in range(1, 8)
        ] + [
            {"batch_id": b.name, "lot": lot_n, "status": "DONE", "missions_count": 1, "mission_ids": mid, "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": "2026-12-17 20:00:00", "started_at": "2026-12-17 20:00:00", "ended_at": "2026-12-17 20:05:00", "duration_s": 300.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": f"data/batches/{b.name}", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "queue_rank": float(lot_n * 100), "commit_sha": "abc12345", "build_id": f"b{lot_n}-lot{lot_n}.0", "enqueued_paths": "", "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": ""}
            for b, lot_n, mid in ((b10, 10, "501"), (b11, 11, "502"), (b12, 12, "503"))
        ]
        pq.write_table(pa.Table.from_pylist(q_rows, schema=BATCH_QUEUE_SCHEMA), batches_dir / "batch_queue.parquet", compression="ZSTD")
        assert tool.summarize_batch_kv_telemetry(batches_dir / "ISO_20261217_190001_lot1.0") == "—"
        assert tool.summarize_batch_kv_telemetry(batches_dir / "ISO_20261217_190001_lot1.0", detail=True) is None
        t0 = time.monotonic()
        st_win = tool.render_batch_status()
        assert len(st_win.encode("utf-8")) <= 4096 and (time.monotonic() - t0) < 1.0
        st10, st11, st12 = tool.render_batch_status("10.0"), tool.render_batch_status("11.0"), tool.render_batch_status("12.0")
        assert "⚡ [KV CACHE] lot10.0: KV%=85% (inv=80% run=90%) | cached=1.47M uncached=251k out=37.7k turns=3 | src=agy_transcript | pfx=" in st10
        assert "⚡ [KV CACHE] lot11.0: KV%=81% (inv=81%) | cached=978k uncached=227k out=9.8k turns=8 | src=agy_transcript | pfx=a1b2c3d4" in st11
        assert "⚡ [KV CACHE] lot12.0: KV%=PFX | src=proxy_pfx | pfx=" in st12 and "(static=" in st12
        exp_txt = Path(tool.export_batch_reports(lot_query="10.0")["output_file"]).read_text(encoding="utf-8")
        assert "KV%" in exp_txt and "⚡ [KV CACHE] lot10.0: KV%=85% (inv=80% run=90%)" in exp_txt
        cli_res = subprocess.run(["make", "--no-print-directory", "batch-status"], env=_isolated_batch_env(sim_root), capture_output=True, text=True, check=True)
        assert "KV%" in cli_res.stdout and "85%" in cli_res.stdout and "PFX" in cli_res.stdout and len(cli_res.stdout.encode("utf-8")) <= 4096

        # 7) inspect_brain_store_hygiene (O(1) scandir), 2-pass KV scan (260 old + 1 new = 0 stat on old) & batch-status hygiene footer <= 4096 B
        assert DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD == 250
        for bad_thr in (0, -5, True):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\]"):
                AgyUsageHygieneMixin.inspect_brain_store_hygiene(warn_threshold=bad_thr)  # type: ignore[arg-type]
        h_miss = AgyUsageHygieneMixin.inspect_brain_store_hygiene(brain_dir=self.tmp_path / "missing_brain")
        assert h_miss["count_scope"] == "brain_dirs" and h_miss["conversations_count"] == 0 and h_miss["orphan_brain_dirs"] == 0 and h_miss["needs_clean"] is False and h_miss["warning"] is None
        h_low = AgyUsageHygieneMixin.inspect_brain_store_hygiene(brain_dir=fake_brain)
        assert h_low["count_scope"] == "brain_dirs" and h_low["conversations_count"] == 4 and h_low["brain_dirs_count"] == 4 and h_low["orphan_brain_dirs"] == 0 and h_low["needs_clean"] is False and h_low["warning"] is None

        big_brain = self.tmp_path / "big_brain"
        big_brain.mkdir(parents=True, exist_ok=True)
        pre_260 = {f"old-{i:03d}" for i in range(260)}
        for i in range(260):
            (big_brain / f"old-{i:03d}").mkdir()
        fresh_ld = big_brain / "fresh-conv" / ".system_generated/logs"
        fresh_ld.mkdir(parents=True, exist_ok=True)
        fresh_log = "data/batches/ISO_20261219_090000_lot99.0/01__699_fast/run_thinking.log"
        (fresh_ld / "transcript_full.jsonl").write_text(
            json.dumps({"type": "USER_INPUT", "content": f"P\n- BUILD=b99-lot99.0 | LOG_FILE={fresh_log}"}) + "\n"
            + json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 100, "cache_read_tokens": 900, "output_tokens": 25, "model": "gemini-4-neon-medium"}) + "\n",
            encoding="utf-8",
        )
        h_high = AgyUsageHygieneMixin.inspect_brain_store_hygiene(brain_dir=big_brain)
        assert h_high["count_scope"] == "brain_dirs" and h_high["conversations_count"] == 261 and h_high["brain_dirs_count"] == 261 and h_high["orphan_brain_dirs"] == 0 and h_high["needs_clean"] is True and h_high["warning"] is not None
        assert "🧹 [BRAIN HYGIENE]" in h_high["warning"] and "make batch-agy-clean" in h_high["warning"]

        orig_stat = os.stat
        stat_paths: List[str] = []

        def _spy_stat(p: Any, *a: Any, **kw: Any) -> Any:
            stat_paths.append(str(p))
            return orig_stat(p, *a, **kw)

        with patch("os.stat", side_effect=_spy_stat):
            st_fast = BatchKvTelemetryMixin.extract_transcript_kv_stats(fresh_log, build_id="b99-lot99.0", pre_existing_ids=pre_260, brain_dir=big_brain)
        assert st_fast is not None and st_fast["kv_hit_pct"] == 90.0
        assert not any("/old-" in p for p in stat_paths)

        stat_paths.clear()
        with patch("os.stat", side_effect=_spy_stat):
            st_fb = BatchKvTelemetryMixin.extract_transcript_kv_stats(fresh_log, build_id="b99-lot99.0", brain_dir=big_brain)
        assert st_fb is not None and st_fb["kv_hit_pct"] == 90.0
        assert len([p for p in stat_paths if "transcript" in p]) <= 2 * _MAX_FALLBACK_SCAN_DIRS + 2

        with patch.dict(os.environ, {AGY_BRAIN_DIR_ENV: str(big_brain)}):
            t1 = time.monotonic(); st_hyg = tool.render_batch_status()
            assert (time.monotonic() - t1) < 1.0 and len(st_hyg.encode("utf-8")) <= 4096 and "🧹 [BRAIN HYGIENE] 261 AGY convs (>250); run: make batch-agy-clean" in st_hyg
        db_brain, db_conv = self.tmp_path / "agy_db_store/brain", self.tmp_path / "agy_db_store/conversations"; db_conv.mkdir(parents=True, exist_ok=True)
        for i in range(300): (db_brain / f"b-{i:03d}").mkdir(parents=True, exist_ok=True)
        for name in [*(f"c-{i:03d}.db" for i in range(50)), "c-000.db-shm", "c-000.db-wal"]: (db_conv / name).write_bytes(b"")
        with patch.dict(os.environ, {AGY_BRAIN_DIR_ENV: str(db_brain)}): assert "🧹 [BRAIN HYGIENE]" not in tool.render_batch_status()
        for i in range(50, 260): (db_conv / f"c-{i:03d}.db").write_bytes(b"")
        with patch.dict(os.environ, {AGY_BRAIN_DIR_ENV: str(db_brain)}):
            st_db = tool.render_batch_status(); assert len(st_db.encode("utf-8")) <= 4096 and "🧹 [BRAIN HYGIENE] 260 AGY convs (>250); run: make batch-agy-clean" in st_db
