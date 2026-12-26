# tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py
"""[ORCH-AGY-01] Native AGY transcript KV cache telemetry capture and compact status formatter mixin."""

import hashlib, json, os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from tools.base_tool import now_brussels, parse_lot_from_name

KV_TELEMETRY_FILENAME = "kv_telemetry.json"
AGY_BRAIN_DIR_ENV = "AGY_BRAIN_DIR"
_EMPTY_KV_CELL = "—"
_MAX_RECENT_BRAIN_DIRS, _MAX_FALLBACK_SCAN_DIRS, _MTIME_GRACE_SEC = 25, 60, 5.0


class BatchKvTelemetryMixin:
    """[ORCH-AGY-01] Orthogonal mixin capturing AGY transcript KV hit metrics and formatting KV% cells."""

    @staticmethod
    def compute_prefix_fingerprint(prompt_text: str) -> Tuple[str, float]:
        """[ORCH-AGY-01] Compute (sha256[:8], static_ratio_pct) on the static KV-cache prefix before dynamic BUILD= metadata."""
        if not prompt_text: return ("", 0.0)
        static_prefix = prompt_text.split("\n- BUILD=", 1)[0] if "\n- BUILD=" in prompt_text else (prompt_text.split("BUILD=", 1)[0] if "BUILD=" in prompt_text else prompt_text)
        return (hashlib.sha256(static_prefix.encode("utf-8")).hexdigest()[:8], round(100.0 * len(static_prefix) / len(prompt_text), 1))

    @staticmethod
    def extract_transcript_kv_stats(
        log_rel: str,
        build_id: str = "",
        session_start_epoch: float = 0.0,
        pre_existing_ids: Optional[Set[str]] = None,
        brain_dir: Optional[Path] = None,
    ) -> Optional[Dict[str, Any]]:
        """[ORCH-AGY-01] Correlate AGY conversation via transcript_full.jsonl and aggregate PLANNER_RESPONSE token counts (0 PII)."""
        if not log_rel: return None
        base_brain = brain_dir if brain_dir is not None else (Path(env_b) if (env_b := os.environ.get(AGY_BRAIN_DIR_ENV, "").strip()) else Path.home() / ".gemini/antigravity-cli/brain")
        try:
            if not base_brain.is_dir(): return None
            pre_ids: Set[str] = set(pre_existing_ids) if pre_existing_ids else set()
            all_dirs: List[os.DirEntry[str]] = []
            with os.scandir(base_brain) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False): all_dirs.append(entry)
                    except OSError: continue
            fresh_entries = [e for e in all_dirs if e.name not in pre_ids] if pre_ids else []
            fallback_entries = [e for e in all_dirs if e.name in pre_ids] if pre_ids else all_dirs
            log_tok, build_tok, matched_stats = (log_rel if "=" in log_rel else f"LOG_FILE={log_rel}"), (f"BUILD={build_id}" if build_id else ""), None
            for pass_idx, pass_entries in ((0, fresh_entries), (1, fallback_entries)):
                if not pass_entries: continue
                if pass_idx == 1 and len(pass_entries) > _MAX_FALLBACK_SCAN_DIRS:
                    stamped: List[Tuple[float, os.DirEntry[str]]] = []
                    for ent in pass_entries:
                        try: stamped.append((-ent.stat(follow_symlinks=False).st_mtime, ent))
                        except OSError: continue
                    stamped.sort(key=lambda item: item[0])
                    pass_entries = [ent for _, ent in stamped[:_MAX_FALLBACK_SCAN_DIRS]]
                candidates: List[Tuple[float, Path, Path]] = []
                for ent in pass_entries:
                    logs_dir = Path(ent.path) / ".system_generated/logs"
                    full_p, compact_p = logs_dir / "transcript_full.jsonl", logs_dir / "transcript.jsonl"
                    try: st_full: Optional[float] = os.stat(full_p).st_mtime
                    except OSError: st_full = None
                    try: st_comp: Optional[float] = os.stat(compact_p).st_mtime
                    except OSError: st_comp = None
                    if st_full is None and st_comp is None: continue
                    mtime = max(m for m in (st_full, st_comp) if m is not None)
                    if session_start_epoch > 0.0 and mtime < (session_start_epoch - _MTIME_GRACE_SEC): continue
                    candidates.append((-mtime, full_p if st_full is not None else compact_p, compact_p if st_comp is not None else full_p))
                candidates.sort(key=lambda item: item[0])
                for _, corr_p, stats_p in candidates[:_MAX_RECENT_BRAIN_DIRS]:
                    try:
                        with corr_p.open("r", encoding="utf-8", errors="replace") as fh:
                            for raw_ln in fh:
                                if not raw_ln.strip(): continue
                                try: rec = json.loads(raw_ln)
                                except json.JSONDecodeError: continue
                                if not isinstance(rec, dict) or rec.get("type") != "USER_INPUT": continue
                                content = rec.get("content")
                                if isinstance(content, str) and log_tok in content and (not build_tok or "BUILD=" not in content or build_tok in content):
                                    matched_stats = stats_p
                                break
                    except OSError: continue
                    if matched_stats is not None: break
                if matched_stats is not None: break
            if matched_stats is None: return None
            cached_tok, uncached_tok, output_tok, turns, model_name = 0, 0, 0, 0, ""
            with matched_stats.open("r", encoding="utf-8", errors="replace") as fh:
                for raw_ln in fh:
                    if not raw_ln.strip(): continue
                    try: rec = json.loads(raw_ln)
                    except json.JSONDecodeError: continue
                    if not isinstance(rec, dict) or rec.get("type") != "PLANNER_RESPONSE": continue
                    turns += 1
                    in_t, ca_t, out_t = rec.get("input_tokens"), rec.get("cache_read_tokens"), rec.get("output_tokens")
                    if isinstance(in_t, (int, float)) and not isinstance(in_t, bool): uncached_tok += max(0, int(in_t))
                    if isinstance(ca_t, (int, float)) and not isinstance(ca_t, bool): cached_tok += max(0, int(ca_t))
                    if isinstance(out_t, (int, float)) and not isinstance(out_t, bool): output_tok += max(0, int(out_t))
                    if isinstance(rec.get("model"), str) and rec["model"].strip(): model_name = rec["model"].strip()
            if turns == 0: return None
            total_in = cached_tok + uncached_tok
            return {
                "kv_src": "agy_transcript", "kv_hit_pct": round(100.0 * cached_tok / total_in, 1) if total_in > 0 else None,
                "cached_tok": cached_tok, "uncached_tok": uncached_tok, "output_tok": output_tok, "turns": turns, "model": model_name,
            }
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError):
            return None

    @staticmethod
    def capture_phase_kv_telemetry(
        step_dir: Path,
        phase: str,
        prompt_text: str,
        log_rel: str,
        build_id: str = "",
        model: str = "",
        session_start_epoch: float = 0.0,
        pre_existing_ids: Optional[Set[str]] = None,
        brain_dir: Optional[Path] = None,
    ) -> Optional[Path]:
        """[ORCH-AGY-01] Atomically persist inv/run KV telemetry sidecar into <step_dir>/kv_telemetry.json with proxy_pfx fallback."""
        try:
            pfx_hash, pfx_ratio = BatchKvTelemetryMixin.compute_prefix_fingerprint(prompt_text)
            stats = BatchKvTelemetryMixin.extract_transcript_kv_stats(log_rel, build_id=build_id, session_start_epoch=session_start_epoch, pre_existing_ids=pre_existing_ids, brain_dir=brain_dir)
            now_iso = now_brussels().strftime("%Y-%m-%d %H:%M:%S")
            if stats is not None:
                phase_entry: Dict[str, Any] = {"kv_src": "agy_transcript", "kv_hit_pct": stats["kv_hit_pct"], "cached_tok": int(stats["cached_tok"]), "uncached_tok": int(stats["uncached_tok"]), "output_tok": int(stats["output_tok"]), "turns": int(stats["turns"]), "model": str(stats["model"] or model or ""), "pfx_hash": pfx_hash, "pfx_ratio_pct": pfx_ratio, "captured_at": now_iso}
            else:
                phase_entry = {"kv_src": "proxy_pfx", "kv_hit_pct": None, "cached_tok": 0, "uncached_tok": 0, "output_tok": 0, "turns": 0, "model": str(model or ""), "pfx_hash": pfx_hash, "pfx_ratio_pct": pfx_ratio, "captured_at": now_iso}
            out_path, phases = step_dir / KV_TELEMETRY_FILENAME, {}
            if out_path.is_file():
                try:
                    existing = json.loads(out_path.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(existing, dict) and isinstance(existing.get("phases"), dict):
                        phases = {str(k): dict(v) for k, v in existing["phases"].items() if isinstance(v, dict)}
                except (OSError, json.JSONDecodeError, ValueError, TypeError): phases = {}
            phase_key = (phase or "").strip().lower() or "run"
            if phase_key == "inv": phases.pop("run", None)
            phases[phase_key] = phase_entry
            ordered = [phases[k] for k in ("inv", "run") if k in phases] + [v for k, v in phases.items() if k not in ("inv", "run")]
            native_ps = [p for p in ordered if p.get("kv_src") == "agy_transcript"]
            if native_ps:
                agg_c, agg_u = sum(int(p.get("cached_tok") or 0) for p in native_ps), sum(int(p.get("uncached_tok") or 0) for p in native_ps)
                agg_o, agg_t = sum(int(p.get("output_tok") or 0) for p in native_ps), sum(int(p.get("turns") or 0) for p in native_ps)
                agg_src, agg_pct = "agy_transcript", (round(100.0 * agg_c / (agg_c + agg_u), 1) if (agg_c + agg_u) > 0 else None)
            else:
                agg_src, agg_pct, agg_c, agg_u, agg_o, agg_t = "proxy_pfx", None, 0, 0, 0, 0
            top_pfx = next((str(p.get("pfx_hash") or "") for p in ordered if str(p.get("pfx_hash") or "")), pfx_hash)
            ratios = [float(p["pfx_ratio_pct"]) for p in ordered if isinstance(p.get("pfx_ratio_pct"), (int, float))]
            payload: Dict[str, Any] = {"schema_version": 1, "kv_src": agg_src, "kv_hit_pct": agg_pct, "cached_tok": agg_c, "uncached_tok": agg_u, "output_tok": agg_o, "turns": agg_t, "pfx_hash": top_pfx, "pfx_ratio_pct": round(sum(ratios) / len(ratios), 1) if ratios else pfx_ratio, "phases": phases}
            step_dir.mkdir(parents=True, exist_ok=True)
            tmp_path = step_dir / f".{KV_TELEMETRY_FILENAME}.tmp.{os.getpid()}"
            tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp_path, out_path)
            return out_path
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError):
            return None

    def summarize_batch_kv_telemetry(self: Any, batch_dir: Path, step_row: Optional[Dict[str, Any]] = None, detail: bool = False) -> Optional[str]:
        """[ORCH-AGY-01] Format compact KV% cell (<=4 chars) or BATCH DETAIL footer line from capsule kv_telemetry.json sidecars."""
        if not batch_dir.is_dir(): return None if detail else _EMPTY_KV_CELL
        target_dirs: List[Path] = []
        if step_row is not None:
            seq, sid, slug = str(step_row.get("seq") or "").strip(), str(step_row.get("source_id") or "").strip(), str(step_row.get("slug") or "").strip()
            if (cand_dir := batch_dir / f"{seq}__{sid}_{slug}").is_dir(): target_dirs = [cand_dir]
            elif seq:
                try: cands = sorted(d for d in batch_dir.glob(f"{seq}__*") if d.is_dir())
                except OSError: cands = []
                if cands: target_dirs = [cands[0]]
        else:
            try: target_dirs = sorted(d for d in batch_dir.iterdir() if d.is_dir() and "__" in d.name)
            except OSError: return None if detail else _EMPTY_KV_CELL
        docs: List[Dict[str, Any]] = []
        for sd in target_dirs:
            kv_p = sd / KV_TELEMETRY_FILENAME
            try:
                if kv_p.is_file() and kv_p.stat().st_size > 0 and isinstance((parsed := json.loads(kv_p.read_text(encoding="utf-8", errors="replace"))), dict):
                    docs.append(parsed)
            except (OSError, json.JSONDecodeError, ValueError, TypeError): continue
        if not docs: return None if detail else _EMPTY_KV_CELL
        native_docs = [d for d in docs if str(d.get("kv_src") or "") == "agy_transcript"]
        cached_tok, uncached_tok = sum(int(d.get("cached_tok") or 0) for d in native_docs), sum(int(d.get("uncached_tok") or 0) for d in native_docs)
        output_tok, turns, total_in = sum(int(d.get("output_tok") or 0) for d in native_docs), sum(int(d.get("turns") or 0) for d in native_docs), cached_tok + uncached_tok
        if not detail: return f"{round(100.0 * cached_tok / total_in)}%" if (native_docs and total_in > 0) else "PFX"
        parsed_lot = parse_lot_from_name(batch_dir.name)
        lot_lbl = f"lot{parsed_lot[0]}.{parsed_lot[1]}" if parsed_lot is not None else batch_dir.name
        pfx_hash = next((str(d.get("pfx_hash") or "") for d in docs if str(d.get("pfx_hash") or "")), "-")
        if native_docs and total_in > 0:
            extra_keys = sorted({str(k) for d in docs if isinstance(d.get("phases"), dict) for k in d["phases"] if str(k) not in ("inv", "run")})
            phase_parts: List[str] = []
            for p_key in ("inv", "run", *extra_keys):
                p_c = sum(int(ph.get("cached_tok") or 0) for d in docs if isinstance(d.get("phases"), dict) and isinstance((ph := d["phases"].get(p_key)), dict) and ph.get("kv_src") == "agy_transcript")
                p_u = sum(int(ph.get("uncached_tok") or 0) for d in docs if isinstance(d.get("phases"), dict) and isinstance((ph := d["phases"].get(p_key)), dict) and ph.get("kv_src") == "agy_transcript")
                if (p_c + p_u) > 0: phase_parts.append(f"{p_key}={round(100.0 * p_c / (p_c + p_u))}%")
            phase_seg = f" ({' '.join(phase_parts)})" if phase_parts else ""
            c_fmt, u_fmt, o_fmt = [f"{v / 1_000_000.0:.2f}M" if v >= 1_000_000 else (f"{round(v / 1_000.0)}k" if v >= 100_000 else (f"{v / 1_000.0:.1f}k" if v >= 1_000 else str(v))) for v in (cached_tok, uncached_tok, output_tok)]
            return f"⚡ [KV CACHE] {lot_lbl}: KV%={round(100.0 * cached_tok / total_in)}%{phase_seg} | cached={c_fmt} uncached={u_fmt} out={o_fmt} turns={turns} | src=agy_transcript | pfx={pfx_hash}"
        ratios = [float(d["pfx_ratio_pct"]) for d in docs if isinstance(d.get("pfx_ratio_pct"), (int, float))]
        return f"⚡ [KV CACHE] {lot_lbl}: KV%=PFX | src=proxy_pfx | pfx={pfx_hash} (static={round(sum(ratios) / len(ratios)) if ratios else 0}%)"
