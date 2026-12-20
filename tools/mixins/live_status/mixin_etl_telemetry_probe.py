# tools/mixins/live_status/mixin_etl_telemetry_probe.py
"""[TOOL-DEVEX-09] & [GLOBAL-ARC-46] Read-only ETL capsule discovery, settings, telemetry Parquet & SHM probe."""

import configparser, json, re, statistics, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.utils_dag_routing import get_dag_spec, infer_run_dag, iter_dag_run_dirs, list_registered_dags, resolve_run_dir

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_PLAN_STAGE_RE = re.compile(r"\[\s*\d+\s*\]\s*\[([a-z0-9_]+)\]\s*(ACTIVE|INACTIVE)", re.IGNORECASE)
_TERMINAL_MARKERS = ("ETL DAG PIPELINE FINISHED", "ETL PIPELINE ABORTED")


class EtlTelemetryProbeMixin:
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Read-only ETL capsule, settings.ini, Parquet telemetry & SHM stats probe."""

    @staticmethod
    def discover_active_etl_capsule(
        root_dir: Path, config: Mapping[str, Any], proc_map: Mapping[int, Dict[str, Any]], run_override: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Finds target or active ETL capsule (via run_override, live main.py --dag process, or recent telemetry)."""
        runs_base = root_dir / str(config["global.output_base_dir"])
        has_batch = any(p["kind"] in ("worker", "run_batch", "agy_inv", "agy_run") for p in proc_map.values())
        etl_p = next((p for p in proc_map.values() if p["kind"] == "etl_main"), None)
        if run_override:
            direct = Path(run_override) if Path(run_override).is_absolute() else (root_dir / run_override)
            rdir = direct if direct.is_dir() else resolve_run_dir(config, run_override=run_override, runs_base_dir=runs_base)
            dag_n = infer_run_dag(config, rdir.name) or str(config["dags.default_dag"])
            return {"run_id": rdir.name, "run_dir": rdir, "dag_name": dag_n, "etl_pid": int(etl_p["pid"]) if etl_p else None, "etl_pid_alive": etl_p is not None, "is_standalone": not has_batch}

        now_ts = time.time()
        pref_dag = str(etl_p["opts"].get("--dag") or "").strip().lower() if etl_p else ""
        dags = list_registered_dags(config)
        scan_dags = [pref_dag, *[d for d in dags if d != pref_dag]] if pref_dag in dags else list(dags)
        best: Optional[Tuple[float, str, Path]] = None
        for d_name in scan_dags:
            if not runs_base.is_dir():
                continue
            cands = list(iter_dag_run_dirs(config, runs_base_dir=runs_base, dag_name=d_name))
            if not cands:
                continue
            latest = sorted(cands, key=lambda p: p.name)[-1]
            hb_p, ev_p = latest / "logs/telemetry_heartbeats.parquet", latest / "logs/telemetry_events.parquet"
            hb_mt = hb_p.stat().st_mtime if hb_p.is_file() else 0.0
            is_fresh, is_term = (hb_mt > 0.0 and (now_ts - hb_mt) < 60.0), False
            if ev_p.is_file():
                try:
                    msgs = pq.read_table(ev_p, columns=["message"]).column("message").to_pylist()
                    is_term = any(any(mk in str(m or "") for mk in _TERMINAL_MARKERS) for m in msgs[-25:])
                except (OSError, pa.ArrowInvalid, ValueError, KeyError):
                    is_term = False
            if (etl_p is not None and (not pref_dag or d_name == pref_dag)) or is_fresh or (ev_p.is_file() and not is_term):
                score = hb_mt if hb_mt > 0.0 else (ev_p.stat().st_mtime if ev_p.is_file() else latest.stat().st_mtime)
                if best is None or score > best[0]:
                    best = (score, d_name, latest)
        if best is None:
            return None
        return {"run_id": best[2].name, "run_dir": best[2], "dag_name": best[1], "etl_pid": int(etl_p["pid"]) if etl_p else None, "etl_pid_alive": etl_p is not None, "is_standalone": not has_batch}

    @staticmethod
    def read_capsule_settings_and_plan(
        run_dir: Path, dag_name: str, config: Mapping[str, Any], ev_rows: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Parses settings.ini (via ini_parser) and resolves ordered active stage_ids for the capsule DAG."""
        ini_parser = configparser.ConfigParser(interpolation=None)
        if (run_dir / "settings.ini").is_file():
            try:
                ini_parser.read(run_dir / "settings.ini", encoding="utf-8")
            except (OSError, configparser.Error):
                pass
        active_toi = ini_parser["global"]["active_toi"].strip().strip('"').strip("'") if ini_parser.has_option("global", "active_toi") else ""
        profile = ini_parser["global"]["active_gtfs_profile"].strip().strip('"').strip("'") if ini_parser.has_option("global", "active_gtfs_profile") else ""
        dataset = ini_parser["global"]["overture_source_dataset"].strip().strip('"').strip("'") if ini_parser.has_option("global", "overture_source_dataset") else (ini_parser["overture_fetch_raw"]["candidate_dataset"].strip().strip('"').strip("'") if ini_parser.has_option("overture_fetch_raw", "candidate_dataset") else "")
        release = ini_parser["global"]["overture_release"].strip().strip('"').strip("'") if ini_parser.has_option("global", "overture_release") else (ini_parser["overture_fetch_raw"]["candidate_release"].strip().strip('"').strip("'") if ini_parser.has_option("overture_fetch_raw", "candidate_release") else "")

        ev_active: List[str] = []
        for row in ev_rows:
            m_st = _PLAN_STAGE_RE.search(_ANSI_RE.sub("", str(row.get("message") or "")))
            if m_st and m_st.group(2).strip().upper() == "ACTIVE" and (sid_l := m_st.group(1).strip().lower()) not in ev_active:
                ev_active.append(sid_l)
        try:
            spec_stages = [str(it["id"]).strip().lower() for it in get_dag_spec(config, dag_name)["execution_order"] if str(it["id"]).strip()]
        except (KeyError, ValueError, TypeError):
            spec_stages = []
        if ev_active:
            active_stages = [s for s in spec_stages if s in ev_active] + [s for s in ev_active if s not in spec_stages]
        else:
            active_stages = [s for s in spec_stages if (not ini_parser.has_option(s, "enabled")) or ini_parser[s]["enabled"].strip().lower() not in ("false", "0", "no", "off")]
        return {"active_toi": active_toi, "profile": profile, "dataset": dataset, "overture_release": release, "active_stages": active_stages}

    @staticmethod
    def read_capsule_telemetry(run_dir: Path, shm_path: Optional[Path] = None, now_epoch: Optional[float] = None) -> Dict[str, Any]:
        """Reads telemetry_heartbeats.parquet & telemetry_events.parquet via pyarrow and optional fresh SHM stats."""
        now_ts = float(now_epoch) if now_epoch is not None else time.time()
        hb_p, ev_p = run_dir / "logs/telemetry_heartbeats.parquet", run_dir / "logs/telemetry_events.parquet"
        hb_rows: List[Dict[str, Any]] = []
        ev_rows: List[Dict[str, Any]] = []
        if hb_p.is_file():
            try:
                hb_rows = pq.read_table(hb_p).to_pylist()
            except (OSError, pa.ArrowInvalid, ValueError):
                hb_rows = []
        if ev_p.is_file():
            try:
                ev_rows = pq.read_table(ev_p).to_pylist()
            except (OSError, pa.ArrowInvalid, ValueError):
                ev_rows = []

        st_status: Dict[str, str] = {}
        st_max_el: Dict[str, float] = {}
        min_ep: Optional[float] = None
        last_ep: Optional[float] = None
        for r in hb_rows:
            raw_sid, sub, el = str(r.get("stage_id") or "").strip(), str(r.get("sub_step") or "").strip(), float(r.get("elapsed_s") or 0.0)
            sid = "GLOBAL" if raw_sid.upper() == "GLOBAL" else raw_sid.lower()
            ts_s = str(r.get("ts_utc") or "").strip()
            if ts_s:
                try:
                    ep = datetime.fromisoformat(ts_s.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()
                    min_ep = ep if min_ep is None else min(min_ep, ep)
                    last_ep = ep if last_ep is None else max(last_ep, ep)
                except ValueError:
                    pass
            if sid and sid != "GLOBAL":
                st_max_el[sid] = max(st_max_el.get(sid, 0.0), el)
                st_status[sid] = "OK" if sub == "STAGE_END" else ("OK" if st_status.get(sid) == "OK" else "RUN")

        term_st = ""
        for ev in reversed(ev_rows):
            msg = str(ev.get("message") or "")
            if "ETL DAG PIPELINE FINISHED" in msg:
                term_st = "FINISHED"
                break
            if "ETL PIPELINE ABORTED" in msg:
                term_st = "ABORTED"
                break

        if term_st == "FINISHED":
            st_status = {k: ("OK" if v == "RUN" else v) for k, v in st_status.items()}

        last_hb = hb_rows[-1] if hb_rows else {}
        raw_act = str(last_hb.get("stage_id") or "").strip()
        act_stg = "GLOBAL" if raw_act.upper() == "GLOBAL" else raw_act.lower()
        if act_stg == "GLOBAL" or st_status.get(act_stg) == "OK":
            act_stg = next((s for s, st in st_status.items() if st == "RUN"), act_stg)
        stg_el = float(last_hb.get("elapsed_s") or st_max_el.get(act_stg, 0.0))
        run_el = max(0.0, now_ts - min_ep) if (min_ep is not None and not term_st) else sum(st_max_el.values())
        hb_age = round(max(0.0, now_ts - last_ep), 1) if last_ep is not None else None
        r_etl, r_v1, r_v2, shm_fresh = float(last_hb.get("etl_ram_mb") or 0.0), float(last_hb.get("valhalla1_ram_mb") or 0.0), float(last_hb.get("valhalla2_ram_mb") or 0.0), False
        if shm_path is not None and shm_path.is_file():
            try:
                shm = json.loads(shm_path.read_text(encoding="utf-8"))
                if isinstance(shm, dict) and 0.0 <= (now_ts - float(shm["timestamp"])) < 5.0:
                    r_etl = float(shm["geo-etl"]["ram_mb"]) if isinstance(shm.get("geo-etl"), dict) else r_etl
                    r_v1 = float(shm["valhalla"]["ram_mb"]) if isinstance(shm.get("valhalla"), dict) else r_v1
                    r_v2 = float(shm["valhalla-2"]["ram_mb"]) if isinstance(shm.get("valhalla-2"), dict) else r_v2
                    shm_fresh = True
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                shm_fresh = False
        return {
            "ev_rows": ev_rows, "stage_status": st_status, "stage_max_elapsed": st_max_el, "active_stage": act_stg,
            "sub_step": str(last_hb.get("sub_step") or "").strip(), "run_elapsed_s": round(run_el, 2), "stage_elapsed_s": round(stg_el, 2),
            "progress_done": int(last_hb.get("progress_done") or 0), "progress_total": int(last_hb.get("progress_total") or 0),
            "rate_req_s": round(float(last_hb.get("rate_req_s") or 0.0), 2), "hb_age_s": hb_age,
            "ram_etl_mb": round(r_etl, 1), "ram_v1_mb": round(r_v1, 1), "ram_v2_mb": round(r_v2, 1),
            "ram_3c_mb": round(r_etl + r_v1 + r_v2, 1), "spill_mb": round(float(last_hb.get("temp_spill_mb") or 0.0), 1),
            "shm_fresh": shm_fresh, "terminal_status": term_st,
        }

    @staticmethod
    def load_historical_stage_medians(root_dir: Path, config: Mapping[str, Any]) -> Dict[str, Any]:
        """Reads run_metrics.parquet & stage_metrics.parquet via pyarrow and computes stage/DAG medians."""
        m_dir = root_dir / str(config["global.metrics_dir"])
        run_rows: List[Dict[str, Any]] = []
        stg_rows: List[Dict[str, Any]] = []
        if (m_dir / "run_metrics.parquet").is_file():
            try:
                run_rows = pq.read_table(m_dir / "run_metrics.parquet").to_pylist()
            except (OSError, pa.ArrowInvalid, ValueError):
                run_rows = []
        if (m_dir / "stage_metrics.parquet").is_file():
            try:
                stg_rows = pq.read_table(m_dir / "stage_metrics.parquet").to_pylist()
            except (OSError, pa.ArrowInvalid, ValueError):
                stg_rows = []
        run_meta: Dict[str, Tuple[str, str]] = {}
        tot_acc: Dict[Tuple[str, str], List[float]] = {}
        for r in run_rows:
            rid, dag_n, toi_n = str(r.get("run_id") or ""), str(r.get("dag_name") or ""), str(r.get("active_toi") or "")
            if rid:
                run_meta[rid] = (dag_n, toi_n)
            if dag_n and toi_n and float(r.get("wall_duration_s") or 0.0) > 0.0:
                tot_acc.setdefault((dag_n, toi_n), []).append(float(r["wall_duration_s"]))
        dts_acc: Dict[Tuple[str, str, str], List[float]] = {}
        s_acc: Dict[str, List[float]] = {}
        for s in stg_rows:
            rid, sid, wall = str(s.get("run_id") or ""), str(s.get("stage_id") or "").strip().lower(), float(s.get("wall_duration_s") or 0.0)
            if not sid or wall <= 0.0:
                continue
            s_acc.setdefault(sid, []).append(wall)
            if rid in run_meta:
                dts_acc.setdefault((run_meta[rid][0], run_meta[rid][1], sid), []).append(wall)
        return {
            "by_dag_toi_stage": {k: round(statistics.median(v), 2) for k, v in dts_acc.items() if v},
            "by_stage": {k: round(statistics.median(v), 2) for k, v in s_acc.items() if v},
            "by_dag_toi_total": {k: round(statistics.median(v), 2) for k, v in tot_acc.items() if v},
        }
