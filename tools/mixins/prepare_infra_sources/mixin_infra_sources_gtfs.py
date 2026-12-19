# tools/mixins/prepare_infra_sources/mixin_infra_sources_gtfs.py

import csv
import hashlib
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import zipfile

from core.engine import get_duckdb_connection
from core.logic_infra_audit_drop import InfraAuditDropProcessor

logger = logging.getLogger(__name__)


class InfraSourcesGtfsMixin:
    """[GLOBAL-ARC-32] [REG-GTFS-01] Expired GTFS filtering & out-of-core DuckDB infra normalization."""

    @staticmethod
    def inspect_gtfs_zip_dates(zip_path: Path) -> Tuple[Optional[str], Optional[str]]:
        return InfraAuditDropProcessor.inspect_gtfs_zip_dates(zip_path)

    @staticmethod
    def _export_filtered_gtfs_subset(conn: Any, src_dir: Path, dst_dir: Path, agency_predicate: str) -> Dict[str, int]:
        dst_dir.mkdir(parents=True, exist_ok=True)
        ag_p, rt_p, tr_p = src_dir / "agency.txt", src_dir / "routes.txt", src_dir / "trips.txt"
        st_p, sp_p = src_dir / "stop_times.txt", src_dir / "stops.txt"
        csv_opt = "delim=',', quote='\"', escape='\"', ALL_VARCHAR=TRUE, HEADER=TRUE"
        conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_ag AS SELECT * FROM read_csv_auto('{ag_p.as_posix()}', {csv_opt}) WHERE {agency_predicate}")
        conn.execute(f"COPY tmp_ip_ag TO '{(dst_dir / 'agency.txt').as_posix()}' (HEADER, DELIMITER ',')")
        conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_rt AS SELECT r.* FROM read_csv_auto('{rt_p.as_posix()}', {csv_opt}) r WHERE TRIM(r.agency_id) IN (SELECT TRIM(agency_id) FROM tmp_ip_ag)")
        conn.execute(f"COPY tmp_ip_rt TO '{(dst_dir / 'routes.txt').as_posix()}' (HEADER, DELIMITER ',')")
        conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_tr AS SELECT t.* FROM read_csv_auto('{tr_p.as_posix()}', {csv_opt}) t WHERE t.route_id IN (SELECT route_id FROM tmp_ip_rt)")
        conn.execute(f"COPY tmp_ip_tr TO '{(dst_dir / 'trips.txt').as_posix()}' (HEADER, DELIMITER ',')")
        conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_st AS SELECT st.* FROM read_csv_auto('{st_p.as_posix()}', {csv_opt}) st WHERE st.trip_id IN (SELECT trip_id FROM tmp_ip_tr)")
        conn.execute(f"COPY tmp_ip_st TO '{(dst_dir / 'stop_times.txt').as_posix()}' (HEADER, DELIMITER ',')")
        conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ip_sids AS SELECT DISTINCT stop_id FROM tmp_ip_st")
        stop_cols = {r[0] for r in conn.execute(f"DESCRIBE SELECT * FROM read_csv_auto('{sp_p.as_posix()}', {csv_opt})").fetchall()}
        if "parent_station" in stop_cols:
            conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_sp AS SELECT s.* FROM read_csv_auto('{sp_p.as_posix()}', {csv_opt}) s WHERE s.stop_id IN (SELECT stop_id FROM tmp_ip_sids) OR s.stop_id IN (SELECT DISTINCT parent_station FROM read_csv_auto('{sp_p.as_posix()}', {csv_opt}) WHERE stop_id IN (SELECT stop_id FROM tmp_ip_sids) AND NULLIF(TRIM(parent_station), '') IS NOT NULL)")
        else:
            conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_sp AS SELECT s.* FROM read_csv_auto('{sp_p.as_posix()}', {csv_opt}) s WHERE s.stop_id IN (SELECT stop_id FROM tmp_ip_sids)")
        conn.execute(f"COPY tmp_ip_sp TO '{(dst_dir / 'stops.txt').as_posix()}' (HEADER, DELIMITER ',')")
        for cal_f in ("calendar.txt", "calendar_dates.txt"):
            cp = src_dir / cal_f
            if cp.is_file():
                conn.execute(f"COPY (SELECT c.* FROM read_csv_auto('{cp.as_posix()}', {csv_opt}) c WHERE c.service_id IN (SELECT DISTINCT service_id FROM tmp_ip_tr)) TO '{(dst_dir / cal_f).as_posix()}' (HEADER, DELIMITER ',')")
        shapes_cnt = 0
        sh_p = src_dir / "shapes.txt"
        trip_cols = {r[0] for r in conn.execute("DESCRIBE SELECT * FROM tmp_ip_tr").fetchall()}
        if sh_p.is_file() and "shape_id" in trip_cols:
            conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_ip_sh AS SELECT sh.* FROM read_csv_auto('{sh_p.as_posix()}', {csv_opt}) sh WHERE sh.shape_id IN (SELECT DISTINCT shape_id FROM tmp_ip_tr WHERE NULLIF(TRIM(shape_id), '') IS NOT NULL)")
            conn.execute(f"COPY tmp_ip_sh TO '{(dst_dir / 'shapes.txt').as_posix()}' (HEADER, DELIMITER ',')")
            sh_row = conn.execute("SELECT COUNT(*) FROM tmp_ip_sh").fetchone()
            shapes_cnt = int(sh_row[0]) if sh_row else 0
        if (src_dir / "feed_info.txt").is_file():
            shutil.copy2(src_dir / "feed_info.txt", dst_dir / "feed_info.txt")
        rt_n = int(conn.execute("SELECT COUNT(*) FROM tmp_ip_rt").fetchone()[0])
        tr_n = int(conn.execute("SELECT COUNT(*) FROM tmp_ip_tr").fetchone()[0])
        sp_n = int(conn.execute("SELECT COUNT(*) FROM tmp_ip_sp").fetchone()[0])
        return {"routes": rt_n, "trips": tr_n, "stops": sp_n, "shapes": shapes_cnt}

    @staticmethod
    def _extract_flat_gtfs_zip(zip_path: Path, dst_dir: Path) -> Dict[str, int]:
        dst_dir.mkdir(parents=True, exist_ok=True)
        cnt = 0
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.namelist():
                if member.endswith("/") or not member.lower().endswith(".txt"):
                    continue
                target = dst_dir / Path(member).name
                with zf.open(member, "r") as src_f, target.open("wb") as out_f:
                    shutil.copyfileobj(src_f, out_f, length=1024 * 1024)
                cnt += 1
        if cnt == 0:
            raise ValueError(f"[GLOBAL-ARC-32] [REG-GTFS-01] GTFS archive '{zip_path.name}' contains zero *.txt files.")
        return {"txt_files": cnt}

    @classmethod
    def normalize_infra_gtfs(
        cls: Any, config: Mapping[str, Any], gtfs_files: Sequence[Tuple[str, Path]], out_dir: Path,
        drop_date: str, prev_manifest: Optional[Dict[str, Any]] = None, force: bool = False,
    ) -> Dict[str, Any]:
        gtfs_inputs_sha256: Dict[str, str] = {}
        excluded: List[Dict[str, Any]] = []
        active_zips: List[Tuple[str, Path, Optional[str], Optional[str]]] = []
        for src_key, zpath in gtfs_files:
            min_d, max_d = cls.inspect_gtfs_zip_dates(zpath)
            if max_d is not None and max_d < drop_date:
                excluded.append({"kind": "gtfs", "source_key": src_key, "filename": zpath.name, "reason": "EXCLUDED_EXPIRED", "valid_from": min_d, "valid_to": max_d})
                continue
            h = hashlib.sha256()
            with zpath.open("rb") as fh:
                for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                    h.update(chunk)
            gtfs_inputs_sha256[src_key] = h.hexdigest()
            active_zips.append((src_key, zpath, min_d, max_d))
        norm_final = out_dir / "gtfs_normalized"
        if not force and norm_final.is_dir() and prev_manifest is not None and "gtfs_inputs_sha256" in prev_manifest and prev_manifest["gtfs_inputs_sha256"] == gtfs_inputs_sha256:
            return {"status": "skipped_idempotent", "gtfs_inputs_sha256": gtfs_inputs_sha256, "normalized_gtfs_sources": prev_manifest["normalized_gtfs_sources"], "excluded_gtfs": excluded}
        temp_root = Path(str(config["engine.temp_dir"]).strip().strip('"').strip("'"))
        work_dir = temp_root / f"infra_prep_gtfs_{os.getpid()}"
        shutil.rmtree(work_dir, ignore_errors=True)
        norm_stage = work_dir / "gtfs_normalized"
        norm_stage.mkdir(parents=True, exist_ok=True)
        src_csv = Path(str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
        if not src_csv.is_file():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] [GLOBAL-ARC-25] Missing gtfs_sources_cfg.csv: {src_csv}")
        csv_lines = [ln for ln in src_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        split_rules: Dict[str, List[Tuple[str, str]]] = {}
        excl_rules: Dict[str, Tuple[str, ...]] = {}
        for row in csv.DictReader(csv_lines):
            r_key = row["raw_source_key"].strip().lower()
            ag_flt = row["source_agency_id_filter"].strip()
            ex_pipe = row["exclude_agency_ids_pipe"].strip()
            if ag_flt != "NONE":
                split_rules.setdefault(r_key, []).append((ag_flt, row["folder_name"].strip()))
            elif ex_pipe != "NONE":
                excl_rules[r_key] = tuple(p.strip() for p in ex_pipe.split("|") if p.strip())
        normalized_sources: Dict[str, Dict[str, Any]] = {}
        try:
            with get_duckdb_connection(dict(config), "prepare_infra_sources") as conn:
                for src_key, zpath, min_d, max_d in active_zips:
                    src_k_lo = src_key.lower()
                    if src_k_lo in split_rules:
                        raw_dir = work_dir / f"raw_{src_key}"
                        cls._extract_flat_gtfs_zip(zpath, raw_dir)
                        for ag_id, op_slug in split_rules[src_k_lo]:
                            st = cls._export_filtered_gtfs_subset(conn, raw_dir, norm_stage / op_slug, f"TRIM(agency_id) = '{ag_id}'")
                            normalized_sources[op_slug] = {"source_key": src_key, "agency_filter": f"={ag_id}", "valid_from": min_d, "valid_to": max_d, **st}
                        shutil.rmtree(raw_dir, ignore_errors=True)
                    elif src_k_lo in excl_rules:
                        raw_dir = work_dir / f"raw_{src_key}"
                        cls._extract_flat_gtfs_zip(zpath, raw_dir)
                        excl_sql = ", ".join(f"'{a}'" for a in excl_rules[src_k_lo])
                        st = cls._export_filtered_gtfs_subset(conn, raw_dir, norm_stage / src_key, f"TRIM(agency_id) NOT IN ({excl_sql})")
                        normalized_sources[src_key] = {"source_key": src_key, "agency_filter": f"NOT IN ({excl_sql})", "valid_from": min_d, "valid_to": max_d, **st}
                        shutil.rmtree(raw_dir, ignore_errors=True)
                    else:
                        st = cls._extract_flat_gtfs_zip(zpath, norm_stage / src_key)
                        normalized_sources[src_key] = {"source_key": src_key, "agency_filter": "NONE", "valid_from": min_d, "valid_to": max_d, **st}
            out_dir.mkdir(parents=True, exist_ok=True)
            stage_sibling = out_dir / f".gtfs_normalized.tmp.{os.getpid()}"
            shutil.rmtree(stage_sibling, ignore_errors=True)
            shutil.move(norm_stage.as_posix(), stage_sibling.as_posix())
            if norm_final.exists():
                shutil.rmtree(norm_final)
            os.replace(stage_sibling, norm_final)
            return {"status": "rebuilt", "gtfs_inputs_sha256": gtfs_inputs_sha256, "normalized_gtfs_sources": normalized_sources, "excluded_gtfs": excluded}
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
