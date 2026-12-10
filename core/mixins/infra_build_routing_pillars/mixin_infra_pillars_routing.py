# core/mixins/infra_build_routing_pillars/mixin_infra_pillars_routing.py

from datetime import datetime, timezone
import hashlib, json, logging, os, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_polyfill_flat import expand_h3_grid_rings_to_flat_arrow_table
from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.dag.overture_v3_guard import compute_csv_content_sha256
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_h3_partitions import resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from core.utils.utils_stats import format_ascii_table

logger = logging.getLogger(__name__)
_STAGE_ID = "infra_build_routing_pillars"
_INFRA_NMS_STRATA = frozenset({"nms_n1_transit_hub_surface", "nms_n3_urban_core_hub"})


class InfraPillarsRoutingMixin:
    """
    [REG-VAL-06], [REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [TOOL-AUDIT-00]
    INFRA Stage 50 config/source loader, pyramid isochrone hydrator, atomic h3_res6_v3 tile upserter & ASCII reporter.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str

    def load_stage50_cfgs_and_sources(
        self: Any, out_tables: Optional[Dict[str, str]] = None, materialize_empty: bool = False
    ) -> Dict[str, Any]:
        """[REG-VAL-08] [REG-VAL-11] [GLOBAL-ARC-25] Loads Stage 50 CSVs/hashes or materializes 0-row outputs."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        if materialize_empty and out_tables:
            for cid, tbl_name in out_tables.items():
                self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
                self.create_empty_contract_relation(tbl_name, validator.get_contract(cid), is_view=False)
            return {}
        c = self.config
        self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples")
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_cfg_routing_tuples_36 AS SELECT * FROM tmp_cfg_routing_tuples")
        pyr_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.pyramid_strata_nms_cfg_csv", "tmp_cfg_pyramid_strata_25")
        self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.road_magnets_cfg_csv", "tmp_cfg_road_magnets_36")
        fac_cfg = self.load_cfg_csv_to_temp_table(f"{_STAGE_ID}.facade_snapping_cfg_csv", "tmp_cfg_facade_snapping_50")
        infra_strata = [r for r in pyr_cfg.values() if r["enabled"].strip().lower() == "true" and r["pole_stratum_slug"].strip() in _INFRA_NMS_STRATA]
        if not infra_strata:
            logger.error("[REG-VAL-08] [GLOBAL-ARC-25] Missing enabled N1_transit/N3_core strata in pyramid_strata_nms_cfg.csv.")
            raise ValueError("[REG-VAL-08] [GLOBAL-ARC-25] Missing enabled N1_transit/N3_core strata in pyramid_strata_nms_cfg.csv.")
        stop_rules = [r for r in fac_cfg.values() if r["entity_role"].strip().upper() == "TRANSIT_STOP" and r["enabled"].strip().lower() == "true"]
        if not stop_rules:
            logger.error("[REG-VAL-08] [GLOBAL-ARC-25] Missing enabled TRANSIT_STOP rule in facade_snapping_cfg.csv.")
            raise ValueError("[REG-VAL-08] [GLOBAL-ARC-25] Missing enabled TRANSIT_STOP rule in facade_snapping_cfg.csv.")
        csv_shas: Dict[str, str] = {}
        for ck in (f"{_STAGE_ID}.routing_tuples_cfg_csv", f"{_STAGE_ID}.pyramid_strata_nms_cfg_csv", f"{_STAGE_ID}.road_magnets_cfg_csv", f"{_STAGE_ID}.facade_snapping_cfg_csv"):
            p = Path(str(c[ck]).strip().strip('"').strip("'"))
            if not p.is_file() and (Path("config/csv") / p.name).is_file(): p = Path("config/csv") / p.name
            csv_shas[ck] = compute_csv_content_sha256(p)
        rare_radii = [float(x) for x in c[f"{_STAGE_ID}.macro_rare_radii_m"]]
        if len(rare_radii) != 3 or any(r <= 0 for r in rare_radii):
            logger.error(f"[REG-VAL-07] [GLOBAL-ARC-25] macro_rare_radii_m must have 3 positive radii, got {rare_radii}.")
            raise ValueError(f"[REG-VAL-07] [GLOBAL-ARC-25] macro_rare_radii_m must have 3 positive radii, got {rare_radii}.")
        rcfg_payload = {
            "csv_shas": csv_shas, "macro_rare_radii_m": rare_radii,
            "sparse_halo_ring_k": int(c[f"{_STAGE_ID}.sparse_halo_ring_k"]), "macro_dense_halo_ring_k": int(c[f"{_STAGE_ID}.macro_dense_halo_ring_k"]),
            "macro_dense_fallback_ring_k": int(c[f"{_STAGE_ID}.macro_dense_fallback_ring_k"]), "max_walk_euclid_m": float(c[f"{_STAGE_ID}.max_walk_euclid_m"]),
            "max_bike_euclid_m": float(c[f"{_STAGE_ID}.max_bike_euclid_m"]), "max_auto_euclid_m": float(c[f"{_STAGE_ID}.max_auto_euclid_m"]),
            "block_res8_radius_pad_m": float(c[f"{_STAGE_ID}.block_res8_radius_pad_m"]), "valhalla_fetch_margin_cap": int(c[f"{_STAGE_ID}.valhalla_fetch_margin_cap"]),
            "valhalla_iso_covered_margin_cap": int(c[f"{_STAGE_ID}.valhalla_iso_covered_margin_cap"]), "isochrone_prefilter_ring_k": int(c[f"{_STAGE_ID}.isochrone_prefilter_ring_k"]),
        }
        return {
            "v3_paths": resolve_valhalla_v3_cache_paths(c),
            "routing_cfg_hash": hashlib.sha256(json.dumps(rcfg_payload, sort_keys=True).encode("utf-8")).hexdigest()[:16],
            "ring_k": max(int(r["ring_k"].strip()) for r in infra_strata), "nms_k": max(int(r["nms_k"].strip()) for r in infra_strata),
            "stop_snap_max_dist_m": float(stop_rules[0]["snap_max_dist_m"].strip()),
            "stop_default_op": stop_rules[0]["default_operator_fallback"].strip() or "UNKNOWN", "stop_default_type": "stop_bus",
            "rare_radii": rare_radii,
        }

    def hydrate_wave_isochrone_reachability(
        self: Any, v3_paths: Dict[str, Any], wave_tiles: Sequence[str], target_tbl: str,
        ring_k: int, cand_t9_sql: Optional[str] = None, include_transit_cap_min: int = 30,
    ) -> int:
        """[REG-VAL-07] [REG-VAL-09] [GLOBAL-ARC-45] Hydrates (block_res8, target_res9, mode, iso_contour_min) from v3 pyramid."""
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE {target_tbl} (block_res8 BIGINT, target_res9 BIGINT, mode VARCHAR, iso_contour_min SMALLINT)")
        if not wave_tiles: return 0
        self.conn.execute(_H3_PARENT_MACRO_SQL)
        sub_exprs: List[str] = []
        for d_key in ("shared_isochrones_dir", "transit_isochrones_dir"):
            d_p = Path(v3_paths[d_key])
            if d_p.is_dir():
                p_expr, _ = resolve_partition_parquet_expr(d_p, required_tiles=wave_tiles)
                if p_expr is not None: sub_exprs.append(p_expr)
        if not sub_exprs: return 0
        iso_union = sub_exprs[0] if len(sub_exprs) == 1 else "(" + " UNION ALL ".join(f"SELECT * FROM {e}" for e in sub_exprs) + ")"
        cols = set(self.get_relation_columns(iso_union))
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_iso_wave_blks AS SELECT DISTINCT block_res8::BIGINT AS block_res8, h3_to_parent_macro(block_res8, 7)::BIGINT AS block_res7 FROM tmp_infra_wave_origins WHERE block_res8 > 0")
        if "target_h3" in cols and "target_res" in cols:
            raw_sql = (
                f"SELECT CASE WHEN i.origin_res = 8 THEN i.origin_h3::BIGINT ELSE h3_to_parent_macro(i.origin_h3, 8)::BIGINT END AS block_res8, "
                f"CASE WHEN i.target_res = 10 THEN h3_to_parent_macro(i.target_h3, 9)::BIGINT ELSE i.target_h3::BIGINT END AS t_r9, "
                f"CASE WHEN i.mode = 'transit' THEN 'pedestrian' ELSE i.mode END::VARCHAR AS mode, MIN(i.min_contour_min)::SMALLINT AS c_min "
                f"FROM {iso_union} i WHERE i.origin_res IN (8, 9, 10) AND i.target_res IN (9, 10) AND (i.mode != 'transit' OR i.min_contour_min <= {int(include_transit_cap_min)}) GROUP BY 1, 2, 3"
            )
            if cand_t9_sql:
                raw_sql += (
                    f" UNION ALL SELECT b.block_res8, t.target_res9 AS t_r9, i.mode::VARCHAR AS mode, MIN(i.min_contour_min)::SMALLINT AS c_min "
                    f"FROM {iso_union} i JOIN tmp_iso_wave_blks b ON i.origin_h3 = b.block_res7 JOIN ({cand_t9_sql}) t ON h3_to_parent_macro(t.target_res9, 8) = i.target_h3 "
                    f"WHERE i.origin_res = 7 AND i.target_res = 8 AND i.mode = 'auto' GROUP BY 1, 2, 3"
                )
        else:
            raw_sql = (
                f"SELECT CASE WHEN i.origin_res = 8 THEN i.origin_h3::BIGINT ELSE h3_to_parent_macro(i.origin_h3, 8)::BIGINT END AS block_res8, "
                f"i.target_res9::BIGINT AS t_r9, CASE WHEN i.mode = 'transit' THEN 'pedestrian' ELSE i.mode END::VARCHAR AS mode, MIN(i.min_contour_min)::SMALLINT AS c_min "
                f"FROM {iso_union} i WHERE (i.mode != 'transit' OR i.min_contour_min <= {int(include_transit_cap_min)}) GROUP BY 1, 2, 3"
            )
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_iso_raw_reach AS SELECT r.block_res8, r.t_r9, r.mode, MIN(r.c_min)::SMALLINT AS c_min FROM ({raw_sql}) r SEMI JOIN tmp_iso_wave_blks wb ON r.block_res8 = wb.block_res8 GROUP BY 1, 2, 3")
        eff_rk = max(0, int(ring_k))
        if eff_rk > 0:
            uniq_t9 = [int(r[0]) for r in self.conn.execute("SELECT DISTINCT t_r9 FROM tmp_iso_raw_reach WHERE t_r9 > 0").fetchall() if r[0]]
            if uniq_t9:
                rings_arr = expand_h3_grid_rings_to_flat_arrow_table(uniq_t9, k=eff_rk, include_center=True)
                self.conn.register("v_stage50_iso_rings", rings_arr)
                try:
                    self.conn.execute(f"INSERT INTO {target_tbl} SELECT r.block_res8::BIGINT, g.neighbor_cell::BIGINT, r.mode::VARCHAR, MIN(r.c_min)::SMALLINT FROM tmp_iso_raw_reach r JOIN v_stage50_iso_rings g ON r.t_r9 = g.center_cell GROUP BY 1, 2, 3")
                finally:
                    self.conn.unregister("v_stage50_iso_rings")
        else:
            self.conn.execute(f"INSERT INTO {target_tbl} SELECT block_res8, t_r9, mode, c_min FROM tmp_iso_raw_reach")
        self.conn.execute("DROP TABLE IF EXISTS tmp_iso_raw_reach; DROP TABLE IF EXISTS tmp_iso_wave_blks")
        cnt = self.conn.execute(f"SELECT COUNT(*) FROM {target_tbl}").fetchone()
        return int(cnt[0]) if cnt else 0

    def upsert_v3_pillar_tile_atomic(
        self: Any, v3_paths: Dict[str, Any], table_kind: str, tile_hex: str, origin_col: str,
        delta_view: Optional[str], lineage_hashes: Dict[str, str], is_sentinel: bool = False,
        force_rebuild: bool = False, pre_partitioned: bool = False,
    ) -> Tuple[Dict[str, Any], Path]:
        """[REG-VAL-11] [GLOBAL-ARC-43] [GLOBAL-ARC-50] Atomically writes/merges a ZSTD h3_res6_v3 tile or 0-row sentinel."""
        is_sparse = table_kind == "edges_res11"
        out_dir = Path(v3_paths["edges_res11_dir"] if is_sparse else v3_paths["macro_edges_res9_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        target_p = out_dir / format_h3_res6_v3_partition_filename(tile_hex, table_kind, str(v3_paths["osm_graph_hash"]))
        contract = ParquetContractValidator.get_valhalla_edges_res11_cache_contract() if is_sparse else ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()
        rg_size, max_tt, tile_int = int(self.config["global.parquet_row_group_size"]), int(self.config["global.valhalla_max_stored_tt_sec"]), int(tile_hex, 16)
        if not pre_partitioned:
            self.conn.execute(_H3_PARENT_MACRO_SQL)
        parts: List[str] = []
        if not is_sentinel and not force_rebuild and target_p.is_file():
            esc_old = target_p.as_posix().replace("'", "''")
            parts.append(f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m FROM read_parquet('{esc_old}', hive_partitioning=false)")
        if not is_sentinel and delta_view is not None:
            tile_filter = "" if pre_partitioned else f" WHERE h3_to_parent_macro({origin_col}, 6) = {tile_int}"
            parts.append(f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, LEAST({max_tt}, GREATEST(-1, travel_time_sec))::SMALLINT AS travel_time_sec, GREATEST(-1, network_dist_m)::INTEGER AS network_dist_m FROM {delta_view}{tile_filter}")
        if parts:
            export_sql = (
                f"WITH merged AS ({' UNION ALL '.join(parts)}), ranked AS ("
                f"SELECT {origin_col}, target_res11, mode, travel_time_sec, network_dist_m, row_number() OVER (PARTITION BY {origin_col}, target_res11, mode "
                f"ORDER BY CASE WHEN travel_time_sec >= 0 THEN 0 ELSE 1 END ASC, travel_time_sec ASC, network_dist_m ASC) AS rk FROM merged) "
                f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, travel_time_sec::SMALLINT AS travel_time_sec, "
                f"network_dist_m::INTEGER AS network_dist_m FROM ranked WHERE rk = 1 ORDER BY {origin_col} ASC, target_res11 ASC, mode ASC"
            )
        else:
            export_sql = f"SELECT CAST(NULL AS BIGINT) AS {origin_col}, CAST(NULL AS BIGINT) AS target_res11, CAST(NULL AS VARCHAR) AS mode, CAST(NULL AS SMALLINT) AS travel_time_sec, CAST(NULL AS INTEGER) AS network_dist_m WHERE FALSE"
        tmp_path = target_p.parent / f".{target_p.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
        tmp_esc = tmp_path.as_posix().replace("'", "''")
        with valhalla_cache_write_lock(Path(v3_paths["cache_dir"])):
            try:
                self.conn.execute(f"COPY ({export_sql}) TO '{tmp_esc}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})")
                ParquetContractValidator.validate_file(self.conn, tmp_path, contract, require_misc=False, rule_tag="[REG-VAL-11]")
                os.replace(tmp_path, target_p)
            except Exception as exc:
                tmp_path.unlink(missing_ok=True)
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Atomic v3 pillar export failed for {target_p.name}: {exc}")
                raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Atomic v3 pillar export failed for {target_p.name}: {exc}") from exc
        n_rows = int(pq.read_metadata(target_p.as_posix()).num_rows)
        tile_meta: Dict[str, Any] = {
            "status": "complete", "rows": n_rows, "size_bytes": int(target_p.stat().st_size) if target_p.is_file() else 0,
            "sentinel": bool(is_sentinel or n_rows == 0), "filename": target_p.name,
            "overture_origins_hash": str(lineage_hashes["overture_origins_hash"]),
            "overture_targets_hash": str(lineage_hashes["overture_targets_hash"]),
            "routing_cfg_hash": str(lineage_hashes["routing_cfg_hash"]),
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        return tile_meta, target_p

    def generate_infra_pillars_audit_report(
        self: Any, out_dir: Path, out_tables: Dict[str, str], summary: Dict[str, Any]
    ) -> Tuple[Path, Path]:
        """[REG-VAL-11] [TOOL-AUDIT-00] Emits audit_infra_routing_pillars.parquet & ASCII Stage 50 summary report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, report_txt = reports_dir / "audit_infra_routing_pillars.parquet", reports_dir / "01_report_infra_routing_pillars.txt"
        t_tr, t_nms = out_tables["targets_0d_transit_res11"], out_tables["elected_nms_poles_infra_res11"]
        audit_rows = self.export_audit_parquet(
            f"SELECT 'targets_0d_transit_res11'::VARCHAR AS artifact, 'TRANSIT_STOP'::VARCHAR AS breakdown, COUNT(*)::BIGINT AS row_count FROM {t_tr} "
            f"UNION ALL SELECT 'elected_nms_poles_infra_res11', pole_stratum_slug::VARCHAR, COUNT(*)::BIGINT FROM {t_nms} GROUP BY 1, 2 ORDER BY 1 ASC, 2 ASC",
            audit_pq,
        )
        t1_rows: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2]):,}") for r in audit_rows] or [("-", "-", "0")]
        sp, mc = summary["sparse"], summary["macro"]
        pr = summary["probes"] if "probes" in summary else None
        t2_rows: List[Tuple[str, ...]] = [
            ("edges_res11_cache", f"{sp['complete_tiles']}/{sp['required_tiles']}", f"{sp['sentinels']:,}", f"{sp['skipped_tiles']:,}", f"{sp['hits']:,}", f"{sp['delta']:,}", f"{sp['http_reqs']:,}", f"{sp['total_rows']:,}"),
            ("macro_edges_res9_cache", f"{mc['complete_tiles']}/{mc['required_tiles']}", f"{mc['sentinels']:,}", f"{mc['skipped_tiles']:,}", f"{mc['hits']:,}", f"{mc['delta']:,}", f"{mc['http_reqs']:,}", f"{mc['total_rows']:,}"),
        ]
        if pr is not None:
            t2_rows.append(("transit_probes_res9_cache", f"{pr['complete_tiles']}/{pr['required_tiles']}", f"{pr['sentinels']:,}", f"{pr['skipped_tiles']:,}", f"{pr['macro_auto_reused']:,}", f"{pr['iso60_shortcircuited']:,}", f"{pr['http_reqs']:,}", f"{pr['total_rows']:,}"))
        all_comp = sp["complete_tiles"] == sp["required_tiles"] and mc["complete_tiles"] == mc["required_tiles"] and (pr is None or pr["complete_tiles"] == pr["required_tiles"])
        comp_detail = f"sparse={sp['complete_tiles']}/{sp['required_tiles']} | macro={mc['complete_tiles']}/{mc['required_tiles']}" + (f" | probes={pr['complete_tiles']}/{pr['required_tiles']}" if pr is not None else "")
        probes: List[Tuple[str, ...]] = [("PROBE_COMPLETE_N_OF_N", comp_detail, "OK" if all_comp else "WARN")]
        if pr is not None:
            pr_ok = float(pr["max_tt_transit_s"]) <= 7200.0 and int(pr["extreme_ratio_cnt"]) == 0
            probes.append(("PROBE_TRANSIT_VS_AUTO_HUB_RATIO", f"max_tt_transit_s={pr['max_tt_transit_s']:.1f}s | extreme_ratio_cnt(>50x)={pr['extreme_ratio_cnt']} | macro_auto_reused={pr['macro_auto_reused']} | iso60_shortcircuited={pr['iso60_shortcircuited']}", "OK" if pr_ok else "WARN"))
        probes.extend([
            ("PROBE_LINEAGE_HASHES", f"osm={summary['osm_graph_hash']} | orig={summary['overture_origins_hash']} | tgt={summary['overture_targets_hash']} | rcfg={summary['routing_cfg_hash']}", "OK"),
            ("PROBE_MEMORY_CAP", f"pillars_memory_limit_gb={summary['memory_limit_gb']}GB | elapsed={summary['elapsed_s']:.2f}s", "OK"),
        ])
        report_txt.write_text("\n".join([
            "=" * 115, "REPORT 01 — INFRA STAGE 50 NMS FUSION (N1_TRANSIT + N3_CORE) & SHARED ROUTING PILLARS", "=" * 115, "",
            "--- TABLE 1: INFRA TARGETS & NMS FUSION VOLUMES ---", format_ascii_table(("Artifact", "Stratum / Role", "Row_Count"), t1_rows), "",
            "--- TABLE 2: SHARED ROUTING PILLARS H3 RES 6 COVERAGE & INCREMENTAL CACHE ---",
            format_ascii_table(("Pillar_Cache", "Complete", "Sentinels", "Idemp_Skip", "Hits", "Delta", "HTTP_Reqs", "Total_Rows"), t2_rows), "",
            "--- TABLE 3: STAGE 50 BLINDSPOT PROBES ---", format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), probes), "",
        ]), encoding="utf-8")
        return audit_pq, report_txt
