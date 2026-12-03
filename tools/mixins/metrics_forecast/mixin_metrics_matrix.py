# tools/mixins/metrics_forecast/mixin_metrics_matrix.py

from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow.parquet as pq

from config.settings import CONFIG
from core.utils.logging.crescendo_matrix_store import (
    CRESCENDO_AXES,
    CRESCENDO_PALIERS,
    VALID_CELL_STATUSES,
    reconcile_crescendo_matrix_from_runs,
    render_crescendo_markdown_report,
    upsert_crescendo_matrix_atomic,
)
from core.utils.utils_dag_routing import resolve_run_dir
from core.utils.utils_stats import format_ascii_table


class MetricsMatrixMixin:
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Manages the 3x4 Crescendo campaign matrix CLI, ASCII, and HTML views."""

    @staticmethod
    def apply_cell_override(
        cells: Sequence[Mapping[str, Any]],
        set_spec: str,
        metrics_dir: Optional[Path] = None,
        runs_dir: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        """[TOOL-DEVEX-09] Parses 'P1_A1:DONE:<run_id>' / 'P1_A2:TODO' overrides with Fail-Fast validation."""
        raw = str(set_spec).strip()
        if not raw:
            raise ValueError("[TOOL-DEVEX-09] Empty --set-cell specification: expected 'CELL_ID:DONE[:RUN_ID]' or 'CELL_ID:TODO'.")
        by_id: Dict[str, Dict[str, Any]] = {str(c["cell_id"]).strip().upper(): dict(c) for c in cells}
        runs_by_id: Dict[str, Dict[str, Any]] = {}
        if metrics_dir is not None and (Path(metrics_dir) / "run_metrics.parquet").is_file():
            for row in pq.read_table(Path(metrics_dir) / "run_metrics.parquet").to_pylist():
                runs_by_id[str(row["run_id"]).strip()] = row
        now_utc = datetime.now(timezone.utc).isoformat()
        tokens = [t.strip() for t in re.split(r"[,;]+", raw) if t.strip()]
        if not tokens:
            raise ValueError(f"[TOOL-DEVEX-09] Invalid --set-cell specification '{set_spec}': no valid tokens found.")
        for tok in tokens:
            parts = tok.split(":", 2)
            if len(parts) < 2:
                raise ValueError(f"[TOOL-DEVEX-09] Malformed --set-cell token '{tok}': expected 'CELL_ID:STATUS[:RUN_ID]'.")
            cid, st = parts[0].strip().upper(), parts[1].strip().upper()
            rid = parts[2].strip() if len(parts) == 3 else ""
            if cid not in by_id:
                raise ValueError(f"[TOOL-DEVEX-09] Unknown Crescendo cell_id '{cid}': expected one of {sorted(by_id.keys())}.")
            if st not in VALID_CELL_STATUSES:
                raise ValueError(f"[TOOL-DEVEX-09] Invalid status '{st}' for cell '{cid}': expected {VALID_CELL_STATUSES}.")
            cell = by_id[cid]
            cell["status"] = st
            cell["updated_at_utc"] = now_utc
            if rid:
                cell["run_id"] = rid
                if rid in runs_by_id:
                    rec = runs_by_id[rid]
                    for fld in ("active_toi", "overture_release", "drop_date", "valhalla_graph_hash", "cache_res6_hash"):
                        if fld in rec and str(rec[fld]).strip():
                            cell[fld] = str(rec[fld]).strip()
                    cell["res6_tiles_count"] = int(rec["res6_tiles_count"])
                    cell["res12_cells_count"] = int(rec["res12_cells_count"])
                    cell["wall_duration_s"] = round(float(rec["wall_duration_s"]), 4)
                if runs_dir is not None:
                    r_path: Optional[Path] = None
                    try:
                        r_path = resolve_run_dir(CONFIG, run_override=rid, runs_base_dir=Path(runs_dir))
                    except FileNotFoundError:
                        r_path = None
                    if r_path is not None and (r_path / "lineage_manifest.json").is_file():
                        try:
                            mf = json.loads((r_path / "lineage_manifest.json").read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            mf = {}
                        if isinstance(mf, dict):
                            for fld in ("active_toi", "overture_release", "drop_date", "tiles_hash", "valhalla_graph_hash", "cache_res6_hash"):
                                if fld in mf and mf[fld]:
                                    cell[fld] = str(mf[fld]).strip()
                            if "pinned_baseline_run" in mf and mf["pinned_baseline_run"]:
                                cell["baseline_run_id"] = str(mf["pinned_baseline_run"]).strip()
                            if "res6_scope" in mf and isinstance(mf["res6_scope"], list) and int(cell["res6_tiles_count"]) == 0:
                                cell["res6_tiles_count"] = len(mf["res6_scope"])
            elif st == "TODO":
                cell["run_id"] = ""
                cell["baseline_run_id"] = ""
        return sorted(by_id.values(), key=lambda c: (str(c["palier"]), str(c["axe"])))

    @staticmethod
    def format_matrix_ascii_table(cells: Sequence[Mapping[str, Any]]) -> str:
        """[TOOL-DEVEX-09] Formats the 12-cell Crescendo campaign matrix as a compact ASCII table."""
        ordered: List[Dict[str, Any]] = sorted([dict(c) for c in cells], key=lambda r: (str(r["palier"]), str(r["axe"])))
        done_cnt = sum(1 for c in ordered if str(c["status"]).upper() == "DONE")
        headers = ("Cell", "Status", "TOI", "Res6", "Res12", "Wall_s", "Release", "Drop", "Tiles_Hash", "Run_ID")
        rows: List[Tuple[str, ...]] = [
            (
                str(c["cell_id"]), str(c["status"]), str(c["active_toi"])[:22], str(int(c["res6_tiles_count"])),
                str(int(c["res12_cells_count"])), f"{float(c['wall_duration_s']):.1f}",
                str(c["overture_release"]) or "-", str(c["drop_date"]) or "-",
                (str(c["tiles_hash"])[:12] if str(c["tiles_hash"]) else "-"),
                (str(c["run_id"])[:36] if str(c["run_id"]) else "-"),
            )
            for c in ordered
        ]
        banner = f"=== CRESCENDO 3x4 CAMPAIGN MATRIX — PROGRESS: {done_cnt}/{len(ordered)} DONE ==="
        return f"{banner}\n{format_ascii_table(headers, rows)}"

    @staticmethod
    def build_matrix_html_section(cells: Sequence[Mapping[str, Any]]) -> str:
        """[TOOL-DEVEX-09] Builds a standalone dark-mode HTML section (zero external URLs) for the 3x4 matrix."""
        ordered: List[Dict[str, Any]] = sorted([dict(c) for c in cells], key=lambda r: (str(r["palier"]), str(r["axe"])))
        by_pa: Dict[Tuple[str, str], Dict[str, Any]] = {(str(c["palier"]), str(c["axe"])): c for c in ordered}
        done_cnt = sum(1 for c in ordered if str(c["status"]).upper() == "DONE")
        fallback_c: Dict[str, Any] = {"status": "TODO", "active_toi": "-", "res6_tiles_count": 0, "run_id": ""}
        grid_rows: List[str] = []
        for p in CRESCENDO_PALIERS:
            tds = [f"<td><strong>{html.escape(p)}</strong></td>"]
            for a in CRESCENDO_AXES:
                cell_g: Dict[str, Any] = by_pa[(p, a)] if (p, a) in by_pa else fallback_c
                st = str(cell_g["status"]).upper()
                bcls = "badge-done" if st == "DONE" else "badge-todo"
                sub = html.escape(f"{cell_g['active_toi']} ({int(cell_g['res6_tiles_count'])} Res6)")
                tds.append(f'<td><span class="{bcls}">{html.escape(st)}</span><div class="m-sub">{sub}</div></td>')
            grid_rows.append("<tr>" + "".join(tds) + "</tr>")
        detail_rows: List[str] = []
        for cell_d in ordered:
            st = str(cell_d["status"]).upper()
            bcls = "badge-done" if st == "DONE" else "badge-todo"
            detail_rows.append(
                "<tr>"
                f"<td><code>{html.escape(str(cell_d['cell_id']))}</code></td>"
                f'<td><span class="{bcls}">{html.escape(st)}</span></td>'
                f"<td>{html.escape(str(cell_d['active_toi']))}</td>"
                f"<td>{int(cell_d['res6_tiles_count'])}</td>"
                f"<td>{int(cell_d['res12_cells_count'])}</td>"
                f"<td>{float(cell_d['wall_duration_s']):.1f}s</td>"
                f"<td><code>{html.escape(str(cell_d['overture_release']) or '-')}</code></td>"
                f"<td><code>{html.escape(str(cell_d['drop_date']) or '-')}</code></td>"
                f"<td><code>{html.escape(str(cell_d['tiles_hash']) or '-')}</code></td>"
                f"<td><code>{html.escape(str(cell_d['run_id']) or '-')}</code></td>"
                "</tr>"
            )
        return (
            '<section class="matrix-section" id="crescendo-matrix">'
            f'<h2>Crescendo 3x4 Campaign Matrix ({done_cnt}/{len(ordered)} DONE)</h2>'
            '<table class="matrix-tbl"><thead><tr><th>Palier</th><th>A1 Spatial Scaling</th><th>A2 INFRA Renewal</th>'
            '<th>A3 Overture-Only</th><th>A4 End-to-End &amp; Replay</th></tr></thead>'
            f'<tbody>{"".join(grid_rows)}</tbody></table>'
            '<table class="matrix-tbl"><thead><tr><th>Cell</th><th>Status</th><th>TOI</th><th>Res6</th>'
            '<th>Res12</th><th>Wall</th><th>Overture</th><th>Drop</th><th>Tiles Hash</th><th>Run ID</th></tr></thead>'
            f'<tbody>{"".join(detail_rows)}</tbody></table></section>'
        )

    def run_metrics_matrix(
        self: Any,
        metrics_dir: Path,
        runs_dir: Path,
        set_cell: Optional[str] = None,
        out_md: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Reconciles, overrides, persists Parquet, and exports frozen Markdown."""
        m_dir, r_dir = Path(metrics_dir), Path(runs_dir)
        cells = reconcile_crescendo_matrix_from_runs(m_dir, r_dir)
        if set_cell is not None and str(set_cell).strip():
            cells = self.apply_cell_override(cells, set_cell, metrics_dir=m_dir, runs_dir=r_dir)
        pq_path = upsert_crescendo_matrix_atomic(m_dir, cells)
        eff_md = Path(out_md) if out_md is not None else (m_dir / "crescendo_matrix_report.md")
        md_path = render_crescendo_markdown_report(cells, eff_md)
        ascii_report = self.format_matrix_ascii_table(cells)
        return {
            "mode": "matrix", "metrics_dir": m_dir, "parquet_path": pq_path,
            "out_md": md_path, "cells": cells, "report": ascii_report,
        }
