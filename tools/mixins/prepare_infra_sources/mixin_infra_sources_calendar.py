# tools/mixins/prepare_infra_sources/mixin_infra_sources_calendar.py

import csv
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

_ALLOWED_HOLIDAY_COUNTRIES = frozenset({"BE", "LU", "FR", "NL", "DE"})
_ALLOWED_HOLIDAY_KINDS = frozenset({"PUBLIC_HOLIDAY", "SCHOOL_HOLIDAY"})
_WEEKDAY_COLS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class InfraSourcesCalendarMixin:
    """[GLOBAL-ARC-32] [REG-GEN-DAT-01] School holiday calendar loader & deterministic P90 Tue-Thu date election."""

    @staticmethod
    def load_school_holidays_cfg(config: Mapping[str, Any]) -> Tuple[List[Dict[str, str]], Set[str]]:
        csv_path = Path(str(config["global.school_holidays_cfg_csv"]).strip().strip('"').strip("'"))
        if not csv_path.is_file():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] [REG-GEN-DAT-01] Missing school_holidays_cfg_csv: '{csv_path.as_posix()}'.")
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        rows: List[Dict[str, str]] = []
        seen_ids: Set[str] = set()
        blocked: Set[str] = set()
        for raw in csv.DictReader(lines):
            hid = raw["holiday_id"].strip()
            c_iso = raw["country_iso2"].strip()
            r_scope = raw["region_scope"].strip()
            s_str = raw["start_date"].strip()
            e_str = raw["end_date"].strip()
            h_kind = raw["holiday_kind"].strip()
            h_label = raw["label"].strip()
            en_str = raw["enabled"].strip().lower()
            if not hid or hid in seen_ids:
                raise ValueError(f"[GLOBAL-ARC-32] Duplicate or empty holiday_id '{hid}' in '{csv_path.as_posix()}'.")
            if c_iso not in _ALLOWED_HOLIDAY_COUNTRIES:
                raise ValueError(f"[GLOBAL-ARC-32] Invalid country_iso2 '{c_iso}' for holiday_id '{hid}'.")
            if h_kind not in _ALLOWED_HOLIDAY_KINDS:
                raise ValueError(f"[GLOBAL-ARC-32] Invalid holiday_kind '{h_kind}' for holiday_id '{hid}'.")
            if en_str not in ("true", "false"):
                raise ValueError(f"[GLOBAL-ARC-32] Invalid enabled '{en_str}' for holiday_id '{hid}'.")
            d_start, d_end = date.fromisoformat(s_str), date.fromisoformat(e_str)
            if d_start > d_end:
                raise ValueError(f"[GLOBAL-ARC-32] Inverted date range {s_str}..{e_str} for holiday_id '{hid}'.")
            seen_ids.add(hid)
            rows.append({"holiday_id": hid, "country_iso2": c_iso, "region_scope": r_scope, "start_date": s_str, "end_date": e_str, "holiday_kind": h_kind, "label": h_label, "enabled": en_str})
            if en_str == "true":
                cur = d_start
                while cur <= d_end:
                    blocked.add(cur.isoformat())
                    cur += timedelta(days=1)
        return rows, blocked

    @staticmethod
    def compute_source_daily_trips(source_dir: Path, start_date: str, end_date: str) -> Dict[str, int]:
        trips_p = source_dir / "trips.txt"
        if not trips_p.is_file():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] [REG-GEN-DAT-01] Missing trips.txt in '{source_dir.as_posix()}'.")
        svc_trips: Dict[str, int] = {}
        with trips_p.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh):
                sid = row["service_id"].strip()
                svc_trips[sid] = svc_trips[sid] + 1 if sid in svc_trips else 1

        cal_rules: List[Tuple[str, str, str, Tuple[bool, ...]]] = []
        cal_p = source_dir / "calendar.txt"
        if cal_p.is_file():
            with cal_p.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                for row in csv.DictReader(fh):
                    sid = row["service_id"].strip()
                    if sid not in svc_trips:
                        continue
                    sd, ed = row["start_date"].strip(), row["end_date"].strip()
                    mask = tuple(row[w].strip() == "1" for w in _WEEKDAY_COLS)
                    cal_rules.append((sid, sd, ed, mask))

        exc_add: Dict[str, Set[str]] = {}
        exc_rem: Dict[str, Set[str]] = {}
        cd_p = source_dir / "calendar_dates.txt"
        if cd_p.is_file():
            with cd_p.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                for row in csv.DictReader(fh):
                    sid = row["service_id"].strip()
                    if sid not in svc_trips:
                        continue
                    ymd, et = row["date"].strip(), row["exception_type"].strip()
                    if et == "1":
                        exc_add.setdefault(ymd, set()).add(sid)
                    elif et == "2":
                        exc_rem.setdefault(ymd, set()).add(sid)

        daily: Dict[str, int] = {}
        cur, d_end = date.fromisoformat(start_date), date.fromisoformat(end_date)
        while cur <= d_end:
            ymd = cur.strftime("%Y%m%d")
            wd = cur.weekday()
            active: Set[str] = {sid for sid, sd, ed, mask in cal_rules if sd <= ymd <= ed and mask[wd]}
            if ymd in exc_add:
                active.update(exc_add[ymd])
            if ymd in exc_rem:
                active.difference_update(exc_rem[ymd])
            daily[cur.isoformat()] = sum(svc_trips[sid] for sid in active)
            cur += timedelta(days=1)
        return daily

    @classmethod
    def elect_common_reference_date(
        cls: Any,
        norm_dir: Path,
        config: Mapping[str, Any],
        drop_date: str,
        alpha: Optional[float] = None,
        horizon_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        eff_alpha = float(alpha) if alpha is not None else float(config["global.infra_date_election_alpha"])
        eff_horizon = int(horizon_days) if horizon_days is not None else int(config["global.infra_date_election_horizon_days"])
        _, blocked_dates = cls.load_school_holidays_cfg(config)
        sources = sorted(p for p in norm_dir.iterdir() if p.is_dir()) if norm_dir.is_dir() else []
        if not sources:
            raise ValueError(f"[GLOBAL-ARC-32] [REG-GEN-DAT-01] No normalized GTFS source directories in '{norm_dir.as_posix()}'.")
        drop_dt = date.fromisoformat(drop_date)
        end_dt = drop_dt + timedelta(days=eff_horizon)
        start_iso, end_iso = drop_dt.isoformat(), end_dt.isoformat()

        daily_by_src: Dict[str, Dict[str, int]] = {}
        p90_by_src: Dict[str, float] = {}
        for s_dir in sources:
            daily = cls.compute_source_daily_trips(s_dir, start_iso, end_iso)
            daily_by_src[s_dir.name] = daily
            tue_thu_vals = sorted(
                cnt for ds, cnt in daily.items()
                if date.fromisoformat(ds).weekday() in (1, 2, 3) and cnt > 0
            )
            p90_by_src[s_dir.name] = float(tue_thu_vals[int(0.90 * (len(tue_thu_vals) - 1))]) if tue_thu_vals else 0.0

        candidates: List[Dict[str, Any]] = []
        cur = drop_dt
        while cur <= end_dt:
            ds = cur.isoformat()
            wd = cur.weekday()
            if wd in (1, 2, 3) and ds not in blocked_dates:
                ratios: List[float] = []
                all_ok = True
                for s_name, daily in daily_by_src.items():
                    p90 = p90_by_src[s_name]
                    if p90 <= 0.0 or daily[ds] < eff_alpha * p90:
                        all_ok = False
                        break
                    ratios.append(min(1.0, daily[ds] / p90))
                if all_ok:
                    mean_norm = round(sum(ratios) / len(ratios), 6)
                    day_prio = 1 if wd in (1, 3) else 0
                    candidates.append({
                        "date": ds,
                        "weekday": cur.strftime("%A"),
                        "day_priority": day_prio,
                        "mean_norm_activity": mean_norm,
                        "days_from_drop": abs((cur - drop_dt).days),
                    })
            cur += timedelta(days=1)

        if not candidates:
            raise RuntimeError(
                f"[GLOBAL-ARC-32] [REG-GEN-DAT-01] No holiday-free Tue-Thu date meets alpha={eff_alpha} across all {len(sources)} sources in {start_iso}..{end_iso}."
            )
        candidates.sort(key=lambda c: (-int(c["day_priority"]), -float(c["mean_norm_activity"]), int(c["days_from_drop"]), str(c["date"])))
        elected = str(candidates[0]["date"])
        return {
            "elected_reference_date": elected,
            "elected_slots": ["08:00", "14:00"],
            "candidate_dates": candidates[:10],
            "source_p90": p90_by_src,
            "alpha": eff_alpha,
            "blocked_holiday_days": len(blocked_dates),
        }
