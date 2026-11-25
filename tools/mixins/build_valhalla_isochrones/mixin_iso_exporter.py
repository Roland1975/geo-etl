# tools/mixins/build_valhalla_isochrones/mixin_iso_exporter.py

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache import write_valhalla_cache_manifest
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
    ) -> Dict[str, Dict[str, Any]]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rg_size = int(config["global.parquet_row_group_size"])
        chunk_files = sorted(chunks_dir.glob("*.parquet"))
        tmp_out = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}.parquet"

        conn = get_duckdb_connection(config, context_id="build_valhalla_isochrones")
        try:
            parts: List[str] = []
            if chunk_files:
                glob_str = (chunks_dir / "*.parquet").as_posix().replace("'", "''")
                parts.append(
                    f"SELECT origin_h3::BIGINT AS origin_h3, origin_res::SMALLINT AS origin_res, "
                    f"target_res9::BIGINT AS target_res9, mode::VARCHAR AS mode, "
                    f"contour_min::SMALLINT AS contour_min FROM read_parquet('{glob_str}')"
                )
            if merge_existing and out_path.is_file() and selected_modes:
                out_esc = out_path.as_posix().replace("'", "''")
                modes_sql = ", ".join("'" + str(m).replace("'", "''") + "'" for m in selected_modes)
                parts.append(
                    f"SELECT origin_h3::BIGINT AS origin_h3, origin_res::SMALLINT AS origin_res, "
                    f"target_res9::BIGINT AS target_res9, mode::VARCHAR AS mode, "
                    f"min_contour_min::SMALLINT AS contour_min FROM read_parquet('{out_esc}') "
                    f"WHERE mode NOT IN ({modes_sql})"
                )

            if not parts:
                union_sql = (
                    "SELECT CAST(NULL AS BIGINT) AS origin_h3, CAST(NULL AS SMALLINT) AS origin_res, "
                    "CAST(NULL AS BIGINT) AS target_res9, CAST(NULL AS VARCHAR) AS mode, "
                    "CAST(NULL AS SMALLINT) AS contour_min WHERE FALSE"
                )
            else:
                union_sql = " UNION ALL ".join(parts)

            tmp_esc = tmp_out.as_posix().replace("'", "''")
            with valhalla_cache_write_lock(out_path.parent):
                conn.execute(
                    f"COPY ("
                    f"SELECT origin_h3, origin_res, target_res9, mode, MIN(contour_min)::SMALLINT AS min_contour_min "
                    f"FROM ({union_sql}) GROUP BY origin_h3, origin_res, target_res9, mode "
                    f"ORDER BY mode ASC, origin_h3 ASC, target_res9 ASC"
                    f") TO '{tmp_esc}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {rg_size})"
                )
                contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
                ParquetContractValidator.validate_file(
                    conn, tmp_out, contract, require_misc=False, rule_tag="[REG-VAL-12]"
                )
                os.replace(tmp_out, out_path)

            final_esc = out_path.as_posix().replace("'", "''")
            stats_rows = conn.execute(
                f"SELECT mode, MIN(origin_res)::INTEGER, COUNT(DISTINCT origin_h3)::BIGINT, "
                f"COUNT(*)::BIGINT, ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) "
                f"FROM read_parquet('{final_esc}') GROUP BY mode ORDER BY mode ASC"
            ).fetchall()
            mode_stats: Dict[str, Dict[str, Any]] = {}
            for r in stats_rows:
                mode_stats[str(r[0])] = {
                    "origin_res": int(r[1]),
                    "origins": int(r[2]),
                    "rows": int(r[3]),
                    "avg_targets_per_origin": float(r[4] or 0.0),
                }
            return mode_stats
        except Exception as exc:
            tmp_out.unlink(missing_ok=True)
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Failed atomic export of {out_path.name}: {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        finally:
            conn.close()

    @staticmethod
    def verify_multimodal_gtfs_coverage(
        mode_stats: Dict[str, Dict[str, Any]],
        min_ratio: float,
    ) -> Optional[float]:
        if "transit" not in mode_stats or "pedestrian" not in mode_stats:
            return None
        tr = mode_stats["transit"]
        ped = mode_stats["pedestrian"]
        if int(tr["origins"]) <= 0 or int(ped["origins"]) <= 0:
            return None
        tr_avg = float(tr["avg_targets_per_origin"])
        ped_avg = float(ped["avg_targets_per_origin"])
        if ped_avg <= 0.0 or (tr_avg / ped_avg) <= float(min_ratio):
            tagged_msg = (
                f"[REG-VAL-10] [REG-VAL-12] Multimodal GTFS coverage degradation detected: "
                f"transit avg targets/origin ({tr_avg:.2f}) / pedestrian ({ped_avg:.2f}) <= {float(min_ratio):.2f}."
            )
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)
        return round(tr_avg / ped_avg, 2)

    @staticmethod
    def format_and_persist_manifest(
        cache_info: Dict[str, Any],
        toi_name: str,
        mode_stats: Dict[str, Dict[str, Any]],
        out_path: Path,
        elapsed_s: float,
    ) -> str:
        total_rows = sum(int(v["rows"]) for v in mode_stats.values())
        size_mb = round(out_path.stat().st_size / (1024.0 * 1024.0), 3) if out_path.is_file() else 0.0
        ratio: Optional[float] = None
        if "transit" in mode_stats and "pedestrian" in mode_stats:
            p_avg = float(mode_stats["pedestrian"]["avg_targets_per_origin"])
            if p_avg > 0.0:
                ratio = round(float(mode_stats["transit"]["avg_targets_per_origin"]) / p_avg, 2)

        profile_id = str(cache_info["profile_id"]) if "profile_id" in cache_info else "unknown"
        gtfs_bundle_hash = str(cache_info["gtfs_bundle_hash"]) if "gtfs_bundle_hash" in cache_info else ""
        write_valhalla_cache_manifest(
            cache_info,
            {
                "valhalla_isochrones_res9": {
                    "file": out_path.name,
                    "toi": toi_name,
                    "profile_id": profile_id,
                    "gtfs_bundle_hash": gtfs_bundle_hash,
                    "total_rows": total_rows,
                    "size_mb": size_mb,
                    "elapsed_s": round(elapsed_s, 2),
                    "transit_vs_pedestrian_ratio": ratio,
                    "modes": mode_stats,
                }
            },
        )
        headers = ("Mode", "Origin_Res", "Origins", "Total_Rows", "Avg_Targets_Res9")
        rows: List[Tuple[str, ...]] = [
            (
                m,
                str(v["origin_res"]),
                f"{int(v['origins']):,}",
                f"{int(v['rows']):,}",
                f"{float(v['avg_targets_per_origin']):.2f}",
            )
            for m, v in sorted(mode_stats.items())
        ]
        table_txt = format_ascii_table(headers, rows)
        ratio_str = f" | transit/pedestrian={ratio:.2f}x" if ratio is not None else ""
        return (
            f"[REG-VAL-12] Offline Valhalla Isochrones H3 Res 9 Summary "
            f"(TOI={toi_name} | PROFILE={profile_id} | FP={cache_info['fingerprint']} | {total_rows:,} rows | "
            f"{size_mb:.3f} MB ZSTD | {elapsed_s:.2f}s{ratio_str})\n{table_txt}"
        )
