# tools/mixins/migrate_infra_layout/mixin_h3_res6_migration.py

from datetime import datetime, timezone
import logging, os, shutil, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.execution.exec_infra_locks import infra_swap_lock, valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions

logger = logging.getLogger(__name__)


class H3Res6MigrationMixin:
    """[REG-VAL-11] & [GLOBAL-ARC-50] Reversible monolithic -> h3_res6_v1 Valhalla cache migration mixin."""

    @staticmethod
    def _split_parquet_by_h3_res6(
        conn: Any, src_parquet: Path, dst_dir: Path, origin_col: str, order_by_sql: str,
        contract: Dict[str, str], rg_size: int, rule_tag: str,
        is_isochrones: bool = False, covered_tois: Optional[List[str]] = None, now_iso: str = "",
    ) -> Dict[str, Any]:
        src_rows = int(pq.read_metadata(src_parquet.as_posix()).num_rows)
        dst_dir.mkdir(parents=True, exist_ok=True); conn.execute(_H3_PARENT_MACRO_SQL)
        cols_sql, src_esc = ", ".join(contract.keys()), src_parquet.as_posix().replace("'", "''")
        part_rows, total_bytes = 0, 0
        tiles_meta: Dict[str, Any] = {}
        conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_mig_h3_src AS SELECT {cols_sql}, h3_to_parent_macro({origin_col}, 6)::BIGINT AS _mig_r6 FROM read_parquet('{src_esc}', hive_partitioning=false)")
        try:
            r6_vals = [int(r[0]) for r in conn.execute("SELECT DISTINCT _mig_r6 FROM tmp_mig_h3_src WHERE _mig_r6 IS NOT NULL ORDER BY _mig_r6 ASC").fetchall()]
            iso_agg: Dict[int, Tuple[int, int, int]] = {}
            if is_isochrones:
                for row in conn.execute(
                    "SELECT _mig_r6, COUNT(DISTINCT CASE WHEN origin_res = 8 THEN origin_h3 END)::BIGINT, "
                    "COUNT(DISTINCT CASE WHEN origin_res = 9 THEN origin_h3 END)::BIGINT, COUNT(*)::BIGINT "
                    "FROM tmp_mig_h3_src WHERE _mig_r6 IS NOT NULL GROUP BY _mig_r6 ORDER BY _mig_r6 ASC"
                ).fetchall():
                    iso_agg[int(row[0])] = (int(row[1]), int(row[2]), int(row[3]))
            for r6 in r6_vals:
                tile_hex = f"{r6:x}"
                tmp_p = dst_dir / f".h3_res6={tile_hex}.parquet.tmp.{os.getpid()}.{time.time_ns()}.parquet"
                dst_p, tmp_esc = dst_dir / f"h3_res6={tile_hex}.parquet", tmp_p.as_posix().replace("'", "''")
                try:
                    conn.execute(f"COPY (SELECT {cols_sql} FROM tmp_mig_h3_src WHERE _mig_r6 = {r6} ORDER BY {order_by_sql}) TO '{tmp_esc}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})")
                    ParquetContractValidator.validate_file(conn, tmp_p, contract, require_misc=False, rule_tag=rule_tag)
                    os.replace(tmp_p, dst_p)
                except Exception as exc:
                    tmp_p.unlink(missing_ok=True)
                    logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed H3 Res 6 split {dst_p}: {exc}")
                    raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed H3 Res 6 split {dst_p}: {exc}") from exc
                p_rows, p_size = int(pq.read_metadata(dst_p.as_posix()).num_rows), int(dst_p.stat().st_size)
                part_rows, total_bytes = part_rows + p_rows, total_bytes + p_size
                if is_isochrones:
                    o8, o9, _ = iso_agg.get(r6, (0, 0, p_rows)); is_comp = o8 == 49 and o9 == 343
                    t_meta: Dict[str, Any] = {"status": "complete" if is_comp else "partial", "rows": p_rows, "size_bytes": p_size, "origins_r8": o8, "origins_r9": o9, "updated_at_utc": now_iso}
                    if not is_comp: t_meta["covered_tois"] = list(covered_tois or [])
                    tiles_meta[tile_hex] = t_meta
        finally:
            conn.execute("DROP TABLE IF EXISTS tmp_mig_h3_src")
        if part_rows != src_rows:
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Row parity mismatch on {src_parquet.name}: src={src_rows} != parts={part_rows}")
            raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Row parity mismatch on {src_parquet.name}: src={src_rows} != parts={part_rows}")
        out: Dict[str, Any] = {"dir": dst_dir.name, "partitions_count": len(r6_vals), "rows": part_rows, "total_rows": part_rows, "size_mb": round(total_bytes / (1024.0 * 1024.0), 3)}
        if is_isochrones: out["tiles"] = tiles_meta
        return out

    def _migrate_profile_to_h3_res6(
        self: Any, conn: Any, prof_dir: Path, profile_id: str, tiles_hash: str, gtfs_bundle_hash: str,
        backup_prof_dir: Path, fallback_tois: List[str], rg_size: int, now_iso: str,
    ) -> Dict[str, Any]:
        pm_p = prof_dir / "profile_cache_manifest.json"; pm_doc = self._load_json(pm_p)
        backup_prof_dir.mkdir(parents=True, exist_ok=True)
        if pm_p.is_file() and not (backup_prof_dir / "profile_cache_manifest.json").exists():
            shutil.copy2(pm_p.as_posix(), (backup_prof_dir / "profile_cache_manifest.json").as_posix())
        tables: Dict[str, Any] = dict(pm_doc["tables"]) if isinstance(pm_doc.get("tables"), dict) else {}
        ops: List[str] = []
        probes_p = prof_dir / "transit_probes_res9_cache.parquet"
        if probes_p.is_file():
            res_p = self._split_parquet_by_h3_res6(conn, probes_p, prof_dir / "transit_probes_res9_cache", "parent_res9", "parent_res9 ASC, hub_res11 ASC", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), rg_size, "[REG-VAL-11]")
            dst_bk = backup_prof_dir / probes_p.name
            if not dst_bk.exists(): shutil.move(probes_p.as_posix(), dst_bk.as_posix())
            else: probes_p.unlink(missing_ok=True)
            tables["transit_probes_res9_cache"] = res_p
            ops.append(f"split_h3_res6:{profile_id}/transit_probes_res9_cache({res_p['partitions_count']}p,{res_p['rows']}r)")
        prev_iso = dict(tables["valhalla_isochrones_res9"]) if isinstance(tables.get("valhalla_isochrones_res9"), dict) else {}
        raw_toi = prev_iso.get("toi")
        prof_tois = [raw_toi.strip()] if isinstance(raw_toi, str) and raw_toi.strip() else list(fallback_tois)
        iso_p = prof_dir / "valhalla_isochrones_res9.parquet"
        if iso_p.is_file():
            res_i = self._split_parquet_by_h3_res6(conn, iso_p, prof_dir / "valhalla_isochrones_res9", "origin_h3", "mode ASC, origin_h3 ASC, target_res9 ASC", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), rg_size, "[REG-VAL-12]", is_isochrones=True, covered_tois=prof_tois, now_iso=now_iso)
            dst_bk = backup_prof_dir / iso_p.name
            if not dst_bk.exists(): shutil.move(iso_p.as_posix(), dst_bk.as_posix())
            else: iso_p.unlink(missing_ok=True)
            prev_iso.pop("file", None)
            prev_iso.update({"dir": "valhalla_isochrones_res9", "profile_id": str(prev_iso.get("profile_id") or profile_id), "gtfs_bundle_hash": str(prev_iso.get("gtfs_bundle_hash") or gtfs_bundle_hash), "partitions_count": res_i["partitions_count"], "rows": res_i["rows"], "total_rows": res_i["total_rows"], "size_mb": res_i["size_mb"], "tiles": res_i["tiles"]})
            tables["valhalla_isochrones_res9"] = prev_iso
            ops.append(f"split_h3_res6:{profile_id}/valhalla_isochrones_res9({res_i['partitions_count']}p,{res_i['rows']}r)")
        self._atomic_write_json(pm_p, {**pm_doc, "schema_version": "infra_v3", "cache_layout": "h3_res6_v1", "profile_id": str(pm_doc.get("profile_id") or profile_id), "tiles_hash": str(pm_doc.get("tiles_hash") or tiles_hash), "graph_hash": str(pm_doc.get("graph_hash") or tiles_hash), "gtfs_bundle_hash": str(pm_doc.get("gtfs_bundle_hash") or gtfs_bundle_hash), "updated_at_utc": now_iso, "tables": tables})
        tiles_map = tables["valhalla_isochrones_res9"].get("tiles", {}) if isinstance(tables.get("valhalla_isochrones_res9"), dict) else {}
        return {"covered_count": len(tiles_map), "complete_count": sum(1 for v in tiles_map.values() if isinstance(v, dict) and v.get("status") == "complete"), "covered_tois": prof_tois, "operations": ops, "tables": tables}

    def run_to_h3_res6(self: Any, tiles_hash: str, fp_man: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        vc_dir, infra_mp = self._p("global.valhalla_cache_dir") / tiles_hash, self._p("global.infra_manifest_path")
        swap_lock_p = self._p("global.valhalla_tiles_base_dir").parent / ".infra_swap.lock"
        rg_size = int(self.config[f"engine.profiles.{self.config['engine.active_profile']}"]["parquet_row_group_size"])
        backup_dir, bh = vc_dir / ".monolithic_backup", str(fp_man["gtfs_bundle_hash"])
        with infra_swap_lock(swap_lock_p, exclusive=True), valhalla_cache_write_lock(vc_dir):
            prof_root = vc_dir / "profiles"
            prof_dirs = sorted(d for d in prof_root.iterdir() if d.is_dir()) if prof_root.is_dir() else []
            shared_specs = (
                ("edges_res11_cache", "origin_res11", "origin_res11 ASC, target_res11 ASC, mode ASC", ParquetContractValidator.get_valhalla_edges_res11_cache_contract()),
                ("macro_edges_res9_cache", "parent_res9", "parent_res9 ASC, target_res11 ASC, mode ASC", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()),
            )
            plan_ops: List[str] = [f"split_h3_res6:{t}" for t, _, _, _ in shared_specs if (vc_dir / f"{t}.parquet").is_file()]
            plan_ops.extend(f"split_h3_res6:{pd.name}/{pt}" for pd in prof_dirs for pt in ("transit_probes_res9_cache", "valhalla_isochrones_res9") if (pd / f"{pt}.parquet").is_file())
            if dry_run: return {"mode": "dry_run_h3_res6", "tiles_hash": tiles_hash, "profiles": [d.name for d in prof_dirs], "operations": plan_ops}
            cm_p, cm_doc = vc_dir / "cache_manifest.json", self._load_json(vc_dir / "cache_manifest.json")
            has_parts = any(list_h3_res6_partitions(vc_dir / t) for t, _, _, _ in shared_specs) or any(list_h3_res6_partitions(pd / pt) for pd in prof_dirs for pt in ("transit_probes_res9_cache", "valhalla_isochrones_res9"))
            if not plan_ops and cm_doc.get("cache_layout") == "h3_res6_v1" and has_parts:
                return {"mode": "migrate_h3_res6", "tiles_hash": tiles_hash, "already_migrated": True, "profiles": [d.name for d in prof_dirs], "operations": []}
            bk_man = backup_dir / "_manifests"; bk_man.mkdir(parents=True, exist_ok=True)
            for src_m, dst_m in ((cm_p, bk_man / "cache_manifest.json"), (infra_mp, bk_man / "infra_manifest.json")):
                if src_m.is_file() and not dst_m.exists(): shutil.copy2(src_m.as_posix(), dst_m.as_posix())
            if (infra_mp.parent / "profiles").is_dir():
                (bk_man / "profiles").mkdir(parents=True, exist_ok=True)
                for pf in sorted((infra_mp.parent / "profiles").glob("*.json")):
                    if not (bk_man / "profiles" / pf.name).exists(): shutil.copy2(pf.as_posix(), (bk_man / "profiles" / pf.name).as_posix())
            now_dt = datetime.now(timezone.utc); now_iso, old_im = now_dt.isoformat(), self._load_json(infra_mp)
            fb_tois = [str(t) for t in old_im.get("isochrones_coverage_tois", []) if isinstance(t, str) and t.strip()]
            cm_tables: Dict[str, Any] = dict(cm_doc["tables"]) if isinstance(cm_doc.get("tables"), dict) else {}
            cm_profs: Dict[str, Any] = dict(cm_doc["profiles"]) if isinstance(cm_doc.get("profiles"), dict) else {}
            exec_ops: List[str] = []; prof_res: Dict[str, Any] = {}
            conn = get_duckdb_connection(self._resolved_cfg(), context_id="migrate_h3_res6")
            try:
                for tname, ocol, ob_sql, contract in shared_specs:
                    src_p = vc_dir / f"{tname}.parquet"
                    if src_p.is_file():
                        res_s = self._split_parquet_by_h3_res6(conn, src_p, vc_dir / tname, ocol, ob_sql, contract, rg_size, "[REG-VAL-11]")
                        dst_bk = backup_dir / src_p.name
                        if not dst_bk.exists(): shutil.move(src_p.as_posix(), dst_bk.as_posix())
                        else: src_p.unlink(missing_ok=True)
                        cm_tables[tname] = res_s; exec_ops.append(f"split_h3_res6:{tname}({res_s['partitions_count']}p,{res_s['rows']}r)")
                for pd in prof_dirs:
                    pr = self._migrate_profile_to_h3_res6(conn, pd, pd.name, tiles_hash, bh, backup_dir / "profiles" / pd.name, fb_tois, rg_size, now_iso)
                    prof_res[pd.name] = pr; exec_ops.extend(pr["operations"])
                    cm_profs[pd.name] = {"profile_manifest": f"profiles/{pd.name}/profile_cache_manifest.json", "updated_at_utc": now_iso}
            finally:
                conn.close()
            self._atomic_write_json(cm_p, {**cm_doc, "schema_version": "infra_v3", "cache_layout": "h3_res6_v1", "tiles_hash": tiles_hash, "graph_fingerprint": tiles_hash, "gtfs_bundle_hash": bh, "updated_at_utc": now_iso, "tables": cm_tables, "profiles": cm_profs})
            for pid, pr in prof_res.items():
                snap_p = infra_mp.parent / "profiles" / f"{pid}.json"
                if snap_p.is_file(): self._atomic_write_json(snap_p, {**self._load_json(snap_p), "cache_layout": "h3_res6_v1", "isochrones_covered_h3_res6_count": pr["covered_count"], "isochrones_complete_h3_res6_count": pr["complete_count"], "updated_at_utc": now_iso})
            active_pid = str(old_im.get("active_gtfs_profile") or self.config["global.active_gtfs_profile"]).strip().strip('"').strip("'")
            prev_rev = str(old_im["revision_id"]).strip() if isinstance(old_im.get("revision_id"), str) and old_im["revision_id"].strip() else None
            rev_dir, base_rev = infra_mp.parent / "revisions", f"REV_MIGRATION_H3_RES6_{now_dt.strftime('%Y%m%dT%H%M%S')}_{active_pid}_{tiles_hash}"
            rev_id, seq = base_rev, 1
            while (rev_dir / f"{rev_id}.json").exists(): rev_id, seq = f"{base_rev}_{seq}", seq + 1
            act_pr = prof_res.get(active_pid, {"covered_count": 0, "complete_count": 0, "covered_tois": fb_tois})
            im_doc = {**old_im, "schema_version": "infra_v3", "cache_layout": "h3_res6_v1", "revision_id": rev_id, "previous_revision_id": prev_rev, "isochrones_covered_h3_res6_count": act_pr["covered_count"], "isochrones_complete_h3_res6_count": act_pr["complete_count"], "isochrones_coverage_tois": sorted(set(fb_tois) | set(act_pr["covered_tois"])), "updated_at_utc": now_iso}
            self._atomic_write_json(rev_dir / f"{rev_id}.json", im_doc); self._atomic_write_json(infra_mp, im_doc)
            return {"mode": "migrate_h3_res6", "tiles_hash": tiles_hash, "already_migrated": False, "revision_id": rev_id, "profiles": [d.name for d in prof_dirs], "operations": exec_ops}

    def rollback_from_h3_res6(self: Any, tiles_hash: str, dry_run: bool = False) -> Dict[str, Any]:
        vc_dir, infra_mp = self._p("global.valhalla_cache_dir") / tiles_hash, self._p("global.infra_manifest_path")
        swap_lock_p, backup_dir = self._p("global.valhalla_tiles_base_dir").parent / ".infra_swap.lock", vc_dir / ".monolithic_backup"
        with infra_swap_lock(swap_lock_p, exclusive=True), valhalla_cache_write_lock(vc_dir):
            if not backup_dir.is_dir():
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Cannot rollback h3_res6_v1: missing backup {backup_dir}")
                raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-27] Cannot rollback h3_res6_v1: missing backup {backup_dir}")
            ops: List[str] = [f"restore:{p.name}" for p in sorted(backup_dir.glob("*.parquet"))]
            bk_profs = sorted(d for d in (backup_dir / "profiles").iterdir() if d.is_dir()) if (backup_dir / "profiles").is_dir() else []
            for bpd in bk_profs: ops.extend(f"restore:{bpd.name}/{p.name}" for p in sorted(bpd.glob("*.parquet")))
            if dry_run: return {"mode": "dry_run_rollback_h3_res6", "tiles_hash": tiles_hash, "operations": ops}
            for t in ("edges_res11_cache", "macro_edges_res9_cache"):
                if (vc_dir / t).is_dir(): shutil.rmtree(vc_dir / t)
                if (backup_dir / f"{t}.parquet").is_file(): shutil.move((backup_dir / f"{t}.parquet").as_posix(), (vc_dir / f"{t}.parquet").as_posix())
            for bpd in bk_profs:
                tpd = vc_dir / "profiles" / bpd.name; tpd.mkdir(parents=True, exist_ok=True)
                for pt in ("transit_probes_res9_cache", "valhalla_isochrones_res9"):
                    if (tpd / pt).is_dir(): shutil.rmtree(tpd / pt)
                    if (bpd / f"{pt}.parquet").is_file(): shutil.move((bpd / f"{pt}.parquet").as_posix(), (tpd / f"{pt}.parquet").as_posix())
                if (bpd / "profile_cache_manifest.json").is_file(): shutil.copy2((bpd / "profile_cache_manifest.json").as_posix(), (tpd / "profile_cache_manifest.json").as_posix())
            bk_man = backup_dir / "_manifests"
            for src_m, dst_m in ((bk_man / "cache_manifest.json", vc_dir / "cache_manifest.json"), (bk_man / "infra_manifest.json", infra_mp)):
                if src_m.is_file(): shutil.copy2(src_m.as_posix(), dst_m.as_posix())
            if (bk_man / "profiles").is_dir():
                (infra_mp.parent / "profiles").mkdir(parents=True, exist_ok=True)
                for pf in sorted((bk_man / "profiles").glob("*.json")): shutil.copy2(pf.as_posix(), (infra_mp.parent / "profiles" / pf.name).as_posix())
            rev_dir = infra_mp.parent / "revisions"
            for rf in (sorted(rev_dir.glob("REV_MIGRATION_H3_RES6_*.json")) if rev_dir.is_dir() else []): rf.unlink(missing_ok=True); ops.append(f"unlink:{rf.name}")
            shutil.rmtree(backup_dir)
            return {"mode": "rollback_h3_res6", "tiles_hash": tiles_hash, "operations": ops}
