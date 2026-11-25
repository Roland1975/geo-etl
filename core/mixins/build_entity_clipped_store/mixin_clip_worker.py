# core/mixins/build_entity_clipped_store/mixin_clip_worker.py

from pathlib import Path
from typing import List

from core.audit.utils_parquet_contracts import validate_metric_crs
from core.base_processor import BaseProcessor

_CLIP_SQL_FILE = Path("core/sql/build_entity_clipped_store/01_clip_and_dump.sql")


class ClipWorkerMixin:
    """[GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-23], [GLOBAL-ARC-31] & [REG-GEO-04] Physical H3 clip chunk SQL builder mixin."""

    @staticmethod
    def build_clip_chunk_sql(
        batch_ids: List[int],
        prepped_expr: str,
        strategy: str,
        h3_resolutions: List[int],
        active_h3_resolution: int,
        target_h3_col: str,
        cols: List[str],
        p7_preclip_min_cells: int,
        metric_crs: str = "EPSG:3812",
    ) -> str:
        crs = validate_metric_crs(metric_crs)
        batch_ids_str = ", ".join(str(b) for b in batch_ids)
        child_res = [r for r in h3_resolutions if r > active_h3_resolution and f"h3_res{r}" in cols]
        raw_h3 = ", ".join([f"h3_res{r}" for r in child_res])
        u_h3 = ", ".join([f"u.h3_res{r} AS h3_res{r}" for r in child_res])
        null_h3 = ", ".join([f"NULL::BIGINT[] AS h3_res{r}" for r in child_res])
        p7_res = max(0, int(active_h3_resolution) - 2)
        has_name_in = (
            "COALESCE(has_name, FALSE)::BOOLEAN AS has_name"
            if "has_name" in cols
            else "FALSE::BOOLEAN AS has_name"
        )

        if strategy == "point":
            pt_h3_proj = ", ".join([
                f"[h3_cell]::BIGINT[] AS h3_res{r}"
                if r == active_h3_resolution
                else (
                    f"[h3_to_parent_macro(h3_cell, {r})]::BIGINT[] AS h3_res{r}"
                    if r < active_h3_resolution
                    else f"h3_res{r}::BIGINT[] AS h3_res{r}"
                )
                for r in h3_resolutions
                if f"h3_res{r}" in cols
            ])
            pt_where = (
                f"WHERE batch_id IN ({batch_ids_str})"
                if batch_ids_str
                else f"WHERE {target_h3_col} IS NOT NULL AND len({target_h3_col}) > 0"
            )
            return (
                f"WITH unnested_pts AS (SELECT id AS entity_id, unnest({target_h3_col})::BIGINT AS h3_cell, ST_Multi(geometry)::GEOMETRY('{crs}') AS geometry, "
                f"theme, type, version, {has_name_in}, misc {', ' + raw_h3 if raw_h3 else ''} FROM {prepped_expr} {pt_where}) "
                f"SELECT (entity_id || '_' || printf('%x', h3_cell) || '_1')::VARCHAR AS id, entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell, "
                f"geometry::GEOMETRY('{crs}') AS geometry, theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, "
                f"has_name::BOOLEAN AS has_name, misc {', ' + pt_h3_proj if pt_h3_proj else ''} FROM unnested_pts"
            )

        clip_h3_proj = ", ".join([
            f"[h3_cell]::BIGINT[] AS h3_res{r}"
            if r == active_h3_resolution
            else (
                f"[h3_to_parent_macro(h3_cell, {r})]::BIGINT[] AS h3_res{r}"
                if r < active_h3_resolution
                else (
                    f"CASE WHEN cell_cnt = 1 THEN h3_res{r}::BIGINT[] "
                    f"ELSE h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform("
                    f"geometry, '{crs}', 'OGC:CRS84', true)), {r})::BIGINT[] END AS h3_res{r}"
                )
            )
            for r in h3_resolutions
            if f"h3_res{r}" in cols
        ])
        tpl = _CLIP_SQL_FILE.read_text(encoding="utf-8").strip().rstrip(";")
        return BaseProcessor.render_sql(
            tpl,
            target_h3_col=target_h3_col,
            strategy=strategy,
            has_name_in=has_name_in,
            p7_res=p7_res,
            p7_preclip_min_cells=int(p7_preclip_min_cells),
            null_h3_clause=(", " + null_h3 if null_h3 else ""),
            raw_h3_clause=(", " + raw_h3 if raw_h3 else ""),
            u_h3_clause=(", " + u_h3 if u_h3 else ""),
            clip_h3_clause=(", " + clip_h3_proj if clip_h3_proj else ""),
            prepped_expr=prepped_expr,
            batch_ids_str=batch_ids_str,
            metric_crs=crs,
        )
