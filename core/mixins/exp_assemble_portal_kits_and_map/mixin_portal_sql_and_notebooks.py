# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_sql_and_notebooks.py

import html
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple
import duckdb
import h3
import numpy as np
import pyarrow.parquet as pq
import pyproj
from shapely import concave_hull, transform as shapely_transform
from shapely.geometry import MultiPoint, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

CONCAVE_HULL_BUFFER_M: float = 300.0
ASSET_SVG_FILENAMES: Tuple[str, ...] = (
    "01_layers_res12.svg", "02_crossborder_5_countries.svg", "03_gtfs_13_operators.svg",
    "04_scales_10m_175m.svg", "05_map_samples.svg", "06_build_vs_buy.svg",
)
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_SNOWFLAKE_ENTERPRISE_DDL_TOKENS: Tuple[str, ...] = ("PACK_MAGNETS_RES12_ENT", "PACK_GTFS_TT_RES12_FULL", "POLES_HIERARCHY_REF", "ENTERPRISE_FULL_SPATIAL_MART")


class PortalSqlAndNotebooksMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Renders portal-scoped SQL scripts, dual-vocation nbformat 4.5 notebooks, OGC:CRS84 territory features and portal SVGs."""

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def render_portal_sql_scripts(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]],
        templates: Mapping[str, Any], catalog_version: str, s3_bucket_uri: str, s3_region: str,
    ) -> List[Path]:
        """1. Writes portal-scoped SQL scripts (0 sql/ dir for datarade) and enforces H3, Enterprise DDL, qa_status_code and 0 banned CRS Fail-Fast."""
        schema_suffix = re.sub(r"[^A-Za-z0-9]+", "_", catalog_version).upper().strip("_")
        fmt_ctx = {"catalog_version": catalog_version, "schema_suffix": schema_suffix, "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region}
        written: List[Path] = []
        sql_tpls = templates["sql"]
        for portal, scope in portal_scopes.items():
            sql_files = tuple(scope["sql_files"])
            if not sql_files:
                continue
            sql_dir = Path(release_dir) / portal / "sql"
            sql_dir.mkdir(parents=True, exist_ok=True)
            for fname in sql_files:
                if fname not in sql_tpls:
                    raise KeyError(f"[REG-EXP-03] Missing SQL template '{fname}' in sql_and_notebook_templates.yaml.")
                rendered = str(sql_tpls[fname]).format(**fmt_ctx)
                if _BANNED_CRS_RE.search(rendered):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in rendered SQL '{fname}'.")
                if "qa_status_code" not in rendered:
                    raise ValueError(f"[REG-EXP-03] Missing qa_status_code filter in rendered SQL '{fname}'.")
                if fname == "snowflake_ddl_and_views.sql":
                    up = rendered.upper()
                    if "CREATE EXTERNAL TABLE" in up or "SECURE VIEW" not in up:
                        raise ValueError("[REG-EXP-03] Snowflake DDL must use Managed/Iceberg + SECURE VIEW and 0 CREATE EXTERNAL TABLE.")
                    missing_ent = [tok for tok in _SNOWFLAKE_ENTERPRISE_DDL_TOKENS if tok not in up]
                    if missing_ent:
                        raise ValueError(f"[REG-EXP-03] Snowflake DDL missing required Enterprise tables/views: {missing_ent}.")
                if fname == "snowflake_usage_examples.sql" and ("H3_LATLNG_TO_CELL(" not in rendered or "H3_LATLNG_TO_CELL_STRING(" not in rendered):
                    raise ValueError("[REG-EXP-03] Snowflake usage examples must demonstrate both H3_LATLNG_TO_CELL and H3_LATLNG_TO_CELL_STRING.")
                if fname == "carto_workflows_join.sql" and "CARTODB.H3_FROMGEOGPOINT(ST_GEOGPOINT(lon, lat), 12)" not in rendered:
                    raise ValueError("[REG-EXP-03] CARTO BigQuery SQL must enforce CARTODB.H3_FROMGEOGPOINT(ST_GEOGPOINT(lon, lat), 12).")
                out_p = sql_dir / fname
                tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.sql")
                tmp_p.write_text(rendered, encoding="utf-8")
                os.replace(tmp_p, out_p)
                written.append(out_p)
        return written

    def render_portal_notebooks(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]],
        templates: Mapping[str, Any], catalog_version: str,
    ) -> Dict[str, Any]:
        """2. Writes dual-vocation nbformat 4.5 notebooks: reports/qa_notebooks/executive_demo.ipynb + client notebooks on snowflake/databricks only."""
        rel_root = Path(release_dir)
        nb_tpls = templates["notebooks"]
        plan: List[Tuple[str, Path, Optional[str], Tuple[str, ...]]] = [
            ("executive_demo", rel_root / "reports" / "qa_notebooks", None, ("../../datarade/data/free_sample", "sample_01_address_grid_res12.parquet", "sample_06_neighborhood_res9.geoparquet")),
        ]
        for portal, scope in portal_scopes.items():
            for nb_key in scope["notebook_keys"]:
                req_paths = ("../data/delta", "../data/canonical") if nb_key == "quickstart_databricks" else ("../data/canonical",)
                plan.append((str(nb_key), rel_root / portal / "notebooks", portal, req_paths))

        qa_path: Optional[Path] = None
        client_nb_by_portal: Dict[str, List[Path]] = {}
        all_written: List[Path] = []
        for nb_key, target_dir, target_portal, req_tokens in plan:
            if nb_key not in nb_tpls:
                raise KeyError(f"[REG-EXP-03] Missing notebook template '{nb_key}' in sql_and_notebook_templates.yaml.")
            spec = nb_tpls[nb_key]
            fname = str(spec["filename"])
            cells_out: List[Dict[str, Any]] = []
            combined_src: List[str] = []
            for idx, cell_spec in enumerate(spec["cells"]):
                c_type = str(cell_spec["cell_type"]).strip()
                raw_src = str(cell_spec["source"]).replace("{catalog_version}", catalog_version)
                if _BANNED_CRS_RE.search(raw_src):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in notebook '{fname}'.")
                combined_src.append(raw_src)
                cell_obj: Dict[str, Any] = {"cell_type": c_type, "id": f"{nb_key}_cell_{idx}", "metadata": {}, "source": raw_src.splitlines(keepends=True)}
                if c_type == "code":
                    cell_obj["execution_count"], cell_obj["outputs"] = None, []
                cells_out.append(cell_obj)
            if not cells_out:
                raise ValueError(f"[REG-EXP-03] Notebook '{fname}' has 0 cells.")
            joined_src = "\n".join(combined_src)
            missing_toks = [tok for tok in req_tokens if tok not in joined_src]
            if missing_toks:
                raise ValueError(f"[REG-EXP-03] Notebook '{fname}' missing required relative data paths: {missing_toks}.")
            nb_doc = {
                "cells": cells_out,
                "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python", "version": "3.11"}},
                "nbformat": 4, "nbformat_minor": 5,
            }
            target_dir.mkdir(parents=True, exist_ok=True)
            out_p = target_dir / fname
            tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.ipynb")
            tmp_p.write_text(json.dumps(nb_doc, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp_p, out_p)
            all_written.append(out_p)
            if target_portal is None:
                qa_path = out_p
            else:
                client_nb_by_portal.setdefault(target_portal, []).append(out_p)
        return {"qa_notebook": qa_path, "client_notebooks": client_nb_by_portal, "all_notebooks": all_written}

    def build_territory_boundaries_geojson(
        self: Any, canonical_root: Path, rollups_root: Path, territories_cfg: Mapping[str, Mapping[str, Any]],
    ) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        """3. Computes SSOT 0-hole OGC:CRS84 territory polygon features (CCW via buffered shapely.concave_hull, 5-dec) and per-territory metrics."""
        features_by_slug: Dict[str, Dict[str, Any]] = {}
        metrics_by_slug: Dict[str, Dict[str, Any]] = {}
        metric_crs = str(self.config["global.metric_crs"]).strip().strip('"').strip("'")
        fwd_tf = pyproj.Transformer.from_crs("OGC:CRS84", metric_crs, always_xy=True)
        inv_tf = pyproj.Transformer.from_crs(metric_crs, "OGC:CRS84", always_xy=True)

        for slug, t_info in territories_cfg.items():
            if not bool(t_info["enabled"]):
                continue
            spine_dir = Path(canonical_root) / "pack_spine_res12" / f"territory={slug}"
            spine_parts = sorted(spine_dir.glob("part-*.parquet")) if spine_dir.is_dir() else []
            res12_cells, country_counts, res6_set = 0, {}, set()
            if spine_parts:
                glob_esc = (spine_dir / "part-*.parquet").as_posix().replace("'", "''")
                for c_iso, c_cnt in self.conn.execute(f"SELECT COALESCE(country_iso2, 'UNKNOWN'), COUNT(*)::BIGINT FROM read_parquet('{glob_esc}') GROUP BY 1").fetchall():
                    country_counts[str(c_iso)] = int(c_cnt)
                    res12_cells += int(c_cnt)
                for (r8_val,) in self.conn.execute(f"SELECT DISTINCT h3_res8::BIGINT FROM read_parquet('{glob_esc}') WHERE h3_res8 IS NOT NULL").fetchall():
                    res6_set.add(h3.cell_to_parent(h3.int_to_str(int(r8_val)), 6))

            r9_pq = Path(rollups_root) / "parquet" / "rollup_res9" / f"territory={slug}" / "rollup_res9.parquet"
            r8_pq = Path(rollups_root) / "parquet" / "rollup_res8" / f"territory={slug}" / "rollup_res8.parquet"
            res9_cells = int(pq.read_metadata(r9_pq.as_posix()).num_rows) if r9_pq.is_file() else 0
            res8_cells = int(pq.read_metadata(r8_pq.as_posix()).num_rows) if r8_pq.is_file() else 0
            canon_bytes = sum(
                int(pf.stat().st_size) for pdir in sorted(Path(canonical_root).iterdir())
                if pdir.is_dir() and (pdir / f"territory={slug}").is_dir()
                for pf in (pdir / f"territory={slug}").glob("*.parquet")
            )
            rollup_bytes = sum(int(rf.stat().st_size) for rf in Path(rollups_root).rglob(f"territory={slug}/*") if rf.is_file()) if Path(rollups_root).is_dir() else 0
            canon_mb, rollup_mb = round(canon_bytes / 1048576.0, 4), round(rollup_bytes / 1048576.0, 4)
            total_mb = round(canon_mb + rollup_mb, 4)

            r9_esc = r9_pq.as_posix().replace("'", "''") if r9_pq.is_file() else ""
            hull_pts: List[Tuple[float, float]] = [(float(lo), float(la)) for lo, la in self.conn.execute(f"SELECT DISTINCT lon::DOUBLE, lat::DOUBLE FROM read_parquet('{r9_esc}') WHERE lon IS NOT NULL AND lat IS NOT NULL").fetchall()] if r9_esc else []
            if len(hull_pts) < 3 and spine_parts:
                glob_esc = (spine_dir / "part-*.parquet").as_posix().replace("'", "''")
                hull_pts = [(float(lo), float(la)) for lo, la in self.conn.execute(f"SELECT DISTINCT lon::DOUBLE, lat::DOUBLE FROM read_parquet('{glob_esc}') WHERE lon IS NOT NULL AND lat IS NOT NULL").fetchall()]
            merged: Any = None
            if len(hull_pts) >= 3:
                cand = concave_hull(MultiPoint(hull_pts), ratio=(0.08 if len(hull_pts) < 5000 else 0.05), allow_holes=False)
                if cand is not None and not cand.is_empty and cand.geom_type in ("Polygon", "MultiPolygon"):
                    base_g = cand if cand.is_valid else cand.buffer(0)
                    merged_m = shapely_transform(base_g, lambda xy: np.column_stack(fwd_tf.transform(xy[:, 0], xy[:, 1]))).buffer(CONCAVE_HULL_BUFFER_M, quad_segs=6)
                    mx0, my0, mx1, my1 = merged_m.bounds
                    merged_m = merged_m.simplify(max(20.0, min(400.0, max(float(mx1) - float(mx0), float(my1) - float(my0)) * 0.0012)), preserve_topology=True)
                    merged = shapely_transform(merged_m, lambda xy: np.column_stack(inv_tf.transform(xy[:, 0], xy[:, 1])))
            if merged is None:
                fb_cells = sorted({h3.int_to_str(int(v)) for (v,) in self.conn.execute(f"SELECT DISTINCT h3_res9::BIGINT FROM read_parquet('{r9_esc}') WHERE h3_res9 IS NOT NULL").fetchall()}) if r9_esc else []
                fb_cells = fb_cells or sorted(res6_set)
                if fb_cells:
                    merged = unary_union([orient(Polygon(rg + [rg[0]]), sign=1.0) for hc in fb_cells for rg in ([(float(lon), float(lat)) for lat, lon in h3.cell_to_boundary(hc)],)])
            geom_obj: Any = None
            if merged is not None and not merged.is_empty:
                merged = merged if merged.is_valid else merged.buffer(0)
                parts = [merged] if merged.geom_type == "Polygon" else ([g for g in merged.geoms if g.geom_type == "Polygon"] if hasattr(merged, "geoms") else [])
                rings_5d = [rc + ([rc[0]] if rc[0] != rc[-1] else []) for part in parts if not part.is_empty for rc in ([[round(float(x), 5), round(float(y), 5)] for x, y in orient(Polygon(part.exterior), sign=1.0).exterior.coords],) if rc]
                rings_5d = [r for r in rings_5d if len(r) >= 4]
                geom_obj = {"type": "Polygon", "coordinates": [rings_5d[0]]} if len(rings_5d) == 1 else ({"type": "MultiPolygon", "coordinates": [[r] for r in rings_5d]} if len(rings_5d) > 1 else None)

            metrics_by_slug[slug] = {
                "territory_slug": slug, "display_name": str(t_info["display_name"]), "category": str(t_info["category"]),
                "coverage_completeness": str(t_info["coverage_completeness"]), "bounds_caveat_note": str(t_info["bounds_caveat_note"]),
                "res12_cells": res12_cells, "res9_cells": res9_cells, "res8_cells": res8_cells, "res6_tiles": len(res6_set),
                "country_counts": country_counts, "canonical_mb": canon_mb, "rollups_mb": rollup_mb, "total_zstd_mb": total_mb,
            }
            features_by_slug[slug] = {
                "type": "Feature",
                "properties": {
                    "territory_slug": slug, "display_name": str(t_info["display_name"]), "category": str(t_info["category"]),
                    "coverage_completeness": str(t_info["coverage_completeness"]), "crs": "OGC:CRS84",
                    "res12_cells": res12_cells, "res9_cells": res9_cells, "res8_cells": res8_cells,
                    "res6_tiles": len(res6_set), "total_zstd_mb": total_mb, "bounds_caveat_note": str(t_info["bounds_caveat_note"]),
                },
                "geometry": geom_obj,
            }
        return features_by_slug, metrics_by_slug

    def render_marketing_asset_svgs(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]], catalog: Mapping[str, Any], templates: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]], catalog_version: str, gtfs_count: int, s3_region: str,
    ) -> List[Path]:
        """4. Writes 5 light-mode B2B 1600x900 SVGs inside each {portal}/assets/ (20 total, explicit text font-family, XML+palette validated)."""
        corr: Mapping[str, Any] = territory_metrics["benelux_fr_de_corridor"] if "benelux_fr_de_corridor" in territory_metrics else {"res12_cells": 0, "res9_cells": 0, "country_counts": {}}
        r12_n, r9_n = int(corr["res12_cells"]), int(corr["res9_cells"])
        r12_s = f"{r12_n / 1e6:.2f}M" if r12_n >= 1_000_000 else (f"{r12_n / 1e3:.1f}K" if r12_n >= 1_000 else str(r12_n))
        r9_s = f"{r9_n / 1e6:.2f}M" if r9_n >= 1_000_000 else (f"{r9_n / 1e3:.1f}K" if r9_n >= 1_000 else str(r9_n))
        cc_cnt = sum(1 for k, v in (corr["country_counts"] if "country_counts" in corr else {}).items() if k != "UNKNOWN" and int(v) > 0) or 5
        basins_cnt = sum(1 for t in catalog["territories"].values() if bool(t["enabled"]) and str(t["category"]) == "CROSSBORDER_BASIN")
        dyn_ctx: Dict[str, Any] = {
            "res12_cells": f"{r12_n:,}", "res12_cells_short": r12_s, "res9_hexes": f"{r9_n:,}", "res9_hexes_short": r9_s,
            "gtfs_count": int(gtfs_count), "countries_count": cc_cnt, "territories_count": int(catalog["territories_count"]),
            "basins_count": basins_cnt, "catalog_version": catalog_version, "s3_region": s3_region,
        }
        ff, ui = "DejaVu Sans, Arial, sans-serif", templates["svg_ui_labels"]
        kpi_pills = tuple((str(c["label"]).format(**dyn_ctx), str(c["value"]).format(**dyn_ctx)) for c in ui["kpi_cards"])
        footer_txt = html.escape(str(ui["footer_tagline"]).format(**dyn_ctx))
        written: List[Path] = []
        for portal in portal_scopes:
            assets_dir = Path(release_dir) / portal / "assets"
            assets_dir.mkdir(parents=True, exist_ok=True)
            portal_label = str(templates["playbooks"][portal]["portal_label"])
            p_ctx = {**dyn_ctx, "portal_label": portal_label}
            edition_txt = html.escape(str(ui["edition_suffix"]).format(**p_ctx))
            for spec in templates["assets_svg_specs"]:
                fname = str(spec["filename"])
                if fname.startswith("05"):
                    continue
                title, subtitle, accent = html.escape(str(spec["title"]).format(**p_ctx)), html.escape(str(spec["subtitle"]).format(**p_ctx)), html.escape(str(spec["accent"]))
                badge_fg = "#0F172A" if accent.upper() == "#E69F00" else "#FFFFFF"
                pills_svg = [
                    f'<rect x="{80 + pi * 365}" y="154" width="345" height="62" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>'
                    f'<rect x="{80 + pi * 365}" y="154" width="6" height="62" rx="3" fill="{accent}"/>'
                    f'<text x="{100 + pi * 365}" y="177" font-family="{ff}" font-size="13" font-weight="700" fill="#475569">{html.escape(lbl)}</text>'
                    f'<text x="{100 + pi * 365}" y="203" font-family="{ff}" font-size="19" font-weight="700" fill="#0F172A">{html.escape(val)}</text>'
                    for pi, (lbl, val) in enumerate(kpi_pills)
                ]
                hls, cards_svg = list(spec["highlights"]), []
                pitch = 112 if len(hls) >= 5 else 124
                for i, hl in enumerate(hls):
                    cy, hl_txt = 242 + i * pitch, str(hl).format(**p_ctx)
                    if ": " in hl_txt:
                        lead, desc = hl_txt.split(": ", 1)
                        txt_nodes = f'<text x="172" y="{cy + 39}" font-family="{ff}" font-size="21" font-weight="700" fill="#0F172A">{html.escape(lead)}</text><text x="172" y="{cy + 69}" font-family="{ff}" font-size="19" fill="#334155">{html.escape(desc)}</text>'
                    else:
                        txt_nodes = f'<text x="172" y="{cy + 54}" font-family="{ff}" font-size="21" font-weight="600" fill="#0F172A">{html.escape(hl_txt)}</text>'
                    cards_svg.append(
                        f'<rect x="80" y="{cy}" width="1440" height="94" rx="12" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>'
                        f'<rect x="80" y="{cy}" width="8" height="94" rx="4" fill="{accent}"/><circle cx="128" cy="{cy + 47}" r="18" fill="{accent}"/>'
                        f'<text x="128" y="{cy + 53}" text-anchor="middle" font-family="{ff}" font-size="18" font-weight="700" fill="{badge_fg}">{i + 1}</text>{txt_nodes}'
                    )
                svg_body = "\n".join([
                    '<?xml version="1.0" encoding="UTF-8"?>',
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
                    f'<rect width="1600" height="900" fill="#F8FAFC"/><rect x="0" y="0" width="1600" height="12" fill="{accent}"/>',
                    f'<text x="80" y="84" font-family="{ff}" font-size="38" font-weight="700" fill="#0F172A">{title}</text>',
                    f'<text x="80" y="126" font-family="{ff}" font-size="22" fill="#334155">{subtitle}</text>',
                    *pills_svg, *cards_svg,
                    '<line x1="80" y1="834" x2="1520" y2="834" stroke="#E2E8F0" stroke-width="1"/>',
                    f'<text x="80" y="864" font-family="{ff}" font-size="15" fill="#475569">{footer_txt}</text>',
                    f'<text x="1520" y="864" text-anchor="end" font-family="{ff}" font-size="15" font-weight="600" fill="#0F172A">{edition_txt}</text>',
                    "</svg>",
                ]) + "\n"
                self.validate_svg_xml_and_palette(svg_body, f"{portal}/assets/{fname}", require_explicit_text_font=True)
                out_p = assets_dir / fname
                tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
                tmp_p.write_text(svg_body, encoding="utf-8")
                os.replace(tmp_p, out_p)
                written.append(out_p)
        return written
