# core/mixins/build_entity_clipped_store/mixin_clip_worker.py
# VERSION ID: 02

from pathlib import Path
from typing import List

_CLIP_CHUNK_SQL = Path("core/sql/build_entity_clipped_store_chunk.sql")


class ClipWorkerMixin:
    """[GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-31] & [REG-GEO-04] Physical H3 clip chunk SQL builder mixin."""

    @staticmethod
    def build_clip_chunk_sql(
        batch_ids: List[int],
        prepped_expr: str,
        strategy: str,
        h3_resolutions: List[int],
        active_h3_resolution: int,
        target_h3_col: str,
        cols: List[str],
    ) -> str:
        batch_ids_str = ", ".join(str(b) for b in batch_ids)
        raw_h3 = ", ".join([f"h3_res{r}" for r in h3_resolutions if f"h3_res{r}" in cols])
        u_h3 = ", ".join([f"u.h3_res{r} AS h3_res{r}" for r in h3_resolutions if f"h3_res{r}" in cols])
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
            return (
                f"WITH unnested_pts AS (SELECT id AS entity_id, unnest({target_h3_col})::BIGINT AS h3_cell, "
                f"ST_Multi(geometry)::GEOMETRY('EPSG:3812') AS geometry, theme, type, version, "
                f"{has_name_in}, misc {', ' + raw_h3 if raw_h3 else ''} "
                f"FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})) "
                f"SELECT (entity_id || '_' || printf('%x', h3_cell) || '_1')::VARCHAR AS id, "
                f"entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell, "
                f"geometry::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme, "
                f"type::VARCHAR AS type, version::INTEGER AS version, "
                f"has_name::BOOLEAN AS has_name, misc {', ' + pt_h3_proj if pt_h3_proj else ''} "
                f"FROM unnested_pts"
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
                    f"geometry, 'EPSG:3812', 'OGC:CRS84', true)), {r})::BIGINT[] END AS h3_res{r}"
                )
            )
            for r in h3_resolutions
            if f"h3_res{r}" in cols
        ])
        tpl = _CLIP_CHUNK_SQL.read_text(encoding="utf-8").strip().rstrip(";")
        return tpl.format(
            target_h3_col=target_h3_col,
            strategy=strategy,
            has_name_in=has_name_in,
            raw_h3_clause=(", " + raw_h3 if raw_h3 else ""),
            u_h3_clause=(", " + u_h3 if u_h3 else ""),
            clip_h3_clause=(", " + clip_h3_proj if clip_h3_proj else ""),
            prepped_expr=prepped_expr,
            batch_ids_str=batch_ids_str,
        )