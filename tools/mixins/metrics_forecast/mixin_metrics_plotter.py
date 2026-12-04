# tools/mixins/metrics_forecast/mixin_metrics_plotter.py

import html
import json
import os
from pathlib import Path
import statistics
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.utils_config import load_toi_typology_catalog, parse_toi_ring_slug
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.metrics_forecast.mixin_metrics_forecaster import MetricsForecasterMixin

_BUCKET_STYLES: Tuple[Tuple[str, str, str], ...] = (("gtfs_compile", "gtfs_s", "#f0883e"), ("valhalla_build", "valhalla_s", "#f85149"), ("cache_res6", "cache_res6_s", "#a371f7"), ("overture", "overture_s", "#3fb950"), ("iso", "iso_s", "#58a6ff"))
_PROFILE_METRICS: Tuple[Tuple[str, str, str], ...] = (("cost_iso_s_per_res6", "s/Res6", "#58a6ff"), ("density_res12_per_res6", "Res12/Res6", "#3fb950"), ("ram_mb_per_res6", "RAM MB/Res6", "#f85149"), ("disk_mb_per_res6", "Disk MB/Res6", "#d29922"))
_PANEL_SPECS: Tuple[Tuple[str, str], ...] = (("spatial_linearity", "1. Spatial Linearity (Wall, CPU, RAM, Disk vs H3 Res 6)"), ("cost_bucket_scenarios", "2. Renewal Scenarios by Cost Bucket (Stacked Duration)"), ("border_convergence", "3. Border Effect Convergence (ring0..ring3)"), ("topological_profiles", "4. Topological Profiles (Normalized Unit Costs by TOI)"))
_BORDER_TARGET_TABLES: Tuple[str, ...] = ("res12_tt_matrix.parquet", "wide_feature_bool_res12.parquet")


class MetricsPlotterMixin:
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Builds series and standalone dark-mode HTML5/SVG scaling dashboards."""

    def build_chart_series(self: Any, run_rows: Sequence[Mapping[str, Any]], stage_rows: Sequence[Mapping[str, Any]], summary: Mapping[str, Any], target_info: Mapping[str, Any], border_data: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
        iso_ok = sorted(
            [r for r in run_rows if str(r["dag_name"]).strip().lower() == "iso" and str(r["status"]).strip().upper() == "SUCCESS" and int(r["res6_tiles_count"]) > 0],
            key=lambda r: (int(r["res6_tiles_count"]), str(r["ts_utc"]), str(r["run_id"])),
        )
        spatial_pts: List[Dict[str, Any]] = [{"run_id": str(r["run_id"]), "active_toi": str(r["active_toi"]).strip(), "res6_tiles_count": int(r["res6_tiles_count"]), "wall_duration_s": float(r["wall_duration_s"]), "cpu_time_s": float(r["cpu_time_s"]), "max_rss_mb": float(r["max_rss_mb"]), "valhalla_max_rss_mb": float(r["valhalla_max_rss_mb"]), "disk_output_mb": float(r["disk_output_mb"])} for r in iso_ok]
        slope, target_tiles = float(summary["metrics"]["cost_iso_s_per_res6"]["median"]), int(target_info["tiles_count"])
        max_x = max([int(p["res6_tiles_count"]) for p in spatial_pts] + [target_tiles, 1])
        matrix = MetricsForecasterMixin.build_four_scenarios_matrix(target_tiles, summary, scenario_filter="all")
        scenarios: List[Dict[str, Any]] = [{"scenario": str(row["scenario"]), "total_s": float(row["total_s"]), "total_h": float(row["total_h"]), "delta_vs_full_pct": float(row["delta_vs_full_pct"]), "buckets": {bkt: float(row["components"][ck]) for bkt, ck, _ in _BUCKET_STYLES}} for row in matrix]
        border_raw: List[Dict[str, Any]] = [{"k": int(it["k"]), "run_id": str(it["run_id"] if "run_id" in it else f"k{int(it['k'])}"), "exact_match_pct": float(it["exact_match_pct"]), "max_abs_diff": float(it["max_abs_diff"]), "worst_col": str(it["worst_col"] if "worst_col" in it else "-")} for it in (border_data or [])]
        border_pts = sorted(border_raw, key=lambda d: int(d["k"]))
        cfg_obj = getattr(self, "config", None)
        catalog = load_toi_typology_catalog(cfg_obj) if isinstance(cfg_obj, Mapping) else {}
        by_toi: Dict[str, List[Mapping[str, Any]]] = {}
        for r in iso_ok:
            toi = str(r["active_toi"]).strip()
            if toi:
                by_toi.setdefault(toi, []).append(r)
        profiles: List[Dict[str, Any]] = []
        for toi, grp in by_toi.items():
            typology = str(catalog[toi]["typology"]) if toi in catalog else "unclassified"
            if typology == "unclassified":
                try:
                    parsed = parse_toi_ring_slug(toi, cfg_obj if isinstance(cfg_obj, Mapping) else None)
                except ValueError:
                    parsed = None
                if parsed is not None and parsed[0] in catalog:
                    typology = str(catalog[parsed[0]]["typology"])
            profiles.append({"active_toi": toi, "typology": typology, "runs": len(grp), "cost_iso_s_per_res6": round(statistics.median(float(r["cost_iso_s_per_res6"]) for r in grp), 4), "density_res12_per_res6": round(statistics.median(float(r["res12_cells_count"]) / float(r["res6_tiles_count"]) for r in grp), 2), "ram_mb_per_res6": round(statistics.median(float(r["max_rss_mb"]) / float(r["res6_tiles_count"]) for r in grp), 2), "disk_mb_per_res6": round(statistics.median(float(r["disk_output_mb"]) / float(r["res6_tiles_count"]) for r in grp), 3)})
        profiles.sort(key=lambda d: (str(d["typology"]), str(d["active_toi"])))
        return {"meta": {"target_info": dict(target_info), "counts_by_dag": dict(summary["counts_by_dag"]), "metrics": dict(summary["metrics"]), "stage_buckets": dict(summary["stage_buckets"])}, "spatial_linearity": {"kind": "spatial_linearity", "points": spatial_pts, "slope_s_per_res6": slope, "target_tiles": target_tiles, "projection_line": [{"x": 0, "y": 0.0}, {"x": max_x, "y": round(slope * float(max_x), 2)}]}, "cost_bucket_scenarios": {"kind": "cost_bucket_scenarios", "scenarios": scenarios, "stage_buckets": dict(summary["stage_buckets"]), "stage_rows_count": len(stage_rows)}, "border_convergence": {"kind": "border_convergence", "points": border_pts}, "topological_profiles": {"kind": "topological_profiles", "profiles": profiles}}

    @staticmethod
    def _render_svg_chart_panel(chart_id: str, title: str, series_spec: Mapping[str, Any]) -> str:
        cid, esc_title, kind = html.escape(chart_id), html.escape(title), str(series_spec["kind"])
        x0, y0, pw, ph, y1, svg_h = 62.0, 26.0, 516.0, 198.0, 224.0, (370 if kind == "topological_profiles" else 300)
        elems: List[str] = [f'<rect x="0" y="0" width="640" height="{svg_h}" rx="8" fill="#161b22"/>']
        axes = f'<line x1="{x0}" y1="{y1}" x2="{x0 + pw}" y2="{y1}" stroke="#30363d"/><line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#30363d"/>'
        empty_txt = f'<text x="320" y="152" text-anchor="middle" fill="#8b949e" font-size="13">No data available for {esc_title}</text>'
        if kind == "spatial_linearity":
            pts = list(series_spec["points"])
            if not pts:
                elems.append(empty_txt)
            else:
                proj = list(series_spec["projection_line"])
                max_x, max_y = max(float(proj[-1]["x"]), max(float(p["res6_tiles_count"]) for p in pts), 1.0), max(float(proj[-1]["y"]), max(float(p["wall_duration_s"]) for p in pts), 1.0)
                px1, py1 = x0 + (float(proj[-1]["x"]) / max_x) * pw, y1 - (float(proj[-1]["y"]) / max_y) * ph
                elems.extend([axes, f'<line x1="{x0:.1f}" y1="{y1:.1f}" x2="{px1:.1f}" y2="{py1:.1f}" stroke="#58a6ff" stroke-width="2" stroke-dasharray="6,4"/>'])
                for col, clr in (("cpu_time_s", "#d29922"), ("max_rss_mb", "#f85149"), ("valhalla_max_rss_mb", "#a371f7"), ("disk_output_mb", "#79c0ff")):
                    cmax = max((float(p[col]) for p in pts), default=0.0)
                    if cmax > 0.0:
                        poly = " ".join(f"{x0 + (float(p['res6_tiles_count']) / max_x) * pw:.1f},{y1 - (float(p[col]) / cmax) * ph:.1f}" for p in pts)
                        elems.append(f'<polyline fill="none" stroke="{clr}" stroke-width="1.5" opacity="0.8" points="{poly}"/>')
                for p in pts:
                    cx, cy = x0 + (float(p["res6_tiles_count"]) / max_x) * pw, y1 - (float(p["wall_duration_s"]) / max_y) * ph
                    tip = html.escape(f"{p['active_toi']} ({p['res6_tiles_count']} Res6): wall={p['wall_duration_s']:.1f}s, cpu={p['cpu_time_s']:.1f}s, rss={p['max_rss_mb']:.0f}MB")
                    elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="#3fb950"><title>{tip}</title></circle>')
                elems.append(f'<text x="{x0}" y="250" fill="#8b949e" font-size="10">0</text><text x="{x0 + pw}" y="250" text-anchor="end" fill="#8b949e" font-size="10">{int(max_x)} Res6 tiles</text><text x="{x0 - 6}" y="{y0 + 8}" text-anchor="end" fill="#8b949e" font-size="10">{max_y:.0f}s</text><text x="62" y="282" fill="#3fb950" font-size="10">● Wall(s)</text><text x="128" y="282" fill="#58a6ff" font-size="10">-- Linear Proj</text><text x="220" y="282" fill="#d29922" font-size="10">— CPU(norm)</text><text x="308" y="282" fill="#f85149" font-size="10">— ETL RSS</text><text x="386" y="282" fill="#a371f7" font-size="10">— Val RSS</text><text x="462" y="282" fill="#79c0ff" font-size="10">— Disk</text>')
        elif kind == "cost_bucket_scenarios":
            scs = list(series_spec["scenarios"])
            max_tot = max((float(s["total_s"]) for s in scs), default=0.0)
            if not scs or max_tot <= 0.0:
                elems.append(empty_txt)
            else:
                elems.append(axes)
                slot, bw = pw / float(len(scs)), min(72.0, (pw / float(len(scs))) * 0.56)
                for i, sc in enumerate(scs):
                    bx, cur_y, sc_name = x0 + i * slot + (slot - bw) * 0.5, y1, str(sc["scenario"])
                    for bkt, _, clr in _BUCKET_STYLES:
                        val = float(sc["buckets"][bkt])
                        if val > 0.0:
                            bh = (val / max_tot) * ph
                            cur_y -= bh
                            elems.append(f'<rect x="{bx:.1f}" y="{cur_y:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{clr}"><title>{html.escape(f"{sc_name} / {bkt}: {val:.1f}s")}</title></rect>')
                    lbl = f"{sc['total_h']:.2f}h ({sc['delta_vs_full_pct']:+.0f}%)"
                    elems.append(f'<text x="{bx + bw * 0.5:.1f}" y="{max(cur_y - 5.0, 16.0):.1f}" text-anchor="middle" fill="#e6edf3" font-size="10">{html.escape(lbl)}</text><text x="{bx + bw * 0.5:.1f}" y="248" text-anchor="middle" fill="#8b949e" font-size="10">{html.escape(sc_name)}</text>')
                elems.append("".join(f'<text x="{62 + idx * 104}" y="282" fill="{clr}" font-size="10">■ {bkt}</text>' for idx, (bkt, _, clr) in enumerate(_BUCKET_STYLES)))
        elif kind == "border_convergence":
            bpts = list(series_spec["points"])
            if not bpts:
                elems.append(empty_txt)
            else:
                max_diff, n_b = max([float(p["max_abs_diff"]) for p in bpts] + [1e-6]), len(bpts)
                elems.append(f'<line x1="{x0}" y1="{y1}" x2="{x0 + pw}" y2="{y1}" stroke="#30363d"/><line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#3fb950"/><line x1="{x0 + pw}" y1="{y0}" x2="{x0 + pw}" y2="{y1}" stroke="#f85149"/>')
                coords_e: List[str] = []
                coords_d: List[str] = []
                for idx, p in enumerate(bpts):
                    px = x0 + (pw * 0.5 if n_b == 1 else (float(idx) / float(n_b - 1)) * pw)
                    ye, yd = y1 - (max(0.0, min(100.0, float(p["exact_match_pct"]))) / 100.0) * ph, y1 - (float(p["max_abs_diff"]) / max_diff) * ph
                    coords_e.append(f"{px:.1f},{ye:.1f}")
                    coords_d.append(f"{px:.1f},{yd:.1f}")
                    tip = html.escape(f"ring{p['k']} ({p['run_id']}): exact={p['exact_match_pct']:.2f}%, max_abs={p['max_abs_diff']:.4g}, worst={p['worst_col']}")
                    elems.append(f'<circle cx="{px:.1f}" cy="{ye:.1f}" r="4" fill="#3fb950"><title>{tip}</title></circle><circle cx="{px:.1f}" cy="{yd:.1f}" r="4" fill="#f85149"><title>{tip}</title></circle><text x="{px:.1f}" y="248" text-anchor="middle" fill="#8b949e" font-size="10">ring{p["k"]}</text><text x="{px:.1f}" y="262" text-anchor="middle" fill="#8b949e" font-size="9">{html.escape(str(p["worst_col"])[:14])}</text>')
                elems.append(f'<polyline fill="none" stroke="#3fb950" stroke-width="2" points="{" ".join(coords_e)}"/><polyline fill="none" stroke="#f85149" stroke-width="2" points="{" ".join(coords_d)}"/><text x="{x0 - 6}" y="{y0 + 8}" text-anchor="end" fill="#3fb950" font-size="10">100%</text><text x="{x0 + pw + 6}" y="{y0 + 8}" fill="#f85149" font-size="10">{max_diff:.3g}</text><text x="62" y="284" fill="#3fb950" font-size="10">● Exact Match (%)</text><text x="200" y="284" fill="#f85149" font-size="10">● Max Abs Diff</text>')
        else:
            profs = list(series_spec["profiles"])
            if not profs:
                elems.append(empty_txt)
            else:
                elems.append(axes)
                max_by_m = {mk: max([float(p[mk]) for p in profs] + [1e-9]) for mk, _, _ in _PROFILE_METRICS}
                slot, bw = pw / float(len(profs)), min(14.0, ((pw / float(len(profs))) * 0.72) / 4.0)
                for i, pr in enumerate(profs):
                    gx, lx, p_toi, p_typ = x0 + i * slot + (slot - bw * 4.0) * 0.5, x0 + i * slot + slot * 0.5, str(pr["active_toi"]), str(pr["typology"])
                    for j, (mk, mlbl, clr) in enumerate(_PROFILE_METRICS):
                        val = float(pr[mk])
                        bh = (val / max_by_m[mk]) * ph
                        elems.append(f'<rect x="{gx + j * bw:.1f}" y="{y1 - bh:.1f}" width="{max(bw - 1.0, 2.0):.1f}" height="{bh:.1f}" fill="{clr}"><title>{html.escape(f"{p_toi} [{p_typ}] {mlbl}: {val}")}</title></rect>')
                    elems.append(f'<text x="{lx:.1f}" y="236.0" text-anchor="end" transform="rotate(-35 {lx:.1f} 236.0)" fill="#8b949e" font-size="8.5">{html.escape(f"{p_toi[:12]} [{p_typ[:4]}]")}</text>')
                elems.append("".join(f'<text x="{62 + idx * 130}" y="{svg_h - 18}" fill="{clr}" font-size="10">■ {mlbl}</text>' for idx, (_, mlbl, clr) in enumerate(_PROFILE_METRICS)))
        return f'<section class="chart-card" id="panel-{cid}"><h2>{esc_title}</h2><svg id="svg-{cid}" viewBox="0 0 640 {svg_h}" role="img" aria-label="{esc_title}">{"".join(elems)}</svg></section>'

    def resolve_border_convergence_series(self: Any, border_runs_spec: Optional[str] = None, border_json_path: Optional[Path] = None, runs_base_dir: Optional[Path] = None, sample_size: int = 100) -> List[Dict[str, Any]]:
        if border_runs_spec is not None and str(border_runs_spec).strip():
            parsed: Dict[int, str] = {}
            for raw_tok in str(border_runs_spec).split(","):
                tok = raw_tok.strip()
                if not tok or ":" not in tok:
                    raise ValueError(f"[TOOL-DEVEX-09] Malformed --border-runs token '{raw_tok}': expected 'label:run_id'.")
                lbl, run_ref = (part.strip() for part in tok.split(":", 1))
                low = lbl.lower()
                k_val = 0 if low in ("ref", "k0") else (int(low[1:]) if low.startswith("k") and low[1:].isdigit() else -1)
                if k_val < 0 or not run_ref or k_val in parsed:
                    raise ValueError(f"[TOOL-DEVEX-09] Invalid or duplicate border ring entry '{raw_tok}' in --border-runs.")
                parsed[k_val] = run_ref
            if 0 not in parsed:
                raise ValueError("[TOOL-DEVEX-09] Missing required 'ref' (k=0) run in --border-runs.")
            cfg_obj = getattr(self, "config", None)
            base_runs = Path(runs_base_dir) if runs_base_dir is not None else (Path(str(cfg_obj["global.output_base_dir"]).strip().strip('"').strip("'")) if isinstance(cfg_obj, Mapping) and "global.output_base_dir" in cfg_obj else Path("data/runs"))
            inspector = InspectCapsuleTool(root_dir=getattr(self, "root_dir", Path(".")), config=cfg_obj)
            prev_dir = inspector.resolve_run_dir(parsed[0], runs_base_dir=base_runs)
            pinned_ids: Optional[List[int]] = None
            out_rows: List[Dict[str, Any]] = [{"k": 0, "run_id": prev_dir.name, "exact_match_pct": 100.0, "max_abs_diff": 0.0, "worst_col": "-"}]
            for k_val in sorted(k for k in parsed if k > 0):
                run_dir = inspector.resolve_run_dir(parsed[k_val], runs_base_dir=base_runs)
                _, common_all = inspector.compare_stage_tables(run_dir, prev_dir)
                common_tables = {k: v for k, v in common_all.items() if Path(k).name in _BORDER_TARGET_TABLES} or common_all
                cmp_res = inspector.compare_value_samples_100_rows(common_tables, sample_size=sample_size, sample_ids=pinned_ids)
                if pinned_ids is None and cmp_res["sample_h3_res12"]:
                    pinned_ids = [int(x) for x in cmp_res["sample_h3_res12"]]
                tbls = cmp_res["tables"]
                exact_pct = min((float(t["exact_match_pct"]) for t in tbls), default=100.0)
                max_abs = max((float(t["max_abs_diff"]) for t in tbls if t["max_abs_diff"] is not None), default=0.0)
                worst_col = "-" if (not tbls or (exact_pct >= 100.0 and max_abs == 0.0)) else str(min(tbls, key=lambda t: (float(t["exact_match_pct"]), -(float(t["max_abs_diff"]) if t["max_abs_diff"] is not None else -1.0), str(t["worst_col"])))["worst_col"])
                out_rows.append({"k": k_val, "run_id": run_dir.name, "exact_match_pct": round(exact_pct, 4), "max_abs_diff": round(max_abs, 6), "worst_col": worst_col})
                prev_dir = run_dir
            return out_rows
        if border_json_path is not None:
            p = Path(border_json_path)
            if not p.is_file():
                raise FileNotFoundError(f"[TOOL-DEVEX-09] Border convergence JSON not found: {p}")
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"[TOOL-DEVEX-09] Invalid border convergence JSON {p}: {exc}") from exc
            if not isinstance(payload, list) or not all(isinstance(it, Mapping) and all(req in it for req in ("k", "exact_match_pct", "max_abs_diff")) for it in payload):
                raise ValueError(f"[TOOL-DEVEX-09] Invalid border convergence schema in {p}: expected list of objects with k, exact_match_pct, max_abs_diff.")
            rows_json: List[Dict[str, Any]] = [{"k": int(it["k"]), "run_id": str(it["run_id"] if "run_id" in it else f"k{int(it['k'])}"), "exact_match_pct": float(it["exact_match_pct"]), "max_abs_diff": float(it["max_abs_diff"]), "worst_col": str(it["worst_col"] if "worst_col" in it else "-")} for it in payload]
            return sorted(rows_json, key=lambda d: int(d["k"]))
        return []

    @classmethod
    def render_metrics_charts_html(cls: Any, chart_series: Mapping[str, Any], out_path: Path, matrix_html: str = "") -> Path:
        meta, cnts, tgt = chart_series["meta"], chart_series["meta"]["counts_by_dag"], chart_series["meta"]["target_info"]
        panels = "\n".join(cls._render_svg_chart_panel(cid, title, chart_series[cid]) for cid, title in _PANEL_SPECS)
        doc = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>GEO ETL Metrics &amp; Scaling Dashboard</title><style>"
            "body{margin:0;padding:24px;background:#0d1117;color:#e6edf3;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}header{margin-bottom:20px;border-bottom:1px solid #30363d;padding-bottom:12px;}h1{margin:0 0 8px;font-size:20px;}"
            ".kpis{display:flex;flex-wrap:wrap;gap:12px;font-size:13px;color:#8b949e;}.kpi{background:#161b22;border:1px solid #30363d;border-radius:6px;padding:6px 10px;}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(560px,1fr));gap:16px;}"
            ".chart-card,.matrix-section{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:14px;}.chart-card h2,.matrix-section h2{margin:0 0 10px;font-size:14px;color:#e6edf3;}svg{width:100%;height:auto;display:block;}"
            ".matrix-section{margin-top:20px;}.matrix-tbl{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:14px;}.matrix-tbl th,.matrix-tbl td{border:1px solid #30363d;padding:6px 8px;text-align:left;}.matrix-tbl th{background:#21262d;color:#8b949e;}"
            ".badge-done{background:#238636;color:#fff;padding:2px 6px;border-radius:4px;font-weight:600;font-size:11px;}.badge-todo{background:#30363d;color:#8b949e;padding:2px 6px;border-radius:4px;font-weight:600;font-size:11px;}.m-sub{font-size:11px;color:#8b949e;margin-top:3px;}</style></head><body><header><h1>GEO ETL — Metrics Scaling &amp; Convergence Dashboard</h1>"
            f'<div class="kpis"><span class="kpi">Target: {html.escape(str(tgt["scope_label"]))} ({int(tgt["tiles_count"])} Res6)</span><span class="kpi">Runs: {int(cnts["total"])} (iso={int(cnts["iso"])}, infra={int(cnts["infra"])}, overture={int(cnts["overture"])})</span><span class="kpi">ISO Median: {float(meta["metrics"]["cost_iso_s_per_res6"]["median"]):.2f} s/Res6</span><span class="kpi">ETL Peak RAM: {float(meta["metrics"]["max_rss_mb"]["max"]):.1f} MB</span></div></header><main class="grid">{panels}</main>{matrix_html}</body></html>\n'
        )
        out_p = Path(out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.parent / f".{out_p.name}.tmp.{os.getpid()}"
        try:
            tmp_p.write_text(doc, encoding="utf-8")
            os.replace(tmp_p, out_p)
        except OSError as exc:
            tmp_p.unlink(missing_ok=True)
            raise RuntimeError(f"[TOOL-DEVEX-09] [GLOBAL-ARC-27] Failed writing charts HTML {out_p}: {exc}") from exc
        return out_p
