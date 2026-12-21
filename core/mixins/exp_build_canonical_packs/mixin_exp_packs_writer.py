# core/mixins/exp_build_canonical_packs/mixin_exp_packs_writer.py

import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
import duckdb
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

DEFAULT_ATTRIBUTION = "Overture Maps Foundation CDLA-2.0; OpenStreetMap ODbL-1.0; Public GTFS Operators"
SCHEMA_VERSION = "1.0.0"

CANONICAL_RES12_PACKS: Tuple[Tuple[str, str], ...] = (
    ("pack_spine_res12", "v_exp_pack_spine_res12"),
    ("pack_local_res12", "v_exp_pack_local_res12"),
    ("pack_magnets_res12_bool", "v_exp_pack_magnets_res12_bool"),
    ("pack_magnets_res12_pro", "v_exp_pack_magnets_res12_pro"),
    ("pack_magnets_res12_ent", "v_exp_pack_magnets_res12_ent"),
    ("pack_poles_hierarchy_res12", "v_exp_pack_poles_hierarchy_res12"),
    ("pack_gtfs_tt_res12_bool", "v_exp_pack_gtfs_tt_res12_bool"),
    ("pack_gtfs_tt_res12_mob", "v_exp_pack_gtfs_tt_res12_mob"),
    ("pack_gtfs_tt_res12_full", "v_exp_pack_gtfs_tt_res12_full"),
)


class ExpPacksWriterMixin:
    """[REG-EXP-01] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-36] [GLOBAL-ARC-43] [GLOBAL-ARC-50] Partitioned territory writer with Z-Order chunking & KV_METADATA."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _build_territory_spine_table(self: Any, slug: str, terr_cfg: Mapping[str, Any], spine_table: str) -> int:
        """1. Materializes the filtered H3 res12 spine for one commercial territory (respecting include_unknown_admin & max_sample_cells)."""
        predicate = str(terr_cfg["filter_predicate_sql"]).strip()
        inc_unk = bool(terr_cfg["include_unknown_admin"])
        max_cells = int(terr_cfg["max_sample_cells"])
        unk_clause = "" if inc_unk else " AND qa_status_code <> 'QA_MISSING_ADMIN' AND country_iso2 <> 'UNKNOWN'"
        lim_clause = f" ORDER BY h3_res12 ASC LIMIT {max_cells}" if max_cells > 0 else ""
        try:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE {spine_table} AS "
                f"SELECT h3_res12, h3_res9, ox, oy FROM tmp_exp_spine_qa "
                f"WHERE ({predicate}){unk_clause}{lim_clause}"
            )
        except duckdb.Error as exc:
            tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-27] Failed territory predicate for '{slug}': {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        row = self.conn.execute(f"SELECT COUNT(*) FROM {spine_table}").fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    def _build_territory_poles_ref(self: Any, slug: str, terr_spine_tbl: str, out_ref_tbl: str, halo_km: float) -> int:
        """2. Builds poles_hierarchy_ref for a territory with external companion poles within halo_km marked is_external_halo_pole=TRUE."""
        halo_m = max(0.1, float(halo_km)) * 1000.0
        halo_d2 = halo_m * halo_m
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {out_ref_tbl} AS "
            f"WITH t_r9 AS (SELECT DISTINCT h3_res9 FROM {terr_spine_tbl}), "
            f"t_km AS (SELECT FLOOR(ox / 1000.0)::BIGINT AS kx, FLOOR(oy / 1000.0)::BIGINT AS ky, AVG(ox)::DOUBLE AS cx, AVG(oy)::DOUBLE AS cy "
            f"FROM {terr_spine_tbl} WHERE ox IS NOT NULL AND oy IS NOT NULL GROUP BY 1, 2), "
            f"t_grid AS (SELECT DISTINCT (FLOOR(cx / {halo_m})::BIGINT + dx.dx) AS gx, (FLOOR(cy / {halo_m})::BIGINT + dy.dy) AS gy, cx, cy "
            f"FROM t_km CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)), "
            f"ext_p AS (SELECT DISTINCT p.pole_id FROM tmp_exp_poles_src p LEFT JOIN t_r9 r ON p.pole_target_res9 = r.h3_res9 "
            f"JOIN t_grid g ON FLOOR(p.px / {halo_m})::BIGINT = g.gx AND FLOOR(p.py / {halo_m})::BIGINT = g.gy "
            f"WHERE r.h3_res9 IS NULL AND p.px IS NOT NULL AND p.py IS NOT NULL AND ((p.px - g.cx)*(p.px - g.cx) + (p.py - g.cy)*(p.py - g.cy)) <= {halo_d2}) "
            f"SELECT p.pole_id, p.country_iso2, p.municipality_name, p.pole_stratum_slug, p.pole_level_id, p.pole_elected_h3, p.pole_elected_h3_res, p.pole_selection_regime, "
            f"p.pole_gravity_loco_score, p.pole_entity_ring3_cnt, p.pole_target_res11, p.pole_target_res9, p.pole_target_res8, p.pole_lat, p.pole_lon, "
            f"(r.h3_res9 IS NULL)::BOOLEAN AS is_external_halo_pole FROM tmp_exp_poles_src p "
            f"LEFT JOIN t_r9 r ON p.pole_target_res9 = r.h3_res9 LEFT JOIN ext_p e ON p.pole_id = e.pole_id "
            f"WHERE r.h3_res9 IS NOT NULL OR e.pole_id IS NOT NULL ORDER BY p.pole_id ASC"
        )
        row = self.conn.execute(f"SELECT COUNT(*) FROM {out_ref_tbl}").fetchone()
        cnt = int(row[0]) if row and row[0] is not None else 0
        logger.debug("[REG-EXP-01] Territory '%s' poles_hierarchy_ref rows=%d (halo=%.1f km).", slug, cnt, halo_km)
        return cnt

    def _export_pack_zorder_chunked(
        self: Any,
        pack_id: str,
        view_name: str,
        terr_spine_tbl: str,
        out_dir: Path,
        contract: Dict[str, str],
        kv_meta: Dict[str, str],
        max_rows_per_file: int,
        chunk_threshold_mb: float,
        chunk_keys_tbl: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """3. Exports one canonical H3 res12 pack in Z-Order ZSTD with KV_METADATA and deterministic chunk splitting (> chunk_threshold_mb)."""
        out_dir.mkdir(parents=True, exist_ok=True)
        for old_p in out_dir.glob("part-*.parquet"):
            old_p.unlink(missing_ok=True)
        rg_size = int(self.config["global.parquet_row_group_size"])
        metric_crs = str(self.config["global.metric_crs"])
        for mk, mv in kv_meta.items():
            if "(" in mv or ")" in mv:
                tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-43] Forbidden parentheses in KV_METADATA '{mk}': {mv!r}"
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
        kv_sql = ", ".join(f"{k}: '{v.replace(chr(39), chr(39) * 2)}'" for k, v in kv_meta.items())
        cnt_row = self.conn.execute(f"SELECT COUNT(*) FROM {terr_spine_tbl}").fetchone()
        row_count = int(cnt_row[0]) if cnt_row and cnt_row[0] is not None else 0
        slug = out_dir.name.removeprefix("territory=")

        emitted: List[Path] = []
        need_chunk = row_count > max_rows_per_file and max_rows_per_file > 0 and chunk_threshold_mb <= 0.0
        if not need_chunk and row_count > max_rows_per_file > 0 and chunk_threshold_mb > 0.0:
            if row_count >= 10:
                decile_step = row_count // 10
                slice_len = min(10_000, decile_step)
                probe_filter = f"WHERE (rn % {decile_step}) < {slice_len} AND rn < {decile_step * 10}"
            else:
                probe_filter = ""
            probe_tmp = out_dir / f".{pack_id}.probe.tmp.{os.getpid()}.parquet"
            try:
                self.conn.execute(
                    f"COPY (WITH _r AS (SELECT h3_res12, (ROW_NUMBER() OVER (ORDER BY h3_res12 ASC) - 1) AS rn FROM {terr_spine_tbl}), "
                    f"_p AS (SELECT h3_res12 FROM _r {probe_filter}) "
                    f"SELECT v.* FROM {view_name} v SEMI JOIN _p ON v.h3_res12 = _p.h3_res12 ORDER BY v.h3_res12 ASC) "
                    f"TO '{probe_tmp.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size}, KV_METADATA {{{kv_sql}}})"
                )
                probe_bytes = probe_tmp.stat().st_size
                probe_rows = int(pq.read_metadata(probe_tmp.as_posix()).num_rows)
            except Exception as exc:
                tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-43] Failed stratified ZSTD probe on {out_dir.as_posix()}: {exc}"
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc
            finally:
                probe_tmp.unlink(missing_ok=True)
            if probe_rows > 0:
                est_total_mb = (probe_bytes / probe_rows) * row_count / 1048576.0
                if est_total_mb > chunk_threshold_mb * 1.10:
                    logger.info(
                        "[REG-EXP-01] Stratified ZSTD probe '%s/%s': est=%.1f MB > %.1f MB (1.10x %.1f MB, probe_rows=%d/%d) -> direct chunking.",
                        slug, pack_id, est_total_mb, chunk_threshold_mb * 1.10, chunk_threshold_mb, probe_rows, row_count,
                    )
                    need_chunk = True
        if not need_chunk:
            part0 = out_dir / "part-00000.parquet"
            tmp0 = out_dir / f".part-00000.tmp.{os.getpid()}.parquet"
            try:
                self.conn.execute(
                    f"COPY (SELECT v.* FROM {view_name} v SEMI JOIN {terr_spine_tbl} t ON v.h3_res12 = t.h3_res12 ORDER BY v.h3_res12 ASC) "
                    f"TO '{tmp0.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size}, KV_METADATA {{{kv_sql}}})"
                )
                size0_mb = tmp0.stat().st_size / 1048576.0
                if row_count > max_rows_per_file and max_rows_per_file > 0 and size0_mb > chunk_threshold_mb:
                    tmp0.unlink(missing_ok=True)
                    need_chunk = True
                else:
                    os.replace(tmp0, part0)
                    emitted.append(part0)
            except Exception as exc:
                tmp0.unlink(missing_ok=True)
                tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-43] Failed atomic ZSTD write on {part0.as_posix()}: {exc}"
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc

        if need_chunk:
            owned_chunk_tbl = chunk_keys_tbl is None
            eff_chunk_tbl = "tmp_exp_chunk_keys" if owned_chunk_tbl else chunk_keys_tbl
            exists = bool((self.conn.execute(f"SELECT COUNT(*) FROM duckdb_tables() WHERE temporary AND table_name = '{eff_chunk_tbl}'").fetchone() or (0,))[0])
            if owned_chunk_tbl or not exists:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE {eff_chunk_tbl} AS "
                    f"SELECT h3_res12, ((ROW_NUMBER() OVER (ORDER BY h3_res12 ASC) - 1) // {max_rows_per_file})::INTEGER AS c_idx "
                    f"FROM {terr_spine_tbl}"
                )
            n_chunks = (row_count + max_rows_per_file - 1) // max_rows_per_file
            try:
                for ci in range(n_chunks):
                    part_p = out_dir / f"part-{ci:05d}.parquet"
                    tmp_p = out_dir / f".part-{ci:05d}.tmp.{os.getpid()}.parquet"
                    try:
                        self.conn.execute(
                            f"COPY (SELECT v.* FROM {view_name} v JOIN {eff_chunk_tbl} k ON v.h3_res12 = k.h3_res12 "
                            f"WHERE k.c_idx = {ci} ORDER BY v.h3_res12 ASC) "
                            f"TO '{tmp_p.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size}, KV_METADATA {{{kv_sql}}})"
                        )
                        os.replace(tmp_p, part_p)
                        emitted.append(part_p)
                    except Exception as exc:
                        tmp_p.unlink(missing_ok=True)
                        tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-43] Failed atomic ZSTD chunk write on {part_p.as_posix()}: {exc}"
                        logger.error(tagged_msg)
                        raise RuntimeError(tagged_msg) from exc
            finally:
                if owned_chunk_tbl:
                    self.conn.execute(f"DROP TABLE IF EXISTS {eff_chunk_tbl}")

        records: List[Dict[str, Any]] = []
        for pq_path in emitted:
            ParquetContractValidator.validate_file(
                self.conn, pq_path, contract, require_misc=False, rule_tag="[REG-EXP-01]", metric_crs=metric_crs
            )
            meta = pq.read_metadata(pq_path.as_posix())
            records.append({
                "territory": slug,
                "pack_id": pack_id,
                "path": pq_path,
                "rows": int(meta.num_rows),
                "size_mb": round(pq_path.stat().st_size / 1048576.0, 4),
            })
        return records

    def export_all_territory_packs(
        self: Any,
        release_dir: Path,
        territories_cfg: Mapping[str, Any],
        columns_cfg: Mapping[str, Any],
        catalog_version: str,
        max_rows_per_file: int,
        chunk_threshold_mb: float,
        poles_halo_km: float,
        export_ref_fn: Optional[Callable[..., int]] = None,
    ) -> List[Dict[str, Any]]:
        """4. Loops over enabled territories to export all 9 canonical H3 res12 packs + poles_hierarchy_ref with KV_METADATA."""
        metric_crs = str(self.config["global.metric_crs"])
        rg_size = int(self.config["global.parquet_row_group_size"])
        validator = ParquetContractValidator(metric_crs=metric_crs)
        all_pack_ids = [pid for pid, _ in CANONICAL_RES12_PACKS] + ["poles_hierarchy_ref"]
        contracts = {pid: validator.get_contract(pid) for pid in all_pack_ids}
        pack_licenses: Dict[str, str] = {}
        for pid, ctr in contracts.items():
            tags = sorted({str(columns_cfg[c]["license_tag"]) for c in ctr if c in columns_cfg})
            pack_licenses[pid] = "+".join(tags) if tags else "CDLA_2_0"

        canonical_root = Path(release_dir) / "data" / "canonical"
        all_records: List[Dict[str, Any]] = []
        for slug, terr_cfg in territories_cfg.items():
            if not bool(terr_cfg["enabled"]):
                continue
            terr_spine_tbl = "tmp_exp_terr_spine"
            terr_poles_tbl = "tmp_exp_terr_poles_ref"
            terr_chunk_tbl = "tmp_exp_chunk_keys"
            terr_rows = self._build_territory_spine_table(slug, terr_cfg, terr_spine_tbl)
            logger.info("[REG-EXP-01] Exporting territory='%s' (%d H3 res12 cells)...", slug, terr_rows)
            try:
                shared_chunk_tbl = terr_chunk_tbl if max_rows_per_file > 0 and terr_rows > max_rows_per_file else None
                for pack_id, view_name in CANONICAL_RES12_PACKS:
                    kv_meta = {
                        "attribution": DEFAULT_ATTRIBUTION,
                        "license": pack_licenses[pack_id],
                        "schema_version": SCHEMA_VERSION,
                        "catalog_version": catalog_version,
                    }
                    pack_dir = canonical_root / pack_id / f"territory={slug}"
                    all_records.extend(
                        self._export_pack_zorder_chunked(
                            pack_id=pack_id, view_name=view_name, terr_spine_tbl=terr_spine_tbl,
                            out_dir=pack_dir, contract=contracts[pack_id], kv_meta=kv_meta,
                            max_rows_per_file=max_rows_per_file, chunk_threshold_mb=chunk_threshold_mb,
                            chunk_keys_tbl=shared_chunk_tbl,
                        )
                    )
                self._build_territory_poles_ref(slug, terr_spine_tbl, terr_poles_tbl, poles_halo_km)
                ref_dir = canonical_root / "poles_hierarchy_ref" / f"territory={slug}"
                ref_dir.mkdir(parents=True, exist_ok=True)
                ref_pq = ref_dir / "poles_hierarchy_ref.parquet"
                if export_ref_fn is not None:
                    export_ref_fn(self.conn, terr_poles_tbl, ref_pq, contracts["poles_hierarchy_ref"])
                ref_kv = {
                    "attribution": DEFAULT_ATTRIBUTION,
                    "license": pack_licenses["poles_hierarchy_ref"],
                    "schema_version": SCHEMA_VERSION,
                    "catalog_version": catalog_version,
                }
                kv_sql = ", ".join(f"{k}: '{v.replace(chr(39), chr(39) * 2)}'" for k, v in ref_kv.items())
                tmp_ref = ref_dir / f".poles_hierarchy_ref.tmp.{os.getpid()}.parquet"
                try:
                    self.conn.execute(
                        f"COPY (SELECT * FROM {terr_poles_tbl} ORDER BY pole_id ASC) "
                        f"TO '{tmp_ref.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size}, KV_METADATA {{{kv_sql}}})"
                    )
                    os.replace(tmp_ref, ref_pq)
                except Exception as exc:
                    tmp_ref.unlink(missing_ok=True)
                    tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-43] Failed writing KV_METADATA on {ref_pq.as_posix()}: {exc}"
                    logger.error(tagged_msg)
                    raise RuntimeError(tagged_msg) from exc
                ParquetContractValidator.validate_file(
                    self.conn, ref_pq, contracts["poles_hierarchy_ref"],
                    require_misc=False, rule_tag="[REG-EXP-01]", metric_crs=metric_crs,
                )
                ref_meta = pq.read_metadata(ref_pq.as_posix())
                all_records.append({
                    "territory": slug, "pack_id": "poles_hierarchy_ref", "path": ref_pq,
                    "rows": int(ref_meta.num_rows), "size_mb": round(ref_pq.stat().st_size / 1048576.0, 4),
                })
            finally:
                self.conn.execute(f"DROP TABLE IF EXISTS {terr_spine_tbl}; DROP TABLE IF EXISTS {terr_poles_tbl}; DROP TABLE IF EXISTS {terr_chunk_tbl};")
        return all_records
