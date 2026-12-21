# core/mixins/infra_build_isochrones_res9/mixin_iso_exporter.py

import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache import write_valhalla_cache_manifest
from core.utils.execution.exec_valhalla_h3_partitions import resolve_partition_parquet_expr
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class IsoExporterMixin:
    """[REG-VAL-10], [REG-VAL-12], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Atomic Z-Order Parquet reducer & manifest updater."""

    @staticmethod
    def reduce_and_export_isochrones_atomic(
        config: Dict[str, Any],
        chunks_dir: Path,
        out_path: Path,
        selected_modes: Sequence[str],
        merge_existing: bool = True,
        merge_same_modes: bool = False,
        lock_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rg_size = int(config["global.parquet_row_group_size"])
        chunk_files = sorted(chunks_dir.glob("*.parquet"))
        tid = threading.get_ident()
        tmp_out = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}.{tid}.{time.time_ns()}.parquet"
        eff_lock_dir = lock_dir if lock_dir is not None else out_path.parent
        conn = get_duckdb_connection(config, context_id=f"build_valhalla_isochrones_{tid}", memory_limit_override="4GB", threads_override=2)
        try:
            parts: List[str] = []
            if chunk_files:
                glob_str = (chunks_dir / "*.parquet").as_posix().replace("'", "''")
                parts.append(
                    f"SELECT origin_h3::BIGINT AS origin_h3, origin_res::SMALLINT AS origin_res, "
                    f"target_res9::BIGINT AS target_res9, mode::VARCHAR AS mode, "
                    f"contour_min::SMALLINT AS contour_min FROM read_parquet('{glob_str}', hive_partitioning=false)"
                )
            if merge_existing and out_path.is_file():
                out_esc = out_path.as_posix().replace("'", "''")
                base_sel = (
                    f"SELECT origin_h3::BIGINT AS origin_h3, origin_res::SMALLINT AS origin_res, "
                    f"target_res9::BIGINT AS target_res9, mode::VARCHAR AS mode, "
                    f"min_contour_min::SMALLINT AS contour_min FROM read_parquet('{out_esc}', hive_partitioning=false)"
                )
                if merge_same_modes:
                    parts.append(base_sel)
                elif selected_modes:
                    modes_sql = ", ".join("'" + str(m).replace("'", "''") + "'" for m in selected_modes)
                    parts.append(f"{base_sel} WHERE mode NOT IN ({modes_sql})")

            union_sql = (
                " UNION ALL ".join(parts)
                if parts
                else (
                    "SELECT CAST(NULL AS BIGINT) AS origin_h3, CAST(NULL AS SMALLINT) AS origin_res, "
                    "CAST(NULL AS BIGINT) AS target_res9, CAST(NULL AS VARCHAR) AS mode, "
                    "CAST(NULL AS SMALLINT) AS contour_min WHERE FALSE"
                )
            )
            tmp_esc = tmp_out.as_posix().replace("'", "''")
            conn.execute(
                f"COPY ("
                f"SELECT origin_h3, origin_res, target_res9, mode, MIN(contour_min)::SMALLINT AS min_contour_min "
                f"FROM ({union_sql}) GROUP BY origin_h3, origin_res, target_res9, mode "
                f"ORDER BY mode ASC, origin_h3 ASC, target_res9 ASC"
                f") TO '{tmp_esc}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {rg_size})"
            )
            contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
            ParquetContractValidator.validate_file(conn, tmp_out, contract, require_misc=False, rule_tag="[REG-VAL-12]")
            with valhalla_cache_write_lock(eff_lock_dir):
                os.replace(tmp_out, out_path)

            final_esc = out_path.as_posix().replace("'", "''")
            stats_rows = conn.execute(
                f"SELECT mode, MIN(origin_res)::INTEGER, COUNT(DISTINCT origin_h3)::BIGINT, COUNT(*)::BIGINT, "
                f"ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) "
                f"FROM read_parquet('{final_esc}', hive_partitioning=false) GROUP BY mode ORDER BY mode ASC"
            ).fetchall()
            res_rows = conn.execute(
                f"SELECT origin_res::INTEGER, COUNT(DISTINCT origin_h3)::BIGINT "
                f"FROM read_parquet('{final_esc}', hive_partitioning=false) GROUP BY origin_res"
            ).fetchall()
            mode_stats: Dict[str, Dict[str, Any]] = {
                str(r[0]): {"origin_res": int(r[1]), "origins": int(r[2]), "rows": int(r[3]), "avg_targets_per_origin": float(r[4] or 0.0)}
                for r in stats_rows
            }
            res_counts = {int(r[0]): int(r[1]) for r in res_rows}
            return {
                "mode_stats": mode_stats,
                "origins_r8": res_counts.get(8, 0),
                "origins_r9": res_counts.get(9, 0),
                "rows": sum(int(v["rows"]) for v in mode_stats.values()),
                "size_bytes": int(out_path.stat().st_size) if out_path.is_file() else 0,
            }
        except Exception as exc:
            tmp_out.unlink(missing_ok=True)
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Failed atomic export of {out_path.name}: {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        finally:
            conn.close()

    @staticmethod
    def verify_multimodal_gtfs_coverage(mode_stats: Dict[str, Dict[str, Any]], min_ratio: float) -> Optional[float]:
        if "transit" not in mode_stats or "pedestrian" not in mode_stats:
            return None
        tr, ped = mode_stats["transit"], mode_stats["pedestrian"]
        if int(tr["origins"]) <= 0 or int(ped["origins"]) <= 0:
            return None
        tr_avg, ped_avg = float(tr["avg_targets_per_origin"]), float(ped["avg_targets_per_origin"])
        if ped_avg <= 0.0 or (tr_avg / ped_avg) <= float(min_ratio):
            tagged_msg = (
                f"[REG-VAL-10] [REG-VAL-12] Multimodal GTFS coverage degradation detected: "
                f"transit avg targets/origin ({tr_avg:.2f}) / pedestrian ({ped_avg:.2f}) <= {float(min_ratio):.2f}."
            )
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)
        return round(tr_avg / ped_avg, 2)

    @staticmethod
    def compute_partitioned_mode_stats(
        config: Dict[str, Any], out_dir: Path, required_tiles: Optional[Sequence[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        pq_expr, matched = resolve_partition_parquet_expr(out_dir, required_tiles)
        if not pq_expr or not matched:
            return {}
        conn = get_duckdb_connection(config, context_id="iso_partition_stats", memory_limit_override="4GB", threads_override=2)
        try:
            rows = conn.execute(
                f"SELECT mode, MIN(origin_res)::INTEGER, COUNT(DISTINCT origin_h3)::BIGINT, COUNT(*)::BIGINT, "
                f"ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) "
                f"FROM {pq_expr} GROUP BY mode ORDER BY mode ASC"
            ).fetchall()
            return {
                str(r[0]): {"origin_res": int(r[1]), "origins": int(r[2]), "rows": int(r[3]), "avg_targets_per_origin": float(r[4] or 0.0)}
                for r in rows
            }
        finally:
            conn.close()

    @staticmethod
    def format_and_persist_manifest(
        cache_info: Dict[str, Any],
        toi_name: str,
        mode_stats: Dict[str, Dict[str, Any]],
        out_dir: Path,
        elapsed_s: float,
        updated_tiles: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> str:
        merged_tiles: Dict[str, Any] = {}
        prof_mp: Optional[Path] = cache_info.get("profile_manifest_path")
        if prof_mp is not None and prof_mp.is_file():
            try:
                prev_tiles = json.loads(prof_mp.read_text(encoding="utf-8")).get("tables", {}).get("valhalla_isochrones_res9", {}).get("tiles")
                if isinstance(prev_tiles, dict):
                    merged_tiles.update(prev_tiles)
            except (OSError, ValueError) as err:
                logger.warning(f"[REG-VAL-12] Ignoring unreadable profile manifest {prof_mp}: {err}")
        for tile_hex, meta in (updated_tiles or {}).items():
            clean_meta = dict(meta)
            if clean_meta.get("status") == "complete":
                clean_meta.pop("covered_tois", None)
            merged_tiles[str(tile_hex)] = clean_meta

        total_rows = sum(int(v.get("rows", 0)) for v in merged_tiles.values()) if merged_tiles else sum(int(v["rows"]) for v in mode_stats.values())
        size_mb = (
            round(sum(int(v.get("size_bytes", 0)) for v in merged_tiles.values()) / (1024.0 * 1024.0), 3)
            if merged_tiles
            else (round(out_dir.stat().st_size / (1024.0 * 1024.0), 3) if out_dir.is_file() else 0.0)
        )
        ratio: Optional[float] = None
        if "transit" in mode_stats and "pedestrian" in mode_stats:
            p_avg = float(mode_stats["pedestrian"]["avg_targets_per_origin"])
            if p_avg > 0.0:
                ratio = round(float(mode_stats["transit"]["avg_targets_per_origin"]) / p_avg, 2)

        profile_id = str(cache_info["profile_id"]) if "profile_id" in cache_info else "unknown"
        gtfs_bundle_hash = str(cache_info["gtfs_bundle_hash"]) if "gtfs_bundle_hash" in cache_info else ""
        comp_c = sum(1 for v in merged_tiles.values() if isinstance(v, dict) and v.get("status") == "complete")
        tot_c = len(merged_tiles)
        write_valhalla_cache_manifest(
            cache_info,
            {"valhalla_isochrones_res9": {
                "dir": out_dir.name, "profile_id": profile_id, "gtfs_bundle_hash": gtfs_bundle_hash,
                "total_rows": total_rows, "size_mb": size_mb, "elapsed_s": round(elapsed_s, 2),
                "complete_tiles_count": comp_c, "total_tiles_count": tot_c, "is_complete_n_of_n": tot_c > 0 and comp_c == tot_c,
                "transit_vs_pedestrian_ratio": ratio, "modes": mode_stats, "tiles": merged_tiles,
            }},
        )
        headers = ("Mode", "Origin_Res", "Origins", "Total_Rows", "Avg_Targets_Res9")
        rows: List[Tuple[str, ...]] = [
            (m, str(v["origin_res"]), f"{int(v['origins']):,}", f"{int(v['rows']):,}", f"{float(v['avg_targets_per_origin']):.2f}")
            for m, v in sorted(mode_stats.items())
        ]
        ratio_str = f" | transit/pedestrian={ratio:.2f}x" if ratio is not None else ""
        return (
            f"[REG-VAL-12] Offline Valhalla Isochrones H3 Res 9 Summary "
            f"(TOI={toi_name} | PROFILE={profile_id} | TILES={len(merged_tiles)} | FP={cache_info['fingerprint']} | "
            f"{total_rows:,} rows | {size_mb:.3f} MB ZSTD | {elapsed_s:.2f}s{ratio_str})\n{format_ascii_table(headers, rows)}"
        )
