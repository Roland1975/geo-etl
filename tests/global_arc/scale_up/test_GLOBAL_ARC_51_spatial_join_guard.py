# tests/global_arc/scale_up/test_GLOBAL_ARC_51_spatial_join_guard.py

import contextlib
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch
import h3

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from tools.sql_probe import SqlProbeTool, _SPATIAL_PAIRING_SCRIPTS


class TestGlobalArc51SpatialJoinGuard(ScaleUpSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-51] Validates static and EXPLAIN (FORMAT JSON) spatial/relational join guardrails
    across all core/sql/**/*.sql scripts and rejects unbounded CROSS/TRUE/comma JOINs.
    """

    def test_GLOBAL_ARC_51_spatial_and_relational_join_guard(self) -> None:
        probe = SqlProbeTool(root_dir=Path("."), config=self.config)
        static_violations = probe.audit_static_sql_joins()
        assert static_violations == [], (
            f"[GLOBAL-ARC-51] Static SQL join violations found: {static_violations}"
        )

        for fname, sql_txt in (
            ("bad_unbounded_cross.sql", "SELECT a.origin_res11, b.target_res11 FROM tbl_origins a CROSS JOIN tbl_targets b;\n"),
            ("bad_join_on_true.sql", "SELECT a.id, b.id FROM tbl_origins a JOIN tbl_targets b ON TRUE;\n"),
            ("bad_join_on_1eq1.sql", "SELECT a.id, b.id FROM tbl_origins a LEFT JOIN tbl_targets b ON 1 = 1;\n"),
            ("bad_comma_join.sql", "SELECT a.id, b.id FROM t1 a, t2 b WHERE a.x = b.x;\n"),
        ):
            bad_f = self.tmp_path / fname
            bad_f.write_text(sql_txt, encoding="utf-8")
            errs = probe.audit_static_sql_joins([bad_f])
            assert len(errs) == 1 and "[GLOBAL-ARC-51]" in errs[0], f"Expected violation for {fname}, got {errs}"

        allowed_values_sql = self.tmp_path / "allowed_values_cross.sql"
        allowed_values_sql.write_text(
            "SELECT a.id, dx.x FROM tbl_origins a CROSS JOIN (VALUES (-1), (0), (1)) dx(x);\n",
            encoding="utf-8",
        )
        assert probe.audit_static_sql_joins([allowed_values_sql]) == []

        for fname, sql_txt in (
            ("02_ov_targets_2d_and_nms_masses.sql", "SELECT a.id, b.id FROM tbl_origins a JOIN tbl_targets b ON a.id = b.id;\n"),
            ("99_custom_spatial.sql", "SELECT a.id, b.id FROM tbl_a a JOIN tbl_b b ON ST_DWithin(a.geometry, b.geometry, 50.0);\n"),
            ("98_gy_substring_bypass.sql", "SELECT a.entry_strategy, b.road_topology FROM tbl_a a JOIN tbl_b b ON ST_Intersects(a.geometry, b.geometry);\n"),
            ("97_multi_stmt_masking.sql", "SELECT h3_res8 FROM src;\nSELECT a.id, b.id FROM tbl_a a JOIN tbl_b b ON ST_DWithin(a.geometry, b.geometry, 50.0);\n"),
            ("96_multi_join_masking.sql", "SELECT a.id, b.id, c.id FROM tbl_a a JOIN tbl_b b ON a.h3_res8 = b.h3_res8 AND ST_DWithin(a.geometry, b.geometry, 50.0) JOIN tbl_c c ON ST_DWithin(a.geometry, c.geometry, 50.0);\n"),
        ):
            ug_f = self.tmp_path / fname
            ug_f.write_text(sql_txt, encoding="utf-8")
            guard_errs = probe.audit_static_sql_joins([ug_f])
            assert len(guard_errs) == 1 and "missing spatial partitioning guard" in guard_errs[0], (
                f"Expected spatial guard violation for {fname}, got {guard_errs}"
            )

        ops_cp: list[str] = []
        viol_cp: list[str] = []
        SqlProbeTool._inspect_plan_nodes(
            [{"name": "CROSS_PRODUCT", "children": [{"operator_cardinality": 200}, {"operator_cardinality": 300}]}],
            "test_cp#1", ops_cp, viol_cp, is_spatial=False,
        )
        assert len(viol_cp) == 1 and "unbounded CROSS_PRODUCT" in viol_cp[0]
        viol_nl: list[str] = []
        SqlProbeTool._inspect_plan_nodes(
            [{"name": "NESTED_LOOP_JOIN", "children": [{"operator_cardinality": 100}, {"operator_cardinality": 150}]}],
            "test_nl#1", [], viol_nl, is_spatial=True,
        )
        assert len(viol_nl) == 1 and "unbounded NESTED_LOOP_JOIN" in viol_nl[0]
        viol_ok: list[str] = []
        SqlProbeTool._inspect_plan_nodes(
            [{"name": "CROSS_PRODUCT", "children": [{"operator_cardinality": 3}, {"operator_cardinality": 500}]}],
            "test_ok#1", [], viol_ok, is_spatial=False,
        )
        assert viol_ok == []

        synth_run = self.tmp_path / "ISO_SYNTH_PROBE"
        r11_cells = sorted(h3.str_to_int(c) for c in h3.grid_disk(h3.latlng_to_cell(50.81, 4.35, 11), 5))[:70]
        r12_cells = sorted(h3.str_to_int(c) for c in h3.grid_disk(h3.latlng_to_cell(50.81, 4.35, 12), 5))[:70]
        v3 = ParquetContractValidator()
        for stg_key, pq_name, contract, rows in (
            ("overture_build_routing_targets", "ov_origins_res11.parquet", v3.get_contract("ov_origins_res11"), [{"origin_res11": c, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8))} for c in r11_cells]),
            ("prep_targets_0d_point", "targets_0d_point_res11.parquet", ParquetContractValidator.get_targets_0d_point_res11_contract(), [{"target_res11": c, "target_res12": r12_cells[i], "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8)), "tuple_slug": "'poi_bakery'", "entity_id": f"'e{i}'"} for i, c in enumerate(r11_cells)]),
            ("overture_build_morphology_store", "ov_road_magnets_res12.parquet", v3.get_contract("ov_road_magnets_res12"), [{"h3_res12": c, "h3_res11": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 11)), "h3_res10": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 10)), "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8))} for c in r12_cells]),
            ("overture_build_morphology_store", "ov_super_magnet_features.parquet", v3.get_contract("ov_super_magnet_features"), [{"h3_res12": c, "h3_res11": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 11)), "h3_res10": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 10)), "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8)), "entity_role": "'poi'", "entity_id": f"'p{i}'"} for i, c in enumerate(r12_cells)]),
            ("overture_build_morphology_store", "ov_highway_access_targets.parquet", v3.get_contract("ov_highway_access_targets"), [{"target_res12": c, "target_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "target_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8)), "target_slug": "'highway_motorway_onramp'" if i % 2 == 0 else "'highway_motorway_axis'", "entity_id": f"'hw_{i}'", "x_3812": str(3920000.0 + i * 10.0), "y_3812": str(3090000.0 + i * 10.0), "lon": "4.35", "lat": "50.81"} for i, c in enumerate(r12_cells)]),
        ):
            s_dir = synth_run / get_stage_dir_name(self.config, stg_key)
            s_dir.mkdir(parents=True, exist_ok=True)
            pq_tmp = self.given_parquet(f"tbl_synth_{pq_name.replace('.', '_')}", contract, rows, filename=f"synth_{pq_name}")
            (s_dir / pq_name).write_bytes(pq_tmp.read_bytes())

        sql_dirs = sorted(d.name for d in Path("core/sql").iterdir() if d.is_dir())
        existing_sql_names = {p.name for p in Path("core/sql").rglob("*.sql")}
        assert len(sql_dirs) == 17 and len(_SPATIAL_PAIRING_SCRIPTS) == 10 and "01_nodes_and_links.sql" not in _SPATIAL_PAIRING_SCRIPTS
        assert _SPATIAL_PAIRING_SCRIPTS.issubset(existing_sql_names), f"Dead scripts in _SPATIAL_PAIRING_SCRIPTS: {_SPATIAL_PAIRING_SCRIPTS - existing_sql_names}"

        per_stage: Dict[str, Tuple[List[str], List[str]]] = {}
        orig_explain = probe.probe_sql_explain
        def _rec_explain(*args: Any, **kwargs: Any) -> Tuple[List[str], List[str]]:
            res = orig_explain(*args, **kwargs)
            per_stage[str(kwargs["stage_id"] if "stage_id" in kwargs else args[0])] = res
            return res
        buf_all = io.StringIO()
        with patch.object(probe, "probe_sql_explain", side_effect=_rec_explain), contextlib.redirect_stdout(buf_all):
            assert probe.execute(stage_override="all", run_override=str(synth_run), sample_blocks=2) == 0
        assert len(per_stage) == 17
        for stg in ("overture_build_division_store", "overture_profile_territory_rules", "overture_build_morphology_store", "overture_build_routing_targets", "build_daas_index_res12", "build_pyramid_poles_nms", "prep_targets_0d_point", "backprop_tt_edges_res12", "compute_tt_matrix_res12", "build_wide_feature_table_res12"):
            summaries, viol = per_stage[stg]
            assert len(summaries) >= (5 if stg == "overture_profile_territory_rules" else 1) and viol == []
        out_all = buf_all.getvalue()
        for expected_plan in (
            "01_targets_0d_and_hygiene.sql#1",
            "01_gtfs_snapping_and_nuisances.sql#1",
            "01_nms_fusion_and_sparse_p3.sql#1",
            "01_transit_probes_iso60.sql#1",
            "01_nodes_and_links.sql#1",
            "01_address_and_residuals.sql#1",
            "02_building_3d_and_part_calibration.sql#1",
            "03_poi_chains_and_quality.sql#1",
            "01_ov_habitable_origins.sql#1",
            "02a_ov_snapping_and_3d.sql#1",
            "01_ov_roads_and_magnets.sql#1",
            "01_ov_origins_and_targets_0d_1d.sql#1",
        ):
            assert expected_plan in out_all, f"Missing Multi-DAG plan '{expected_plan}' in stage=all output."

        conn = get_duckdb_connection(self.config, context_id="test_arc51_ov_t1d")
        proc: Optional[BaseProcessor] = None
        try:
            proc = BaseProcessor(conn, config=self.config, load_spatial=True)
            params = probe._hydrate_stage_context(conn, proc, "overture_build_routing_targets", synth_run, sample_blocks=0)
            sql_01 = Path("core/sql/overture_build_routing_targets/01_ov_origins_and_targets_0d_1d.sql").read_text(encoding="utf-8")
            stmts_01 = [s.strip() for s in proc.render_sql(sql_01, **params).split(";") if s.strip()]
            conn.execute(stmts_01[0])
            stack: List[Dict[str, Any]] = []
            for _, p_str in conn.execute(f"EXPLAIN (FORMAT JSON) {stmts_01[3]}").fetchall():
                parsed = json.loads(p_str)
                stack.extend([parsed] if isinstance(parsed, dict) else [x for x in parsed if isinstance(x, dict)])
            hash_grid_joins = 0
            data_cross_products: List[Dict[str, Any]] = []
            while stack:
                node = stack.pop()
                op_name = str(node.get("name") or node.get("operator_type") or node.get("operator_name") or "").strip()
                children = [c for c in node.get("children", []) if isinstance(c, dict)]
                if op_name == "HASH_JOIN":
                    conds = json.dumps(node.get("extra_info", {}))
                    if "n_gx" in conds and "n_gy" in conds:
                        hash_grid_joins += 1
                elif op_name == "CROSS_PRODUCT":
                    child_names = {str(c.get("name") or c.get("operator_type") or c.get("operator_name") or "").strip() for c in children}
                    if "COLUMN_DATA_SCAN" not in child_names:
                        data_cross_products.append(node)
                stack.extend(children)
            assert hash_grid_joins >= 3, f"[GLOBAL-ARC-51] Expected >=3 HASH_JOIN on (n_gx, n_gy) in ov_t1d, got {hash_grid_joins}"
            assert data_cross_products == [], f"[GLOBAL-ARC-51] Data CROSS_PRODUCT found in ov_t1d: {data_cross_products}"
        finally:
            try:
                if proc is not None:
                    proc.cleanup()
            finally:
                conn.close()
