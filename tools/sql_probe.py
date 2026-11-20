# tools/sql_probe.py
# VERSION ID: 02

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple
import duckdb

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool

_UNBOUNDED_CROSS_JOIN_RE = re.compile(r"\bCROSS\s+JOIN\b(?!\s*\(\s*(?:VALUES|SELECT\s+unnest\(\[)|\s+tmp_cfg_)", re.IGNORECASE)
_SPATIAL_PAIRING_SCRIPTS = {
    "01_unify_targets_and_blocks.sql", "01_macro_parents_and_targets.sql", "01_local_nuisances_and_perimeters.sql",
    "01_transit_and_land_use_links.sql", "02_buildings_addresses_pois_links.sql",
}
_SPATIAL_GUARD_TOKENS = ("gx", "gy", "h3_res8", "block_res8", "ring_r9", "&&", "max_walk_d2", "max_bike_d2", "max_auto_d2")


class SqlProbeTool(BaseCLITool):
    """[GLOBAL-ARC-51] & [TOOL-DEVEX-06] Read-only SQL Plan Probe & Spatial Join Auditor (EXPLAIN FORMAT JSON under 4GB ceiling)."""

    def audit_static_sql_joins(self, sql_paths: Optional[List[Path]] = None) -> List[str]:
        targets = sql_paths if sql_paths is not None else sorted((self.root_dir / "core/sql").rglob("*.sql"))
        violations: List[str] = []
        for sf in targets:
            if not sf.is_file():
                continue
            clean_sql = "\n".join(re.sub(r"--.*$", "", ln) for ln in sf.read_text(encoding="utf-8", errors="replace").splitlines())
            if _UNBOUNDED_CROSS_JOIN_RE.search(clean_sql):
                violations.append(f"[GLOBAL-ARC-51] {sf.as_posix()}: forbidden unbounded CROSS JOIN detected.")
            if sf.name in _SPATIAL_PAIRING_SCRIPTS and not any(tok in clean_sql for tok in _SPATIAL_GUARD_TOKENS):
                violations.append(f"[GLOBAL-ARC-51] {sf.as_posix()}: missing spatial partitioning guard ({_SPATIAL_GUARD_TOKENS}).")
        return violations

    def _hydrate_stage_context(
        self, conn: duckdb.DuckDBPyConnection, proc: BaseProcessor, stage_id: str, run_dir: Optional[Path], sample_blocks: int = 0
    ) -> Dict[str, Any]:
        conn.execute("SET memory_limit='4GB'; SET threads=4;")
        for sfx in ("35", "36", "37", "38", "52"):
            proc.load_cfg_csv_to_temp_table("route_valhalla_sparse_res11.routing_tuples_cfg_csv", f"tmp_cfg_routing_tuples_{sfx}")
        proc.load_cfg_csv_to_temp_table("compute_tt_matrix_res12.wide_daas_kpis_cfg_csv", "tmp_cfg_wide_daas_kpis_38")
        proc.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_isochrone_tuples_52")
        V = ParquetContractValidator
        specs: Tuple[Tuple[str, str, str, Dict[str, str]], ...] = (
            ("origins_res11_expr", "origins_res11.parquet", "tmp_prb_orig", V.get_origins_res11_contract()),
            ("origin_map_expr", "origin_res12_to_res11_map.parquet", "tmp_prb_omap", V.get_origin_res12_to_res11_map_contract()),
            ("targets_0d_expr", "targets_0d_point_res11.parquet", "tmp_prb_t0d", V.get_targets_0d_point_res11_contract()),
            ("targets_1d_expr", "targets_1d_line_res11.parquet", "tmp_prb_t1d", V.get_targets_1d_line_res11_contract()),
            ("targets_2d_s1_expr", "targets_2d_single_street.parquet", "tmp_prb_t2s1", V.get_targets_2d_single_street_contract()),
            ("targets_2d_sn_expr", "targets_2d_multi_street.parquet", "tmp_prb_t2sn", V.get_targets_2d_multi_street_contract()),
            ("sparse_edges_expr", "sparse_edges_res11.parquet", "tmp_prb_sp", V.get_sparse_edges_res11_contract()),
            ("macro_edges_expr", "macro_edges_res9.parquet", "tmp_prb_mac", V.get_macro_edges_res9_contract()),
            ("probes_expr", "transit_hub_probes_res9.parquet", "tmp_prb_prb", V.get_transit_hub_probes_res9_contract()),
            ("tt_edges_expr", "res12_tt_edges.parquet", "tmp_prb_tte", V.get_tt_edges_res12_contract()),
            ("magnet_index_expr", "super_magnet_index.parquet", "tmp_prb_midx", V.get_super_magnet_index_contract()),
            ("magnet_features_expr", "super_magnet_features.parquet", "tmp_prb_mfeat", V.get_super_magnet_features_contract()),
            ("hw_targets_expr", "highway_access_targets.parquet", "tmp_prb_hw", V.get_highway_access_targets_contract()),
            ("nuisances_expr", "magnet_nuisances_res12.parquet", "tmp_prb_nuis", V.get_magnet_nuisances_res12_contract()),
            ("pyramid_scores_expr", "magnet_pyramid_scores_res12.parquet", "tmp_prb_pscr", V.get_magnet_pyramid_scores_res12_contract()),
            ("elected_poles_expr", "elected_nms_poles_res11.parquet", "tmp_prb_epol", V.get_elected_nms_poles_res11_contract()),
        )
        params: Dict[str, Any] = {}
        for param_key, pq_name, empty_view, contract in specs:
            matches = sorted(run_dir.rglob(pq_name)) if (run_dir and run_dir.is_dir()) else []
            if matches:
                params[param_key] = f"read_parquet('{matches[0].as_posix()}')"
            else:
                proc.create_empty_contract_relation(empty_view, contract, is_view=True)
                params[param_key] = empty_view
        if sample_blocks > 0:
            base_orig = params["origins_res11_expr"]
            conn.execute(
                f"CREATE OR REPLACE TEMP VIEW v_sampled_origins_res11 AS SELECT * FROM {base_orig} "
                f"WHERE COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8)) IN ("
                f"SELECT COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8)) FROM {base_orig} GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT {int(sample_blocks)})"
            )
            params["origins_res11_expr"] = "v_sampled_origins_res11"
            conn.execute(f"CREATE OR REPLACE TEMP VIEW v_sampled_origin_map AS SELECT * FROM {params['origin_map_expr']} WHERE origin_res11 IN (SELECT origin_res11 FROM v_sampled_origins_res11)")
            params["origin_map_expr"] = "v_sampled_origin_map"
            conn.execute(f"CREATE OR REPLACE TEMP VIEW v_sampled_tt_edges AS SELECT * FROM {params['tt_edges_expr']} LIMIT 50000")
            params["tt_edges_expr"] = "v_sampled_tt_edges"
        conn.execute("CREATE OR REPLACE TEMP VIEW v_sparse_valhalla_raw AS SELECT 0::BIGINT AS origin_res11, 0::BIGINT AS target_res11, 'auto'::VARCHAR AS mode, 0::INTEGER AS travel_time_sec, 0::INTEGER AS network_dist_m WHERE 1=0")
        conn.execute("CREATE OR REPLACE TEMP VIEW v_macro_valhalla_raw AS SELECT 0::BIGINT AS parent_res9, 0::BIGINT AS target_res11, 'auto'::VARCHAR AS mode, 0::INTEGER AS travel_time_sec, 0::INTEGER AS network_dist_m WHERE 1=0")
        conn.execute("CREATE OR REPLACE TEMP VIEW v_macro_tc_probes AS SELECT 0::BIGINT AS parent_res9, 0::INTEGER AS tt_transit_hub_s, 0::INTEGER AS tt_auto_hub_s, 1.0::DOUBLE AS tc_vs_car_ratio, 1000::INTEGER AS d_auto_m WHERE 1=0")
        c = self.config
        w_key = f"{stage_id}.max_walk_euclid_m" if f"{stage_id}.max_walk_euclid_m" in c else "route_valhalla_sparse_res11.max_walk_euclid_m"
        b_key = f"{stage_id}.max_bike_euclid_m" if f"{stage_id}.max_bike_euclid_m" in c else "route_valhalla_sparse_res11.max_bike_euclid_m"
        a_key = f"{stage_id}.max_auto_euclid_m" if f"{stage_id}.max_auto_euclid_m" in c else "route_valhalla_sparse_res11.max_auto_euclid_m"
        params.update({
            "max_walk_d2": float(c[w_key]) ** 2, "max_bike_d2": float(c[b_key]) ** 2, "max_auto_d2": float(c[a_key]) ** 2,
            "out_sparse_table": "tmp_prb_out_sparse", "out_macro_edges_table": "tmp_prb_out_macro", "out_probes_table": "tmp_prb_out_probes",
            "out_edges_table": "tmp_prb_out_edges", "output_table_name": "tmp_prb_out_tt_mat",
            "oneway_detour_factor": float(c["compute_tt_matrix_res12.oneway_detour_factor"]),
            "offset_walk_mps": float(c["compute_tt_matrix_res12.offset_walk_speed_mps"]), "offset_bike_mps": float(c["compute_tt_matrix_res12.offset_bike_speed_mps"]),
            "offset_auto_mps": float(c["compute_tt_matrix_res12.offset_auto_speed_mps"]), "transit_wait_penalty_sec": int(c["compute_tt_matrix_res12.transit_wait_penalty_sec"]),
            "transit_tram_rail_speed_mps": float(c["compute_tt_matrix_res12.transit_tram_rail_speed_mps"]), "transit_bus_speed_mps": float(c["compute_tt_matrix_res12.transit_bus_speed_mps"]),
            "max_edge_tt_sec": int(c["compute_tt_matrix_res12.max_edge_tt_sec"]), "circ_min_net_m": float(c["compute_tt_matrix_res12.circuity_min_net_dist_m"]),
            "circ_min_euclid_m": float(c["compute_tt_matrix_res12.circuity_min_euclid_m"]), "circ_max_euclid_m": float(c["compute_tt_matrix_res12.circuity_max_euclid_m"]),
            "circ_max_cap": float(c["compute_tt_matrix_res12.circuity_max_cap"]), "default_circ_walk": float(c["compute_tt_matrix_res12.default_circuity_walk"]),
            "hansen_beta": float(c["compute_tt_matrix_res12.hansen_gravity_beta"]), "max_food_tt_s": 900,
            "barrier_floor_m": float(c["compute_tt_matrix_res12.barrier_floor_m"]), "enclave_perim_max_m": float(c["compute_tt_matrix_res12.barrier_enclave_perim_max_m"]),
            "enclave_tt_min_s": int(c["compute_tt_matrix_res12.barrier_enclave_tt_min_s"]), "tot_res9": 1,
            "min_footprint_pct": float(c["build_wide_feature_table_res12.min_footprint_pct"]), "start_idx": 0, "end_idx": 4999,
            "r12_lo": 0, "r12_hi": 9223372036854775807, "m_name": "pedestrian", "max_sec": 900, "max_dist_m": 1500,
            "cnt_proj": "SUM(entity_weight) FILTER (WHERE min_tt <= 900 AND min_dist <= 1500)::INTEGER AS c0",
        })
        return params

    @staticmethod
    def _inspect_plan_nodes(nodes: List[Dict[str, Any]], label: str, ops: List[str], violations: List[str]) -> None:
        for node in nodes:
            name = str(node.get("name", "")).strip()
            if name:
                ops.append(name)
            children = node.get("children", [])
            if name == "CROSS_PRODUCT" and isinstance(children, list) and len(children) == 2:
                blob = json.dumps(node)
                cards = [
                    int(str(c.get("extra_info", {}).get("Estimated Cardinality", "0")).split()[0] or 0)
                    for c in children
                    if isinstance(c, dict) and str(c.get("extra_info", {}).get("Estimated Cardinality", "0")).split()[0].isdigit()
                ]
                is_safe = (cards and min(cards) <= 64) or "COLUMN_DATA_SCAN" in blob or "is_rare_grp" in blob or "is_dense_grp" in blob
                if not is_safe:
                    violations.append(f"[GLOBAL-ARC-51] {label}: unbounded CROSS_PRODUCT in execution plan (cards={cards}).")
            if isinstance(children, list):
                SqlProbeTool._inspect_plan_nodes([c for c in children if isinstance(c, dict)], label, ops, violations)

    def probe_sql_explain(
        self, stage_id: str = "route_valhalla_sparse_res11", sql_path: Optional[Path] = None,
        run_override: Optional[str] = None, sample_blocks: int = 0, analyze: bool = False,
    ) -> Tuple[List[str], List[str]]:
        try:
            run_dir: Optional[Path] = InspectCapsuleTool(root_dir=self.root_dir, config=self.config).resolve_run_dir(run_override)
        except FileNotFoundError:
            run_dir = None
        stage_sql_dir = sql_path.parent if sql_path is not None else (self.root_dir / "core/sql" / stage_id)
        all_scripts = sorted(stage_sql_dir.glob("*.sql")) if stage_sql_dir.is_dir() else ([sql_path] if sql_path else [])
        target_set = {sql_path.resolve()} if sql_path is not None else {p.resolve() for p in all_scripts}
        conn = get_duckdb_connection(self.config, context_id=f"sql_probe_{stage_id}")
        try:
            proc = BaseProcessor(conn, config=self.config, load_spatial=True)
            params = self._hydrate_stage_context(conn, proc, stage_id, run_dir, sample_blocks=sample_blocks)
            summaries: List[str] = []
            violations: List[str] = []
            exp_kw = "EXPLAIN (ANALYZE, FORMAT JSON)" if analyze else "EXPLAIN (FORMAT JSON)"
            for sf in all_scripts:
                rendered = proc.render_sql(sf.read_text(encoding="utf-8"), **params)
                stmts = [s.strip() for s in rendered.split(";") if s.strip()]
                is_target = sf.resolve() in target_set
                for idx, stmt in enumerate(stmts, start=1):
                    if is_target:
                        raw_exp = conn.execute(f"{exp_kw} {stmt}").fetchall()
                        ops: List[str] = []
                        for _, plan_json_str in raw_exp:
                            parsed = json.loads(plan_json_str)
                            if isinstance(parsed, list):
                                self._inspect_plan_nodes(parsed, f"{sf.name}#{idx}", ops, violations)
                        summaries.append(f"{sf.name}#{idx}: ops={ops[:8]}")
                    if not (is_target and analyze):
                        conn.execute(stmt)
            return summaries, violations
        finally:
            conn.close()

    def execute(
        self, sql_override: Optional[str] = None, stage_override: Optional[str] = None,
        run_override: Optional[str] = None, sample_blocks: int = 0, analyze: bool = False,
    ) -> int:
        sql_p = Path(sql_override.strip()) if (sql_override and sql_override.strip()) else None
        stg = stage_override.strip() if (stage_override and stage_override.strip()) else (sql_p.parent.name if sql_p is not None else "route_valhalla_sparse_res11")
        static_v = self.audit_static_sql_joins([sql_p] if sql_p else None)
        summaries, plan_v = self.probe_sql_explain(stage_id=stg, sql_path=sql_p, run_override=run_override, sample_blocks=sample_blocks, analyze=analyze)
        print(f"=== 🧪 SQL PLAN PROBE: stage={stg} | sample_blocks={sample_blocks} | analyze={analyze} ===")
        for s in summaries:
            print(f"  [PLAN] {s}")
        for v in static_v + plan_v:
            print(f"  ❌ {v}")
        return 1 if (static_v or plan_v) else 0


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Probe SQL join plans and spatial partitioning guards.")
    parser.add_argument("--sql", type=str, default=None)
    parser.add_argument("--stage", type=str, default=None)
    parser.add_argument("--run", type=str, default=None)
    parser.add_argument("--sample-blocks", type=int, default=0)
    parser.add_argument("--analyze", action="store_true")
    args = parser.parse_args(argv)
    code = SqlProbeTool().execute(
        sql_override=args.sql, stage_override=args.stage, run_override=args.run,
        sample_blocks=int(args.sample_blocks), analyze=bool(args.analyze),
    )
    if code != 0:
        sys.exit(code)


__all__ = ["SqlProbeTool", "main"]

if __name__ == "__main__":
    main()
