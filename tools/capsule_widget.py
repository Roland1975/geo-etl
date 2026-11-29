# tools/capsule_widget.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple
import h3

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.udfs.udfs_h3_indexing import _CELL_TO_PARENT, _GRID_DISK
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_dag_routing import get_stage_dir_name
from core.utils.utils_execution import resolve_active_overture_release
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.capsule_widget import (
    WidgetHtmlRendererMixin,
    WidgetLayersExtractorMixin,
    WidgetRulesExplorerMixin,
    WidgetXrayExtractorMixin,
)

__all__ = ["CapsuleWidgetTool", "main"]


class CapsuleWidgetTool(
    WidgetHtmlRendererMixin,
    WidgetRulesExplorerMixin,
    WidgetXrayExtractorMixin,
    WidgetLayersExtractorMixin,
    BaseCLITool,
):
    """
    [TOOL-DEVEX-06], [GLOBAL-ARC-10], [GLOBAL-ARC-23], [GLOBAL-ARC-27] & [GLOBAL-ARC-35]
    Standalone CLI generating a self-contained offline dark-mode HTML5/SVG/JS explorer
    (EPSG:3035 vector layers, inter-stage 10..52 X-Ray & *_cfg.csv rules correlation).
    """

    def _resolve_focus_cell(self, conn: Any, idx_expr: str, focus_h3: Optional[str]) -> Tuple[int, int, List[int]]:
        """1. Resolves focus H3 cell (hex or BIGINT Res 9..12) or auto-elects highest density cell."""
        if focus_h3 is not None and focus_h3.strip():
            raw = focus_h3.strip()
            try:
                cell_int = int(raw, 10) if raw.isdigit() else int(raw, 16)
                cell_hex = hex(cell_int)[2:]
                valid_fn = h3.is_valid_cell if hasattr(h3, "is_valid_cell") else getattr(h3, "h3_is_valid")
                if cell_int <= 0 or not valid_fn(cell_hex):
                    raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Invalid focus_h3 cell '{raw}'.")
            except ValueError as e:
                raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Invalid focus_h3 cell '{raw}': {e}") from e
            res_fn = h3.get_resolution if hasattr(h3, "get_resolution") else getattr(h3, "h3_get_resolution")
            res = int(res_fn(cell_hex))
            if res < 9 or res > 12:
                raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] focus_h3 resolution must be 9..12, got {res} for '{raw}'.")
            r9_hex = cell_hex if res == 9 else str(_CELL_TO_PARENT(cell_hex, 9))
            r9_int = int(r9_hex, 16)
            row = conn.execute(
                f"SELECT h3_res12, h3_res9 FROM {idx_expr} WHERE h3_res{res} = {cell_int}::BIGINT "
                f"ORDER BY (COALESCE(n_bosa_units, 0) + COALESCE(n_pois, 0)) DESC, h3_res12 ASC LIMIT 1"
            ).fetchone()
            if row is None:
                raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] focus_h3 '{raw}' not found in Stage 21 super_magnet_index.")
            r12_int, r9_int = int(row[0]), int(row[1])
            disk = sorted(int(c, 16) for c in _GRID_DISK(hex(r9_int)[2:], 1))
            return r12_int, r9_int, disk

        row = conn.execute(
            f"SELECT h3_res12, h3_res9 FROM {idx_expr} "
            f"ORDER BY (COALESCE(n_bosa_units, 0) + COALESCE(n_pois, 0)) DESC, h3_res12 ASC LIMIT 1"
        ).fetchone()
        if row is None:
            raise ValueError("[TOOL-DEVEX-06] [GLOBAL-ARC-27] Stage 21 super_magnet_index is empty; cannot elect focus_h3.")
        r12_int, r9_int = int(row[0]), int(row[1])
        disk = sorted(int(c, 16) for c in _GRID_DISK(hex(r9_int)[2:], 1))
        return r12_int, r9_int, disk

    def _discover_widget_inputs(self, run_dir: Path) -> Dict[str, Any]:
        """2. Discovers mandatory Stage 21 Parquet (Fail-Fast) and optional Stages 10..52 + Overture contours."""
        s21_dir = run_dir / get_stage_dir_name(self.config, "build_daas_index_res12")
        pq_idx = s21_dir / "super_magnet_index.parquet"
        if not pq_idx.is_file():
            raise FileNotFoundError(
                f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Missing Stage 21 super_magnet_index.parquet in '{s21_dir.as_posix()}'."
            )
        inputs: Dict[str, Any] = {"magnet_index_expr": f"read_parquet('{pq_idx.as_posix()}')"}
        opt_specs = (
            ("road_topo_expr", "build_road_magnets_res12", "road_topology_res12.parquet"),
            ("division_lookup_expr", "build_road_magnets_res12", "division_lookup.parquet"),
            ("building_3d_expr", "snap_facade_entities_res12", "building_3d_bosa_res12.parquet"),
            ("magnet_features_expr", "snap_facade_entities_res12", "super_magnet_features.parquet"),
            ("poles_expr", "build_pyramid_poles_nms", "elected_nms_poles_res11.parquet"),
            ("targets_0d_expr", "prep_targets_0d_point", "targets_0d_point_res11.parquet"),
            ("targets_1d_expr", "prep_targets_1d_line", "targets_1d_line_res11.parquet"),
            ("targets_2d_s1_expr", "prep_targets_2d_single_street", "targets_2d_single_street.parquet"),
            ("targets_2d_sn_expr", "prep_targets_2d_multi_street", "targets_2d_multi_street.parquet"),
            ("tt_edges_expr", "backprop_tt_edges_res12", "res12_tt_edges.parquet"),
            ("tt_matrix_expr", "compute_tt_matrix_res12", "res12_tt_matrix.parquet"),
            ("wide_bool_expr", "build_wide_feature_table_res12", "wide_feature_bool_res12.parquet"),
            ("wide_count_expr", "build_wide_feature_table_res12", "wide_feature_count_res12.parquet"),
        )
        for key, stage_id, fname in opt_specs:
            p = run_dir / get_stage_dir_name(self.config, stage_id) / fname
            inputs[key] = f"read_parquet('{p.as_posix()}')" if p.is_file() else None

        s10_dir = run_dir / get_stage_dir_name(self.config, "build_entity_store")
        s12_dir = run_dir / get_stage_dir_name(self.config, "filter_entity_store")
        for theme in ("places_place", "buildings_building", "addresses_address", "base_land_use"):
            p10, p12 = s10_dir / f"{theme}.parquet", s12_dir / f"{theme}.parquet"
            inputs[f"stage10_{theme}"] = f"read_parquet('{p10.as_posix()}')" if p10.is_file() else None
            inputs[f"stage12_{theme}"] = f"read_parquet('{p12.as_posix()}')" if p12.is_file() else None

        inputs["div_l4_expr"], inputs["div_l5_expr"], inputs["country_env_expr"] = None, None, None
        if "global.overture_base_dir" in self.config and "ingest_overture_transit.overture_source_dataset" in self.config:
            ov_raw = str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'")
            ov_base = (self.root_dir / ov_raw) if (self.root_dir / ov_raw).is_dir() else Path(ov_raw)
            ds_name = str(self.config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
            try:
                rel_name = resolve_active_overture_release(self.config)
            except (FileNotFoundError, KeyError, ValueError):
                rel_name = ""
            derived_dir = ov_base / rel_name / ds_name / "derived" / "divisions" if rel_name else None
            if derived_dir is not None and derived_dir.is_dir():
                for key, cname in (
                    ("div_l4_expr", "division_L4_locality.parquet"),
                    ("div_l5_expr", "division_L5_neighborhood.parquet"),
                    ("country_env_expr", "country_envelopes.parquet"),
                ):
                    cp = derived_dir / cname
                    if cp.is_file():
                        inputs[key] = f"read_parquet('{cp.as_posix()}')"
        return inputs

    def execute(
        self,
        run_override: Optional[str] = None,
        out_override: Optional[str] = None,
        focus_h3: Optional[str] = None,
        runs_base_dir: Path = Path("data/runs"),
    ) -> Dict[str, Any]:
        """3. Extracts capsule layers/X-Ray/rules via DuckDB and writes standalone HTML5/SVG/JS widget."""
        inspector = InspectCapsuleTool(root_dir=self.root_dir, config=self.config)
        run_dir = inspector.resolve_run_dir(run_override, runs_base_dir=runs_base_dir, dag_name="iso")
        inputs = self._discover_widget_inputs(run_dir)
        metric_crs = str(self.config["global.metric_crs"]).strip().strip('"').strip("'")
        out_html = run_dir / "reports" / "capsule_widget.html"
        if out_override and out_override.strip():
            raw_out = Path(out_override.strip())
            out_html = raw_out if raw_out.is_absolute() else (self.root_dir / raw_out)

        conn = get_duckdb_connection(self.config, context_id="capsule_widget")
        try:
            register_core_spatial_udfs(conn)
            focus_r12, focus_r9, focus_disk = self._resolve_focus_cell(conn, inputs["magnet_index_expr"], focus_h3)
            layers = self.extract_admin_and_road_layers(conn, inputs, focus_disk, metric_crs)
            poles_targets = self.extract_poles_and_targets_layers(conn, inputs)
            h3_res9 = self.extract_h3_res9_grid_and_metrics(conn, inputs, metric_crs)
            h3_res12 = self.extract_focus_h3_res12_detail(conn, inputs, focus_disk, metric_crs)
            s10_12 = self.extract_stage10_to_12_trace(conn, inputs, focus_disk)
            s19_21 = self.extract_stage19_to_21_buildings_3d(conn, inputs, focus_disk)
            s37_onion = self.extract_stage37_tt_edges_and_onion(conn, inputs, h3_res12["r12_ids"])
            xray = self.assemble_xray_index(focus_r12, focus_r9, s10_12, s19_21, s37_onion, h3_res12)
            catalog = self.load_cfg_rules_catalog(run_dir)
            audits = self.load_capsule_audit_counters(conn, run_dir)
            rules_payload = self.build_rules_explorer_payload(self.correlate_rules_with_audits(catalog, audits))
        finally:
            conn.close()

        bb = h3_res9["bbox"] if h3_res9["bbox"] else layers["bbox"]
        pad_x = max(100, int((bb[2] - bb[0]) * 0.05))
        pad_y = max(100, int((bb[3] - bb[1]) * 0.05))
        viewbox = [bb[0] - pad_x, -(bb[3] + pad_y), max(200, (bb[2] - bb[0]) + 2 * pad_x), max(200, (bb[3] - bb[1]) + 2 * pad_y)]
        payload: Dict[str, Any] = {
            "meta": {"run_id": run_dir.name, "metric_crs": metric_crs, "focus_r12_hex": hex(focus_r12)[2:], "focus_r9_hex": hex(focus_r9)[2:]},
            "viewbox": viewbox,
            "layers": layers,
            "poles_targets": poles_targets,
            "h3_res9": {"cells": h3_res9["cells"], "variables": h3_res9["variables"]},
            "h3_res12": {"cells": h3_res12["cells"]},
            "xray": xray,
            "rules": rules_payload,
        }
        widget_path = self.render_widget_html(out_html, payload)
        size_mb = widget_path.stat().st_size / (1024.0 * 1024.0)
        summary_rows: List[Tuple[str, ...]] = [
            ("Run Capsule", run_dir.name),
            ("Focus H3 Res12 / Res9", f"{hex(focus_r12)[2:]} / {hex(focus_r9)[2:]}"),
            ("H3 Res9 / Res12 Focus", f"{len(h3_res9['cells'])} / {len(h3_res12['cells'])}"),
            ("Poles / Targets / Rules", f"{len(poles_targets['poles'])} / {len(poles_targets['targets'])} / {rules_payload['total_rules']}"),
            ("HTML Widget Size", f"{size_mb:.3f} MB -> {widget_path.as_posix()}"),
        ]
        print(f"=== CAPSULE WIDGET INTERACTIVE SVG EXPLORER — {run_dir.name} ===")
        print(format_ascii_table(("Metric", "Value"), summary_rows))
        return {"run_dir": run_dir, "widget_html": widget_path, "size_mb": size_mb, "payload": payload}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate standalone offline HTML5/SVG/JS explorer for an ISO Time Capsule.")
    parser.add_argument("--run", default=None, help="ISO Time Capsule run ID or directory path (defaults to latest ISO_*).")
    parser.add_argument("--out", default=None, help="Optional output HTML path override.")
    parser.add_argument("--focus-h3", default=None, help="Optional focus H3 cell (hex or BIGINT Res 9..12).")
    parser.add_argument("--runs-dir", default="data/runs", help="Base runs directory (default: data/runs).")
    args = parser.parse_args(argv)
    CapsuleWidgetTool().execute(run_override=args.run, out_override=args.out, focus_h3=args.focus_h3, runs_base_dir=Path(args.runs_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
