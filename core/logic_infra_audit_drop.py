# core/logic_infra_audit_drop.py

import csv
import io
import logging
from pathlib import Path
import re
import struct
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import zipfile
import zlib
import duckdb
import pyarrow as pa

from core.base_processor import BaseProcessor
from core.mixins.infra_audit_drop import InfraAuditDropChecksMixin, InfraAuditDropReportMixin
from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.dag.infra_country_guard import (
    check_toi_profile_geometry_inclusion,
    resolve_compiled_artifact_operators,
    resolve_expected_gtfs_operators,
)

logger = logging.getLogger(__name__)
_DROP_NAME_RE = re.compile(r"^[a-z0-9_]+__[A-Za-z0-9._-]+$")
_AUDIT_DROP_ARROW_SCHEMA = pa.schema([
    ("check_scope", pa.string()), ("item_key", pa.string()), ("country_iso2", pa.string()),
    ("status", pa.string()), ("action_plan", pa.string()), ("target_gtfs_bundle_hash", pa.string()),
    ("target_tiles_hash", pa.string()), ("size_bytes", pa.int64()), ("details", pa.string()),
])


def _read_pbf_fields(buf: bytes) -> List[Tuple[int, int, int, bytes]]:
    out: List[Tuple[int, int, int, bytes]] = []
    pos = 0
    while pos < len(buf):
        fn, wt = buf[pos] >> 3, buf[pos] & 7
        pos, val, shift = pos + 1, 0, 0
        while pos < len(buf):
            b = buf[pos]
            pos, val, shift = pos + 1, val | ((b & 0x7F) << shift), shift + 7
            if not (b & 0x80):
                break
        if wt == 2:
            out.append((fn, wt, val, buf[pos : pos + val]))
            pos += val
        else:
            out.append((fn, wt, val, b""))
    return out


class InfraAuditDropProcessor(InfraAuditDropReportMixin, InfraAuditDropChecksMixin, BaseProcessor):
    """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-ARC-31] [TOOL-AUDIT-00] Read-only pre-flight auditor for monthly INFRA raw drops."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    @staticmethod
    def validate_drop_naming(drop_dir: Path) -> Dict[str, List[Tuple[str, Path]]]:
        if not drop_dir.is_dir():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] Missing raw drop directory: '{drop_dir.as_posix()}'.")
        osm_dir, gtfs_dir = drop_dir / "osm", drop_dir / "gtfs"
        if not osm_dir.is_dir() or not gtfs_dir.is_dir():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] Drop '{drop_dir.as_posix()}' must contain both 'osm/' and 'gtfs/' directories.")
        result: Dict[str, List[Tuple[str, Path]]] = {"osm": [], "gtfs": []}
        for kind, files in (
            ("osm", sorted(p for p in osm_dir.glob("*.osm.pbf") if p.is_file())),
            ("gtfs", sorted(p for p in gtfs_dir.rglob("*.zip") if p.is_file())),
        ):
            if not files:
                raise ValueError(f"[GLOBAL-ARC-32] No '{kind}' archives found under '{drop_dir.as_posix()}'.")
            seen_keys: Set[str] = set()
            for fpath in files:
                fname = fpath.name
                if not fname.isascii() or not _DROP_NAME_RE.fullmatch(fname):
                    raise ValueError(f"[GLOBAL-ARC-32] Invalid raw filename '{fname}' under '{kind}/' (expected ^[a-z0-9_]+__[A-Za-z0-9._-]+$).")
                src_key = fname.split("__", 1)[0]
                if src_key in seen_keys:
                    raise ValueError(f"[GLOBAL-ARC-32] Duplicate source key '{src_key}' in '{kind}/' of drop '{drop_dir.name}'.")
                seen_keys.add(src_key)
                result[kind].append((src_key, fpath))
        return result

    @staticmethod
    def read_osm_pbf_bbox(pbf_path: Path) -> Optional[Tuple[float, float, float, float]]:
        with pbf_path.open("rb") as fh:
            raw_len = fh.read(4)
            if len(raw_len) < 4:
                return None
            hdr_bytes = fh.read(struct.unpack(">I", raw_len)[0])
            blob_type, data_size = "", 0
            for fn, wt, val, data in _read_pbf_fields(hdr_bytes):
                if wt == 2 and fn == 1:
                    blob_type = data.decode("utf-8", errors="replace")
                elif wt == 0 and fn == 3:
                    data_size = val
            if blob_type != "OSMHeader" or data_size <= 0:
                return None
            blob_bytes = fh.read(data_size)
        raw_data, z_data = b"", b""
        for fn, wt, _, data in _read_pbf_fields(blob_bytes):
            if wt == 2 and fn == 1:
                raw_data = data
            elif wt == 2 and fn == 3:
                z_data = data
        payload = zlib.decompress(z_data) if z_data else raw_data
        bbox_msg = next((data for fn, wt, _, data in _read_pbf_fields(payload) if wt == 2 and fn == 1), b"")
        if not bbox_msg:
            return None
        coords: Dict[int, float] = {
            fn: ((val >> 1) ^ -(val & 1)) / 1e9
            for fn, wt, val, _ in _read_pbf_fields(bbox_msg)
            if wt == 0 and fn in (1, 2, 3, 4)
        }
        return (coords[1], coords[4], coords[2], coords[3]) if all(k in coords for k in (1, 2, 3, 4)) else None

    @staticmethod
    def compute_bbox_overlap_ratio(pbf_bbox: Optional[Tuple[float, float, float, float]], target_bbox: Sequence[float]) -> float:
        if pbf_bbox is None:
            return 1.0
        p_min_lon, p_min_lat, p_max_lon, p_max_lat = pbf_bbox
        t_min_lon, t_min_lat, t_max_lon, t_max_lat = (float(target_bbox[i]) for i in range(4))
        iw = max(0.0, min(p_max_lon, t_max_lon) - max(p_min_lon, t_min_lon))
        ih = max(0.0, min(p_max_lat, t_max_lat) - max(p_min_lat, t_min_lat))
        p_area = max(0.0, (p_max_lon - p_min_lon) * (p_max_lat - p_min_lat))
        return 0.0 if (iw <= 0.0 or ih <= 0.0 or p_area <= 0.0) else round((iw * ih) / p_area, 6)

    @staticmethod
    def inspect_gtfs_zip_dates(zip_path: Path) -> Tuple[Optional[str], Optional[str]]:
        min_d, max_d = None, None
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            cal_m = next((n for n in names if Path(n).name == "calendar.txt"), None)
            if cal_m:
                txt = zf.read(cal_m).decode("utf-8-sig", errors="replace")
                for row in csv.DictReader(io.StringIO(txt)):
                    sd = row["start_date"].strip() if "start_date" in row and row["start_date"] else ""
                    ed = row["end_date"].strip() if "end_date" in row and row["end_date"] else ""
                    if len(sd) == 8 and sd.isdigit():
                        min_d = sd if (min_d is None or sd < min_d) else min_d
                    if len(ed) == 8 and ed.isdigit():
                        max_d = ed if (max_d is None or ed > max_d) else max_d
            cd_m = next((n for n in names if Path(n).name == "calendar_dates.txt"), None)
            if cd_m:
                txt = zf.read(cd_m).decode("utf-8-sig", errors="replace")
                for row in csv.DictReader(io.StringIO(txt)):
                    dt_s = row["date"].strip() if "date" in row and row["date"] else ""
                    et_s = row["exception_type"].strip() if "exception_type" in row and row["exception_type"] else ""
                    if len(dt_s) == 8 and dt_s.isdigit() and et_s == "1":
                        min_d = dt_s if (min_d is None or dt_s < min_d) else min_d
                        max_d = dt_s if (max_d is None or dt_s > max_d) else max_d
        fmt_min = f"{min_d[:4]}-{min_d[4:6]}-{min_d[6:8]}" if min_d else None
        fmt_max = f"{max_d[:4]}-{max_d[4:6]}-{max_d[6:8]}" if max_d else None
        return fmt_min, fmt_max

    def audit_toi_profile_coverage(
        self,
        profile_spec: Dict[str, Any],
        gtfs_hash: str,
        tiles_hash: str,
        active_gtfs_hash: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-DEF-TOI] Audits TOI geometry inclusion & 100% enabled GTFS operator exhaustiveness."""
        pid = str(profile_spec["profile_id"])
        expected_ops = resolve_expected_gtfs_operators(self.config)
        compiled_ops = resolve_compiled_artifact_operators(
            self.config, manifest=None, cache_info={"gtfs_bundle_hash": gtfs_hash},
        )
        if (
            compiled_ops is None
            and active_gtfs_hash not in (None, "", "NONE", "UNAVAILABLE")
            and active_gtfs_hash != gtfs_hash
        ):
            compiled_ops = resolve_compiled_artifact_operators(
                self.config, manifest=None, cache_info={"gtfs_bundle_hash": str(active_gtfs_hash)},
            )
        missing_ops = sorted(expected_ops - compiled_ops) if compiled_ops is not None else []
        csv_path = Path(str(self.config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        toi_specs: List[Dict[str, Any]] = []
        for raw in csv.DictReader(lines):
            if raw["enabled"].strip().lower() != "true":
                continue
            spec = resolve_toi_context(self.config, toi_slug=raw["toi_slug"].strip(), require_enabled=False)
            if spec is not None:
                toi_specs.append(spec)
        toi_specs.sort(key=lambda s: (int(s["scale_order"]), str(s["toi_slug"])))
        rows: List[Dict[str, Any]] = []
        comp_txt = f"{len(compiled_ops)}/{len(expected_ops)}" if compiled_ops is not None else "NONE"
        miss_txt = ",".join(missing_ops) if missing_ops else "NONE"
        for spec in toi_specs:
            slug, scale_order = str(spec["toi_slug"]), int(spec["scale_order"])
            geom = check_toi_profile_geometry_inclusion(self.config, toi_slug=slug, profile_id=pid)
            status = "FAIL" if not geom["ok"] else ("WARN" if missing_ops else "OK")
            action_plan = "FIX_PROFILE_GEOMETRY_COVERAGE" if not geom["ok"] else ("REBUILD_GTFS_BUNDLE" if missing_ops else "COVERED")
            geom_txt = "OK" if geom["ok"] else ",".join(geom["failures"])
            details = (
                f"geom={geom_txt} poly={geom['prune_polygon_scope']} "
                f"expected_ops={len(expected_ops)} compiled_ops={comp_txt} missing_ops={miss_txt}"
            )
            rows.append({
                "check_scope": "toi_infra_coverage", "item_key": f"S{scale_order}:{slug}@{pid}",
                "country_iso2": str(spec["default_country_iso2"]), "status": status, "action_plan": action_plan,
                "target_gtfs_bundle_hash": gtfs_hash, "target_tiles_hash": tiles_hash,
                "size_bytes": len(expected_ops), "details": details,
            })
        return rows

    def run_audit_drop(self, drop_override: Optional[str] = None, profile_override: Optional[str] = None) -> Dict[str, Any]:
        resolved_drop = (
            drop_override.strip() if (drop_override is not None and drop_override.strip())
            else str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")
        )
        drops_dir = Path(str(self.config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'"))
        target_bbox = [float(x) for x in self.config["global.overture_datalake_bbox"]]
        validated = self.validate_drop_naming(drops_dir / resolved_drop)

        osm_csv = Path(str(self.config["global.osm_sources_cfg_csv"]).strip().strip('"').strip("'"))
        gtfs_csv = Path(str(self.config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
        osm_cfg_rows = list(csv.DictReader(ln for ln in osm_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")))
        gtfs_cfg_rows = list(csv.DictReader(ln for ln in gtfs_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")))

        osm_rows, pbf_sha, osm_countries = self.audit_drop_osm_pbfs(validated["osm"], target_bbox, osm_cfg_rows)
        gtfs_rows, gtfs_sha, gtfs_countries = self.audit_drop_gtfs_zips(validated["gtfs"], resolved_drop, gtfs_cfg_rows)
        cov_rows = self.audit_five_country_coverage(osm_countries, gtfs_countries)
        target_profiles = self.resolve_target_audit_profiles(self.config, profile_override=profile_override)
        prep_rows, prepared_up_to_date = self.audit_prepared_state(self.config, resolved_drop, pbf_sha, gtfs_sha)
        all_rows: List[Dict[str, Any]] = [*osm_rows, *gtfs_rows, *cov_rows, *prep_rows]

        toi_tiles_cache: Dict[str, List[str]] = {}
        profiles_meta: List[Dict[str, Any]] = []
        for prof_spec in target_profiles:
            prof_rows, meta = self.simulate_profile_fingerprints_and_stages(self.config, resolved_drop, prof_spec, prepared_up_to_date)
            cresc_rows = self.audit_h3_res6_crescendo_plan(
                self.config, str(meta["profile_id"]), str(meta["gtfs_bundle_hash"]),
                str(meta["tiles_hash"]), str(meta["active_tiles_hash"]), toi_tiles_cache,
            )
            toi_cov_rows = self.audit_toi_profile_coverage(
                prof_spec, str(meta["gtfs_bundle_hash"]), str(meta["tiles_hash"]), active_gtfs_hash=str(meta["active_gtfs_hash"]),
            )
            all_rows.extend([*prof_rows, *cresc_rows, *toi_cov_rows])
            profiles_meta.append(meta)

        summary: Dict[str, Any] = {
            "drop_id": resolved_drop, "prepared_up_to_date": prepared_up_to_date,
            "profiles": [str(p["profile_id"]) for p in target_profiles], "profiles_meta": profiles_meta,
            "ok_count": sum(1 for r in all_rows if r["status"] == "OK"),
            "warn_count": sum(1 for r in all_rows if r["status"] == "WARN"),
            "fail_count": sum(1 for r in all_rows if r["status"] == "FAIL"),
            "rows": all_rows,
        }
        summary["report_text"] = self.format_infra_audit_ascii_report(summary, out_dir=None)
        return summary

    def process_audit_drop(self, run_dir: Path, out_dir: Path, table_name: str = "tmp_infra_audit_drop_report") -> Dict[str, Any]:
        _ = run_dir
        summary = self.run_audit_drop()
        arrow_tbl = pa.Table.from_pylist(summary["rows"], schema=_AUDIT_DROP_ARROW_SCHEMA)
        self.conn.register("_v_infra_audit_drop_arrow", arrow_tbl)
        try:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE {table_name} AS "
                "SELECT check_scope, item_key, country_iso2, status, action_plan, "
                "target_gtfs_bundle_hash, target_tiles_hash, size_bytes, details "
                "FROM _v_infra_audit_drop_arrow"
            )
        finally:
            self.conn.unregister("_v_infra_audit_drop_arrow")
        if bool(self.config["infra_audit_drop.export_ascii_reports"]):
            self.format_infra_audit_ascii_report(summary, out_dir=out_dir)
        logger.info(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-32] infra_audit_drop drop='{summary['drop_id']}' "
            f"OK={summary['ok_count']} WARN={summary['warn_count']} FAIL={summary['fail_count']}"
        )
        return summary
