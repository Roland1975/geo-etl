# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_sql_and_notebooks.py

import html
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Tuple
import duckdb
import h3
import pyarrow.parquet as pq
from shapely.geometry import Polygon, mapping
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

ASSET_SVG_FILENAMES: Tuple[str, ...] = (
    "01_architecture_h3_res12.svg",
    "02_crossborder_proof_benelux.svg",
    "03_multimodal_gtfs_13_ops.svg",
    "04_urban_micro_granularity.svg",
    "05_territory_coverage_map.svg",
    "06_build_vs_buy_roi.svg",
)
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)


class PortalSqlAndNotebooksMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Renders multi-dialect SQL scripts, nbformat 4.5 notebooks, OGC:CRS84 territory GeoJSON and 6 marketing SVGs."""

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def render_portal_sql_scripts(
        self: Any,
        release_dir: Path,
        templates: Mapping[str, Any],
        catalog_version: str,
        s3_bucket_uri: str,
        s3_region: str,
    ) -> List[Path]:
        """1. Writes the 4 SQL portal scripts atomically and verifies H3 signatures, qa_status_code filter and 0 banned CRS Fail-Fast."""
        sql_dir = Path(release_dir) / "sql"
        sql_dir.mkdir(parents=True, exist_ok=True)
        schema_suffix = re.sub(r"[^A-Za-z0-9]+", "_", catalog_version).upper().strip("_")
        fmt_ctx = {"catalog_version": catalog_version, "schema_suffix": schema_suffix, "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region}
        expected_files = ("snowflake_ddl_and_views.sql", "snowflake_usage_examples.sql", "carto_workflows_join.sql", "databricks_views_v1_v6.sql")
        written: List[Path] = []
        sql_tpls = templates["sql"]
        for fname in expected_files:
            if fname not in sql_tpls:
                raise KeyError(f"[REG-EXP-03] Missing SQL template '{fname}' in sql_and_notebook_templates.yaml.")
            rendered = str(sql_tpls[fname]).format(**fmt_ctx)
            if _BANNED_CRS_RE.search(rendered):
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in rendered SQL '{fname}'.")
            if "qa_status_code" not in rendered:
                raise ValueError(f"[REG-EXP-03] Missing qa_status_code filter in rendered SQL '{fname}'.")
            if fname == "snowflake_ddl_and_views.sql" and ("CREATE EXTERNAL TABLE" in rendered.upper() or "SECURE VIEW" not in rendered.upper()):
                raise ValueError("[REG-EXP-03] Snowflake DDL must use Managed/Iceberg + SECURE VIEW and 0 CREATE EXTERNAL TABLE.")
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
        self: Any,
        release_dir: Path,
        templates: Mapping[str, Any],
        catalog_version: str,
    ) -> List[Path]:
        """2. Writes quickstart_databricks.ipynb and executive_demo.ipynb as valid nbformat 4.5 JSON atomically."""
        nb_dir = Path(release_dir) / "notebooks"
        nb_dir.mkdir(parents=True, exist_ok=True)
        written: List[Path] = []
        nb_tpls = templates["notebooks"]
        for nb_key in ("quickstart_databricks", "executive_demo"):
            if nb_key not in nb_tpls:
                raise KeyError(f"[REG-EXP-03] Missing notebook template '{nb_key}' in sql_and_notebook_templates.yaml.")
            spec = nb_tpls[nb_key]
            fname = str(spec["filename"])
            cells_out: List[Dict[str, Any]] = []
            for idx, cell_spec in enumerate(spec["cells"]):
                c_type = str(cell_spec["cell_type"]).strip()
                raw_src = str(cell_spec["source"]).replace("{catalog_version}", catalog_version)
                if _BANNED_CRS_RE.search(raw_src):
                    raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in notebook '{fname}'.")
                cell_obj: Dict[str, Any] = {"cell_type": c_type, "id": f"{nb_key}_cell_{idx}", "metadata": {}, "source": raw_src.splitlines(keepends=True)}
                if c_type == "code":
                    cell_obj["execution_count"], cell_obj["outputs"] = None, []
                cells_out.append(cell_obj)
            if not cells_out:
                raise ValueError(f"[REG-EXP-03] Notebook '{fname}' has 0 cells.")
            nb_doc = {
                "cells": cells_out,
                "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python", "version": "3.11"}},
                "nbformat": 4, "nbformat_minor": 5,
            }
            out_p = nb_dir / fname
            tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.ipynb")
            tmp_p.write_text(json.dumps(nb_doc, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp_p, out_p)
            written.append(out_p)
        return written

    def build_territory_boundaries_geojson(
        self: Any,
        release_dir: Path,
        canonical_root: Path,
        rollups_root: Path,
        territories_cfg: Mapping[str, Mapping[str, Any]],
    ) -> Tuple[Path, Dict[str, Dict[str, Any]]]:
        """3. Computes exact OGC:CRS84 territory polygons (CCW via shapely.unary_union) and per-territory metrics from Stage 10/20."""
        manifests_dir = Path(release_dir) / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)
        out_gj = manifests_dir / "territory_boundaries.geojson"
        features: List[Dict[str, Any]] = []
        metrics_by_slug: Dict[str, Dict[str, Any]] = {}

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

            geom_obj: Any = None
            if res6_set:
                polys: List[Polygon] = []
                for h6 in sorted(res6_set):
                    ring = [(float(lon), float(lat)) for lat, lon in h3.cell_to_boundary(h6)]
                    ring.append(ring[0])
                    polys.append(orient(Polygon(ring), sign=1.0))
                merged = unary_union(polys)
                if not merged.is_valid:
                    merged = merged.buffer(0)
                if merged.geom_type == "Polygon":
                    merged = orient(merged, sign=1.0)
                geom_obj = mapping(merged)

            metrics_by_slug[slug] = {
                "territory_slug": slug, "display_name": str(t_info["display_name"]), "category": str(t_info["category"]),
                "coverage_completeness": str(t_info["coverage_completeness"]), "bounds_caveat_note": str(t_info["bounds_caveat_note"]),
                "res12_cells": res12_cells, "res9_cells": res9_cells, "res8_cells": res8_cells, "res6_tiles": len(res6_set),
                "country_counts": country_counts, "canonical_mb": canon_mb, "rollups_mb": rollup_mb, "total_zstd_mb": total_mb,
            }
            features.append({
                "type": "Feature",
                "properties": {
                    "territory_slug": slug, "display_name": str(t_info["display_name"]), "category": str(t_info["category"]),
                    "coverage_completeness": str(t_info["coverage_completeness"]), "crs": "OGC:CRS84",
                    "res12_cells": res12_cells, "res9_cells": res9_cells, "res8_cells": res8_cells,
                    "res6_tiles": len(res6_set), "total_zstd_mb": total_mb, "bounds_caveat_note": str(t_info["bounds_caveat_note"]),
                },
                "geometry": geom_obj,
            })

        gj_txt = json.dumps({"type": "FeatureCollection", "name": "commercial_territory_boundaries", "crs_name": "OGC:CRS84", "features": features}, indent=2) + "\n"
        if _BANNED_CRS_RE.search(gj_txt):
            raise ValueError("[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in territory_boundaries.geojson.")
        tmp_gj = out_gj.with_suffix(f".tmp.{os.getpid()}.geojson")
        tmp_gj.write_text(gj_txt, encoding="utf-8")
        os.replace(tmp_gj, out_gj)
        return out_gj, metrics_by_slug

    def render_marketing_asset_svgs(
        self: Any,
        release_dir: Path,
        templates: Mapping[str, Any],
        territory_metrics: Mapping[str, Mapping[str, Any]],
        interactive_svg_text: str,
        catalog_version: str,
        gtfs_count: int,
    ) -> List[Path]:
        """4. Writes the 6 standalone 1600x900 SVGs under release_dir/assets/ (05_territory_coverage_map.svg mirrors interactive SVG statically)."""
        assets_dir = Path(release_dir) / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        corr = territory_metrics.get("benelux_fr_de_corridor", {"res12_cells": 0, "res9_cells": 0, "res6_tiles": 0, "total_zstd_mb": 0.0})
        written: List[Path] = []
        for spec in templates["assets_svg_specs"]:
            fname = str(spec["filename"])
            out_p = assets_dir / fname
            if fname == "05_territory_coverage_map.svg":
                svg_body = _SCRIPT_TAG_RE.sub("", interactive_svg_text).replace('viewBox="0 0 1600 960"', 'viewBox="0 0 1600 900" width="1600" height="900"', 1)
            else:
                title, subtitle, accent = html.escape(str(spec["title"])), html.escape(str(spec["subtitle"])), html.escape(str(spec["accent"]))
                cards = [
                    f'<rect x="90" y="{270 + i * 108}" width="1420" height="84" rx="12" fill="#162032" stroke="{accent}" stroke-width="2"/>'
                    f'<circle cx="136" cy="{312 + i * 108}" r="16" fill="{accent}"/>'
                    f'<text x="136" y="{318 + i * 108}" text-anchor="middle" font-size="18" font-weight="700" fill="#0B1120">{i + 1}</text>'
                    f'<text x="176" y="{320 + i * 108}" font-size="24" fill="#F8FAFC">{html.escape(str(hl))}</text>'
                    for i, hl in enumerate(spec["highlights"])
                ]
                kpi = f"Release {html.escape(catalog_version)} | Corridor: {int(corr['res12_cells']):,} H3 Res 12 | {int(corr['res9_cells']):,} H3 Res 9 | {int(corr['res6_tiles']):,} H3 Res 6 | {gtfs_count} GTFS Operators | OGC:CRS84 | AWS S3"
                svg_body = "\n".join([
                    '<?xml version="1.0" encoding="UTF-8"?>',
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">',
                    f'<rect width="1600" height="900" fill="#0B1120"/><rect x="0" y="0" width="1600" height="14" fill="{accent}"/>',
                    f'<text x="90" y="108" font-family="DejaVu Sans, Arial, sans-serif" font-size="44" font-weight="700" fill="#FFFFFF">{title}</text>',
                    f'<text x="90" y="156" font-family="DejaVu Sans, Arial, sans-serif" font-size="24" fill="#CBD5E1">{subtitle}</text>',
                    f'<rect x="90" y="184" width="1420" height="52" rx="8" fill="#1E293B"/>',
                    f'<text x="112" y="218" font-family="DejaVu Sans, Arial, sans-serif" font-size="20" font-weight="600" fill="{accent}">{kpi}</text>',
                    '<g font-family="DejaVu Sans, Arial, sans-serif">', *cards, "</g>",
                    '<text x="90" y="864" font-family="DejaVu Sans, Arial, sans-serif" font-size="16" fill="#94A3B8">Overture Maps (CDLA-2.0) | OpenStreetMap (ODbL-1.0) | Public GTFS Operators | 0 PII GDPR-Native</text>',
                    "</svg>",
                ]) + "\n"
            tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}.svg")
            tmp_p.write_text(svg_body, encoding="utf-8")
            os.replace(tmp_p, out_p)
            written.append(out_p)
        return written
